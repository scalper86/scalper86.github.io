# 정리함 · Dev AI Brief

개발자·빌더를 위한 매일 아침 AI 브리핑 아카이브.
GitHub Pages: <https://scalper86.github.io/> · X: <https://x.com/DevScalper>

## 구조

```
index.html                      블로그 홈 (카테고리 필터, 글 목록)
assets/style.css                공용 스타일시트
robots.txt                      크롤러 허용 + sitemap 위치 안내
sitemap.xml                     검색엔진용 URL 목록 (스크립트로 자동 생성)
scripts/update_sitemap.py       posts/ 를 훑어 sitemap.xml 재생성
posts/<YYYY-MM-DD>-<slot>/      글 한 편 = 폴더 하나
  index.html
  assets/                       그 글의 카드 이미지·첨부 파일
.nojekyll                       GitHub Pages의 Jekyll 처리 비활성화
```

## 글 추가하기 (새 글은 이 폴더를 그대로 복사)

1. `posts/YYYY-MM-DD-morning/` 폴더를 만들고 `index.html`의 본문·소제목·이미지 경로·OG 메타태그를 새 내용으로 바꿉니다.
2. 카드 이미지는 `posts/YYYY-MM-DD-morning/assets/`에 넣고 상대 경로(`assets/…`)로 연결합니다.
3. 글의 `og:image`는 절대 URL(`https://scalper86.github.io/posts/…/assets/….png`)로 지정해야 X 미리보기가 뜹니다.
4. 홈 `index.html`의 `.posts` 안에 `.post-card` 하나를 추가합니다. `data-category`는 `ai` / `insight` / `oss` 중 하나입니다.
5. `python3 scripts/update_sitemap.py` 로 `sitemap.xml`을 갱신합니다(새 글이 자동으로 들어갑니다). 커밋 전 확인은 `python3 scripts/update_sitemap.py --check`.

## 검색 노출 (robots.txt · sitemap.xml)

- `robots.txt`: 모든 크롤러 허용, `Sitemap: https://scalper86.github.io/sitemap.xml` 안내.
- `sitemap.xml`: 홈(`/`, `changefreq=daily`, `priority=1.0`) + 모든 `posts/*/index.html`(`priority=0.8`).
  `lastmod`는 홈이 스크립트 실행일, 글은 폴더명 앞 `YYYY-MM-DD` 날짜입니다.
- 글을 추가·삭제한 뒤에는 반드시 `python3 scripts/update_sitemap.py` 를 실행하고 함께 커밋하세요.
- Google Search Console에 `https://scalper86.github.io/` 속성을 등록하면 이 sitemap을 제출할 수 있습니다.

## 로컬 확인

이 저장소는 빌드가 없는 정적 HTML입니다. 루트에서 `python3 -m http.server 8000` 후 `http://localhost:8000/`을 열면 됩니다.
