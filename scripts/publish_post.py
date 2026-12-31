#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""블로그 포스트 원클릭 발행 스크립트 (publish_post.py).

`posts/<slug>/index.html` 생성 + 카드 이미지 복사 + 홈 `index.html` 최상단 카드
삽입 + `scripts/update_sitemap.py` · `scripts/build_nav_and_feed.py` 호출을 한 번에 처리한다.
(실제 발행 시 새 글과 직전 글의 이전/다음 글 링크와 `feed.xml` 까지 최신 상태로 갱신된다.)
새 글 하단에는 X(@DevScalper) 팔로우·DM · RSS 구독 공통 안내 박스(`<!-- post-cta:start -->`)가
`build_nav_and_feed.py` 의 `build_cta_block()` 을 그대로 써서 자동으로 들어간다.

    python3 scripts/publish_post.py --slug 2026-12-20-lunch --category insight \\
        --title "..." --short-title "[2026.12.20] 점심 AI 인사이트 — ..." \\
        --summary "..." --eyebrow "점심 인사이트" --kicker "인사이트 4단" \\
        --tags "#인사이트,#AI개발" \\
        --cards-dir ../downloads/my-cards --body-md ../downloads/my-body.md

지원 모드
  * cards    : 표지 → [구분선·소제목 → 카드 1장 → 본문] 교차 배치 (이슈/인사이트/툴 글)
  * dialogue : 캐릭터 말풍선(`**후배군**: ...`) + 장표(`> **📌 장표 1 · ...**`) 대화형 글
  * auto     : 입력에서 자동 판별(기본)

주요 옵션 (전체는 `--help`)
  --category           ai | dialogue | insight | oss (`dialogue` = 대화형 시리즈)
  --spec FILE          JSON 스펙(메타 + 섹션 + 블록). CLI 옵션이 스펙보다 우선.
  --body-md FILE       본문 마크다운. 대화형 초안이면 `## 본문 (게시용)`부터 읽는다.
  --cards-dir DIR      표지·카드 이미지가 있는 폴더 → posts/<slug>/assets/ 로 복사
  --cover FILE         표지 파일명 (기본: 01_cover.png → 없으면 cover.png/poster.png/첫 이미지)
  --dry-run            실제 저장소는 건드리지 않고 /tmp/publish_post_preview/<slug>/ 에 생성·검증
  --force              같은 slug 가 이미 있어도 덮어쓰기(홈 카드는 맨 위로 교체)
  --no-sitemap         update_sitemap.py 호출 생략
  --no-nav-feed        build_nav_and_feed.py 호출 생략 (이전/다음 글·feed.xml 갱신 안 함)

