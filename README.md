# 정리함 · Dev AI Brief

개발자·빌더를 위한 매일 아침 AI 브리핑 아카이브.
GitHub Pages: <https://scalper86.github.io/> · X: <https://x.com/DevScalper>

## 구조

```
index.html                      블로그 홈 (카테고리 필터·실시간 검색, 글 목록)
assets/style.css                공용 스타일시트
feed.xml                        RSS 2.0 피드 (스크립트로 자동 생성)
robots.txt                      크롤러 허용 + sitemap 위치 안내
sitemap.xml                     검색엔진용 URL 목록 (스크립트로 자동 생성)
scripts/update_sitemap.py       posts/ 를 훑어 sitemap.xml 재생성
scripts/build_nav_and_feed.py   글 하단 이전/다음 글·공통 안내 박스·맨 위로 버튼 + feed.xml 생성
scripts/publish_post.py         새 글 원클릭 발행 (위 스크립트 자동 호출)
posts/<YYYY-MM-DD>-<slot>/      글 한 편 = 폴더 하나
  index.html
  assets/                       그 글의 카드 이미지·첨부 파일
.nojekyll                       GitHub Pages의 Jekyll 처리 비활성화
```

## 글 추가하기 (새 글은 이 폴더를 그대로 복사)

1. `posts/YYYY-MM-DD-morning/` 폴더를 만들고 `index.html`의 본문·소제목·이미지 경로·OG 메타태그를 새 내용으로 바꿉니다.
2. 카드 이미지는 `posts/YYYY-MM-DD-morning/assets/`에 넣고 상대 경로(`assets/…`)로 연결합니다.
3. 글의 `og:image`는 절대 URL(`https://scalper86.github.io/posts/…/assets/….png`)로 지정해야 X 미리보기가 뜹니다.
4. 홈 `index.html`의 `.posts` 안에 `.post-card` 하나를 추가합니다. `data-category`는 `ai` / `dialogue` / `insight` / `oss` 중 하나입니다. (`dialogue` = 대화형 시리즈)
5. `python3 scripts/update_sitemap.py` 로 `sitemap.xml`을, `python3 scripts/build_nav_and_feed.py` 로 모든 글 하단의 이전/다음 글·맨 위로 버튼과 `feed.xml`을 갱신합니다. 커밋 전 확인은 `python3 scripts/update_sitemap.py --check`, `python3 scripts/build_nav_and_feed.py --check`.

> 보통은 `python3 scripts/publish_post.py ...` 한 번으로 글 생성·홈 카드 삽입·위 두 스크립트 호출까지 자동 처리됩니다(`scripts/README.md` 참고). `--category`에 `dialogue`를 주면 홈 카드가 `data-category="dialogue"`로 들어가 `대화형` 필터 칩에 잡힙니다.

## 검색 노출 (robots.txt · sitemap.xml)

- `robots.txt`: 모든 크롤러 허용, `Sitemap: https://scalper86.github.io/sitemap.xml` 안내.
- `sitemap.xml`: 홈(`/`, `changefreq=daily`, `priority=1.0`) + 모든 `posts/*/index.html`(`priority=0.8`).
  `lastmod`는 홈이 스크립트 실행일, 글은 폴더명 앞 `YYYY-MM-DD` 날짜입니다.
- 글을 추가·삭제한 뒤에는 반드시 `python3 scripts/update_sitemap.py` 를 실행하고 함께 커밋하세요.
- Google Search Console에 `https://scalper86.github.io/` 속성을 등록하면 이 sitemap을 제출할 수 있습니다.

## RSS 피드 · 이전/다음 글 · 하단 안내 박스 (`feed.xml` · `build_nav_and_feed.py`)

- `index.html`의 `.post-card` 순서(최신 글 먼저)를 기준으로 `build_nav_and_feed.py`가
  모든 `posts/*/index.html` 하단에 이전 글 / 다음 글 이동 바(제목·날짜)와 `↑ 맨 위로` 버튼을
  멱등하게 삽입·갱신하고, `feed.xml`(RSS 2.0, UTF-8, 절대 URL, 최근 글 순)을 다시 씁니다.
- 모든 글 하단(`post-nav` 바로 위)에 **공통 안내 박스**도 같은 스크립트가
  `<!-- post-cta:start --> ... <!-- post-cta:end -->` 블록으로 멱등하게 삽입·갱신합니다.
  내용은 짧은 한 줄 안내 + `X(@DevScalper) 팔로우 · DM`(https://x.com/DevScalper) +
  `RSS 구독`(`../../feed.xml`) 버튼 두 개이며, 스타일은 `assets/style.css`의 `.post-cta-box`입니다.
  `publish_post.py`도 새 글 템플릿에 같은 블록을 직접 넣습니다.
- 이전 글 = 더 예전에 쓴 글(목록에서 아래 카드), 다음 글 = 더 나중에 쓴 글(목록에서 위 카드).
- 홈 `<head>`에 `<link rel="alternate" type="application/rss+xml" ... href="https://scalper86.github.io/feed.xml">`가 있고,
  상단 nav와 푸터에 `RSS` 링크가 있습니다.
- 글을 추가·삭제·교체한 뒤에는 `python3 scripts/build_nav_and_feed.py` 를 실행해 함께 커밋하세요.
  (`publish_post.py`로 발행하면 자동 호출됩니다.)

## 로컬 확인

이 저장소는 빌드가 없는 정적 HTML입니다. 루트에서 `python3 -m http.server 8000` 후 `http://localhost:8000/`을 열면 됩니다.
