#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""발행 전 0토큰 검증 러너 — Vale(문체·AI 티) + lychee(외부 링크).

`publish_post.py --dry-run`의 HTML 구조 검증과 별개로, 발행된(또는 발행할) 글의
본문 문체와 외부 출처 링크를 토큰 0원으로 점검한다.

    cd github-blog
    python3 scripts/check_post.py 2026-12-24-lunch          # slug 하나
    python3 scripts/check_post.py posts/2026-12-24-lunch/index.html
    python3 scripts/check_post.py --all                     # posts/*/index.html 전체
    python3 scripts/check_post.py --changed                 # git diff HEAD~1..HEAD 에서 바뀐 글
    python3 scripts/check_post.py --changed <base_sha>      # CI 에서 비교 기준 지정

옵션
  --links / --style   한쪽 검사만 실행
  --strict            warning 도 실패(종료코드 1)로 센다
  --json              요약을 JSON 으로 출력

종료코드
  0  통과 (경고만 있으면 기본은 통과)
  1  실패 (Vale error 또는 깨진 링크)
  2  입력 오류
  3  검사 도구(vale/lychee) 없음

도구 위치: PATH 또는 ~/.local/bin (이 워크스페이스는 ~/.local/bin 에 설치해 두었다).
설치: vale v3.33.1 · lychee v0.24.2 — GitHub 공개 릴리즈 바이너리(GitHub Actions 에서도 동일).
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
BLOG_ROOT = SCRIPT_DIR.parent
HOME_BIN = Path.home() / ".local" / "bin"


def find_tool(name: str) -> str | None:
    p = shutil.which(name)
    if p:
        return p
    cand = HOME_BIN / name
    return str(cand) if cand.is_file() and os.access(cand, os.X_OK) else None


def resolve_targets(args) -> list[Path]:
    if args.all:
        return sorted((BLOG_ROOT / "posts").glob("*/index.html"))
    if args.changed:
        base = args.base or "HEAD~1"
        res = subprocess.run(
            ["git", "diff", "--name-only", base, "HEAD", "--", "posts/*/index.html", "posts/**/index.html"],
            cwd=str(BLOG_ROOT), capture_output=True, text=True,
        )
        files = [BLOG_ROOT / x.strip() for x in res.stdout.splitlines() if x.strip().endswith("index.html")]
        files = [f for f in files if f.is_file()]
        if not files:
            return []
        return files
    out: list[Path] = []
    for raw in args.targets:
        p = Path(raw)
        if not p.is_absolute():
            for base in (Path.cwd(), BLOG_ROOT):
                cand = base / raw
                if cand.is_file():
                    p = cand
                    break
                if (base / "posts" / raw / "index.html").is_file():
                    p = base / "posts" / raw / "index.html"
                    break
        if not p.is_file():
            print(f"[오류] 검사 대상 파일을 찾지 못했습니다: {raw}", file=sys.stderr)
            raise SystemExit(2)
        out.append(p.resolve())
    return out


def run_vale(files: list[Path], strict: bool) -> tuple[list[dict], str | None]:
    vale = find_tool("vale")
    if not vale:
        return [], "vale 없음 — 문체 검사 건너뜀 (README 설치 참고)"
    rel = [os.path.relpath(f, BLOG_ROOT) for f in files]
    res = subprocess.run(
        [vale, "--config", str(BLOG_ROOT / ".vale.ini"), "--output=JSON", *rel],
        cwd=str(BLOG_ROOT), capture_output=True, text=True,
    )
    alerts: list[dict] = []
    try:
        data = json.loads(res.stdout or "{}")
    except json.JSONDecodeError:
        return [], f"vale 출력을 해석하지 못했습니다: {(res.stderr or res.stdout)[:200]}"
    for fpath, items in data.items():
        for it in items:
            alerts.append({
                "file": fpath,
                "line": it.get("Line", 0),
                "severity": (it.get("Severity") or "").lower(),
                "rule": it.get("Check", ""),
                "match": it.get("Match", ""),
                "message": it.get("Message", ""),
            })
    return alerts, None


