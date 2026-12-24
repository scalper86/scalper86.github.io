#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""발행 글 인덱스(`data/post-index.json`) 생성·증분 갱신 스크립트.

`publish_post.py` 가 실제 발행(성공) 직후 이 모듈의 `upsert_entry()` 로
새 글 항목을 인덱스에 자동 누적(중복 slug 는 교체)한다. 기존 글만 다시 훑어
인덱스를 통째로 재생성할 때는 아래처럼 실행한다.

    python3 scripts/build_post_index.py --write    # posts/*/index.html → data/post-index.json 재생성
    python3 scripts/build_post_index.py --check    # 인덱스가 최신인지 확인 (다르면 종료코드 1)
    python3 scripts/build_post_index.py            # 요약만 출력

각 항목 필드: slug, date, time, category, title, tags, url, source_urls
"""

from __future__ import annotations

import argparse
import datetime as dt
import html
import json
import re
import sys
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
BLOG_ROOT = SCRIPT_DIR.parent
INDEX_REL = Path("data") / "post-index.json"
BASE_URL = "https://scalper86.github.io"

# 본문 안에 두면 인덱스 '출처'로 세지 않는 링크 (사이트 자체·운영자 SNS)
_NON_SOURCE_HOSTS = ("scalper86.github.io", "x.com/DevScalper", "github.com/scalper86")


def _unescape(s: str) -> str:
    return html.unescape(re.sub(r"<[^>]+>", "", s or "")).strip()


def _body_region(html_text: str) -> str:
    """<div class="body"> ... <!-- post-cta:start --> 사이(본문)만 잘라 낸다."""
    m = re.search(r'<div class="body">', html_text)
    if not m:
        return ""
    rest = html_text[m.end():]
    cut = rest.find("<!-- post-cta:start -->")
    return rest[:cut] if cut != -1 else rest


def _category_map(blog_root: Path) -> dict[str, str]:
    """홈 index.html 의 .post-card 에서 slug → data-category 매핑."""
    home = blog_root / "index.html"
    if not home.is_file():
        return {}
    text = home.read_text(encoding="utf-8")
    return {
        slug: cat
        for slug, cat in re.findall(
            r'<a class="post-card" href="posts/([^/"]+)/" data-category="([^"]+)"', text
        )
    }


def entry_from_post_html(html_text: str, slug: str, category: str | None = None) -> dict:
    """글 HTML 한 편에서 인덱스 항목(dict)을 뽑는다."""
    date = ""
    time = ""
    m = re.search(r'<meta property="article:published_time" content="(\d{4}-\d{2}-\d{2})T(\d{2}:\d{2})', html_text)
    if m:
        date, time = m.group(1), m.group(2)
    if not date and re.match(r"^\d{4}-\d{2}-\d{2}", slug):
        date = slug[:10]
    if not time:
        slot = slug[11:] if len(slug) > 11 else ""
        time = {"morning": "08:00", "lunch": "13:30", "afternoon": "16:30", "evening": "20:00"}.get(slot, "")

    tm = re.search(r"<h1>(.*?)</h1>", html_text, re.S)
    title = _unescape(tm.group(1)) if tm else ""

    tags: list[str] = []
    pm = re.search(r'<div class="post-meta">(.*?)</div>', html_text, re.S)
    if pm:
        for t in re.findall(r'<span class="tag">(.*?)</span>', pm.group(1), re.S):
            t = _unescape(t)
            if t and t not in tags:
                tags.append(t)

    cm = re.search(r'<link rel="canonical" href="([^"]+)"', html_text)
    url = html.unescape(cm.group(1)) if cm else f"{BASE_URL}/posts/{slug}/"

    body = _body_region(html_text)
    sources: list[str] = []
    for href in re.findall(r'<a[^>]+href="(https?://[^"]+)"', body):
        u = html.unescape(href).strip()
        if any(h in u for h in _NON_SOURCE_HOSTS):
            continue
        if u not in sources:
            sources.append(u)

    return {
        "slug": slug,
        "date": date,
        "time": time,
        "category": category or "",
        "title": title,
        "tags": tags,
        "url": url,
        "source_urls": sources,
    }


def build_index(blog_root: Path = BLOG_ROOT) -> dict:
    cats = _category_map(blog_root)
    entries = []
    for p in sorted((blog_root / "posts").glob("*/index.html")):
        slug = p.parent.name
        entries.append(entry_from_post_html(p.read_text(encoding="utf-8"), slug, cats.get(slug, "")))
    entries.sort(key=lambda e: (e["date"], e["time"], e["slug"]), reverse=True)
    return {"base_url": BASE_URL, "count": len(entries), "posts": entries}


def load_index(index_path: Path) -> dict:
    if not index_path.is_file():
        return {"base_url": BASE_URL, "count": 0, "posts": []}
    try:
        data = json.loads(index_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {"base_url": BASE_URL, "count": 0, "posts": []}
    if not isinstance(data, dict) or not isinstance(data.get("posts"), list):
        return {"base_url": BASE_URL, "count": 0, "posts": []}
    return data


def dump_index(index: dict) -> str:
    index = dict(index)
    index["count"] = len(index.get("posts") or [])
    return json.dumps(index, ensure_ascii=False, indent=2) + "\n"


def write_index(blog_root: Path = BLOG_ROOT) -> Path:
    path = blog_root / INDEX_REL
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(dump_index(build_index(blog_root)), encoding="utf-8")
    tmp.replace(path)
    return path


def upsert_entry(index_path: Path, entry: dict) -> dict:
    """같은 slug 항목은 교체하고 없으면 추가한 뒤 날짜·시각 내림차순으로 저장."""
    data = load_index(index_path)
    posts = [p for p in data["posts"] if p.get("slug") != entry.get("slug")]
    posts.append(entry)
    posts.sort(key=lambda e: (e.get("date", ""), e.get("time", ""), e.get("slug", "")), reverse=True)
    data["posts"] = posts
    data["count"] = len(posts)
    index_path.parent.mkdir(parents=True, exist_ok=True)
    tmp = index_path.with_suffix(".json.tmp")
    tmp.write_text(dump_index(data), encoding="utf-8")
    tmp.replace(index_path)
    return data


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="발행 글 인덱스(data/post-index.json) 생성·검점")
    ap.add_argument("--write", action="store_true", help="posts/*/index.html 을 훑어 인덱스 재생성")
    ap.add_argument("--check", action="store_true", help="인덱스가 최신인지 확인 (다르면 종료코드 1)")
    args = ap.parse_args(argv)
    path = BLOG_ROOT / INDEX_REL

    if args.write:
        path = write_index()
        data = load_index(path)
        print(f"인덱스 {data['count']}건 작성: {path}")
        return 0

    fresh = build_index()
    if args.check:
        current = load_index(path)
        if json.dumps(current, sort_keys=True, ensure_ascii=False) != json.dumps(fresh, sort_keys=True, ensure_ascii=False):
            print("[오류] data/post-index.json 이 posts/ 와 다릅니다. `python3 scripts/build_post_index.py --write` 실행")
            return 1
        print(f"data/post-index.json 최신 ✓ ({fresh['count']}건)")
        return 0

    data = load_index(path)
    print(f"index: {path} / {data.get('count', 0)}건 / posts 폴더 글 {fresh['count']}건")
    by_cat: dict[str, int] = {}
    for p in fresh["posts"]:
        by_cat[p["category"]] = by_cat.get(p["category"], 0) + 1
    print("카테고리:", ", ".join(f"{k or '?'}={v}" for k, v in sorted(by_cat.items())))
    print("출처 링크:", sum(len(p["source_urls"]) for p in fresh["posts"]), "건")
    print("최신:", fresh["posts"][0]["slug"] if fresh["posts"] else "-", "|", dt.datetime.now().isoformat(timespec="seconds"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
