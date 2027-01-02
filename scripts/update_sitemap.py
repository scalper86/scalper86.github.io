#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""sitemap.xml 자동 생성기.

`posts/*/index.html` 과 고정 페이지(`STATIC_PAGES`, 예: `/glossary/`)를 훑어 sitemap.xml 을 다시 씁니다.
새 글을 올리기 전에 저장소 루트에서 아래처럼 실행하세요.

    python3 scripts/update_sitemap.py

자주 쓰는 옵션:
    --check     sitemap.xml 이 현재 포스트 목록과 다르면 종료코드 1 (CI/검증용)
    --dry-run   파일을 쓰지 않고 결과만 출력
    --base-url  기본값 https://scalper86.github.io

lastmod 규칙
    - 홈(/)        : 실행일(오늘) 날짜
    - 고정 페이지  : STATIC_PAGES 에 적은 파일의 git 마지막 커밋일 (없으면 파일 수정일)
    - posts/<slug> : slug 앞 YYYY-MM-DD (없으면 index.html 의 git 마지막 커밋일, 그것도 없으면 파일 수정일)
"""

from __future__ import annotations

import argparse
import datetime as dt
import re
import subprocess
import sys
from pathlib import Path
from xml.sax.saxutils import escape

DEFAULT_BASE_URL = "https://scalper86.github.io"
ROOT = Path(__file__).resolve().parent.parent

DATE_RE = re.compile(r"^(\d{4}-\d{2}-\d{2})")

# posts/*/index.html 처럼 자동 스캔되지 않는 고정 페이지 — 매 실행 시 sitemap 에 유지한다.
# (URL 경로, lastmod 기준 파일(저장소 루트 기준 상대경로), priority)
STATIC_PAGES: list[tuple[str, str, str]] = [
    ("/glossary/", "glossary/index.html", "0.7"),
]


def post_date(slug: str, index_path: Path) -> str:
    m = DATE_RE.match(slug)
    if m:
        return m.group(1)
    try:
        out = subprocess.run(
            ["git", "log", "-1", "--format=%ad", "--date=short", "--", str(index_path)],
            cwd=ROOT,
            capture_output=True,
            text=True,
            timeout=15,
        )
        value = out.stdout.strip()
        if re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
            return value
    except (OSError, subprocess.SubprocessError):
        pass
    return dt.date.fromtimestamp(index_path.stat().st_mtime).isoformat()


def file_date(rel_path: str, file_path: Path) -> str:
    """고정 파일의 마지막 수정일: git 마지막 커밋일 → 없으면 파일 수정일."""
    try:
        out = subprocess.run(
            ["git", "log", "-1", "--format=%ad", "--date=short", "--", rel_path],
            cwd=ROOT,
            capture_output=True,
            text=True,
            timeout=15,
        )
        value = out.stdout.strip()
        if re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
            return value
    except (OSError, subprocess.SubprocessError):
        pass
    return dt.date.fromtimestamp(file_path.stat().st_mtime).isoformat()


def collect_posts() -> list[tuple[str, str]]:
    """(URL 경로, lastmod) 목록. 최신 글부터."""
    posts_dir = ROOT / "posts"
    items: list[tuple[str, str]] = []
    if not posts_dir.is_dir():
        return items
    for index_path in sorted(posts_dir.glob("*/index.html")):
        slug = index_path.parent.name
        items.append((f"/posts/{slug}/", post_date(slug, index_path)))
    items.sort(key=lambda item: (item[1], item[0]), reverse=True)
    return items


def build_sitemap(base_url: str, today: str | None = None) -> str:
    base = base_url.rstrip("/")
    today = today or dt.date.today().isoformat()
    lines = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">',
        "  <url>",
        f"    <loc>{escape(base + '/')}</loc>",
        f"    <lastmod>{today}</lastmod>",
        "    <changefreq>daily</changefreq>",
        "    <priority>1.0</priority>",
        "  </url>",
    ]
    for path, rel_file, priority in STATIC_PAGES:
        file_path = ROOT / rel_file
        if not file_path.is_file():
            continue
        lines += [
            "  <url>",
            f"    <loc>{escape(base + path)}</loc>",
            f"    <lastmod>{file_date(rel_file, file_path)}</lastmod>",
            f"    <priority>{priority}</priority>",
            "  </url>",
        ]
    for path, lastmod in collect_posts():
        lines += [
            "  <url>",
            f"    <loc>{escape(base + path)}</loc>",
            f"    <lastmod>{lastmod}</lastmod>",
            "    <priority>0.8</priority>",
            "  </url>",
        ]
    lines.append("</urlset>")
    return "\n".join(lines) + "\n"


def main() -> int:
    parser = argparse.ArgumentParser(description="posts/*/index.html 기준으로 sitemap.xml 생성")
    parser.add_argument("--base-url", default=DEFAULT_BASE_URL)
    parser.add_argument("--out", default=str(ROOT / "sitemap.xml"))
    parser.add_argument("--date", default=None, help="홈 lastmod 로 쓸 날짜 (기본: 오늘)")
    parser.add_argument("--check", action="store_true", help="최신 상태가 아니면 종료코드 1")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    out_path = Path(args.out)

    if args.check:
        # --check 는 URL 목록만 비교합니다. 홈 lastmod 는 파일에 적힌 날짜를 그대로 둡니다.
        current = out_path.read_text(encoding="utf-8") if out_path.exists() else ""
        current_home = re.search(r"<loc>([^<]+)</loc>\s*<lastmod>(\d{4}-\d{2}-\d{2})</lastmod>", current)
        expected = build_sitemap(args.base_url, current_home.group(2) if current_home else args.date)
        same = current.strip() == expected.strip()
        print("sitemap.xml: 최신 상태" if same else "sitemap.xml: 갱신 필요 (python3 scripts/update_sitemap.py)")
        return 0 if same else 1

    xml = build_sitemap(args.base_url, args.date)

    if args.dry_run:
        print(xml, end="")
        return 0

    out_path.write_text(xml, encoding="utf-8")
    count = xml.count("<loc>")
    static_count = sum(1 for _, rel, _ in STATIC_PAGES if (ROOT / rel).is_file())
    print(f"{out_path} 갱신 완료 — URL {count}개 (홈 1 + 고정 페이지 {static_count} + 포스트 {count - 1 - static_count})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