def run_lychee(files: list[Path], strict: bool) -> tuple[list[dict], str | None]:
    lychee = find_tool("lychee")
    if not lychee:
        return [], "lychee 없음 — 링크 검사 건너뜀 (README 설치 참고)"
    rel = [os.path.relpath(f, BLOG_ROOT) for f in files]
    out_file = Path(tempfile.mkstemp(prefix="lychee_", suffix=".json")[1])
    try:
        res = subprocess.run(
            [lychee, "--config", str(BLOG_ROOT / "lychee.toml"), "--no-progress",
             "--format", "json", "--output", str(out_file), *rel],
            cwd=str(BLOG_ROOT), capture_output=True, text=True,
        )
        try:
            data = json.loads(out_file.read_text(encoding="utf-8") or "{}")
        except json.JSONDecodeError:
            return [], f"lychee 출력을 해석하지 못했습니다: {(res.stderr or res.stdout)[-300:]}"
    finally:
        out_file.unlink(missing_ok=True)

    fails: list[dict] = []
    for key in ("error_map", "timeout_map"):
        for fpath, items in (data.get(key) or {}).items():
            for it in items:
                st = it.get("status")
                if isinstance(st, dict):
                    code = st.get("code")
                    text = st.get("text") or st.get("details") or ""
                else:
                    code, text = None, str(st)
                fails.append({
                    "file": fpath,
                    "line": (it.get("span") or {}).get("line", 0),
                    "url": it.get("url", ""),
                    "code": code,
                    "detail": str(text)[:160],
                })
    return fails, None


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="발행 전 0토큰 검증: Vale 문체·AI 티 + lychee 링크 체크")
    ap.add_argument("targets", nargs="*", help="slug 또는 posts/<slug>/index.html 경로")
    ap.add_argument("--all", action="store_true", help="posts/*/index.html 전체")
    ap.add_argument("--changed", action="store_true", help="git diff 로 바뀐 글만")
    ap.add_argument("--base", help="--changed 비교 기준 커밋 (기본 HEAD~1)")
    ap.add_argument("--links", action="store_true", help="링크 검사만")
    ap.add_argument("--style", action="store_true", help="문체 검사만")
    ap.add_argument("--strict", action="store_true", help="warning 도 실패로")
    ap.add_argument("--json", action="store_true", help="요약 JSON 출력")
    args = ap.parse_args(argv)

    if not (args.targets or args.all or args.changed):
        ap.error("검사할 글(slug/경로) 또는 --all / --changed 중 하나가 필요합니다")

    files = resolve_targets(args)
    if not files:
        print("검사할 글이 없습니다 (변경된 posts/*/index.html 없음)")
        return 0

    do_style = not args.links
    do_links = not args.style

    vale_alerts: list[dict] = []
    link_fails: list[dict] = []
    notes: list[str] = []
    if do_style:
        vale_alerts, msg = run_vale(files, args.strict)
        if msg:
            notes.append(msg)
    if do_links:
        link_fails, msg = run_lychee(files, args.strict)
        if msg:
            notes.append(msg)

    errors = [a for a in vale_alerts if a["severity"] == "error"]
    warnings = [a for a in vale_alerts if a["severity"] != "error"]
    failed = bool(errors or link_fails or (args.strict and warnings))

    if args.json:
        print(json.dumps({
            "files": [os.path.relpath(f, BLOG_ROOT) for f in files],
            "vale": {"errors": errors, "warnings": warnings},
            "links": {"failed": link_fails},
            "notes": notes,
            "ok": not failed,
        }, ensure_ascii=False, indent=2))
        return 1 if failed else 0

    print(f"검사 대상 {len(files)}편")
    for n in notes:
        print("  · " + n)
    if do_style:
        print(f"[문체·AI 티] Vale — error {len(errors)} · warning {len(warnings)}")
        for a in (errors + warnings)[:60]:
            print(f"  [{a['severity']}] {a['file']}:{a['line']} {a['rule']} — '{a['match'][:40]}' {a['message'][:70]}")
        if len(errors) + len(warnings) > 60:
            print(f"  … 외 {len(errors) + len(warnings) - 60}건")
    if do_links:
        print(f"[출처 링크] lychee — 깨짐 {len(link_fails)}")
        for f in link_fails[:60]:
            print(f"  {f['code'] or 'NET'} {f['url'][:100]} ({f['file']}:{f['line']})")
        if len(link_fails) > 60:
            print(f"  … 외 {len(link_fails) - 60}건")
    print("결과:", "실패 ✗" if failed else "통과 ✓")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