사용 예시·스펙 형식은 같은 폴더의 README.md 참고.
"""

from __future__ import annotations

import argparse
import datetime as dt
import html
import importlib.util
import json
import re
import shutil
import struct
import subprocess
import sys
from html.parser import HTMLParser
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
BLOG_ROOT = SCRIPT_DIR.parent

DEFAULT_BASE_URL = "https://scalper86.github.io"
CATEGORIES = ("ai", "dialogue", "insight", "oss")
SLOT_TIMES = {"morning": "08:00", "lunch": "13:30", "afternoon": "16:30", "evening": "20:00"}
SLOT_LABELS = {
    "morning": "아침 AI 브리핑",
    "lunch": "점심 AI 인사이트",
    "afternoon": "오후 AI 포스팅",
    "evening": "저녁 오픈소스·툴",
}
CATEGORY_LABELS = {"ai": "AI 이슈", "dialogue": "대화형", "insight": "인사이트", "oss": "오픈소스·툴"}
IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp", ".gif", ".svg", ".avif"}
WEEKDAY_KO = ["월", "화", "수", "목", "금", "토", "일"]
CIRCLED = {i: chr(0x2460 + i - 1) for i in range(1, 21)}
CIRCLED_CHARS = "".join(CIRCLED.values())

CHARACTERS = {
    "sinip": {"name": "후배군", "file": "sinip.png", "alt": "후배군 — 강아지"},
    "seonbae": {"name": "선배군", "file": "seonbae.png", "alt": "선배군 — 안경 쓴 부엉이"},
    "gihoek": {"name": "기획군", "file": "gihoek.png", "alt": "기획군 — 안경 쓴 여우"},
    "devteam": {"name": "개발팀", "file": "devteam.png", "alt": "개발팀 — 안경 쓴 회색 고양이"},
}
CHAR_ALIASES = {
    "후배군": "sinip",
    "sinip": "sinip",
    "선배군": "seonbae",
    "seonbae": "seonbae",
    "기획군": "gihoek",
    "gihoek": "gihoek",
    "개발팀": "devteam",
    "devteam": "devteam",
}

DIALOG_RE = re.compile(r"^\*\*([^*]{1,20})\*\*\s*:\s*(.+)$")
BOLD_ONLY_RE = re.compile(r"^\*\*([^*]+)\*\*$")
PART_HEADING_RE = re.compile(r"^(?:\d+\s*부|[①②③④⑤⑥⑦⑧⑨⑩]|Part\s*\d+)")

FORBIDDEN_PATTERNS = [
    (re.compile(r"<audio\b", re.I), "오디오 태그(<audio>) 금지 — 블로그 본문에 오디오 없음"),
    (re.compile(r"\.mp3\b", re.I), "mp3 파일 참조 금지 — 블로그 본문에 오디오 없음"),
    (re.compile(r"검토\s*메모"), "검토 메모 문구 금지"),
    (re.compile(r"\[검토"), "검토용 메모 금지"),
    (re.compile(r"초안을\s*먼저\s*보여"), "초안 검토 문구 금지"),
    (re.compile(r"발행\s*전에?\s*보여\s*드"), "발행 전 검토 문구 금지"),
    (re.compile(r"내부\s*작업\s*문구"), "내부 작업 문구 금지"),
    (re.compile(r"AI\s*[\(（]?면책"), "AI 면책 문구 금지"),
    (re.compile(r"본\s*글은\s*AI"), "AI 작성 고지 문구 금지"),
    (re.compile(r"AI\s*(?:가|로)\s*(?:작성|생성)했"), "AI 작성·생성 고지 문구 금지"),
]

# ---------------------------------------------------------------------------
# 공용 유틸
# ---------------------------------------------------------------------------


def esc(s: object) -> str:
    """HTML 속성·텍스트 공용 이스케이프."""
    return html.escape("" if s is None else str(s), quote=True)


def esc_text(s: object) -> str:
    return html.escape("" if s is None else str(s), quote=False)


def _apply_emphasis(s: str) -> str:
    s = re.sub(r"\*\*([^*]+)\*\*", r"<strong>\1</strong>", s)
    s = re.sub(r"(?<!\*)\*([^*\s][^*]*?)\*(?!\*)", r"<em>\1</em>", s)
    return s


def render_inline(text: str) -> str:
    """인라인 마크다운(**strong**, *em*, `code`, [text](url)) → HTML."""
    if text is None:
        return ""
    tokens: list[str] = []

    def stash(snippet: str) -> str:
        tokens.append(snippet)
        return f"\x00{len(tokens) - 1}\x00"

    s = html.escape(str(text), quote=False)
    # 코드 스팬 보호
    s = re.sub(r"`([^`]+)`", lambda m: stash("<code>" + m.group(1) + "</code>"), s)
    # 링크
    def link_repl(m: re.Match) -> str:
        label = _apply_emphasis(m.group(1))
        url = m.group(2)
        return stash(f'<a href="{url}" target="_blank" rel="noopener">{label}</a>')

    s = re.sub(r"\[([^\]]+)\]\((https?://[^)\s]+)\)", link_repl, s)
    s = _apply_emphasis(s)
    # 본문 텍스트 노드에 그대로 적힌 평문 URL 자동 링크 (코드 스팬·마크다운 링크는 이미 stash/HTML 로 보호됨)
    s = autolink_plain_urls(s)
    for _ in range(6):
        if "\x00" not in s:
            break
        s = re.sub(r"\x00(\d+)\x00", lambda m: tokens[int(m.group(1))], s)
    return s


def strip_md(text: str) -> str:
    """마크다운 장식을 걷어 낸 평문(alt/id 생성용)."""
    s = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", text or "")
    s = s.replace("**", "").replace("`", "")
    s = re.sub(r"(?<!\*)\*([^*]+)\*(?!\*)", r"\1", s)
    return s.strip()


def slugify_ascii(text: str, fallback: str = "section") -> str:
    s = re.sub(r"[^a-z0-9]+", "-", (text or "").lower()).strip("-")
    return s or fallback


def normalize_tag(tag: str) -> str:
    t = (tag or "").strip()
    if not t:
        return ""
    return t if t.startswith("#") else "#" + t


def parse_tags(value) -> list[str]:
    if value is None:
        return []
    if isinstance(value, (list, tuple)):
        items = value
    else:
        items = re.split(r"[,;\s]+", str(value))
    out = []
    for item in items:
        t = normalize_tag(item)
        if t and t not in out:
            out.append(t)
    return out


AUDIENCE_LABEL = "이 글이 필요한 분"
SHORTS_CHANNEL = "AI 낙서장 | Doodle AI"
SHORTS_CTA = "✏️ 이 내용을 45초 손그림 쇼츠로 복습하기 →"

# 테마(라이트 노트 기본 · 다크 토글) — 모든 글 HTML 에 들어가는 공통 조각.
# 기존 posts/*/index.html 일괄 적용 스크립트도 같은 문자열을 쓴다.
THEME_INIT_SCRIPT = (
    "<script>\n"
    "(function(){try{var t=localStorage.getItem('theme');if(t!=='dark'&&t!=='light'){t='light';}document.documentElement.setAttribute('data-theme',t);}catch(e){document.documentElement.setAttribute('data-theme','light');}})();\n"
    "</script>"
)
THEME_TOGGLE_BUTTON = (
    '<button class="theme-toggle" type="button" id="theme-toggle" aria-label="다크 모드 전환" title="다크 모드 전환" aria-pressed="false">🌙</button>'
)
THEME_TOGGLE_SCRIPT = """<script>
(function () {
  var root = document.documentElement;
  var btn = document.getElementById('theme-toggle');
  if (!btn) return;
  function sync() {
    var dark = root.getAttribute('data-theme') === 'dark';
    btn.textContent = dark ? '☀️' : '🌙';
    btn.title = dark ? '라이트 모드로 전환' : '다크 모드로 전환';
    btn.setAttribute('aria-pressed', String(dark));
    var meta = document.querySelector('meta[name="theme-color"]');
    if (meta) meta.setAttribute('content', dark ? '#0B1120' : '#FAF7F2');
  }
  btn.addEventListener('click', function () {
    var next = root.getAttribute('data-theme') === 'dark' ? 'light' : 'dark';
    root.setAttribute('data-theme', next);
    try { localStorage.setItem('theme', next); } catch (e) {}
    sync();
  });
  sync();
})();
</script>"""


def parse_tldr(value) -> list[str]:
    """`--tldr "줄1|줄2|줄3"`(또는 리스트·줄바꿈) → 핵심 결론 줄 목록."""
    if value is None:
        return []
    if isinstance(value, (list, tuple)):
        items = [str(v) for v in value]
    else:
        raw = str(value)
        items = raw.split("|") if "|" in raw else raw.splitlines()
    out: list[str] = []
    for item in items:
        s = item.strip()
        if s:
            out.append(s)
    return out


def derive_label(url: str) -> str:
    s = re.sub(r"^https?://", "", url)
    if len(s) <= 44:
        return s
    m = re.match(r"^(https?://[^/]+)", url)
    if m:
        return re.sub(r"^https?://", "", m.group(1)).rstrip("/")
    return s[:44]


# 본문 평문 URL 자동 링크용 패턴 — HTML 이스케이프된 텍스트에서 ASCII URL 문자만 잡는다.
BARE_URL_RE = re.compile(r"https?://[A-Za-z0-9\-._~:/?#\[\]@!$&'()*+,;=%]+")
_URL_TRAILING_PUNCT = ".,;:!?'\"”’…»"
_URL_ENTITY_STOPS = ("&lt;", "&gt;", "&quot;")


def _trim_url_tail(raw: str) -> tuple[str, str]:
    """URL 뒤에 붙어 버린 구두점·닫는 괄호·HTML 엔티티 조각을 떼어 낸다(괄호는 짝이 맞으면 유지)."""
    cut = len(raw)
    for stop in _URL_ENTITY_STOPS:
        idx = raw.find(stop)
        if idx != -1:
            cut = min(cut, idx)
    url, tail = raw[:cut], raw[cut:]
    while url:
        ch = url[-1]
        if ch in _URL_TRAILING_PUNCT:
            url = url[:-1]
        elif ch == ")" and url.count("(") < url.count(")"):
            url = url[:-1]
        elif ch == "]" and url.count("[") < url.count("]"):
            url = url[:-1]
        elif ch == "(" and url.count("(") > url.count(")"):
            url = url[:-1]
        elif ch == "[" and url.count("[") > url.count("]"):
            url = url[:-1]
        elif ch == "}" and url.count("{") < url.count("}"):
            url = url[:-1]
        else:
            break
    return url, tail


def autolink_plain_urls(s: str) -> str:
    """이미 HTML 이스케이프된 텍스트 노드 안의 평문 `https?://...` 를 클릭 가능한 <a> 로 바꾼다.

    - href 는 원문 URL 그대로(이스케이프 상태 유지, `&amp;` 는 속성에서도 올바른 표기).
    - 표시 텍스트는 `ul.sources` 와 같은 `derive_label()` 규칙(짧으면 경로까지, 길면 도메인만).
    - 이미 태그 속성(`href="..."`, `src="..."`) 안이면 건드리지 않는다.
    """
    if not s or "http" not in s:
        return s

    def repl(m: re.Match) -> str:
        before = s[max(0, m.start() - 6) : m.start()].lower()
        if before.endswith(("href=", "src=\'", "href=\'", "src=", "=\"", "='")):
            return m.group(0)
        url, tail = _trim_url_tail(m.group(0))
        if not url or url in ("http://", "https://"):
            return m.group(0)
        label = derive_label(url)
        return f'<a href="{url}" target="_blank" rel="noopener">{label}</a>{tail}'

    return BARE_URL_RE.sub(repl, s)


def strip_title_prefix(title: str) -> str:
    """'[2026.12.19] 점심 AI 인사이트 — 헤드라인' → '헤드라인'."""
    m = re.match(r"^\[[^\]]+\]\s*[^—]+—\s*(.+)$", title or "")
    return m.group(1).strip() if m else (title or "").strip()


def strip_date_prefix(title: str) -> str:
    return re.sub(r"^\[[^\]]+\]\s*", "", (title or "").strip()).strip()


def derive_home_title(title: str) -> str:
    return strip_title_prefix(title)


def korean_weekday(date_str: str) -> str:
    y, m, d = (int(x) for x in date_str.split("-"))
    return WEEKDAY_KO[dt.date(y, m, d).weekday()]


def display_date(date_str: str) -> str:
    return date_str.replace("-", ".")


def image_size(path: Path) -> tuple[int, int] | None:
    """PNG/JPEG/GIF/WebP 헤더에서 (width, height) 읽기."""
    try:
        data = path.read_bytes()
    except OSError:
        return None
    if data[:8] == b"\x89PNG\r\n\x1a\n" and len(data) >= 24:
        w, h = struct.unpack(">II", data[16:24])
        return int(w), int(h)
    if data[:6] in (b"GIF87a", b"GIF89a") and len(data) >= 10:
        w, h = struct.unpack("<HH", data[6:10])
        return int(w), int(h)
    if data[:2] == b"\xff\xd8":
        i = 2
        n = len(data)
        while i + 9 < n:
            if data[i] != 0xFF:
                i += 1
                continue
            marker = data[i + 1]
            if marker in (0xD8, 0xD9):
                i += 2
                continue
            seg_len = struct.unpack(">H", data[i + 2 : i + 4])[0]
            if marker in (0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7, 0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF):
                h, w = struct.unpack(">HH", data[i + 5 : i + 9])
                return int(w), int(h)
            i += 2 + seg_len
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        chunk = data[12:16]
        if chunk == b"VP8X" and len(data) >= 30:
            w = 1 + int.from_bytes(data[24:27], "little")
            h = 1 + int.from_bytes(data[27:30], "little")
            return w, h
        if chunk == b"VP8 " and len(data) >= 30:
            w, h = struct.unpack("<HH", data[26:30])
            return w & 0x3FFF, h & 0x3FFF
        if chunk == b"VP8L" and len(data) >= 25:
            b = int.from_bytes(data[21:25], "little")
            return (b & 0x3FFF) + 1, ((b >> 14) & 0x3FFF) + 1
    return None


def find_cover_file(cards_dir: Path, explicit: str | None) -> str:
    if explicit:
        return explicit
    for name in ("01_cover.png", "cover.png", "poster.png", "01_cover.jpg", "cover.jpg"):
        if (cards_dir / name).is_file():
            return name
    imgs = sorted(
        p.relative_to(cards_dir).as_posix()
        for p in cards_dir.rglob("*")
        if p.is_file() and p.suffix.lower() in IMAGE_EXTS
    )
    return imgs[0] if imgs else "01_cover.png"


def load_cards_json(cards_dir: Path | None) -> dict:
    """cards-dir 안의 선택적 cards.json (파일명 → alt/캡션 메타) 로드."""
    if not cards_dir:
        return {}
    p = cards_dir / "cards.json"
    if not p.is_file():
        return {}
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    if not isinstance(data, dict):
        return {}
    result: dict = {}
    if isinstance(data.get("cards"), dict):
        if isinstance(data.get("cover"), dict):
            cover = data["cover"]
            fname = cover.get("file")
            if fname:
                result[fname] = dict(cover)
        for k, v in data["cards"].items():
            result[k] = v if isinstance(v, dict) else {"alt": str(v)}
    else:
        for k, v in data.items():
            if k in ("cover", "cards"):
                continue
            result[k] = v if isinstance(v, dict) else {"alt": str(v)}
    return result


def card_meta_for(cards_meta: dict, filename: str) -> dict:
    fn = Path(filename).name
    v = cards_meta.get(fn) or cards_meta.get(filename) or {}
    return v if isinstance(v, dict) else {"alt": str(v)}


# ---------------------------------------------------------------------------
# 메타 모델
# ---------------------------------------------------------------------------


class PostMeta:
    def __init__(self):
        self.slug = ""
        self.category = "insight"
        self.date = ""
        self.time = "13:30"
        self.title = ""
        self.short_title = ""
        self.summary = ""
        self.description = ""
        self.og_description = ""
        self.twitter_description = ""
        self.eyebrow = ""
        self.kicker = ""
        self.read_time = ""
        self.tags: list[str] = []
        self.cover_file = "01_cover.png"
        self.cover_src = "assets/01_cover.png"
        self.cover_in_assets = True
        self.cover_alt = ""
        self.cover_w = 0
        self.cover_h = 0
        self.gallery_cover_alt = ""
        self.thumb_pos = "50% 30%"
        self.thumb_alt = ""
        self.mode = "cards"
        self.card_caption = "탭하면 크게 볼 수 있어요"
        self.article_end = "읽어 주셔서 고맙습니다."
        self.sources_heading = ""
        # 머리말 박스(선택) — 비어 있으면 렌더링하지 않는다(기존 글과 1바이트 동일)
        self.audience = ""
        self.tldr: list[str] = []
        self.shorts_url = ""
        self.shorts_title = ""
        self.extra_css = ""
        self.base_url = DEFAULT_BASE_URL
        self.home_meta = ""
        self.home_title = ""
        self.home_summary = ""
        self.auto_cards = True

    @property
    def url(self) -> str:
        return f"{self.base_url.rstrip('/')}/posts/{self.slug}/"

    @property
    def og_image(self) -> str:
        return f"{self.base_url.rstrip('/')}/posts/{self.slug}/{self.cover_src}"

    def home_meta_text(self) -> str:
        if self.home_meta:
            return self.home_meta
        parts = [f"{display_date(self.date)} ({korean_weekday(self.date)})"]
        if self.eyebrow:
            parts.append(self.eyebrow)
        if self.kicker:
            parts.append(self.kicker)
        return " · ".join(parts)

    def home_title_text(self) -> str:
        return self.home_title or derive_home_title(self.title)

    def home_summary_text(self) -> str:
        return self.home_summary or self.summary

    def home_thumb_alt_text(self) -> str:
        return self.thumb_alt or self.cover_alt or self.title

    def published_time(self) -> str:
        return f"{self.date}T{self.time}:00+09:00"


# ---------------------------------------------------------------------------
# 마크다운/블록 → HTML 렌더러
# ---------------------------------------------------------------------------


class Renderer:
    def __init__(self, meta: PostMeta, card_queue: list[str] | None = None, cards_meta: dict | None = None):
        self.meta = meta
        self.mode = meta.mode
        self.cards_meta = cards_meta or {}
        self.queue = list(card_queue or [])
        self.auto_cards = meta.auto_cards and self.mode == "cards" and bool(self.queue)
        self.parts: list[str] = []
        self.features: set[str] = set()
        # 표지가 갤러리 0번
        cover_alt = meta.gallery_cover_alt or (
            "표지 — " + strip_date_prefix(strip_title_prefix(meta.short_title or meta.title))
        )
        self.gallery: list[dict] = [{"src": meta.cover_src, "alt": cover_alt}]
        self.gallery_index: dict[str, int] = {meta.cover_src: 0}
        self.h2_seen = False
        self.step_count = 0
        self.section_count = 0
        self.part_count = 0
        self.sources_mode: str | None = None  # None | 'inline' | 'final'
        self.used_cards: set[str] = set()

    # ---- 기본 추가 ----
    def add(self, block: str) -> None:
        self.parts.append(block.rstrip("\n"))

    def asset_src(self, name: str) -> str:
        name = str(name).replace("\\", "/").strip()
        while name.startswith("./"):
            name = name[2:]
        if name.startswith("assets/") or (("/" in name) and not name.startswith("posts/")):
            return name
        return "assets/" + name

    # ---- 개별 블록 ----
    def render_p(self, text: str) -> None:
        self.add(f"      <p>{render_inline(text)}</p>")

    def render_narration(self, text: str) -> None:
        self.features.add("dialogue")
        self.add(f'      <p class="narration">{render_inline(text)}</p>')

    def render_h2(self, num: str | None, title: str, anchor_id: str | None = None) -> None:
        self.h2_seen = True
        if not anchor_id:
            self.section_count += 1
            anchor_id = f"section-{self.section_count}"
        cls = "section first" if self.parts and (not any('class="section' in p for p in self.parts)) else "section"
        # first 판정: 이전에 h2.section 이 없으면 first
        if not any(re.search(r'<h2 class="section', p) for p in self.parts):
            cls = "section first"
        lines = [f'      <h2 class="{cls}" id="{esc(anchor_id)}">']
        if num:
            lines.append(f'        <span class="num">{render_inline(num)}</span>')
        lines.append(f'        <span class="t">{render_inline(title)}</span>')
        lines.append("      </h2>")
        self.add("\n".join(lines))

    def render_h3_sub(self, title: str) -> None:
        m = re.match(rf"^([{CIRCLED_CHARS}])\s*(.+)$", title.strip())
        if m:
            self.add(
                '      <h3 class="sub"><span class="num">'
                + esc_text(m.group(1))
                + '</span><span class="t">'
                + render_inline(m.group(2))
                + "</span></h3>"
            )
        else:
            self.add(f'      <h3 class="sub"><span class="t">{render_inline(title)}</span></h3>')

    def render_step(self, title: str, no: str | None = None, anchor_id: str | None = None) -> None:
        self.features.add("step")
        self.step_count += 1
        if not anchor_id:
            anchor_id = f"step-{self.step_count}"
        title = title.strip()
        if no is None:
            m = re.match(rf"^([{CIRCLED_CHARS}])\s*(.+)$", title)
            if m:
                no, title = m.group(1), m.group(2)
        lines = [f'      <h3 class="step" id="{esc(anchor_id)}">']
        if no:
            lines.append(f'        <span class="step-no">{render_inline(no)}</span>')
        lines.append(f'        <span class="step-t">{render_inline(title)}</span>')
        lines.append("      </h3>")
        self.add("\n".join(lines))

    def render_card(
        self,
        file: str,
        alt: str = "",
        caption: str | None = None,
        gallery: int | None = None,
        width: int | None = None,
        height: int | None = None,
    ) -> None:
        src = self.asset_src(file)
        cmeta = card_meta_for(self.cards_meta, Path(file).name)
        if not alt:
            alt = cmeta.get("alt") or (strip_md(caption) if caption else "") or "본문 카드 이미지"
        if not caption:
            caption = cmeta.get("caption") or self.meta.card_caption
        if src not in self.gallery_index:
            self.gallery.append({"src": src, "alt": alt})
            self.gallery_index[src] = len(self.gallery) - 1
        idx = self.gallery_index[src] if gallery is None else gallery
        self.used_cards.add(Path(file).name)
        wh = ""
        w = width or cmeta.get("width")
        h = height or cmeta.get("height")
        if w and h:
            wh = f' width="{int(w)}" height="{int(h)}"'
        lines = [
            f'      <figure class="card" data-gallery="{idx}">',
            f'        <img src="{esc(src)}" alt="{esc(alt)}"{wh} loading="lazy">',
        ]
        if caption:
            lines.append(f"        <figcaption>{render_inline(caption)}</figcaption>")
        lines.append("      </figure>")
        self.add("\n".join(lines))

    def render_dialog(self, lines: list[dict]) -> None:
        self.features.add("dialogue")
        out = ['      <div class="dialog">']
        for line in lines:
            if isinstance(line, str):
                m = DIALOG_RE.match(line.strip())
                if not m:
                    continue
                who_raw, text = m.group(1).strip(), m.group(2).strip()
            else:
                who_raw = str(line.get("who") or line.get("name") or "").strip()
                text = str(line.get("text") or "").strip()
            key = CHAR_ALIASES.get(who_raw, CHAR_ALIASES.get(who_raw.lower()))
            if not key:
                # 알 수 없는 화자 → 구분 없이 일반 대화 버블로
                key = "seonbae" if self.mode == "dialogue" else "sinip"
                ch = {"name": who_raw or "대화", "file": "seonbae.png", "alt": who_raw or "대화"}
            else:
                ch = CHARACTERS[key]
            paras = [p.strip() for p in re.split(r"\n{2,}", text) if p.strip()]
            body = "".join(f"<p>{render_inline(p)}</p>" for p in paras)
            out += [
                f'        <div class="said {key}">',
                f'          <img class="av" src="../../assets/characters/{ch["file"]}" alt="{esc(ch["alt"])}" width="1024" height="1024" loading="lazy">',
                '          <div class="bubble">',
                f'            <span class="who">{esc(ch["name"])}</span>',
                f"            {body}",
                "          </div>",
                "        </div>",
            ]
        out.append("      </div>")
        self.add("\n".join(out))

    def render_slide(self, block: dict) -> None:
        self.features.add("slide")
        tag_no = block.get("tag") or block.get("tag_no") or "📌 장표"
        title = block.get("title", "")
        out = [
            '      <div class="slide">',
            '        <div class="slide-head">',
            f'          <span class="tag-no">{render_inline(tag_no)}</span>',
            f'          <span class="tag-t">{render_inline(title)}</span>',
            "        </div>",
            '        <div class="slide-body">',
        ]
        groups = block.get("groups") or []
        if not groups and block.get("items"):
            groups = [{"list_type": block.get("list_type", "plain"), "items": block.get("items")}]
        for group in groups:
            if group.get("table"):
                t = group["table"]
                thead = t.get("head") or []
                trows = t.get("rows") or []
                out.append('          <div class="tbl slide-tbl">')
                out.append("            <table>")
                out.append("              <thead><tr>" + "".join(f"<th>{render_inline(c)}</th>" for c in thead) + "</tr></thead>")
                out.append("              <tbody>")
                for row in trows:
                    out.append("                <tr>" + "".join(f"<td>{render_inline(c)}</td>" for c in row) + "</tr>")
                out.append("              </tbody>")
                out.append("            </table>")
                out.append("          </div>")
                continue
            if group.get("label"):
                out.append(f'          <span class="slide-group">{render_inline(group["label"])}</span>')
            list_type = group.get("list_type", "plain")
            items = group.get("items") or []
            if not items:
                continue
            out.append('          <ul class="slide-list">')
            for item in items:
                if isinstance(item, dict):
                    kind = item.get("type", list_type)
                    mk = item.get("mk", "")
                    text = item.get("text", "")
                else:
                    raw = str(item)
                    m = re.match(rf"^([{CIRCLED_CHARS}])\s*(.+)$", raw)
                    if m:
                        kind, mk, text = "num", m.group(1), m.group(2)
                    elif raw.startswith("□"):
                        kind, mk, text = "chk", "□", raw.lstrip("□").strip()
                    elif raw.startswith("→"):
                        kind, mk, text = "arw", "→", raw.lstrip("→").strip()
                    else:
                        kind, mk, text = ("num" if list_type == "num" else list_type), "", raw
                if kind == "num":
                    out.append(f'            <li class="num"><span class="mk">{esc_text(mk or "•")}</span>{render_inline(text)}</li>')
                elif kind == "chk":
                    out.append(f'            <li class="chk"><span class="mk">{esc_text(mk or "□")}</span>{render_inline(text)}</li>')
                elif kind == "arw":
                    out.append(f'            <li class="arw"><span class="mk">{esc_text(mk or "→")}</span>{render_inline(text)}</li>')
                else:
                    out.append(f"            <li>{render_inline(text)}</li>")
            out.append("          </ul>")
        if block.get("note"):
            out.append(f'          <div class="slide-note">{render_inline(block["note"])}</div>')
        out += ["        </div>", "      </div>"]
        self.add("\n".join(out))

    def render_example(self, block: dict) -> None:
        self.features.add("example")
        title = block.get("title", "")
        note = block.get("note", "")
        head = render_inline(title)
        if note:
            head += f' <span class="example-note">({render_inline(note)})</span>'
        out = [
            '      <div class="example">',
            f'        <div class="example-head">{head}</div>',
            '        <div class="example-body">',
        ]
        paragraphs = block.get("paragraphs") or []
        for p in paragraphs:
            out.append(f"          <p>{render_inline(p)}</p>")
        tbl = block.get("table")
        if tbl:
            out.append('          <div class="tbl example-tbl">')
            out.append("            <table>")
            out.append("              <thead><tr>" + "".join(f"<th>{render_inline(c)}</th>" for c in tbl.get("head") or []) + "</tr></thead>")
            out.append("              <tbody>")
            for row in tbl.get("rows") or []:
                out.append("                <tr>" + "".join(f"<td>{render_inline(c)}</td>" for c in row) + "</tr>")
            out.append("              </tbody>")
            out.append("            </table>")
            out.append("          </div>")
        steps = block.get("steps") or block.get("items") or []
        if steps:
            tag = "ol" if block.get("ordered", True) else "ul"
            cls = ' class="example-steps"' if tag == "ol" else ' class="example-steps"'
            out.append(f"          <{tag}{cls}>")
            for it in steps:
                out.append(f"          <li>{render_inline(it)}</li>")
            out.append(f"          </{tag}>")
        out += ["        </div>", "      </div>"]
        self.add("\n".join(out))

    def render_callout(self, title: str, text: str, extra_class: str = "") -> None:
        self.features.add("callout")
        cls = "callout" + (" " + extra_class if extra_class else "")
        head = f"<strong>{render_inline(title)}</strong> " if title else ""
        self.add(f'      <div class="{cls}">\n        {head}{render_inline(text)}\n      </div>')

    def render_quote(self, text: str, who: str | None = None) -> None:
        self.features.add("quote")
        paras = [p.strip() for p in re.split(r"\n{2,}", text) if p.strip()]
        body = "".join(f"<p>{render_inline(p)}</p>" for p in paras)
        who_html = f'<span class="who">{esc(who)}</span>' if who else ""
        self.add(f'      <blockquote class="quote">\n        {body}{who_html}\n      </blockquote>')

    def render_table(self, head: list[str], rows: list[list[str]], extra_class: str = "") -> None:
        self.features.add("table")
        cls = "tbl" + (" " + extra_class if extra_class else "")
        out = [
            f'      <div class="{cls}">',
            "        <table>",
            "          <thead><tr>" + "".join(f"<th>{render_inline(c)}</th>" for c in head) + "</tr></thead>",
            "          <tbody>",
        ]
        for row in rows:
            out.append("            <tr>" + "".join(f"<td>{render_inline(c)}</td>" for c in row) + "</tr>")
        out += ["          </tbody>", "        </table>", "      </div>"]
        self.add("\n".join(out))

    def source_li(self, text: str) -> str:
        text = text.strip()
        m = re.match(r"^(.+?)\s*(?::|—|–)\s*(https?://\S+)\s*$", text)
        if not m:
            return f"<li>{render_inline(text)}</li>"
        name, url = m.group(1).strip(), m.group(2).strip()
        return self.source_li_from_parts(name, url, None)

    def source_li_from_parts(self, name: str, url: str, label: str | None = None) -> str:
        if not label:
            label = derive_label(url)
        return (
            f'<li><span class="src-name">{render_inline(name)}</span>'
            f' — <a href="{esc(url)}" target="_blank" rel="noopener">{esc_text(label)}</a></li>'
        )

    def render_sources_list(self, items: list) -> None:
        if not items:
            return
        out = ['      <ul class="sources">']
        for item in items:
            if isinstance(item, str):
                out.append("        " + self.source_li(item))
            elif isinstance(item, dict):
                name = item.get("name") or item.get("title") or ""
                url = item.get("url") or ""
                label = item.get("label")
                if isinstance(url, str) and url and re.match(r"^[\w.-]+\.[a-z]{2,}", url):
                    url = "https://" + url
                out.append("        " + self.source_li_from_parts(name, url, label))
        out.append("      </ul>")
        self.add("\n".join(out))

    # ---- 마크다운 파서 ----
    def _is_character(self, name: str) -> bool:
        return name.strip() in CHAR_ALIASES or name.strip().lower() in CHAR_ALIASES

    def _prepare_md(self, text: str) -> list[str]:
        text = text.replace("\r\n", "\n").replace("\r", "\n")
        lines = text.split("\n")
        # '## 본문 (게시용)' 이전의 초안 메모는 건너뜀
        for i, line in enumerate(lines):
            if re.match(r"^##\s*본문\s*(\(게시용\))?\s*$", line.strip()):
                lines = lines[i + 1 :]
                break
        # 발행 본문 종료 마커
        for i, line in enumerate(lines):
            s = line.strip()
            if "여기부터는 발행 본문이 아닙니다" in s or s.startswith("## ↓"):
                lines = lines[:i]
                break
        return lines

    def render_md(self, text: str) -> None:
        lines = self._prepare_md(text)
        n = len(lines)
        i = 0
        open_list: str | None = None  # 'plain' | 'steps' | 'sources'
        list_buf: list[str] = []

        def close_list():
            nonlocal open_list, list_buf
            if open_list:
                tag = "ol" if open_list == "steps" else "ul"
                self.add(
                    f'      <{tag} class="{open_list}">\n'
                    + "\n".join(list_buf)
                    + f"\n      </{tag}>"
                )
                open_list = None
                list_buf = []

        def open_ul(kind: str, cls: str):
            nonlocal open_list, list_buf
            if open_list == kind:
                return
            close_list()
            open_list = kind
            list_buf = []

        # 사전 스캔: 명시적 카드 지시가 있으면 자동 카드 삽입 끔
        pre = "\n".join(lines)
        if re.search(r"^(?:!\[[^\]]*\]\([^)]+\)|<!--\s*card\s*:)", pre, re.M):
            self.auto_cards = False

        while i < n:
            raw = lines[i]
            s = raw.strip()
            if not s:
                i += 1
                continue
            # 최종 출처 목록 이후의 내용은 발행 본문이 아님
            if self.sources_mode == "final":
                if s == "---":
                    i += 1
                    continue
                if re.match(r"^[-*]\s+", s):
                    if open_list != "sources":
                        open_ul("sources", "sources")
                    list_buf.append("        " + self.source_li(re.sub(r"^[-*]\s+", "", s)))
                    i += 1
                    continue
                break
            if s == "---":
                close_list()
                i += 1
                continue
            # 제목 앞 메타 줄(예: '2026.12.19 (토) · 점심 AI 인사이트')은 발행 본문이 아니므로 건너뜀
            if not self.h2_seen and re.match(r"^\d{4}\.\d{2}\.\d{2}\s*\([월화수목금토일]\)\s*·", s):
                i += 1
                continue
            if s.startswith("```"):
                close_list()
                fence = s[3:].strip()
                code_lines = []
                i += 1
                while i < n and not lines[i].strip().startswith("```"):
                    code_lines.append(lines[i])
                    i += 1
                if i < n:
                    i += 1
                lang = f' class="lang-{esc(fence)}"' if fence else ""
                self.add(f"      <pre><code{lang}>" + esc_text("\n".join(code_lines)) + "</code></pre>")
                continue
            if s.startswith("# "):
                i += 1
                continue

            # 대화 한 줄 (**후배군**: ...) → 연속 대화 묶음
            m = DIALOG_RE.match(s)
            if m and self._is_character(m.group(1)):
                close_list()
                if self.sources_mode == "inline":
                    self.sources_mode = None
                self.mode = "dialogue"
                dialog_lines = []
                j = i
                while j < n:
                    ss = lines[j].strip()
                    mm = DIALOG_RE.match(ss)
                    if mm and self._is_character(mm.group(1)):
                        dialog_lines.append({"who": mm.group(1).strip(), "text": mm.group(2).strip()})
                        j += 1
                        k = j
                        while k < n and not lines[k].strip():
                            k += 1
                        if k < n:
                            mm2 = DIALOG_RE.match(lines[k].strip())
                            if mm2 and self._is_character(mm2.group(1)):
                                j = k
                        continue
                    break
                self.render_dialog(dialog_lines)
                i = j
                continue

            # H2
            if s.startswith("## "):
                close_list()
                if self.sources_mode == "inline":
                    self.sources_mode = None
                content = s[3:].strip()
                anchor = None
                am = re.search(r"\s*\{#([\w-]+)\}\s*$", content)
                if am:
                    anchor = am.group(1)
                    content = content[: am.start()].strip()
                if re.match(r"^(X\s|↓|발행\s*후|발행\s*전|검토|초안)", content):
                    break
                if self._is_sources_heading(content):
                    heading = re.sub(r"\s*\([^)]*\)\s*$", "", content).strip()
                    if self.mode == "dialogue":
                        self.add(f'      <h2 class="sources-head" id="sources">{render_inline(heading)}</h2>')
                    else:
                        self.render_h2(None, heading, "sources")
                    self.sources_mode = "final"
                    i += 1
                    continue
                part_m = re.match(r"^(\d+부|마무리|에필로그|프롤로그|번외)[.\s]\s*(.+)$", content)
                num_m = re.match(r"^(\d+)[.)]\s*(.+)$", content)
                plain_title = content
                num_label = None
                if part_m and (self.mode == "dialogue" or not num_m):
                    self.part_count += 1
                    grp = part_m.group(1)
                    gid = "wrap-up" if grp in ("마무리", "에필로그") else f"part-{self.part_count}"
                    plain_title = part_m.group(2)
                    num_label = grp
                    self.render_h2(grp, part_m.group(2), anchor or gid)
                elif num_m:
                    num_int = int(num_m.group(1))
                    num = CIRCLED.get(num_int, num_m.group(1))
                    plain_title = num_m.group(2)
                    num_label = num
                    self.render_h2(num, num_m.group(2), anchor or f"section-{num_int}")
                elif part_m:
                    self.part_count += 1
                    grp = part_m.group(1)
                    gid = "wrap-up" if grp in ("마무리", "에필로그") else f"part-{self.part_count}"
                    plain_title = part_m.group(2)
                    num_label = grp
                    self.render_h2(grp, part_m.group(2), anchor or gid)
                else:
                    self.section_count += 1
                    self.render_h2(None, content, anchor or f"section-{self.section_count}")
                # 카드 자동 배치: 카드 남아 있으면 제목 바로 아래
                if self.auto_cards and self.queue:
                    cfile = self.queue.pop(0)
                    cmeta = card_meta_for(self.cards_meta, Path(cfile).name)
                    auto_alt = cmeta.get("alt") or f"{num_label if num_label else '본문'} 카드 — {strip_md(plain_title)}"
                    self.render_card(cfile, auto_alt)
                i += 1
                continue

            # H3 / H4
            if s.startswith("### ") or s.startswith("#### "):
                close_list()
                if self.sources_mode == "inline":
                    self.sources_mode = None
                level = 4 if s.startswith("#### ") else 3
                content = s[4:].strip() if level == 3 else s[5:].strip()
                anchor = None
                am = re.search(r"\s*\{#([\w-]+)\}\s*$", content)
                if am:
                    anchor = am.group(1)
                    content = content[: am.start()].strip()
                if level == 3 and self.mode == "dialogue":
                    part_m = re.match(r"^(\d+부|마무리|에필로그|프롤로그|번외)[.\s]\s*(.+)$", content)
                    if part_m:
                        self.part_count += 1
                        grp = part_m.group(1)
                        if grp in ("마무리", "에필로그"):
                            gid = "wrap-up"
                        elif anchor and anchor.startswith("part-"):
                            gid = anchor
                        else:
                            gid = f"part-{self.part_count}"
                        self.render_h2(grp, part_m.group(2), anchor or gid)
                        i += 1
                        continue
                    self.render_step(content, anchor_id=anchor)
                    i += 1
                    continue
                if level == 4:
                    if self.mode == "dialogue":
                        self.render_step(content, anchor_id=anchor)
                    else:
                        self.render_h3_sub(content)
                    i += 1
                    continue
                self.render_h3_sub(content)
                i += 1
                continue

            # 인용/장표/예시/콜아웃
            if s.startswith(">"):
                close_list()
                if self.sources_mode == "inline":
                    self.sources_mode = None
                q_lines = []
                j = i
                while j < n and lines[j].strip().startswith(">"):
                    q = lines[j].strip()[1:]
                    if q.startswith(" "):
                        q = q[1:]
                    q_lines.append(q.rstrip())
                    j += 1
                self._render_blockquote(q_lines)
                i = j
                continue

            # 표
            if s.startswith("|"):
                close_list()
                if self.sources_mode == "inline":
                    self.sources_mode = None
                rows = []
                j = i
                while j < n and lines[j].strip().startswith("|"):
                    rows.append(lines[j].strip())
                    j += 1
                cells = []
                for r in rows:
                    inner = r.strip()
                    if inner.startswith("|"):
                        inner = inner[1:]
                    if inner.endswith("|"):
                        inner = inner[:-1]
                    cells.append([c.strip() for c in inner.split("|")])
                if len(cells) >= 2 and all(re.fullmatch(r":?-{2,}:?", c) for c in cells[1] if c != ""):
                    head = cells[0]
                    body = cells[2:]
                else:
                    head = cells[0] if cells else []
                    body = cells[1:]
                if head:
                    self.render_table(head, body)
                i = j
                continue

            # 목록
            if re.match(r"^[-*]\s+", s):
                item = re.sub(r"^[-*]\s+", "", s)
                if self.sources_mode in ("inline", "final"):
                    if open_list != "sources":
                        open_ul("sources", "sources")
                    list_buf.append("        " + self.source_li(item))
                else:
                    if open_list != "plain":
                        open_ul("plain", "plain")
                    list_buf.append("        <li>" + render_inline(item) + "</li>")
                i += 1
                continue
            if re.match(r"^\d+\.\s+", s):
                if open_list != "steps":
                    open_ul("steps", "steps")
                item = re.sub(r"^\d+\.\s+", "", s)
                list_buf.append("        <li>" + render_inline(item) + "</li>")
                i += 1
                continue

            # 굵은 한 줄: 출처 마커 또는 소제목
            bm = BOLD_ONLY_RE.match(s)
            if bm:
                close_list()
                label = bm.group(1).strip()
                if label in ("출처", "참고", "참고 자료", "출처 목록", "Sources"):
                    self.sources_mode = "inline"
                    i += 1
                    continue
                if self.sources_mode == "inline":
                    self.sources_mode = None
                self.render_h3_sub(label)
                i += 1
                continue

            if self.sources_mode == "inline":
                self.sources_mode = None

            # 명시적 카드 지시 한 줄
            card_m = re.match(r"^<!--\s*card\s*:\s*(.+?)\s*-->$", s)
            img_m = re.match(r"^!\[([^\]]*)\]\(([^)\s]+)(?:\s+\"([^\"]*)\")?\)$", s)
            if card_m or img_m:
                close_list()
                if card_m:
                    parts = [p.strip() for p in card_m.group(1).split("|")]
                    cfile = parts[0]
                    alt = parts[1] if len(parts) > 1 else ""
                    cap = parts[2] if len(parts) > 2 else None
                else:
                    alt, cfile, cap = img_m.group(1), img_m.group(2), img_m.group(3)
                self.render_card(cfile, alt, cap)
                i += 1
                continue

            # 일반 문단
            close_list()
            # 대화형: 본문 첫 문단 또는 단독 기울임 줄(*...*)은 장면 지문(narration)
            if self.mode == "dialogue" and not self.parts and not re.match(r"^\*\*.+\*\*$", s):
                para_narr = [s]
                j = i + 1
                while j < n and lines[j].strip() and not re.match(r"^(#{1,4}\s|>|\||```|---|[-*]\s+|\d+\.\s+)", lines[j].strip()):
                    if DIALOG_RE.match(lines[j].strip()):
                        break
                    para_narr.append(lines[j].strip())
                    j += 1
                self.render_narration(" ".join(para_narr))
                i = j
                continue
            if (
                self.mode == "dialogue"
                and re.match(r"^\*[^*].*\*$", s)
                and not s.startswith("**")
                and len(s) > 4
                and (i + 1 >= n or not lines[i + 1].strip())
            ):
                # 대화형 단독 기울임 줄(*장면 설명*) → 지문
                self.render_narration(s[1:-1].strip())
                i += 1
                continue
            para = [s]
            j = i + 1
            while j < n:
                t = lines[j].strip()
                if not t:
                    break
                if re.match(r"^(#{1,4}\s|>|\||```|---|[-*]\s+|\d+\.\s+)", t):
                    break
                if BOLD_ONLY_RE.match(t):
                    break
                mm = DIALOG_RE.match(t)
                if mm and self._is_character(mm.group(1)):
                    break
                if re.match(r"^<!--\s*card\s*:|^!\[[^\]]*\]\([^)]+\)$", t):
                    break
                para.append(t)
                j += 1
            text_para = " ".join(para)
            src_m = re.match(r"^\*\*원문\s*:?\*\*\s*:?\s*(.+)$", text_para)
            if src_m:
                self.add(f'      <p class="src-line"><strong>원문:</strong> {render_inline(src_m.group(1))}</p>')
            elif re.match(r"^\*\*원문\s*:", text_para):
                rest = re.sub(r"^\*\*원문\s*:?\*\*\s*:?\s*", "", text_para)
                self.add(f'      <p class="src-line"><strong>원문:</strong> {render_inline(rest)}</p>')
            else:
                self.render_p(text_para)
            i = j

        close_list()

    def _is_sources_heading(self, title: str) -> bool:
        t = strip_md(title).lower()
        return bool(re.search(r"(출처|참고한|참고\s*자료|references?|sources?)", t)) and not re.search(r"(원문|예시)", t)

    def _render_blockquote(self, q_lines: list[str]) -> None:
        cleaned = [q.strip() for q in q_lines]
        while cleaned and not cleaned[-1]:
            cleaned.pop()
        if not cleaned:
            return
        first = cleaned[0]
        # 장표
        if "📌" in first or re.match(r"^\*\*장표\s*\d*", first):
            self._render_slide_from_md(cleaned)
            return
        # 예시 박스
        fm = BOLD_ONLY_RE.match(first)
        if fm and "예시" in fm.group(1):
            self._render_example_from_md(cleaned)
            return
        # 체크포인트/콜아웃
        cm = re.match(r"^\*\*\[?(실무\s*체크포인트|체크포인트)\]?\*\*\s*(.*)$", first)
        if cm:
            title = cm.group(1).replace("  ", " ")
            rest_lines = []
            if cm.group(2):
                rest_lines.append(cm.group(2))
            rest_lines += [x for x in cleaned[1:] if x]
            self.render_callout(title, " ".join(rest_lines))
            return
        tip = re.match(r"^\[!(NOTE|TIP|CHECK|중요)\]\s*(.*)$", first)
        if tip:
            title = tip.group(2).strip() or "체크포인트"
            self.render_callout(title, " ".join(x for x in cleaned[1:] if x), extra_class="sel")
            return
        # 일반 인용구
        text = "\n\n".join(re.sub(r"\n+", "\n", "\n".join(cleaned)).split("\n\n"))
        text = " ".join(cleaned)
        self.render_quote(text)

    def _render_slide_from_md(self, cleaned: list[str]) -> None:
        header = cleaned[0]
        hm = re.search(r"📌\s*(장표\s*\d+)?\s*[·.\-]?\s*(.*)$", strip_md(header))
        tag_no = "📌"
        title = ""
        if hm:
            if hm.group(1):
                tag_no = "📌 " + hm.group(1).strip()
            title = (hm.group(2) or "").strip()
        groups: list[dict] = []
        note = ""
        current: dict | None = None
        i = 0
        lines = cleaned[1:]
        while i < len(lines):
            line = lines[i]
            if not line:
                i += 1
                continue
            if line.startswith("|"):
                # 장표 안의 마크다운 비교표 → .tbl 표로 렌더
                trows: list[str] = []
                while i < len(lines) and lines[i].startswith("|"):
                    trows.append(lines[i].strip())
                    i += 1
                cells = []
                for r in trows:
                    inner = r
                    if inner.startswith("|"):
                        inner = inner[1:]
                    if inner.endswith("|"):
                        inner = inner[:-1]
                    cells.append([c.strip() for c in inner.split("|")])
                if len(cells) >= 2 and all(re.fullmatch(r":?-{2,}:?", c) for c in cells[1] if c != ""):
                    thead, tbody = cells[0], cells[2:]
                else:
                    thead, tbody = (cells[0] if cells else []), cells[1:]
                if thead:
                    groups.append({"label": "", "list_type": "table", "items": [], "table": {"head": thead, "rows": tbody}})
                    current = None
                continue
            if line.startswith("※"):
                note = line.lstrip("※").strip()
                i += 1
                continue
            bm = BOLD_ONLY_RE.match(line)
            if bm and not PART_HEADING_RE.match(bm.group(1).strip()):
                current = {"label": bm.group(1).strip(), "list_type": "plain", "items": []}
                groups.append(current)
                i += 1
                continue
            if current is None:
                current = {"label": "", "list_type": "plain", "items": []}
                groups.append(current)
            m = re.match(rf"^([{CIRCLED_CHARS}])\s*(.+)$", line)
            if m:
                current["items"].append({"type": "num", "mk": m.group(1), "text": m.group(2)})
                if not current["label"] and current["list_type"] == "plain":
                    current["list_type"] = "num"
                i += 1
                continue
            if line.startswith("□"):
                current["items"].append({"type": "chk", "mk": "□", "text": line.lstrip("□").strip()})
                i += 1
                continue
            if not current["label"] and not current["items"] and not groups[:-1]:
                # 첫 줄부터 일반 텍스트(그룹 라벨 없는 슬라이드) → 항목
                current["items"].append({"type": "plain", "text": line})
                i += 1
                continue
            if not current["label"] and current["items"] and current is groups[-1] and i == len(lines) - 1 and not line.startswith("**"):
                # 그룹 라벨 없는 슬라이드의 마지막 일반 텍스트는 슬라이드 노트
                note = line
                i += 1
                continue
            current["items"].append({"type": "plain", "text": line})
            i += 1
        self.render_slide({"tag": tag_no, "title": title, "groups": groups, "note": note})

    def _render_example_from_md(self, cleaned: list[str]) -> None:
        header = cleaned[0].strip()
        hm = BOLD_ONLY_RE.match(header)
        header_text = hm.group(1).strip() if hm else strip_md(header)
        note = ""
        nm = re.search(r"\s*\(([^()]*)\)\s*$", header_text)
        if nm:
            note = nm.group(1).strip()
            header_text = header_text[: nm.start()].strip()
        body = [x for x in cleaned[1:] if x]
        steps = []
        paragraphs = []
        table = None
        trows = [x for x in body if x.startswith("|")]
        body = [x for x in body if not x.startswith("|")]
        if trows:
            cells = []
            for r in trows:
                inner = r.strip()
                if inner.startswith("|"):
                    inner = inner[1:]
                if inner.endswith("|"):
                    inner = inner[:-1]
                cells.append([c.strip() for c in inner.split("|")])
            if len(cells) >= 2 and all(re.fullmatch(r":?-{2,}:?", c) for c in cells[1] if c != ""):
                thead, tbody = cells[0], cells[2:]
            else:
                thead, tbody = (cells[0] if cells else []), cells[1:]
            if thead:
                table = {"head": thead, "rows": tbody}
        ordered = bool(body) and all(re.match(r"^\d+\.\s+", x) for x in body)
        if ordered:
            steps = [re.sub(r"^\d+\.\s+", "", x) for x in body]
        else:
            paragraphs = body
        self.render_example({"title": header_text, "note": note, "paragraphs": paragraphs, "steps": steps, "ordered": True, "table": table})

    # ---- 스펙 블록 ----
    def render_blocks(self, blocks: list) -> None:
        for block in blocks or []:
            if isinstance(block, str):
                self.render_md(block)
                continue
            if not isinstance(block, dict):
                continue
            t = block.get("type") or block.get("kind") or "p"
            if t in ("p", "paragraph"):
                self.render_p(block.get("text", ""))
            elif t in ("md", "markdown", "body_md"):
                self.render_md(block.get("text") or block.get("md") or "")
            elif t == "html":
                self.add(block.get("html", ""))
            elif t == "h2":
                self.render_h2(block.get("num") or block.get("no"), block.get("title", ""), block.get("id"))
            elif t in ("h3", "sub", "h3.sub"):
                self.render_h3_sub(block.get("title") or block.get("text", ""))
            elif t == "step":
                self.render_step(block.get("title") or "", block.get("no") or block.get("step_no"), block.get("id"))
            elif t in ("card", "figure"):
                self.render_card(
                    block.get("file") or block.get("src", ""),
                    block.get("alt", ""),
                    block.get("caption"),
                    block.get("gallery"),
                    block.get("width"),
                    block.get("height"),
                )
            elif t in ("dialog", "dialogue"):
                self.render_dialog(block.get("lines") or block.get("items") or [])
            elif t == "narration":
                self.render_narration(block.get("text", ""))
            elif t == "slide":
                self.render_slide(block)
            elif t == "example":
                self.render_example(block)
            elif t == "callout":
                self.render_callout(
                    block.get("title", ""),
                    block.get("text", ""),
                    block.get("class") or "",
                )
            elif t == "quote":
                self.render_quote(block.get("text", ""), block.get("who"))
            elif t == "table":
                self.render_table(block.get("head") or [], block.get("rows") or [], block.get("class") or "")
            elif t == "sources":
                self.render_sources_list(block.get("items") or [])
            elif t == "series_next":
                self.features.add("series_next")
                label = block.get("label", "다음 편")
                inner = block.get("html") or render_inline(block.get("text", ""))
                self.add(f'      <div class="series-next"><b>{render_inline(label)}</b> {inner}</div>')
            else:
                raise ValueError(f"알 수 없는 spec 블록 type: {t!r}")

    # ---- 스펙 전체 ----
    def render_spec(self, spec: dict) -> None:
        lead = spec.get("lead_blocks") or spec.get("lead")
        if lead:
            self.render_blocks(lead if isinstance(lead, list) else [lead])
        if spec.get("lead_md"):
            self.render_md(spec["lead_md"])
        if spec.get("blocks") and not spec.get("sections"):
            self.render_blocks(spec["blocks"])
        sections = spec.get("sections") or []
        for idx, sec in enumerate(sections, start=1):
            if not isinstance(sec, dict):
                continue
            heading = sec.get("heading") if isinstance(sec.get("heading"), dict) else {}
            num = heading.get("num", sec.get("num"))
            title = heading.get("title", sec.get("title"))
            anchor_id = heading.get("id", sec.get("id"))
            if title is not None:
                if anchor_id is None and num and re.match(r"^\d+부$|^마무리$", str(num)):
                    self.part_count += 1
                    anchor_id = "wrap-up" if str(num) == "마무리" else f"part-{self.part_count}"
                elif anchor_id is None and num and str(num).strip() in CIRCLED_CHARS and sec.get("numbered"):
                    anchor_id = f"section-{idx}"
                self.render_h2(num, str(title), anchor_id)
            card = sec.get("card")
            if isinstance(card, str):
                card = {"file": card}
            if isinstance(card, dict) and card.get("file"):
                self.render_card(
                    card["file"],
                    card.get("alt", ""),
                    card.get("caption"),
                    card.get("gallery"),
                    card.get("width"),
                    card.get("height"),
                )
            elif self.auto_cards and self.queue and (sec.get("md") or sec.get("body_md") or sec.get("blocks")):
                self.render_card(self.queue.pop(0), "")
            if sec.get("blocks"):
                self.render_blocks(sec["blocks"])
            if sec.get("md"):
                self.render_md(sec["md"])
            if sec.get("body_md"):
                self.render_md(sec["body_md"])
        # 출처
        sources = spec.get("sources")
        if sources:
            if self.mode == "dialogue":
                heading = self.meta.sources_heading or "참고한 현장 기록"
                self.add(f'      <h2 class="sources-head" id="sources">{render_inline(heading)}</h2>')
            else:
                heading = self.meta.sources_heading or "출처"
                self.render_h2(None, heading, "sources")
            self.render_sources_list(sources)

    # ---- 대화형 CSS용 특징 감지 ----
    def detect_features_from_html(self) -> None:
        body = "\n".join(self.parts)
        for key, pattern in (
            ("dialogue", r'class="dialog"|class="narration"'),
            ("slide", r'class="slide"'),
            ("example", r'class="example"'),
            ("step", r'class="step"'),
            ("series_next", r'class="series-next"'),
            ("table", r'class="tbl'),
            ("quote", r'<blockquote class="quote"'),
            ("callout", r'class="callout'),
        ):
            if re.search(pattern, body):
                self.features.add(key)


# ---------------------------------------------------------------------------
# CSS
# ---------------------------------------------------------------------------

CARD_CSS = """  h3.sub {
    margin: 32px 0 10px;
    font-size: clamp(17px, 3vw, 19.5px);
    line-height: 1.5;
    font-weight: 800;
    letter-spacing: -0.015em;
    display: flex;
    gap: 10px;
    align-items: baseline;
  }
  h3.sub .num { flex: none; color: #38BDF8; font-size: 14px; font-weight: 800; letter-spacing: 0.04em; }
  p.src-line { font-size: 14.5px; color: var(--muted); }
  .tbl { margin: 0 0 26px; border: 1px solid var(--line-soft); border-radius: 14px; background: rgba(15, 23, 42, 0.55); overflow-x: auto; -webkit-overflow-scrolling: touch; }
  .tbl table { border-collapse: collapse; width: 100%; font-size: 14px; }
  .tbl th, .tbl td { padding: 10px 14px; text-align: left; vertical-align: top; border-bottom: 1px solid var(--line-soft); line-height: 1.6; }
  .tbl thead th { background: rgba(56, 189, 248, 0.09); color: #fff; font-size: 13px; line-height: 1.4; font-weight: 700; }
  .tbl tbody tr:last-child td, .tbl tbody tr:last-child th { border-bottom: 0; }
  .callout.sel { margin: 0 0 26px; }
  @media (max-width: 640px) {
    h3.sub { margin-top: 26px; }
    .tbl table { font-size: 13px; }
    .tbl th, .tbl td { padding: 9px 10px; }
  }"""

EXTRA_BOX_CSS = """  /* ---------- 머리말 안내 박스: 이 글이 필요한 분 · 핵심 결론 · 손그림 쇼츠 배너 ---------- */
  .who-box {
    margin: 0 0 14px;
    padding: 11px 16px;
    display: flex;
    flex-wrap: wrap;
    align-items: baseline;
    gap: 2px 12px;
    background: rgba(17, 28, 46, 0.55);
    border: 1px solid var(--line-soft);
    border-left: 3px solid var(--cyan);
    border-radius: 10px;
    font-size: 14.5px;
    line-height: 1.6;
    color: #CBD5E1;
  }
  .who-box .who-label {
    flex: none;
    font-size: 12px;
    font-weight: 800;
    letter-spacing: 0.04em;
    color: var(--cyan);
  }
  .who-box p { margin: 0; }
  .tldr-box {
    margin: 0 0 22px;
    padding: 16px 20px 15px;
    background: linear-gradient(180deg, rgba(56, 189, 248, 0.13), rgba(17, 28, 46, 0.72));
    border: 1px solid var(--line);
    border-radius: 14px;
  }
  .tldr-box .tldr-head {
    margin: 0 0 9px;
    font-size: 12.5px;
    font-weight: 800;
    letter-spacing: 0.06em;
    color: var(--cyan);
  }
  .tldr-box ol.tldr-list { margin: 0; padding: 0; list-style: none; counter-reset: tldr; }
  .tldr-box ol.tldr-list li {
    position: relative;
    margin: 0 0 8px;
    padding-left: 28px;
    font-size: 15.5px;
    line-height: 1.65;
    color: #E6EDF7;
  }
  .tldr-box ol.tldr-list li:last-child { margin-bottom: 0; }
  .tldr-box ol.tldr-list li::before {
    counter-increment: tldr;
    content: counter(tldr);
    position: absolute;
    left: 0;
    top: 3px;
    width: 19px;
    height: 19px;
    display: grid;
    place-items: center;
    border-radius: 50%;
    background: rgba(56, 189, 248, 0.2);
    color: var(--cyan);
    font-size: 11.5px;
    font-weight: 800;
  }
  .shorts-banner { margin: 0 0 26px; }
  .shorts-banner.bottom { margin: 30px 0 0; }
  .shorts-card {
    display: block;
    padding: 14px 18px;
    border-radius: 14px;
    border: 1px solid rgba(245, 158, 11, 0.42);
    background: linear-gradient(135deg, rgba(245, 158, 11, 0.15), rgba(16, 185, 129, 0.12));
    color: var(--text);
  }
  a.shorts-card { transition: border-color 0.18s, transform 0.18s, box-shadow 0.18s; }
  a.shorts-card:hover {
    text-decoration: none;
    border-color: #F59E0B;
    transform: translateY(-2px);
    box-shadow: 0 16px 36px -22px rgba(245, 158, 11, 0.55);
  }
  .shorts-banner .shorts-ch {
    display: inline-block;
    margin-bottom: 6px;
    padding: 2px 10px;
    border-radius: 999px;
    border: 1px solid rgba(16, 185, 129, 0.45);
    background: rgba(16, 185, 129, 0.14);
    color: #6EE7B7;
    font-size: 11.5px;
    font-weight: 800;
    letter-spacing: 0.03em;
    line-height: 1.7;
  }
  .shorts-banner .shorts-cta { display: block; font-size: 15.5px; font-weight: 800; line-height: 1.5; color: #FDE68A; }
  .shorts-banner .shorts-sub { display: block; margin-top: 3px; font-size: 13px; line-height: 1.5; color: #CBD5E1; }
  .shorts-banner .shorts-links { display: flex; flex-wrap: wrap; gap: 8px; margin-top: 10px; }
  .shorts-banner .shorts-pill {
    display: inline-flex;
    align-items: center;
    gap: 4px;
    padding: 6px 12px;
    border-radius: 999px;
    border: 1px solid rgba(245, 158, 11, 0.5);
    background: rgba(11, 17, 32, 0.55);
    color: #FDE68A;
    font-size: 13px;
    font-weight: 700;
    line-height: 1.4;
    transition: border-color 0.18s, background 0.18s;
  }
  .shorts-banner .shorts-pill:hover { text-decoration: none; border-color: #F59E0B; background: rgba(245, 158, 11, 0.16); }
  @media (max-width: 640px) {
    .who-box { font-size: 14px; padding: 10px 13px; }
    .tldr-box { padding: 14px 16px 12px; }
    .shorts-card { padding: 13px 15px; }
    .shorts-banner .shorts-cta { font-size: 15px; }
  }"""

DIALOGUE_CSS = """  /* ---------- 지문 ---------- */
  .body .narration {
    margin: 0 0 28px;
    font-size: 14.5px;
    line-height: 1.75;
    color: var(--muted);
    text-align: center;
  }

  /* ---------- 대화 말풍선 ---------- */
  .dialog { margin: 0 0 8px; }
  .said {
    display: flex;
    align-items: flex-start;
    gap: 12px;
    margin: 0 0 14px;
  }
  .said:last-child { margin-bottom: 0; }
  .said .av {
    flex: none;
    width: 44px;
    height: 44px;
    border-radius: 50%;
    object-fit: cover;
    object-position: 50% 32%;
    border: 2px solid var(--line-soft);
    background: var(--surface);
  }
  .said .bubble {
    max-width: 78%;
    padding: 12px 16px 13px;
    border-radius: 14px;
    background: var(--surface);
    border: 1px solid var(--line-soft);
  }
  .said .who {
    display: block;
    margin-bottom: 5px;
    font-size: 12px;
    font-weight: 800;
    letter-spacing: 0.05em;
  }
  .said .bubble p {
    margin: 0;
    font-size: 15.5px;
    line-height: 1.72;
    color: #E3EBF6;
  }
  .said .bubble p + p { margin-top: 8px; }
  .said .bubble code { font-size: 0.88em; }

  /* 후배군 — 민트, 왼쪽 */
  .said.sinip .av { border-color: rgba(52, 211, 153, 0.55); }
  .said.sinip .who { color: #34D399; }
  .said.sinip .bubble {
    background: rgba(52, 211, 153, 0.07);
    border-color: rgba(52, 211, 153, 0.2);
    border-bottom-left-radius: 4px;
  }

  /* 기획군 — 앰버, 왼쪽 */
  .said.gihoek .av { border-color: rgba(251, 191, 36, 0.55); }
  .said.gihoek .who { color: #FBBF24; }
  .said.gihoek .bubble {
    background: rgba(251, 191, 36, 0.06);
    border-color: rgba(251, 191, 36, 0.2);
    border-bottom-left-radius: 4px;
  }

  /* 선배군 — 앰버, 오른쪽 */
  .said.seonbae { flex-direction: row-reverse; }
  .said.seonbae .av { border-color: rgba(251, 191, 36, 0.55); }
  .said.seonbae .who { color: #FBBF24; }
  .said.seonbae .bubble {
    background: rgba(251, 191, 36, 0.08);
    border-color: rgba(251, 191, 36, 0.22);
    border-bottom-right-radius: 4px;
  }

  /* 개발팀 — 그레이, 오른쪽 */
  .said.devteam { flex-direction: row-reverse; }
  .said.devteam .av { border-color: rgba(148, 163, 184, 0.55); }
  .said.devteam .who { color: #A7B6C9; }
  .said.devteam .bubble {
    background: rgba(148, 163, 184, 0.1);
    border-color: rgba(148, 163, 184, 0.24);
    border-bottom-right-radius: 4px;
  }

  /* ---------- 소제목 ---------- */
  h3.step {
    display: flex;
    align-items: baseline;
    gap: 9px;
    margin: 38px 0 14px;
    font-size: 17.5px;
    line-height: 1.5;
    letter-spacing: -0.01em;
    font-weight: 800;
    color: #F1F6FC;
  }
  h3.step .step-no {
    flex: none;
    font-size: 16px;
    font-weight: 800;
    color: #FBBF24;
  }
  h2.section + .dialog,
  h3.step + .dialog { margin-top: 0; }

  /* ---------- 장표(슬라이드 요약 카드) ---------- */
  .slide {
    margin: 30px 0 36px;
    border: 1px solid var(--line);
    border-radius: 16px;
    background:
      linear-gradient(180deg, rgba(24, 38, 62, 0.92), rgba(13, 21, 36, 0.94));
    box-shadow: 0 24px 54px -34px rgba(56, 189, 248, 0.7);
    overflow: hidden;
  }
  .slide-head {
    display: flex;
    align-items: center;
    gap: 10px;
    padding: 13px 18px;
    background: linear-gradient(90deg, rgba(56, 189, 248, 0.18), rgba(56, 189, 248, 0));
    border-bottom: 1px solid var(--line);
  }
  .slide-head .tag-no {
    flex: none;
    padding: 3px 10px 4px;
    border-radius: 999px;
    background: var(--cyan);
    color: #04121F;
    font-size: 11.5px;
    font-weight: 800;
    letter-spacing: 0.08em;
  }
  .slide-head .tag-t {
    font-size: 14.5px;
    font-weight: 800;
    letter-spacing: -0.01em;
    color: #EAF3FB;
  }
  .slide-body { padding: 18px 20px 20px; }
  .slide-body .tbl { margin: 0; }
  .slide-body .tbl thead th { background: rgba(56, 189, 248, 0.14); }
  .slide-group {
    display: block;
    margin: 0 0 9px;
    font-size: 11.5px;
    font-weight: 800;
    letter-spacing: 0.1em;
    color: var(--cyan);
  }
  .slide-group:not(:first-child) { margin-top: 16px; }
  .slide-list {
    margin: 0 0 14px;
    padding: 0;
    list-style: none;
  }
  .slide-list:last-child { margin-bottom: 0; }
  .slide-list li {
    position: relative;
    padding-left: 22px;
    margin: 0 0 7px;
    font-size: 15px;
    line-height: 1.6;
    color: #DCE7F5;
  }
  .slide-list li:last-child { margin-bottom: 0; }
  .slide-list li .mk {
    position: absolute;
    left: 0;
    top: 0;
    font-weight: 800;
  }
  .slide-list li.num .mk { color: #FBBF24; }
  .slide-list li.arw .mk { color: #38BDF8; }
  .slide-list li.chk { padding-left: 24px; }
  .slide-list li.chk .mk { color: #34D399; }
  .slide-list li code { white-space: normal; }
  .slide-note {
    margin-top: 14px;
    padding-top: 12px;
    border-top: 1px dashed var(--line-soft);
    font-size: 14px;
    line-height: 1.6;
    color: #A9BAD0;
  }

  /* ---------- 예시 박스 ---------- */
  .example {
    margin: 22px 0 26px;
    border: 1px dashed rgba(251, 191, 36, 0.4);
    border-radius: 14px;
    background: rgba(251, 191, 36, 0.05);
    overflow: hidden;
  }
  .example-head {
    padding: 10px 16px;
    background: rgba(251, 191, 36, 0.1);
    border-bottom: 1px dashed rgba(251, 191, 36, 0.28);
    font-size: 13px;
    font-weight: 800;
    color: #FCD34D;
    letter-spacing: -0.005em;
  }
  .example-note { font-weight: 600; color: #C9B37A; }
  .example-body { padding: 14px 16px 15px; }
  .example-body p {
    margin: 0 0 8px;
    font-size: 14.5px;
    line-height: 1.7;
    color: #E3EBF6;
  }
  .example-body p:last-child { margin-bottom: 0; }
  .example-steps {
    margin: 0;
    padding-left: 20px;
    font-size: 14.5px;
    line-height: 1.7;
    color: #E3EBF6;
  }
  .example-steps li { margin: 0 0 5px; }
  .example-steps li:last-child { margin-bottom: 0; }
  .example-body .tbl { margin: 0; border-color: rgba(251, 191, 36, 0.2); background: rgba(15, 23, 42, 0.5); }
  .example-body .tbl thead th { background: rgba(251, 191, 36, 0.1); }
  .example-body .tbl + p { margin-top: 10px; }

  /* ---------- 다음 편 예고 ---------- */
  .series-next {
    margin: 34px 0 0;
    padding: 15px 18px;
    border: 1px dashed var(--line);
    border-radius: 12px;
    font-size: 14.5px;
    line-height: 1.7;
    color: var(--muted);
  }
  .series-next b { color: var(--cyan); font-weight: 800; }

  /* ---------- 출처 ---------- */
  .sources-head {
    margin: 46px 0 10px;
    padding-top: 24px;
    border-top: 1px solid var(--line-soft);
    font-size: 16px;
    font-weight: 800;
    letter-spacing: -0.01em;
    color: #EAF3FB;
  }
  .body ul.sources { margin-top: 8px; }

  /* ---------- 반응형 ---------- */
  @media (max-width: 720px) {
    .said { gap: 9px; margin-bottom: 12px; }
    .said .av { width: 36px; height: 36px; }
    .said .bubble { max-width: 83%; padding: 11px 13px 12px; }
    .said .bubble p { font-size: 15px; line-height: 1.7; }
    .said .who { font-size: 11.5px; }
    h3.step { margin-top: 32px; font-size: 16.5px; }
    .slide { margin: 26px 0 30px; }
    .slide-body { padding: 16px 15px 17px; }
    .slide-head { padding: 11px 15px; }
    .slide-list li { font-size: 14.5px; }
    .example-body { padding: 12px 13px 13px; }
    .example-body p, .example-steps { font-size: 14px; }
    .example-body .tbl table { font-size: 12.5px; }
    .example-body .tbl th, .example-body .tbl td { padding: 7px 8px; }
    .narration { font-size: 13.5px; }
  }"""


# ---------------------------------------------------------------------------
# 페이지 조립
# ---------------------------------------------------------------------------


def build_gallery_js(gallery: list[dict]) -> str:
    entries = ",\n".join(
        f"    {{ src: {json.dumps(g['src'], ensure_ascii=False).replace('</', '<\\/')}, alt: {json.dumps(g['alt'], ensure_ascii=False).replace('</', '<\\/')} }}"
        for g in gallery
    )
    return entries


def describe_boxes(meta: PostMeta) -> str:
    """머리말 박스 사용 여부 한 줄 요약(아무 옵션도 없으면 빈 문자열)."""
    names = []
    if meta.audience:
        names.append("이 글이 필요한 분")
    if meta.tldr:
        names.append(f"핵심 결론 {len(meta.tldr)}줄")
    if meta.shorts_url:
        names.append("쇼츠 배너(상·하단)")
    return " · ".join(names)


def build_audience_box(meta: PostMeta) -> str:
    """본문 최상단 '이 글이 필요한 분' 안내 박스(선택 — meta.audience 가 있을 때만)."""
    if not meta.audience:
        return ""
    return (
        '      <aside class="who-box" aria-label="이 글이 필요한 분">\n'
        f'        <span class="who-label">{esc(AUDIENCE_LABEL)}</span>\n'
        f'        <p>{render_inline(meta.audience)}</p>\n'
        '      </aside>'
    )


def build_tldr_box(meta: PostMeta) -> str:
    """본문 최상단 '핵심 결론 3줄' 요약 박스(선택 — meta.tldr 이 있을 때만)."""
    if not meta.tldr:
        return ""
    n = len(meta.tldr)
    head = "핵심 결론 3줄" if n == 3 else f"핵심 결론 {n}줄"
    items = "\n".join(f"        <li>{render_inline(line)}</li>" for line in meta.tldr)
    return (
        f'      <aside class="tldr-box" aria-label="{esc(head)}">\n'
        f'        <p class="tldr-head">{esc(head)}</p>\n'
        '        <ol class="tldr-list">\n'
        f"{items}\n"
        '        </ol>\n'
        '      </aside>'
    )


def build_shorts_banner(meta: PostMeta, position: str = "top") -> str:
    """손그림 쇼츠 배너 카드(선택 — meta.shorts_url 이 있을 때만). position: top | bottom."""
    if not meta.shorts_url:
        return ""
    cls = "shorts-banner bottom" if position == "bottom" else "shorts-banner top"
    sub = ""
    if meta.shorts_title:
        sub = f'\n          <span class="shorts-sub">{esc(meta.shorts_title)}</span>'
    return (
        f'      <aside class="{cls}" aria-label="손그림 쇼츠로 보기">\n'
        f'        <a class="shorts-card" href="{esc(meta.shorts_url)}" target="_blank" rel="noopener">\n'
        f'          <span class="shorts-ch">{esc(SHORTS_CHANNEL)}</span>\n'
        f'          <span class="shorts-cta">{esc(SHORTS_CTA)}</span>{sub}\n'
        '        </a>\n'
        '      </aside>'
    )


def build_post_html(meta: PostMeta, body_html: str, gallery: list[dict], features: set[str]) -> str:
    css_parts = [CARD_CSS]
    if meta.mode == "dialogue" or ({ "dialogue", "slide", "example", "step", "narration" } & features):
        css_parts.append(DIALOGUE_CSS)
    if meta.audience or meta.tldr or meta.shorts_url:
        css_parts.append(EXTRA_BOX_CSS)
    if meta.extra_css:
        css_parts.append(meta.extra_css)
    style_block = "\n".join(css_parts)

    # 머리말 박스(대상 독자 → 핵심 결론 3줄 → 쇼츠 배너). 하나도 없으면 body_html 그대로 = 기존 출력과 1바이트 동일.
    top_boxes = "\n\n".join(
        b for b in (
            build_audience_box(meta),
            build_tldr_box(meta),
            build_shorts_banner(meta, "top"),
        ) if b
    )
    bottom_box = build_shorts_banner(meta, "bottom")
    body_block = body_html
    if top_boxes:
        body_block = top_boxes + "\n\n" + body_block
    if bottom_box:
        body_block = body_block + "\n\n" + bottom_box

    wd = korean_weekday(meta.date)
    date_text = f"{display_date(meta.date)} ({wd})"
    meta_bits = [f'      <span>{esc((date_text + " " + meta.eyebrow).strip())}</span>']
    if meta.kicker:
        meta_bits.append('      <span class="sep">·</span>')
        meta_bits.append(f"      <span>{esc(meta.kicker)}</span>")
    if meta.read_time:
        meta_bits.append('      <span class="sep">·</span>')
        meta_bits.append(f"      <span>{esc(meta.read_time)}</span>")
    meta_bits.append('      <span class="sep">·</span>')
    if meta.tags:
        tag_html = "\n".join(f'        <span class="tag">{esc(t)}</span>' for t in meta.tags)
        meta_bits.append('      <span class="tags">\n' + tag_html + "\n      </span>")
    meta_block = "\n".join(meta_bits)

    multi = len(gallery) > 1
    if multi:
        lightbox = """<div class="lightbox" id="lightbox" role="dialog" aria-modal="true" aria-label="이미지 크게 보기">
  <div class="stage">
    <button class="lb-close" type="button" id="lb-close" aria-label="닫기">✕</button>
    <button class="lb-nav prev" type="button" id="lb-prev" aria-label="이전 이미지">‹</button>
    <img id="lb-img" src="" alt="">
    <button class="lb-nav next" type="button" id="lb-next" aria-label="다음 이미지">›</button>
  </div>
  <div class="lb-bar">
    <span id="lb-count">1 / __COUNT__</span>
    <span class="lb-dots" id="lb-dots"></span>
  </div>
</div>"""
        script = """<script>
(function () {
  var imgs = [
__IMGS__
  ];

  var lb = document.getElementById('lightbox');
  var lbImg = document.getElementById('lb-img');
  var lbCount = document.getElementById('lb-count');
  var lbDots = document.getElementById('lb-dots');
  var cur = 0;

  imgs.forEach(function (_, i) {
    var d = document.createElement('i');
    if (i === 0) d.className = 'on';
    lbDots.appendChild(d);
  });
  var dots = lbDots.querySelectorAll('i');

  function show(i) {
    cur = (i + imgs.length) % imgs.length;
    lbImg.src = imgs[cur].src;
    lbImg.alt = imgs[cur].alt;
    lbCount.textContent = (cur + 1) + ' / ' + imgs.length;
    dots.forEach(function (d, k) { d.className = k === cur ? 'on' : ''; });
  }

  function open(i) {
    show(i);
    lb.classList.add('open');
    document.body.style.overflow = 'hidden';
    document.getElementById('lb-close').focus();
  }

  function close() {
    lb.classList.remove('open');
    document.body.style.overflow = '';
    lbImg.src = '';
  }

  document.querySelectorAll('[data-gallery]').forEach(function (el) {
    el.addEventListener('click', function (e) {
      e.preventDefault();
      open(parseInt(el.getAttribute('data-gallery'), 10) || 0);
    });
  });

  document.getElementById('lb-close').addEventListener('click', close);
  document.getElementById('lb-prev').addEventListener('click', function (e) { e.stopPropagation(); show(cur - 1); });
  document.getElementById('lb-next').addEventListener('click', function (e) { e.stopPropagation(); show(cur + 1); });
  lb.addEventListener('click', function (e) { if (e.target === lb || e.target.classList.contains('stage')) close(); });

  document.addEventListener('keydown', function (e) {
    if (!lb.classList.contains('open')) return;
    if (e.key === 'Escape') close();
    if (e.key === 'ArrowLeft') show(cur - 1);
    if (e.key === 'ArrowRight') show(cur + 1);
  });

  var sx = null;
  lb.addEventListener('touchstart', function (e) { sx = e.touches[0].clientX; }, { passive: true });
  lb.addEventListener('touchend', function (e) {
    if (sx === null) return;
    var dx = e.changedTouches[0].clientX - sx;
    if (Math.abs(dx) > 40) show(cur + (dx < 0 ? 1 : -1));
    sx = null;
  }, { passive: true });
})();
</script>"""
        lightbox = lightbox.replace("__COUNT__", str(len(gallery)))
        script = script.replace("__IMGS__", build_gallery_js(gallery))
    else:
        cover_src_js = json.dumps(gallery[0]["src"], ensure_ascii=False) if gallery else '"assets/01_cover.png"'
        cover_alt_js = json.dumps(gallery[0]["alt"] if gallery else meta.cover_alt, ensure_ascii=False).replace("</", "<\\/")
        lightbox = """<div class="lightbox" id="lightbox" role="dialog" aria-modal="true" aria-label="이미지 크게 보기">
  <div class="stage">
    <button class="lb-close" type="button" id="lb-close" aria-label="닫기">✕</button>
    <img id="lb-img" src="" alt="">
  </div>
  <div class="lb-bar">
    <span id="lb-count">1 / 1</span>
  </div>
</div>"""
        script = """<script>
(function () {
  var lb = document.getElementById('lightbox');
  var lbImg = document.getElementById('lb-img');
  var coverSrc = __COVER_SRC__;
  var coverAlt = __COVER_ALT__;

  function open() {
    lbImg.src = coverSrc;
    lbImg.alt = coverAlt;
    lb.classList.add('open');
    document.body.style.overflow = 'hidden';
    document.getElementById('lb-close').focus();
  }

  function close() {
    lb.classList.remove('open');
    document.body.style.overflow = '';
    lbImg.src = '';
  }

  document.querySelectorAll('[data-gallery]').forEach(function (el) {
    el.addEventListener('click', function (e) {
      e.preventDefault();
      open();
    });
  });

  document.getElementById('lb-close').addEventListener('click', close);
  lb.addEventListener('click', function (e) { if (e.target === lb || e.target.classList.contains('stage')) close(); });

  document.addEventListener('keydown', function (e) {
    if (!lb.classList.contains('open')) return;
    if (e.key === 'Escape') close();
  });
})();
</script>"""
        script = script.replace("__COVER_SRC__", cover_src_js).replace("__COVER_ALT__", cover_alt_js)

    cw = meta.cover_w or 1080
    ch = meta.cover_h or 1350
    cta_block = load_nav_feed_module().build_cta_block()

    head = f"""<!DOCTYPE html>
<html lang="ko">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{esc(meta.short_title)} | AI 낙서장</title>
<meta name="description" content="{esc(meta.description)}">
<meta name="theme-color" content="#FAF7F2">
<link rel="canonical" href="{esc(meta.url)}">

<meta property="og:type" content="article">
<meta property="og:site_name" content="AI 낙서장 · Doodle AI">
<meta property="og:title" content="{esc(meta.short_title)}">
<meta property="og:description" content="{esc(meta.og_description)}">
<meta property="og:url" content="{esc(meta.url)}">
<meta property="og:image" content="{esc(meta.og_image)}">
<meta property="og:image:width" content="{int(cw)}">
<meta property="og:image:height" content="{int(ch)}">
<meta property="og:locale" content="ko_KR">
<meta property="article:published_time" content="{esc(meta.published_time())}">

<meta name="twitter:card" content="summary_large_image">
<meta name="twitter:site" content="@DevScalper">
<meta name="twitter:title" content="{esc(meta.short_title)}">
<meta name="twitter:description" content="{esc(meta.twitter_description)}">
<meta name="twitter:image" content="{esc(meta.og_image)}">

<link rel="stylesheet" href="../../assets/style.css">
{THEME_INIT_SCRIPT}
<style>
{style_block}
</style>
<!-- Google tag (gtag.js) -->
<script async src="https://www.googletagmanager.com/gtag/js?id=G-ES0M6ZVTNZ"></script>
<script>
  window.dataLayer = window.dataLayer || [];
  function gtag(){{dataLayer.push(arguments);}}
  gtag('js', new Date());
  gtag('config', 'G-ES0M6ZVTNZ');
</script>
</head>
<body>

<header class="site-head">
  <div class="wrap">
    <a class="brand" href="../../">AI 낙서장<span class="dot">.</span> <small>Doodle AI</small></a>
    <nav class="head-links">
      <a href="https://x.com/DevScalper" target="_blank" rel="noopener">X @DevScalper ↗</a>
      {THEME_TOGGLE_BUTTON}
    </nav>
  </div>
</header>

<main class="article">
  <div class="wrap narrow">

    <a class="back" href="../../">← 글 목록으로</a>

    <h1>{esc(meta.title)}</h1>

    <div class="post-meta">
{meta_block}
    </div>

    <figure class="cover" data-gallery="0">
      <img src="{esc(meta.cover_src)}" alt="{esc(meta.cover_alt)}" width="{int(cw)}" height="{int(ch)}">
    </figure>

    <div class="body">

{body_block}

      <p class="article-end">{esc(meta.article_end)}</p>

      <div class="next-cta">
        <a class="btn" href="../../">글 목록으로</a>
        <a class="btn ghost" href="https://x.com/DevScalper" target="_blank" rel="noopener">X에서 이어보기</a>
      </div>
    </div>

{cta_block}

  </div>
</main>

<footer class="site-foot">
  <div class="wrap">
    <span>AI 낙서장 · Doodle AI — 개발자·빌더를 위한 AI 이슈 정리</span>
    <span><a href="https://x.com/DevScalper" target="_blank" rel="noopener">X @DevScalper</a> · <a href="https://github.com/scalper86" target="_blank" rel="noopener">GitHub</a></span>
  </div>
</footer>

{lightbox}

{script}

{THEME_TOGGLE_SCRIPT}
</body>
</html>
"""
    return head


def build_home_card(meta: PostMeta) -> str:
    tags_html = "".join(f'<span class="tag">{esc(t)}</span>' for t in meta.tags)
    thumb_src = f"posts/{meta.slug}/{meta.cover_src}"
    return (
        f'      <a class="post-card" href="posts/{esc(meta.slug)}/" data-category="{esc(meta.category)}">\n'
        f'        <div class="thumb"><img src="{esc(thumb_src)}" alt="{esc(meta.home_thumb_alt_text())}" loading="lazy" style="object-position:{esc(meta.thumb_pos)}"></div>\n'
        f'        <div class="body">\n'
        f'          <div class="meta">{esc(meta.home_meta_text())}</div>\n'
        f'          <h2>{esc(meta.home_title_text())}</h2>\n'
        f'          <p>{esc(meta.home_summary_text())}</p>\n'
        f'          <div class="tags">{tags_html}</div>\n'
        f'        </div>\n'
        f'      </a>'
    )


def insert_home_card(home_html: str, slug: str, card_html: str, force: bool) -> str:
    existing = re.search(
        r'[ \t]*<a class="post-card" href="posts/' + re.escape(slug) + r'/".*?</a>\n?',
        home_html,
        re.S,
    )
    if existing:
        if not force:
            raise RuntimeError(
                f"홈 index.html 에 이미 posts/{slug}/ 카드가 있습니다. 덮어쓰려면 --force"
            )
        home_html = home_html[: existing.start()] + home_html[existing.end() :]
    m = re.search(r'(<section class="posts" id="posts"[^>]*>\n)', home_html)
    if not m:
        raise RuntimeError('홈 index.html 에서 <section class="posts" id="posts"> 를 찾지 못했습니다')
    pos = m.end()
    # 섹션 태그 뒤 빈 줄 유지
    rest = home_html[pos:]
    if rest.startswith("\n"):
        rest = rest[1:]
    else:
        rest = "\n" + rest
    new_html = home_html[:pos] + "\n" + card_html + "\n\n" + rest.lstrip("\n")
    # 연속 빈 줄 정리(3줄 이상 → 2줄)
    new_html = re.sub(r"\n{4,}", "\n\n\n", new_html)
    return new_html


# ---------------------------------------------------------------------------
# 검증
# ---------------------------------------------------------------------------

VOID_TAGS = {
    "area", "base", "br", "col", "embed", "hr", "img", "input", "link",
    "meta", "param", "source", "track", "wbr",
}


class _AuditParser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.stack: list[tuple[str, int]] = []
        self.errors: list[str] = []
        self.imgs: list[dict] = []
        self.links: list[dict] = []
        self.metas: dict[str, str] = {}
        self.metas_name: dict[str, str] = {}
        self.ids: list[str] = []
        self.figures: list[dict] = []
        self.h1: list[str] = []
        self.title = ""
        self._in_title = False
        self._in_h1 = False
        self._h1_buf = ""
        self.hrefs_a: list[str] = []
        self._cur_figure: dict | None = None
        self.tag_counts: dict[str, int] = {}
        self.audio = 0
        self.scripts = 0
        self.in_style = False
        self.style_buf = []

    def handle_starttag(self, tag, attrs):
        a = {k.lower(): (v or "") for k, v in attrs}
        self.tag_counts[tag] = self.tag_counts.get(tag, 0) + 1
        if tag == "audio":
            self.audio += 1
        if tag == "script":
            self.scripts += 1
        if tag not in VOID_TAGS:
            self.stack.append((tag, self.getpos()[0]))
        if tag == "img":
            self.imgs.append(a)
            if self._cur_figure is not None and "data-gallery" in self._cur_figure:
                self._cur_figure.setdefault("img_src", a.get("src", ""))
                self._cur_figure.setdefault("img_alt", a.get("alt", ""))
        if tag == "a":
            self.hrefs_a.append(a.get("href", ""))
        if tag == "meta":
            if "property" in a:
                self.metas[a["property"]] = a.get("content", "")
            if "name" in a:
                self.metas_name[a["name"]] = a.get("content", "")
        if "id" in a:
            self.ids.append(a["id"])
        if tag == "figure" and "data-gallery" in a:
            self._cur_figure = {"gallery": a.get("data-gallery", ""), "class": a.get("class", "")}
        if tag == "h1":
            self._in_h1 = True
            self._h1_buf = ""
        if tag == "title":
            self._in_title = True
        if tag == "style":
            self.in_style = True

    def handle_endtag(self, tag):
        if tag in VOID_TAGS:
            return
        if self.stack and self.stack[-1][0] == tag:
            self.stack.pop()
        else:
            # 조상에 있는지 확인(잘못 닫힌 태그)
            found = None
            for idx in range(len(self.stack) - 1, -1, -1):
                if self.stack[idx][0] == tag:
                    found = idx
                    break
            if found is None:
                self.errors.append(f"line {self.getpos()[0]}: 닫는 </{tag}> 에 대응하는 여는 태그가 없음")
            else:
                for t, ln in self.stack[found + 1 :]:
                    self.errors.append(f"line {ln}: <{t}> 가 닫히지 않은 채 </{tag}> 로 닫힘")
                del self.stack[found:]
        if tag == "figure" and self._cur_figure is not None:
            self.figures.append(self._cur_figure)
            self._cur_figure = None
        if tag == "h1":
            self._in_h1 = False
            self.h1.append(self._h1_buf.strip())
        if tag == "title":
            self._in_title = False
        if tag == "style":
            self.in_style = False

    def handle_data(self, data):
        if self._in_h1:
            self._h1_buf += data
        if self._in_title:
            self.title += data


def _iter_local_imgs(html_text: str) -> list[str]:
    return re.findall(r'<img[^>]+src="([^"]+)"', html_text)


def _asset_file_exists(rel: str, assets_dir: Path, pending_dir: Path | None) -> bool:
    if (assets_dir / rel).is_file():
        return True
    if pending_dir is not None and (pending_dir / rel).is_file():
        return True
    return False


def validate_post_html(
    html_text: str,
    meta: PostMeta,
    assets_dir: Path,
    blog_root: Path = BLOG_ROOT,
    lint: bool = True,
    pending_dir: Path | None = None,
) -> tuple[list[str], list[str]]:
    errors: list[str] = []
    warnings: list[str] = []
    parser = _AuditParser()
    try:
        parser.feed(html_text)
        parser.close()
    except Exception as e:  # pragma: no cover
        return [f"HTML 파싱 실패: {e}"], warnings
    errors.extend(parser.errors)
    if parser.stack:
        errors.append("닫히지 않은 태그: " + ", ".join(f"<{t}> (line {ln})" for t, ln in parser.stack))
    if parser.audio:
        errors.append("<audio> 태그가 있습니다 — 블로그 본문에 오디오 금지")

    # 필수 메타
    if not parser.metas.get("og:image", "").startswith("https://"):
        errors.append("og:image 가 절대 URL 이 아닙니다")
    if parser.metas.get("og:image") != meta.og_image:
        errors.append(f"og:image 불일치: {parser.metas.get('og:image')!r} != {meta.og_image!r}")
    if not parser.metas.get("og:url", "").endswith(f"/posts/{meta.slug}/") or not parser.metas.get("og:url", "").startswith("https://"):
        errors.append("og:url 이 올바르지 않습니다")
    for prop in ("og:type", "og:title", "og:description", "og:image:width", "og:image:height", "og:site_name"):
        if not parser.metas.get(prop):
            errors.append(f"<meta property={prop}> 누락")
    for nm in ("description", "twitter:card", "twitter:image", "twitter:description"):
        if not parser.metas_name.get(nm):
            errors.append(f"<meta name={nm}> 누락")
    if parser.metas_name.get("twitter:image") != meta.og_image:
        errors.append("twitter:image 가 og:image 와 다릅니다")
    if not parser.h1 or not parser.h1[0]:
        errors.append("<h1> 제목이 비어 있습니다")
    if not parser.title.strip():
        errors.append("<title> 이 비어 있습니다")
    if parser.tag_counts.get("main", 0) != 1:
        errors.append("<main> 태그가 정확히 1개가 아닙니다")

    # 하단 공통 안내 박스 (X 팔로우·DM · RSS 구독)
    cta_m = re.search(r"<!-- post-cta:start -->(.*?)<!-- post-cta:end -->", html_text, re.S)
    if not cta_m:
        errors.append("하단 공통 안내 박스(post-cta) 누락")
    else:
        cta_html = cta_m.group(1)
        if 'href="https://x.com/DevScalper"' not in cta_html:
            errors.append("하단 공통 안내 박스에 X(@DevScalper) 링크 누락")
        if 'href="../../feed.xml"' not in cta_html:
            errors.append("하단 공통 안내 박스에 RSS(../../feed.xml) 링크 누락")

    # id 중복
    seen = set()
    for idv in parser.ids:
        if idv in seen:
            errors.append(f"id 중복: {idv}")
        seen.add(idv)
    for required_id in ("lightbox", "lb-close", "lb-img"):
        if required_id not in seen:
            errors.append(f"라이트박스 요소 #{required_id} 누락")

    # 로컬 이미지·링크 확인 (pending_dir: 실제 저장 전 cards-dir 원본 경로)
    cover_rel = meta.cover_src[len("assets/") :] if meta.cover_src.startswith("assets/") else None
    for img in parser.imgs:
        src = img.get("src", "")
        if not src:
            continue
        if src.startswith("http://") or src.startswith("https://") or src.startswith("data:"):
            continue
        if src.startswith("assets/"):
            rel = src[len("assets/") :]
            exists = _asset_file_exists(rel, assets_dir, pending_dir)
        elif src.startswith("../../"):
            exists = (blog_root / src[6:]).is_file()
        else:
            exists = _asset_file_exists(src, assets_dir, pending_dir)
        if not exists:
            errors.append(f"이미지 파일 없음: {src} → {assets_dir / (src[len('assets/'):] if src.startswith('assets/') else src)}")
        if not img.get("alt", "").strip() and "lb-img" not in img.get("id", ""):
            warnings.append(f"alt 없는 이미지: {src}")
    if cover_rel is not None and not _asset_file_exists(cover_rel, assets_dir, pending_dir):
        errors.append(f"표지 파일 없음: {assets_dir / cover_rel}")
    for href in parser.hrefs_a:
        if not href or href.startswith(("http://", "https://", "#", "mailto:", "tel:")):
            continue
        path_part = href.split("#", 1)[0].split("?", 1)[0]
        if path_part.startswith("../../"):
            target = blog_root / path_part[6:]
            if path_part == "../../":
                target = blog_root / "index.html"
            elif target.is_dir():
                target = target / "index.html"
        elif path_part.startswith("../"):
            # 이전/다음 글 내비게이션 등 같은 posts/ 안의 상대 링크
            target = (blog_root / "posts" / meta.slug / path_part).resolve()
            if target.is_dir():
                target = target / "index.html"
        else:
            target = assets_dir / path_part
        if not target.exists():
            errors.append(f"로컬 링크 대상 없음: {href} → {target}")
    # og:image 가 로컬 파일과 일치하는지
    if cover_rel is not None and not _asset_file_exists(cover_rel, assets_dir, pending_dir):
        errors.append("og:image 대상 표지 파일이 assets 에 없습니다")

    # 갤러리(라이트박스) 일치
    m = re.search(r"var imgs = \[(.*?)\];", html_text, re.S)
    if "['data-gallery']" in html_text or "querySelectorAll('[data-gallery]')" in html_text:
        if m:
            js_entries = re.findall(r"src:\s*\"([^\"]+)\"", m.group(1))
            if not js_entries:
                js_entries = re.findall(r"src:\s*'([^']+)'", m.group(1))
            gallery_ids = [int(f["gallery"]) for f in parser.figures if f["gallery"].isdigit()]
            if gallery_ids and (max(gallery_ids) >= len(js_entries) or min(gallery_ids) < 0):
                errors.append(f"data-gallery 인덱스 범위 초과: figures={sorted(set(gallery_ids))} / imgs={len(js_entries)}")
            for fig in parser.figures:
                if not fig["gallery"].isdigit():
                    continue
                gi = int(fig["gallery"])
                if gi < len(js_entries):
                    expected = js_entries[gi]
                    if fig.get("img_src") and fig["img_src"] != expected:
                        errors.append(
                            f"figure data-gallery={gi} 의 이미지({fig['img_src']})가 라이트박스 배열({expected})과 다릅니다"
                        )
            cover_figs = [f for f in parser.figures if 'cover' in f.get("class", "").split()]
            if not cover_figs or cover_figs[0]["gallery"] != "0":
                errors.append("표지 figure 가 data-gallery=\"0\" 이 아닙니다")
            if js_entries and js_entries[0] != meta.cover_src:
                errors.append(f"라이트박스 첫 이미지가 표지({meta.cover_src})가 아닙니다: {js_entries[0]}")
        else:
            # 단일 이미지 라이트박스
            if "coverSrc" not in html_text or meta.cover_src not in html_text:
                errors.append("단일 라이트박스에 표지 경로가 없습니다")
    else:
        errors.append("라이트박스 스크립트가 없습니다")

    # 라이트박스 스크립트 핵심 기능 확인
    if "lightbox" not in html_text or "classList.add('open')" not in html_text:
        errors.append("라이트박스 열기 스크립트 누락")
    if len(parser.figures) > 1:
        for needle in ("lb-prev", "lb-next", "ArrowLeft", "touchstart"):
            if needle not in html_text:
                errors.append(f"멀티 이미지 라이트박스 기능 누락: {needle}")
    else:
        if "lb-close" not in html_text:
            errors.append("라이트박스 닫기 버튼 누락")

    # 금지 문구 lint (본문만: script/style 제외한 텍스트 + 태그)
    if lint:
        body_only = re.sub(r"<script\b.*?</script>", "", html_text, flags=re.S | re.I)
        body_only = re.sub(r"<style\b.*?</style>", "", body_only, flags=re.S | re.I)
        for pattern, msg in FORBIDDEN_PATTERNS:
            mm = pattern.search(body_only)
            if mm:
                errors.append(f"금지 문구: {msg} — “{mm.group(0)[:30]}”")
    return errors, warnings


def validate_home_html(
    home_html: str, meta: PostMeta, assets_dir: Path, pending_dir: Path | None = None
) -> list[str]:
    errors: list[str] = []
    parser = _AuditParser()
    try:
        parser.feed(home_html)
        parser.close()
    except Exception as e:  # pragma: no cover
        return [f"홈 HTML 파싱 실패: {e}"]
    errors.extend(parser.errors)
    if parser.stack:
        errors.append("홈 index.html 닫히지 않은 태그: " + ", ".join(f"<{t}>" for t, _ in parser.stack))
    hrefs = re.findall(r'<a class="post-card" href="([^"]+)"', home_html)
    target = f"posts/{meta.slug}/"
    if hrefs.count(target) != 1:
        errors.append(f"홈 카드가 정확히 1개가 아닙니다(count={hrefs.count(target)})")
    elif hrefs[0] != target:
        errors.append(f"새 글 카드가 최상단이 아닙니다(최상단={hrefs[0]!r})")
    cm = re.search(
        r'<a class="post-card" href="posts/' + re.escape(meta.slug) + r'/" data-category="([^"]+)">(.*?)</a>',
        home_html,
        re.S,
    )
    if not cm:
        errors.append("홈 카드 블록을 찾지 못했습니다")
    else:
        if cm.group(1) != meta.category:
            errors.append(f"홈 카드 data-category 불일치: {cm.group(1)!r} != {meta.category!r}")
        inner = cm.group(2)
        if f'posts/{meta.slug}/{meta.cover_src}' not in inner:
            errors.append("홈 카드 썸네일 경로가 표지와 다릅니다")
        if not re.search(r"<h2>[^<]+</h2>", inner):
            errors.append("홈 카드 <h2> 제목 누락")
        if not re.search(r"<p>[^<]+</p>", inner):
            errors.append("홈 카드 <p> 요약 누락")
        if meta.tags and inner.count('class="tag"') != len(meta.tags):
            warnings = f"홈 카드 태그 수({inner.count('class=\"tag\"')})가 메타 태그 수({len(meta.tags)})와 다릅니다"
            errors.append(warnings)
        # 썸네일 파일 실제 존재
        thumb_name = Path(meta.cover_src).name if meta.cover_src.startswith("assets/") else meta.cover_src
        if meta.cover_src.startswith("assets/") and not _asset_file_exists(thumb_name, assets_dir, pending_dir):
            errors.append(f"홈 썸네일 파일 없음: {assets_dir / thumb_name}")
    return errors


# ---------------------------------------------------------------------------
# 스펙/CLI → PostMeta
# ---------------------------------------------------------------------------


def pick(cli_value, spec_value, default=None):
    if cli_value is not None:
        return cli_value
    if spec_value is not None:
        return spec_value
    return default


def build_meta_from_spec(spec: dict, args, cards_meta: dict, cards_dir: Path | None) -> PostMeta:
    meta = PostMeta()
    meta.slug = pick(args.slug, spec.get("slug"), "")
    meta.category = pick(args.category, spec.get("category"), "insight")
    if meta.category not in CATEGORIES:
        raise ValueError(f"--category 는 {CATEGORIES} 중 하나여야 합니다: {meta.category!r}")
    date = pick(args.date, spec.get("date"))
    if not date:
        date = meta.slug[:10] if re.match(r"^\d{4}-\d{2}-\d{2}", meta.slug or "") else dt.date.today().isoformat()
    meta.date = date
    slot = meta.slug[11:] if len(meta.slug) > 11 else ""
    meta.time = pick(args.time, spec.get("time"), SLOT_TIMES.get(slot, "13:30"))
    meta.title = pick(args.title, spec.get("title"), "")
    meta.short_title = pick(args.short_title, spec.get("short_title"), meta.title)
    meta.summary = pick(args.summary, spec.get("summary"), "")
    meta.description = pick(args.description, spec.get("description"), meta.summary)
    meta.og_description = pick(args.og_description, spec.get("og_description"), meta.description)
    meta.twitter_description = pick(
        args.twitter_description, spec.get("twitter_description"), meta.og_description
    )
    meta.eyebrow = pick(args.eyebrow, spec.get("eyebrow"), SLOT_LABELS.get(slot, CATEGORY_LABELS.get(meta.category, "")))
    meta.kicker = pick(args.kicker, spec.get("kicker"), "")
    meta.read_time = pick(args.read_time, spec.get("read_time"), "") or ""
    tags_val = pick(args.tags, spec.get("tags"), [])
    meta.tags = parse_tags(tags_val)
    meta.base_url = pick(args.base_url, spec.get("base_url"), DEFAULT_BASE_URL).rstrip("/")
    meta.card_caption = pick(args.card_caption, spec.get("card_caption"), meta.card_caption)
    meta.article_end = pick(args.article_end, spec.get("article_end"), meta.article_end)
    meta.sources_heading = pick(args.sources_heading, spec.get("sources_heading"), "") or ""
    # 머리말 박스(선택) — 모두 기본값 없음/빈 값
    meta.audience = str(pick(args.audience, spec.get("audience"), "") or "").strip()
    meta.tldr = parse_tldr(pick(args.tldr, spec.get("tldr"), None))
    meta.shorts_url = str(pick(args.shorts_url, spec.get("shorts_url"), "") or "").strip()
    meta.shorts_title = str(pick(args.shorts_title, spec.get("shorts_title"), "") or "").strip()
    meta.thumb_pos = pick(args.home_thumb_pos, spec.get("thumb_pos"), None) or meta.thumb_pos
    meta.home_meta = pick(args.home_meta, spec.get("home_meta"), "") or ""
    meta.home_title = pick(args.home_title, spec.get("home_title"), "") or ""
    meta.home_summary = pick(args.home_summary, spec.get("home_summary"), "") or ""

    # 커버
    cover_spec = spec.get("cover")
    if isinstance(cover_spec, str):
        cover_spec = {"file": cover_spec}
    cover_spec = cover_spec or {}
    cover_file = pick(args.cover, cover_spec.get("file"), None)
    if not cover_file:
        if cards_dir:
            cover_file = find_cover_file(cards_dir, None)
        else:
            cover_file = "01_cover.png"
    meta.cover_file = cover_file
    meta.cover_in_assets = cover_spec.get("in_assets", True)
    meta.cover_src = ("assets/" + cover_file) if meta.cover_in_assets and not cover_file.startswith("assets/") else cover_file
    cmeta = card_meta_for(cards_meta, cover_file)
    meta.cover_alt = pick(args.cover_alt, cover_spec.get("alt"), cmeta.get("alt")) or meta.title
    meta.gallery_cover_alt = cover_spec.get("gallery_alt") or cmeta.get("gallery_alt") or ""
    meta.thumb_alt = cover_spec.get("thumb_alt") or cmeta.get("thumb_alt") or ""
    if args.home_thumb_pos is None and cover_spec.get("thumb_pos"):
        meta.thumb_pos = cover_spec["thumb_pos"]
    if args.home_thumb_pos is None and spec.get("home", {}).get("thumb_pos"):
        meta.thumb_pos = spec["home"]["thumb_pos"]
    if not meta.thumb_alt:
        meta.thumb_alt = spec.get("home", {}).get("thumb_alt", "")
    if not meta.thumb_pos and spec.get("home", {}).get("thumb_pos"):
        meta.thumb_pos = spec["home"]["thumb_pos"]

    # 홈 오버라이드
    home = spec.get("home") or {}
    if not args.home_meta and home.get("meta"):
        meta.home_meta = home["meta"]
    if not args.home_title and home.get("title"):
        meta.home_title = home["title"]
    if not args.home_summary and home.get("summary"):
        meta.home_summary = home["summary"]
    if args.home_thumb_pos is None and home.get("thumb_pos"):
        meta.thumb_pos = home["thumb_pos"]
    if not args.home_thumb_alt and home.get("thumb_alt"):
        meta.thumb_alt = home["thumb_alt"]
    if args.home_thumb_pos is not None:
        meta.thumb_pos = args.home_thumb_pos

    # 모드
    meta.mode = pick(args.mode, spec.get("mode"), "auto")
    if meta.mode not in ("auto", "cards", "dialogue"):
        raise ValueError("--mode 는 auto|cards|dialogue 중 하나여야 합니다")

    # 추가 CSS
    extra_css = ""
    if args.css:
        extra_css += Path(args.css).read_text(encoding="utf-8")
    if spec.get("extra_css"):
        extra_css = (extra_css + "\n" + spec["extra_css"]).strip() if extra_css else spec["extra_css"]
    meta.extra_css = extra_css.strip("\n")

    if not meta.slug:
        raise ValueError("--slug 는 필수입니다")
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}-[a-z0-9][a-z0-9-]*", meta.slug):
        raise ValueError(f"slug 형식이 올바르지 않습니다(YYYY-MM-DD-<slot>): {meta.slug!r}")
    if meta.slug[:10] != meta.date:
        raise ValueError(f"slug 날짜({meta.slug[:10]})와 --date({meta.date})가 다릅니다")
    if not meta.title:
        raise ValueError("--title 또는 spec.title 이 필요합니다")
    if meta.shorts_url and not re.match(r"^https?://\S+$", meta.shorts_url):
        raise ValueError(f"--shorts-url 은 http(s) URL 이어야 합니다: {meta.shorts_url!r}")
    if meta.shorts_title and not meta.shorts_url:
        meta.shorts_title = ""
    if not meta.summary:
        raise ValueError("--summary 또는 spec.summary 가 필요합니다")
    if not meta.description:
        meta.description = meta.summary
    if not meta.og_description:
        meta.og_description = meta.description
    if not meta.twitter_description:
        meta.twitter_description = meta.og_description
    return meta


def detect_mode(mode: str, spec: dict | None, body_md: str | None) -> str:
    if mode != "auto":
        return mode
    if spec and spec.get("mode") in ("cards", "dialogue"):
        return spec["mode"]
    text = body_md or ""
    if spec:
        text += "\n" + json.dumps(spec, ensure_ascii=False)
    if re.search(r"^\*\*(후배군|선배군|기획군|개발팀)\*\*\s*:", text, re.M):
        return "dialogue"
    if "📌 장표" in text or '"type": "dialog"' in text or '"type": "slide"' in text:
        return "dialogue"
    return "cards"


# ---------------------------------------------------------------------------
# 카드 복사
# ---------------------------------------------------------------------------


def collect_referenced_images(spec: dict | None, body_md: str | None) -> list[str]:
    names: list[str] = []
    if spec:
        raw = json.dumps(spec, ensure_ascii=False)
        names += re.findall(r'"file"\s*:\s*"([^"]+)"', raw)
        names += re.findall(r'"src"\s*:\s*"([^"]+)"', raw)
    if body_md:
        names += re.findall(r"<!--\s*card\s*:\s*([^|>\s]+)", body_md)
        names += re.findall(r"!\[[^\]]*\]\(([^)\s]+)", body_md)
    out = []
    for n in names:
        b = Path(n).name
        if b and b not in out and Path(b).suffix.lower() in IMAGE_EXTS:
            out.append(b)
    return out


def list_card_images(cards_dir: Path, cover_file: str) -> tuple[Path | None, list[str]]:
    """cards-dir 에서 (표지 경로, 표지 제외 이미지 파일명 목록) 반환."""
    files = sorted(
        p.relative_to(cards_dir).as_posix()
        for p in cards_dir.rglob("*")
        if p.is_file() and p.suffix.lower() in IMAGE_EXTS
    )
    cover_path = cards_dir / cover_file
    if not cover_path.is_file():
        match = [f for f in files if Path(f).name == Path(cover_file).name]
        if match:
            cover_path = cards_dir / match[0]
        else:
            return None, files
    rest = [f for f in files if Path(f) != cover_path.relative_to(cards_dir)]
    return cover_path, rest


def copy_images(src_dir: Path, dest_assets: Path, cover_file: str) -> list[str]:
    dest_assets.mkdir(parents=True, exist_ok=True)
    copied = []
    for p in sorted(src_dir.rglob("*")):
        if p.is_file() and p.suffix.lower() in IMAGE_EXTS:
            rel = p.relative_to(src_dir)
            target = dest_assets / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(p, target)
            copied.append(rel.as_posix())
    return copied


# ---------------------------------------------------------------------------
# 사이트맵
# ---------------------------------------------------------------------------


def load_sitemap_module():
    path = SCRIPT_DIR / "update_sitemap.py"
    spec = importlib.util.spec_from_file_location("update_sitemap_mod", path)
    mod = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(mod)
    return mod


def load_nav_feed_module():
    """build_nav_and_feed.py 의 공통 하단 안내 박스(post-cta) 생성기를 공유한다."""
    path = SCRIPT_DIR / "build_nav_and_feed.py"
    spec = importlib.util.spec_from_file_location("build_nav_and_feed_mod", path)
    mod = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(mod)
    return mod


def load_post_index_module():
    """build_post_index.py — 발행 인덱스(data/post-index.json) 자동 누적에 쓴다."""
    path = SCRIPT_DIR / "build_post_index.py"
    spec = importlib.util.spec_from_file_location("build_post_index_mod", path)
    mod = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(mod)
    return mod


def update_post_index(meta: PostMeta, post_html: str) -> dict:
    """실제 발행된 글을 data/post-index.json 에 upsert한다(같은 slug는 교체)."""
    mod = load_post_index_module()
    entry = mod.entry_from_post_html(post_html, meta.slug, meta.category)
    mod.upsert_entry(BLOG_ROOT / "data" / "post-index.json", entry)
    return entry


def build_preview_sitemap(meta: PostMeta) -> str:
    mod = load_sitemap_module()
    items = [it for it in mod.collect_posts() if it[0] != f"/posts/{meta.slug}/"]
    items.append((f"/posts/{meta.slug}/", meta.date))
    items.sort(key=lambda item: (item[1], item[0]), reverse=True)
    orig = mod.collect_posts
    mod.collect_posts = lambda: items  # type: ignore[assignment]
    try:
        return mod.build_sitemap(meta.base_url, dt.date.today().isoformat())
    finally:
        mod.collect_posts = orig


def run_update_sitemap() -> subprocess.CompletedProcess:
    cmd = [sys.executable, str(SCRIPT_DIR / "update_sitemap.py")]
    return subprocess.run(cmd, cwd=str(BLOG_ROOT), capture_output=True, text=True, timeout=60)


def run_build_nav_and_feed() -> subprocess.CompletedProcess:
    cmd = [sys.executable, str(SCRIPT_DIR / "build_nav_and_feed.py")]
    return subprocess.run(cmd, cwd=str(BLOG_ROOT), capture_output=True, text=True, timeout=120)


# ---------------------------------------------------------------------------
# 메인 파이프라인
# ---------------------------------------------------------------------------


def build_arg_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        description="블로그 포스트 원클릭 발행(posts/<slug>/index.html + 홈 카드 + sitemap)",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    g = p.add_argument_group("기본")
    g.add_argument("--slug", help="YYYY-MM-DD-<slot> 예: 2026-12-20-lunch")
    g.add_argument("--category", help="ai | dialogue | insight | oss")
    g.add_argument("--spec", help="JSON 스펙 파일 경로")
    g.add_argument("--body-md", help="본문 마크다운 파일 경로")
    g.add_argument("--date", help="YYYY-MM-DD (기본: slug 앞 날짜)")
    g.add_argument("--time", help="발행 시각 HH:MM (기본: 슬롯별 08:00/13:30/16:30/20:00)")
    g.add_argument("--title", help="본문 h1 제목")
    g.add_argument("--short-title", help="<title>·og:title 용 짧은 제목(기본: --title)")
    g.add_argument("--summary", help="홈 카드 요약문")
    g.add_argument("--description", help="meta description (기본: summary)")
    g.add_argument("--og-description", help="og:description (기본: description)")
    g.add_argument("--twitter-description", help="twitter:description (기본: og:description)")
    g.add_argument("--eyebrow", help='포스트 메타 라벨 예: "점심 인사이트", "아침 AI 브리핑"')
    g.add_argument("--kicker", help='포스트 메타 보조 문구 예: "인사이트 4단", "이슈 3건"')
    g.add_argument("--read-time", help='예: "읽는 데 약 13분"')
    g.add_argument("--tags", help='쉼표 구분 태그 예: "#인사이트,#AI개발"')
    g.add_argument("--mode", choices=("auto", "cards", "dialogue"), default=None, help="렌더 모드(기본 auto)")
    g.add_argument("--article-end", help="본문 마지막 한 줄")
    g.add_argument("--sources-heading", help="출처 제목(대화형 기본: 참고한 현장 기록)")
    g5 = p.add_argument_group("머리말 박스 (선택 — 안 주면 기존 레이아웃 그대로)")
    g5.add_argument("--audience", help='본문 최상단 "이 글이 필요한 분" 안내 한 줄')
    g5.add_argument("--tldr", help='본문 최상단 "핵심 결론 3줄" 요약 — | 로 구분: "줄1|줄2|줄3"')
    g5.add_argument("--shorts-url", help="본문 상·하단 손그림 쇼츠 배너 링크 (YouTube Shorts URL)")
    g5.add_argument("--shorts-title", help="쇼츠 배너에 곁들일 쇼츠 제목(선택)")

    g2 = p.add_argument_group("이미지/표지")
    g2.add_argument("--cards-dir", help="표지·카드 이미지 폴더 (posts/<slug>/assets/로 복사)")
    g2.add_argument("--cover", help="표지 파일명 (기본: 01_cover.png 자동 탐색)")
    g2.add_argument("--cover-alt", help="표지 alt 텍스트")
    g2.add_argument("--cover-width", type=int)
    g2.add_argument("--cover-height", type=int)
    g2.add_argument("--card-caption", help='카드 캡션 (기본: "탭하면 크게 볼 수 있어요")')

    g3 = p.add_argument_group("홈 카드")
    g3.add_argument("--home-meta", help='홈 카드 meta 예: "2026.12.19 (토) · 점심 인사이트 · 인사이트 4단"')
    g3.add_argument("--home-title", help="홈 카드 제목 (기본: --title 에서 접두부 제거)")
    g3.add_argument("--home-summary", help="홈 카드 요약 (기본: --summary)")
    g3.add_argument("--home-thumb-pos", help='홈 썸네일 object-position (기본 "50%% 30%%", 대화형은 "50%% 45%%" 권장)')
    g3.add_argument("--home-thumb-alt", help="홈 썸네일 alt")

    g4 = p.add_argument_group("실행/검증")
    g4.add_argument("--dry-run", action="store_true", help="저장소를 건드리지 않고 /tmp 미리보기로 생성·검증")
    g4.add_argument("--out-dir", help="--dry-run 미리보기 출력 폴더 (기본 /tmp/publish_post_preview/<slug>)")
    g4.add_argument("--force", action="store_true", help="같은 slug 덮어쓰기 + 홈 카드 교체")
    g4.add_argument("--no-sitemap", action="store_true", help="update_sitemap.py 호출 생략")
    g4.add_argument("--no-nav-feed", action="store_true", help="build_nav_and_feed.py 호출 생략 (이전/다음 글·feed.xml 갱신 안 함)")
    g4.add_argument("--no-lint", action="store_true", help="금지 문구 lint 생략")
    g4.add_argument("--css", help="추가 CSS 파일 경로")
    g4.add_argument("--base-url", help=f"기본 {DEFAULT_BASE_URL}")
    g4.add_argument("--print-summary", action="store_true", help="생성 요약만 JSON 으로 출력")
    return p


def main(argv: list[str] | None = None) -> int:
    parser = build_arg_parser()
    args = parser.parse_args(argv)

    # spec / body-md 읽기
    spec = None
    if args.spec:
        spec_path = Path(args.spec)
        if not spec_path.is_file():
            print(f"[오류] spec 파일이 없습니다: {spec_path}", file=sys.stderr)
            return 2
        try:
            spec = json.loads(spec_path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as e:
            print(f"[오류] spec JSON 파싱 실패: {e}", file=sys.stderr)
            return 2

    body_md = None
    if args.body_md:
        md_path = Path(args.body_md)
        if not md_path.is_file():
            print(f"[오류] body-md 파일이 없습니다: {md_path}", file=sys.stderr)
            return 2
        body_md = md_path.read_text(encoding="utf-8")

    if not args.slug and not (spec and spec.get("slug")):
        parser.error("--slug (또는 spec.slug) 은 필수입니다")
    if not args.category and not (spec and spec.get("category")):
        parser.error("--category (또는 spec.category) 은 필수입니다")
    if not body_md and not spec:
        parser.error("--body-md 또는 --spec 중 하나는 필요합니다")
    if args.slug is None and spec:
        args.slug = spec.get("slug")
    if args.category is None and spec:
        args.category = spec.get("category")

    cards_dir = Path(args.cards_dir).resolve() if args.cards_dir else None
    if cards_dir and not cards_dir.is_dir():
        print(f"[오류] cards-dir 폴더가 없습니다: {cards_dir}", file=sys.stderr)
        return 2
    cards_meta = load_cards_json(cards_dir)

    try:
        meta = build_meta_from_spec(spec or {}, args, cards_meta, cards_dir)
    except ValueError as e:
        print(f"[오류] {e}", file=sys.stderr)
        return 2

    # 모드 판정
    meta.mode = detect_mode(meta.mode, spec, body_md)

    # 표지 크기: 명시 > 실제 파일 > 기본값
    cover_path_for_size = None
    if cards_dir and meta.cover_file:
        cand = cards_dir / meta.cover_file
        if cand.is_file():
            cover_path_for_size = cand
    if cover_path_for_size:
        sz = image_size(cover_path_for_size)
        if sz:
            meta.cover_w, meta.cover_h = sz
    cm = card_meta_for(cards_meta, meta.cover_file)
    if args.cover_width:
        meta.cover_w = args.cover_width
    elif cm.get("width"):
        meta.cover_w = int(cm["width"])
    if args.cover_height:
        meta.cover_h = args.cover_height
    elif cm.get("height"):
        meta.cover_h = int(cm["height"])
    if not meta.cover_w or not meta.cover_h:
        meta.cover_w = meta.cover_w or 1080
        meta.cover_h = meta.cover_h or 1350

    # 카드 큐 구성
    card_queue: list[str] = []
    cover_file_actual = meta.cover_file
    cover_in_cards = False
    if cards_dir:
        cover_path, rest = list_card_images(cards_dir, meta.cover_file)
        if not cover_path:
            print(f"[오류] cards-dir 에 표지 파일이 없습니다: {meta.cover_file} ({cards_dir})", file=sys.stderr)
            return 2
        cover_in_cards = True
        cover_file_actual = cover_path.relative_to(cards_dir).as_posix()
        meta.cover_file = cover_file_actual
        # meta.cover_src 를 실제 파일명 기준으로 보정
        if meta.cover_in_assets and not meta.cover_src.startswith("assets/"):
            meta.cover_src = "assets/" + cover_file_actual
        elif meta.cover_in_assets:
            meta.cover_src = "assets/" + cover_file_actual
        card_queue = rest
        # cards.json 커버 메타가 있으면 반영
        cmeta = card_meta_for(cards_meta, cover_file_actual)
        if not meta.cover_alt or meta.cover_alt == meta.title:
            if cmeta.get("alt"):
                meta.cover_alt = cmeta["alt"]
        if not meta.gallery_cover_alt:
            meta.gallery_cover_alt = cmeta.get("gallery_alt") or ""
        if not meta.thumb_alt:
            meta.thumb_alt = cmeta.get("thumb_alt") or ""
        if args.home_thumb_pos is None and cmeta.get("thumb_pos"):
            meta.thumb_pos = cmeta["thumb_pos"]

    # 스펙이 있으면 스펙 카드 명시 여부 판단
    meta.auto_cards = True
    if spec and spec.get("auto_cards") is False:
        meta.auto_cards = False
    if body_md and not spec:
        meta.auto_cards = True
    elif spec and spec.get("sections"):
        has_explicit = any(isinstance(s, dict) and s.get("card") for s in spec.get("sections") or [])
        if spec.get("blocks"):
            has_explicit = has_explicit or any(
                isinstance(b, dict) and b.get("type") in ("card", "figure") for b in spec["blocks"]
            )
        if has_explicit:
            meta.auto_cards = False
    elif spec and not spec.get("sections"):
        # blocks 만 있는 스펙: 명시 카드가 없으면 자동 카드 안 함(레이아웃은 블록 순서대로)
        meta.auto_cards = False

    # 렌더러 실행
    renderer = Renderer(meta, card_queue if cover_in_cards or cards_dir else [], cards_meta)
    if spec:
        renderer.render_spec(spec)
    if body_md:
        renderer.render_md(body_md)
    # 남은 카드 경고(자동 배치 모드)
    if renderer.auto_cards and renderer.queue:
        print(
            f"[경고] 본문에 배치되지 않은 카드 이미지 {len(renderer.queue)}장: {', '.join(renderer.queue)}",
            file=sys.stderr,
        )
    renderer.detect_features_from_html()
    body_html = "\n\n".join(p for p in renderer.parts if p.strip())
    if not body_html:
        print("[오류] 본문이 비었습니다", file=sys.stderr)
        return 2

    # 표지 alt 기본값 보정
    if not meta.cover_alt:
        meta.cover_alt = meta.title

    post_html = build_post_html(meta, body_html, renderer.gallery, renderer.features)

    # 결과물 경로
    real_post_dir = BLOG_ROOT / "posts" / meta.slug
    real_home = BLOG_ROOT / "index.html"
    if not real_home.is_file():
        print(f"[오류] 홈 index.html 을 찾지 못했습니다: {real_home}", file=sys.stderr)
        return 2
    original_home = real_home.read_text(encoding="utf-8")

    preview_dir = None
    if args.dry_run:
        preview_dir = Path(args.out_dir) if args.out_dir else Path("/tmp/publish_post_preview") / meta.slug
        preview_dir.mkdir(parents=True, exist_ok=True)
        assets_dir = preview_dir / "assets"
        if assets_dir.exists():
            shutil.rmtree(assets_dir)
        assets_dir.mkdir(parents=True, exist_ok=True)
        if cards_dir:
            copy_images(cards_dir, assets_dir, meta.cover_file)
        (preview_dir / "index.html").write_text(post_html, encoding="utf-8")
        home_out = insert_home_card(original_home, meta.slug, build_home_card(meta), force=True)
        (preview_dir / "home-index.html").write_text(home_out, encoding="utf-8")
        (preview_dir / "sitemap.xml").write_text(build_preview_sitemap(meta), encoding="utf-8")
    else:
        assets_dir = real_post_dir / "assets"
        # 중복 확인
        if real_post_dir.exists() and not args.force:
            print(
                f"[오류] posts/{meta.slug}/ 가 이미 있습니다. 덮어쓰려면 --force",
                file=sys.stderr,
            )
            return 3
        existing_card = re.search(
            r'<a class="post-card" href="posts/' + re.escape(meta.slug) + r'/"', original_home
        )
        if existing_card and not args.force:
            print(
                f"[오류] 홈 index.html 에 이미 posts/{meta.slug}/ 카드가 있습니다. 덮어쓰려면 --force",
                file=sys.stderr,
            )
            return 3

    # 사전 검증(쓰기 전: 실제 저장 전이므로 cards-dir 원본을 pending_dir 로 넘겨 확인)
    lint = not args.no_lint
    pending_dir = None if args.dry_run else cards_dir
    errors, warnings = validate_post_html(post_html, meta, assets_dir, BLOG_ROOT, lint, pending_dir)
    home_check_html = (
        (preview_dir / "home-index.html").read_text(encoding="utf-8") if preview_dir else None
    )
    if home_check_html is None:
        try:
            home_check_html = insert_home_card(
                original_home, meta.slug, build_home_card(meta), force=args.force
            )
        except RuntimeError as e:
            print(f"[오류] {e}", file=sys.stderr)
            return 3
    home_errors = validate_home_html(home_check_html, meta, assets_dir, pending_dir)
    errors += home_errors

    # dry-run 에서 cards-dir 없이 미리보기만 만들 때는 이미지 파일 존재 오류를 제외
    if args.dry_run and not cards_dir:
        __skip_missing = (
            "이미지 파일 없음",
            "표지 파일 없음",
            "로컬 링크 대상 없음",
            "홈 썸네일 파일 없음",
            "og:image 대상 표지 파일이",
        )
        errors = [e for e in errors if not any(tok in e for tok in __skip_missing)]

    if errors:
        print("[검증 실패]", file=sys.stderr)
        for e in errors:
            print("  - " + e, file=sys.stderr)
        if preview_dir:
            print(f"미리보기 파일은 남겨 두었습니다: {preview_dir}")
        return 4

    # ---- 실제 저장 ----
    if not args.dry_run:
        backup_post_existed = real_post_dir.exists()
        backup_index = None
        if backup_post_existed and (real_post_dir / "index.html").is_file():
            backup_index = (real_post_dir / "index.html").read_text(encoding="utf-8")
        # 롤백용 스냅샷: 모든 포스트 index.html · feed.xml · sitemap.xml
        snapshot: dict[Path, str | None] = {}
        for snap_path in sorted((BLOG_ROOT / "posts").glob("*/index.html")):
            snapshot[snap_path] = snap_path.read_text(encoding="utf-8")
        for extra_name in ("feed.xml", "sitemap.xml", "data/post-index.json"):
            extra_path = BLOG_ROOT / extra_name
            snapshot[extra_path] = extra_path.read_text(encoding="utf-8") if extra_path.is_file() else None

        def rollback_all() -> None:
            try:
                for snap_path, content in snapshot.items():
                    if content is None:
                        if snap_path.exists():
                            snap_path.unlink()
                    else:
                        snap_path.write_text(content, encoding="utf-8")
                if backup_post_existed:
                    if backup_index is not None:
                        (real_post_dir / "index.html").write_text(backup_index, encoding="utf-8")
                else:
                    shutil.rmtree(real_post_dir, ignore_errors=True)
                real_home.write_text(original_home, encoding="utf-8")
            except Exception:
                pass

        written_assets: list[str] = []
        try:
            real_post_dir.mkdir(parents=True, exist_ok=True)
            shutil.rmtree(real_post_dir / "assets", ignore_errors=True)
            if cards_dir:
                written_assets = copy_images(cards_dir, real_post_dir / "assets", meta.cover_file)
            (real_post_dir / "index.html").write_text(post_html, encoding="utf-8")
            new_home = insert_home_card(
                original_home, meta.slug, build_home_card(meta), force=args.force
            )
            tmp_home = real_home.with_name("index.html.publish_tmp")
            tmp_home.write_text(new_home, encoding="utf-8")
            tmp_home.replace(real_home)
        except Exception as e:
            print(f"[오류] 파일 저장 중 실패: {e}", file=sys.stderr)
            rollback_all()
            return 5

        sitemap_msg = "생략(--no-sitemap)"
        if not args.no_sitemap:
            try:
                res = run_update_sitemap()
            except Exception as e:
                res = None
                sitemap_msg = f"실패: {e}"
            if res is not None:
                if res.returncode == 0:
                    sitemap_msg = (res.stdout or "갱신 완료").strip()
                else:
                    sitemap_msg = "실패: " + (res.stderr or res.stdout or "").strip()
            if res is None or res.returncode != 0:
                print(f"[오류] update_sitemap.py 실행 실패: {sitemap_msg}", file=sys.stderr)
                rollback_all()
                return 6

        nav_feed_msg = "생략(--no-nav-feed)"
        if not args.no_nav_feed:
            try:
                res_nav = run_build_nav_and_feed()
            except Exception as e:
                res_nav = None
                nav_feed_msg = f"실패: {e}"
            if res_nav is not None:
                if res_nav.returncode == 0:
                    nav_feed_msg = (res_nav.stdout or "갱신 완료").strip()
                else:
                    nav_feed_msg = "실패: " + (res_nav.stderr or res_nav.stdout or "").strip()
            if res_nav is None or res_nav.returncode != 0:
                print(f"[오류] build_nav_and_feed.py 실행 실패: {nav_feed_msg}", file=sys.stderr)
                rollback_all()
                return 6

        # 저장 후 디스크 파일 재검증
        post_on_disk = (real_post_dir / "index.html").read_text(encoding="utf-8")
        errors2, warnings2 = validate_post_html(post_on_disk, meta, real_post_dir / "assets", BLOG_ROOT, lint)
        home_on_disk = real_home.read_text(encoding="utf-8")
        errors2 += validate_home_html(home_on_disk, meta, real_post_dir / "assets")
        sitemap_xml = (BLOG_ROOT / "sitemap.xml").read_text(encoding="utf-8") if (BLOG_ROOT / "sitemap.xml").is_file() else ""
        if not args.no_sitemap:
            if f"{meta.base_url.rstrip('/')}/posts/{meta.slug}/" not in sitemap_xml:
                errors2.append("sitemap.xml 에 새 글 URL 이 없습니다")
        if "<!-- post-cta:start -->" not in post_on_disk:
            errors2.append("포스트 하단 공통 안내 박스(post-cta)가 없습니다")
        if not args.no_nav_feed:
            if "<!-- post-nav:start -->" not in post_on_disk:
                errors2.append("포스트 하단 이전/다음 글 내비게이션이 없습니다")
            feed_xml = (BLOG_ROOT / "feed.xml").read_text(encoding="utf-8") if (BLOG_ROOT / "feed.xml").is_file() else ""
            if f"{meta.base_url.rstrip('/')}/posts/{meta.slug}/" not in feed_xml:
                errors2.append("feed.xml 에 새 글 URL 이 없습니다")
        if errors2:
            print("[검증 실패(저장 후)]", file=sys.stderr)
            for e in errors2:
                print("  - " + e, file=sys.stderr)
            return 4

        # 발행 인덱스(data/post-index.json) 자동 누적 — 실패하면 롤백
        try:
            update_post_index(meta, post_on_disk)
            post_index_msg = f"upsert {meta.slug}"
        except Exception as e:
            print(f"[오류] data/post-index.json 갱신 실패: {e}", file=sys.stderr)
            rollback_all()
            return 6

        summary = {
            "mode": meta.mode,
            "slug": meta.slug,
            "post": str(real_post_dir / "index.html"),
            "assets_copied": len(written_assets),
            "gallery_images": len(renderer.gallery),
            "home_card": "최상단 삽입",
            "sitemap": sitemap_msg,
            "nav_feed": nav_feed_msg,
            "post_index": post_index_msg,
            "warnings": warnings + warnings2,
            "ok": True,
        }
        print("발행 준비 완료 ✓")
        print(f"  포스트   : {summary['post']}")
        print(f"  이미지   : {summary['assets_copied']}장 복사 / 라이트박스 {summary['gallery_images']}장")
        box_line = describe_boxes(meta)
        if box_line:
            print(f"  머리말 박스: {box_line}")
        print(f"  홈 카드  : {summary['home_card']} (data-category={meta.category})")
        print(f"  사이트맵 : {summary['sitemap']}")
        print("  내비·피드:")
        for line in (nav_feed_msg or "").splitlines():
            print("    " + line)
        print(f"  글 인덱스: {summary['post_index']} (data/post-index.json)")
        if args.print_summary:
            print(json.dumps(summary, ensure_ascii=False, indent=2))
        return 0

    # ---- dry-run 출력 ----
    warnings_all = warnings
    summary = {
        "dry_run": True,
        "mode": meta.mode,
        "slug": meta.slug,
        "preview_dir": str(preview_dir),
        "post": str(preview_dir / "index.html"),
        "home_preview": str(preview_dir / "home-index.html"),
        "sitemap_preview": str(preview_dir / "sitemap.xml"),
        "gallery_images": len(renderer.gallery),
        "home_card_preview": build_home_card(meta).splitlines()[0].strip(),
        "warnings": warnings_all,
        "ok": True,
    }
    print("DRY-RUN 검증 통과 ✓ (실제 저장소는 변경하지 않음)")
    print(f"  모드      : {meta.mode}")
    box_line = describe_boxes(meta)
    if box_line:
        print(f"  머리말 박스: {box_line}")
    print(f"  미리보기  : {preview_dir}")
    print(f"  포스트    : {preview_dir / 'index.html'}")
    print(f"  홈 프리뷰 : {preview_dir / 'home-index.html'}")
    print(f"  갤러리    : {len(renderer.gallery)}장 {[g['src'] for g in renderer.gallery]}")
    print(f"  og:image  : {meta.og_image}")
    print(f"  홈 카드   : {summary['home_card_preview']}")
    if warnings_all:
        print("  경고:")
        for w in warnings_all:
            print("    - " + w)
    if args.print_summary:
        print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
