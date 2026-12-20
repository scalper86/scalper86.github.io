#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""포스트 이전/다음 글 내비게이션 · 맨 위로 버튼 · 하단 공통 안내 박스 · RSS 피드(feed.xml) 생성기.

`index.html` 의 `.post-card` 순서(최신 글 먼저)를 기준으로:

  1) 모든 `posts/*/index.html` 하단에 **이전 글 / 다음 글 이동 바**(글 제목·날짜)와
     **맨 위로(`↑ 맨 위로`) 버튼**을 멱등하게 삽입·갱신한다.
     - 이전 글 = 더 예전에 쓴 글(목록에서 아래 카드), 다음 글 = 더 나중에 쓴 글(목록에서 위 카드)
     - `<!-- post-nav:start --> ... <!-- post-nav:end -->` 블록을 교체/삽입하므로 몇 번을 돌려도 결과가 같다.
  1-1) 모든 글 하단(`post-nav` 바로 위)에 **공통 안내 박스**(X(@DevScalper) 팔로우·DM + RSS 구독)를
     `<!-- post-cta:start --> ... <!-- post-cta:end -->` 블록으로 멱등하게 삽입·갱신한다.
     같은 블록을 `publish_post.py` 도 새 글 템플릿에 직접 넣는다(`build_cta_block` 공유).
  2) `feed.xml` (RSS 2.0, UTF-8, 절대 URL, 최근 글 순)을 생성한다.

실행 (저장소 루트 또는 어디서든):

    python3 scripts/build_nav_and_feed.py

자주 쓰는 옵션:
    --check     내비게이션·feed.xml 이 현재 상태와 다르면 종료코드 1 (검증용)
    --dry-run   파일을 쓰지 않고 결과 요약만 출력
    --base-url  기본값 https://scalper86.github.io
    --feed-out  기본값 <저장소>/feed.xml
"""

from __future__ import annotations

import argparse
import datetime as dt
import html as html_lib
import re
import sys
from email.utils import format_datetime
from pathlib import Path
from xml.sax.saxutils import escape as xml_escape

DEFAULT_BASE_URL = "https://scalper86.github.io"
ROOT = Path(__file__).resolve().parent.parent
KST = dt.timezone(dt.timedelta(hours=9))

WEEKDAY_KO = ["월", "화", "수", "목", "금", "토", "일"]
SLOT_TIMES = {"morning": "08:00", "lunch": "13:30", "afternoon": "16:30", "evening": "20:00"}
CATEGORY_LABELS = {
    "ai": "AI 이슈",
    "dialogue": "대화형",
    "insight": "인사이트",
    "oss": "오픈소스·툴",
}
SITE_TITLE = "정리함 · Dev AI Brief"

NAV_START = "<!-- post-nav:start -->"
NAV_END = "<!-- post-nav:end -->"
NAV_BLOCK_RE = re.compile(r"[ \t]*<!-- post-nav:start -->.*?<!-- post-nav:end -->", re.S)

CTA_START = "<!-- post-cta:start -->"
CTA_END = "<!-- post-cta:end -->"
CTA_BLOCK_RE = re.compile(r"[ \t]*<!-- post-cta:start -->.*?<!-- post-cta:end -->", re.S)

CARD_RE = re.compile(r'<a class="post-card" href="posts/([^/"]+)/"([^>]*)>(.*?)</a>', re.S)


# ---------------------------------------------------------------------------
# 유틸
# ---------------------------------------------------------------------------


def strip_tags(text: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", text or "")).strip()


def date_text_from_slug(slug: str) -> str:
    m = re.match(r"^(\d{4})-(\d{2})-(\d{2})", slug)
    if not m:
        return ""
    d = dt.date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
    return f"{d:%Y.%m.%d} ({WEEKDAY_KO[d.weekday()]})"


def published_datetime(slug: str, iso: str, index_path: Path) -> dt.datetime:
    """article:published_time → slug 날짜+슬롯 시각 → 파일 수정일 순으로 결정."""
    if iso:
        try:
            d = dt.datetime.fromisoformat(iso)
            if d.tzinfo is None:
                d = d.replace(tzinfo=KST)
            return d.astimezone(KST)
        except ValueError:
            pass
    m = re.match(r"^(\d{4})-(\d{2})-(\d{2})(?:-(.+))?$", slug)
    if m:
        slot = m.group(4) or ""
        hh, mm = SLOT_TIMES.get(slot, "09:00").split(":")
        return dt.datetime(
            int(m.group(1)), int(m.group(2)), int(m.group(3)), int(hh), int(mm), tzinfo=KST
        )
    return dt.datetime.fromtimestamp(index_path.stat().st_mtime, KST)


# ---------------------------------------------------------------------------
# 홈(.post-card) → 포스트 목록
# ---------------------------------------------------------------------------


def collect_home_posts(base_url: str) -> list[dict]:
    """index.html 의 .post-card 순서(최신순)대로 포스트 메타를 모은다."""
    home_path = ROOT / "index.html"
    home = home_path.read_text(encoding="utf-8")
    posts: list[dict] = []
    for m in CARD_RE.finditer(home):
        slug, attrs, body = m.group(1), m.group(2), m.group(3)
        cat_m = re.search(r'data-category="([^"]*)"', attrs)
        title_m = re.search(r"<h2>(.*?)</h2>", body, re.S)
        summary_m = re.search(r"<p>(.*?)</p>", body, re.S)
        meta_m = re.search(r'<div class="meta">(.*?)</div>', body, re.S)
        meta_text = strip_tags(html_lib.unescape(meta_m.group(1))) if meta_m else ""
        date_text = meta_text.split(" · ")[0].strip() if meta_text else ""

        index_path = ROOT / "posts" / slug / "index.html"
        if not index_path.is_file():
            print(f"[경고] 홈 카드 posts/{slug}/ 에 해당하는 글이 없습니다 — 건너뜀", file=sys.stderr)
            continue
        post_html = index_path.read_text(encoding="utf-8")
        desc_m = re.search(r'<meta name="description" content="([^"]*)"', post_html)
        pub_m = re.search(r'<meta property="article:published_time" content="([^"]*)"', post_html)
        pub_dt = published_datetime(slug, pub_m.group(1) if pub_m else "", index_path)

        posts.append(
            {
                "slug": slug,
                "category": cat_m.group(1) if cat_m else "",
                "title": strip_tags(html_lib.unescape(title_m.group(1))) if title_m else slug,
                "summary": strip_tags(html_lib.unescape(summary_m.group(1))) if summary_m else "",
                "description": html_lib.unescape(desc_m.group(1)) if desc_m else "",
                "date_text": date_text or date_text_from_slug(slug),
                "pub_dt": pub_dt,
                "url": f"{base_url.rstrip('/')}/posts/{slug}/",
                "path": index_path,
                "html": post_html,
            }
        )
    return posts


# ---------------------------------------------------------------------------
# 이전 / 다음 글 내비게이션 + 맨 위로 버튼
# ---------------------------------------------------------------------------


def build_nav_block(prev_post: dict | None, next_post: dict | None) -> str:
    """prev_post = 이전 글(더 예전 글), next_post = 다음 글(더 나중 글)."""
    lines = [
        f"    {NAV_START}",
        '    <nav class="post-nav" aria-label="이전 글 · 다음 글">',
    ]
    if prev_post:
        lines += [
            f'      <a class="post-nav-item prev" href="../{prev_post["slug"]}/">',
            '        <span class="post-nav-label">← 이전 글</span>',
            f'        <span class="post-nav-title">{html_lib.escape(prev_post["title"], quote=False)}</span>',
            f'        <span class="post-nav-date">{html_lib.escape(prev_post["date_text"], quote=False)}</span>',
            "      </a>",
        ]
    if next_post:
        lines += [
            f'      <a class="post-nav-item next" href="../{next_post["slug"]}/">',
            '        <span class="post-nav-label">다음 글 →</span>',
            f'        <span class="post-nav-title">{html_lib.escape(next_post["title"], quote=False)}</span>',
            f'        <span class="post-nav-date">{html_lib.escape(next_post["date_text"], quote=False)}</span>',
            "      </a>",
        ]
    lines += [
        "    </nav>",
        '    <div class="to-top-wrap">',
        '      <a class="to-top" href="#top">↑ 맨 위로</a>',
        "    </div>",
        f"    {NAV_END}",
    ]
    return "\n".join(lines)


def apply_nav_block(post_html: str, block: str) -> tuple[str, str]:
    """멱등 적용. 반환: (새 HTML, 상태 'updated' | 'unchanged' | 'inserted' | 'error')."""
    if NAV_BLOCK_RE.search(post_html):
        new_html = NAV_BLOCK_RE.sub(lambda _m: block, post_html, count=1)
        return new_html, ("unchanged" if new_html == post_html else "updated")
    patterns = (
        r"\n[ \t]*</div>[ \t]*\n[ \t]*</main>",
        r"\n[ \t]*</div>\s*</main>",
        r"</main>",
    )
    for pat in patterns:
        m = re.search(pat, post_html)
        if not m:
            continue
        idx = m.start()
        return post_html[:idx] + "\n" + block + "\n" + post_html[idx:], "inserted"
    return post_html, "error"


def build_cta_block() -> str:
    """글 하단 공통 안내 박스(X 팔로우·DM · RSS 구독). publish_post.py 도 이 함수를 쓴다."""
    return "\n".join(
        [
            f"    {CTA_START}",
            '    <aside class="post-cta-box" aria-label="새 글 알림 · 문의 안내">',
            '      <p class="post-cta-lead">새 글 알림이나 의견·문의는 <strong>X(@DevScalper) DM</strong> 또는 <strong>RSS</strong>로 편하게 받아보세요.</p>',
            '      <div class="post-cta-actions">',
            '        <a class="post-cta-btn primary" href="https://x.com/DevScalper" target="_blank" rel="noopener noreferrer">X(@DevScalper) 팔로우 · DM<span class="post-cta-arrow" aria-hidden="true">↗</span></a>',
            '        <a class="post-cta-btn ghost" href="../../feed.xml" target="_blank" rel="noopener"><svg class="post-cta-rss" viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" aria-hidden="true"><path d="M5 11a8 8 0 0 1 8 8"/><path d="M5 5a14 14 0 0 1 14 14"/><circle cx="6.2" cy="17.8" r="1.5" fill="currentColor" stroke="none"/></svg>RSS 구독</a>',
            "      </div>",
            "    </aside>",
            f"    {CTA_END}",
        ]
    )


def apply_cta_block(post_html: str, block: str) -> tuple[str, str]:
    """멱등 적용. 반환: (새 HTML, 상태 'updated' | 'unchanged' | 'inserted' | 'error')."""
    if CTA_BLOCK_RE.search(post_html):
        new_html = CTA_BLOCK_RE.sub(lambda _m: block, post_html, count=1)
        return new_html, ("unchanged" if new_html == post_html else "updated")
    m = re.search(r"\n[ \t]*<!-- post-nav:start -->", post_html)
    if m:
        idx = m.start() + 1
        return post_html[:idx] + block + "\n\n" + post_html[idx:], "inserted"
    patterns = (
        r"\n[ \t]*</div>[ \t]*\n[ \t]*</main>",
        r"\n[ \t]*</div>\s*</main>",
        r"</main>",
    )
    for pat in patterns:
        mm = re.search(pat, post_html)
        if not mm:
            continue
        idx = mm.start()
        return post_html[:idx] + "\n" + block + "\n" + post_html[idx:], "inserted"
    return post_html, "error"


def build_nav_updates(posts: list[dict]) -> tuple[dict[str, str], dict[str, str], dict[str, str]]:
    """slug → 새 HTML, slug → 내비 상태, slug → 안내 박스 상태."""
    cta_block = build_cta_block()
    new_html: dict[str, str] = {}
    status: dict[str, str] = {}
    cta_status: dict[str, str] = {}
    for i, post in enumerate(posts):
        # 목록은 최신순: i-1 = 더 나중에 쓴 글(다음 글), i+1 = 더 예전에 쓴 글(이전 글)
        next_post = posts[i - 1] if i > 0 else None
        prev_post = posts[i + 1] if i + 1 < len(posts) else None
        block = build_nav_block(prev_post, next_post)
        updated, state = apply_nav_block(post["html"], block)
        updated, cstate = apply_cta_block(updated, cta_block)
        new_html[post["slug"]] = updated
        status[post["slug"]] = state
        cta_status[post["slug"]] = cstate
    return new_html, status, cta_status


# ---------------------------------------------------------------------------
# RSS 2.0 feed.xml
# ---------------------------------------------------------------------------


def build_feed(posts: list[dict], base_url: str) -> str:
    base = base_url.rstrip("/")
    home_path = ROOT / "index.html"
    site_desc = ""
    if home_path.is_file():
        dm = re.search(
            r'<meta name="description" content="([^"]*)"', home_path.read_text(encoding="utf-8")
        )
        if dm:
            site_desc = html_lib.unescape(dm.group(1))

    ordered = sorted(posts, key=lambda p: p["pub_dt"], reverse=True)
    item_lines: list[str] = []
    for p in ordered:
        link = p["url"]
        desc = p["description"] or p["summary"]
        category = CATEGORY_LABELS.get(p["category"], p["category"])
        item_lines += [
            "    <item>",
            f"      <title>{xml_escape(p['title'])}</title>",
            f"      <link>{xml_escape(link)}</link>",
            f'      <guid isPermaLink="true">{xml_escape(link)}</guid>',
            f"      <pubDate>{format_datetime(p['pub_dt'])}</pubDate>",
        ]
        if category:
            item_lines.append(f"      <category>{xml_escape(category)}</category>")
        item_lines += [
            f"      <description>{xml_escape(desc)}</description>",
            "    </item>",
        ]

    last_build = (
        format_datetime(ordered[0]["pub_dt"])
        if ordered
        else format_datetime(dt.datetime.now(KST))
    )
    lines = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        '<rss version="2.0" xmlns:atom="http://www.w3.org/2005/Atom">',
        "  <channel>",
        f"    <title>{xml_escape(SITE_TITLE)}</title>",
        f"    <link>{xml_escape(base + '/')}</link>",
        f"    <description>{xml_escape(site_desc)}</description>",
        "    <language>ko</language>",
        f'    <atom:link href="{xml_escape(base + "/feed.xml")}" rel="self" type="application/rss+xml"/>',
        f"    <lastBuildDate>{last_build}</lastBuildDate>",
        *item_lines,
        "  </channel>",
        "</rss>",
    ]
    return "\n".join(lines) + "\n"


# ---------------------------------------------------------------------------
# 메인
# ---------------------------------------------------------------------------


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="홈 .post-card 순서 기준으로 이전/다음 글 내비게이션·맨 위로 버튼과 feed.xml 생성"
    )
    parser.add_argument("--base-url", default=DEFAULT_BASE_URL, help=f"기본 {DEFAULT_BASE_URL}")
    parser.add_argument("--feed-out", default=str(ROOT / "feed.xml"), help="feed.xml 출력 경로")
    parser.add_argument("--check", action="store_true", help="최신 상태가 아니면 종료코드 1")
    parser.add_argument("--dry-run", action="store_true", help="파일을 쓰지 않고 요약만 출력")
    args = parser.parse_args(argv)

    posts = collect_home_posts(args.base_url)
    if not posts:
        print("[오류] index.html 에서 .post-card 를 찾지 못했습니다", file=sys.stderr)
        return 2

    nav_html, status, cta_status = build_nav_updates(posts)
    feed_xml = build_feed(posts, args.base_url)
    feed_path = Path(args.feed_out)

    # 홈에 없는 posts/*/index.html 은 내비게이션이 갱신되지 않으므로 알려 준다.
    listed = {p["slug"] for p in posts}
    for idx in sorted((ROOT / "posts").glob("*/index.html")):
        if idx.parent.name not in listed:
            print(f"[경고] posts/{idx.parent.name}/ 이 홈 목록에 없어 내비게이션·피드에서 빠졌습니다", file=sys.stderr)

    changed_nav = [p["slug"] for p in posts if nav_html[p["slug"]] != p["html"]]
    nav_touched = [slug for slug, st in status.items() if st in ("inserted", "updated")]
    cta_inserted = [slug for slug, st in cta_status.items() if st == "inserted"]
    cta_updated = [slug for slug, st in cta_status.items() if st == "updated"]
    errors = [slug for slug, st in status.items() if st == "error"]
    errors += [slug for slug, st in cta_status.items() if st == "error"]
    old_feed = feed_path.read_text(encoding="utf-8") if feed_path.is_file() else ""
    feed_changed = old_feed != feed_xml

    if errors:
        print(f"[오류] 내비게이션/안내 박스를 넣을 위치(본문 끝)를 찾지 못한 글: {', '.join(errors)}", file=sys.stderr)
        return 2

    if args.check:
        ok = not changed_nav and not feed_changed
        if ok:
            print(f"내비게이션·안내 박스·feed.xml: 최신 상태 (글 {len(posts)}편)")
            return 0
        if changed_nav:
            print(f"내비게이션·안내 박스: 갱신 필요 {len(changed_nav)}편 — {', '.join(changed_nav)}")
        if feed_changed:
            print("feed.xml: 갱신 필요")
        print("→ python3 scripts/build_nav_and_feed.py 를 실행하세요")
        return 1

    if args.dry_run:
        print(
            f"글 {len(posts)}편 — 내비게이션 갱신 {len(nav_touched)}편,"
            f" 안내 박스 신규 삽입 {len(cta_inserted)}편·갱신 {len(cta_updated)}편,"
            f" feed.xml 변경 {'있음' if feed_changed else '없음'}"
        )
        return 0

    written_nav = 0
    for p in posts:
        slug = p["slug"]
        if nav_html[slug] != p["html"]:
            p["path"].write_text(nav_html[slug], encoding="utf-8")
            written_nav += 1

    if feed_changed:
        feed_path.write_text(feed_xml, encoding="utf-8")

    print(
        f"포스트 내비게이션: {len(posts)}편 기준 — {len(nav_touched)}편 갱신"
        f" (신규 삽입 {sum(1 for s in nav_touched if status[s] == 'inserted')}편)"
    )
    print(
        f"하단 안내 박스: {len(posts)}편 기준 — 신규 삽입 {len(cta_inserted)}편, 갱신 {len(cta_updated)}편"
    )
    print(
        f"feed.xml: {'갱신 완료' if feed_changed else '변경 없음'} — 글 {len(posts)}편 ({feed_path})"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
