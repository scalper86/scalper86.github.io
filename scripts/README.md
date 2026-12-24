# 블로그 발행 스크립트 (`publish_post.py`)

`posts/<slug>/index.html` 생성, 카드 이미지 복사(`posts/<slug>/assets/`), 홈 `index.html`
최상단 카드 삽입, `scripts/update_sitemap.py` · `scripts/build_nav_and_feed.py` 호출을 한 번에 처리한다.
발행 규칙은 `workflows/post-guide.md` 7절(블로그 발행)을 따른다.

- 오디오 없음 · AI 면책 문구 없음 · 검토 메모/내부 작업 문구 없음 → 금지 문구 lint로 차단
- `og:image` 절대 URL (`https://scalper86.github.io/posts/<slug>/assets/<표지>`)
- 표지 → 소제목 → 카드 → 본문 교차 배치(cards) / 캐릭터 말풍선·장표(dialogue) 모두 지원
- 탭 확대 + 좌우 스와이프·키보드 이동 라이트박스 자동 생성
- 스크립트는 **커밋·푸시를 하지 않는다**. 검증 후 직접 커밋한다.

## 빠른 시작 (일반 카드 교차 배치 글)

```bash
cd github-blog

# 1) 먼저 dry-run: 저장소를 건드리지 않고 미리보기 + 검증
python3 scripts/publish_post.py --dry-run \
  --slug 2026-12-20-lunch --category insight --date 2026-12-20 \
  --title "[2026.12.20] 점심 AI 인사이트 — 헤드라인 — 부제" \
  --short-title "[2026.12.20] 점심 AI 인사이트 — 헤드라인" \
  --summary "홈 카드에 들어갈 요약 (한두 문장)" \
  --description "meta description" \
  --og-description "og:description" \
  --twitter-description "twitter:description" \
  --eyebrow "점심 인사이트" --kicker "인사이트 4단" \
  --tags "#인사이트,#AI개발" \
  --cover-alt "표지 이미지 alt" \
  --home-thumb-pos "50% 30%" \
  --home-thumb-alt "홈 썸네일 alt" \
  --cards-dir ../downloads/my-cards \
  --body-md ../downloads/my-body.md \
  --article-end "내일 아침에도 개발자·빌더에게 실제로 영향 있는 이슈만 골라 정리해서 올리겠습니다."

# 2) 검증 통과 후 실제 반영 (같은 명령에서 --dry-run 만 뺀다)
python3 scripts/publish_post.py ... --cards-dir ... --body-md ...
```

dry-run 기본 출력: `/tmp/publish_post_preview/<slug>/` (원하면 `--out-dir` 로 변경)
→ `index.html`, `assets/`, `home-index.html`(홈 카드 삽입 결과), `sitemap.xml`(미리보기).

실제 실행 시 결과: `posts/<slug>/index.html` + `assets/` 생성, 홈 `index.html` 최상단에
`.post-card` 삽입, `sitemap.xml` 갱신, 그 다음 `build_nav_and_feed.py`가 모든 글(새 글 + 직전 글)의
이전/다음 글 링크와 `feed.xml`을 최신 상태로 갱신한다. 같은 slug 가 이미 있으면 기본 거부(`--force` 로 덮어쓰기/교체).

## 주요 옵션

| 옵션 | 설명 |
|---|---|
| `--slug YYYY-MM-DD-<slot>` | 필수. 예: `2026-12-20-lunch` (slot: morning/lunch/afternoon/evening 등) |
| `--category ai\|dialogue\|insight\|oss` | 필수. 홈 카드 `data-category` (`dialogue` = 대화형 시리즈 → `대화형` 필터 칩) |
| `--spec FILE` | JSON 스펙(메타 + 섹션·카드·본문 + 출처). CLI 옵션이 스펙보다 우선 |
| `--body-md FILE` | 마크다운 본문. `--spec` 없이 메타는 CLI 로 지정 |
| `--title` / `--short-title` | h1 제목 / `<title>`·`og:title` (짧은 제목, 기본=title) |
| `--summary` / `--description` | 홈 카드·description. 따로 안 주면 description=summary |
| `--og-description` / `--twitter-description` | 미리보기 문구 (기본: description) |
| `--eyebrow` / `--kicker` / `--read-time` | 포스트 메타 줄. 예: `점심 인사이트` / `인사이트 4단` / `읽는 데 약 13분` |
| `--tags "#a,#b"` | 태그(쉼표 구분, `#` 자동 보완) |
| `--date` / `--time` | 기본 date=slug 앞 날짜, time=슬롯별(08:00/13:30/16:30/20:00) |
| `--cards-dir DIR` | 카드·표지 폴더(하위 이미지까지) → `posts/<slug>/assets/` 로 복사 |
| `--cover FILE` | 표지 파일명(기본 자동: `01_cover.png` → `cover.png` → `poster.png` → 첫 이미지) |
| `--cover-alt` / `--cover-width` / `--cover-height` | 표지 alt·크기(기본은 PNG/JPEG 헤더에서 자동 판독) |
| `--home-meta` / `--home-title` / `--home-summary` | 홈 카드 문구 직접 지정(기본은 자동 유도) |
| `--home-thumb-pos` / `--home-thumb-alt` | 홈 썸네일 `object-position`·alt (기본 `50% 30%`, 대화형은 `50% 45%`) |
| `--mode auto\|cards\|dialogue` | 기본 auto (대화 줄·장표가 있으면 dialogue) |
| `--article-end` | 본문 마지막 한 줄 (기본 `읽어 주셔서 고맙습니다.`) |
| `--sources-heading` | 출처 제목 (기본: cards `출처`, dialogue `참고한 현장 기록`) |
| `--css FILE` | 추가 CSS (스펙 `extra_css` 와 합쳐짐) |
| `--dry-run` / `--out-dir DIR` | 저장소 미변경 미리보기 생성·검증 |
| `--force` | 같은 slug 덮어쓰기 + 홈 카드를 맨 위로 교체 |
| `--no-sitemap` / `--no-nav-feed` / `--no-lint` | sitemap 호출 / 이전·다음 글·feed.xml 갱신 / 금지 문구 lint 생략 |
| `--print-summary` | 성공 요약 JSON 출력 |

종료 코드: `0` 성공, `2` 입력 오류, `3` 중복 slug, `4` 검증 실패(금지 문구·이미지/링크 누락·라이트박스 불일치 등), `5/6` 저장·sitemap·내비/피드 실패(롤백).

## `--body-md` 마크다운 규칙

기존 초안 마크다운(`downloads/*-draft-*.md`)을 거의 그대로 쓸 수 있게 맞춰 두었다.

- `## 본문 (게시용)` 줄이 있으면 그 아래부터만 발행한다. `## ↓ 여기부터는 발행 본문이 아닙니다` 이후는 잘라 낸다.
- 제목의 소개 메타 줄(`2026.12.19 (토) · 점심 AI 인사이트`)은 자동으로 건너뛴다.
- `# 제목` 은 무시(제목은 `--title`/`--short-title`).
- `## 1. 소제목` → `<h2 class="section">` ① 번호 + **카드 자동 배치**(`--cards-dir` 의 표지 제외 카드를 파일명 순으로 1절부터 하나씩 소제목 바로 아래에 삽입).
  `## 소제목` → 번호 없는 h2. `## 출처` / `## 참고한 현장 기록` → 출처 블록(문서 끝).
- `### 소제목` → `h3.sub` (앞에 ①②③ 이 있으면 번호 span 분리). `**굵은 한 줄**` 도 `h3.sub`.
- `> **[실무 체크포인트]** 본문` → `.callout`. `> [!TIP] 제목` → 선택 강조 콜아웃.
- `> 인용문` → `blockquote.quote`.
- 파이프 표 → `.tbl` 표. `- 항목` → `ul.plain`, `1. 항목` → `ol.steps`.
- `**원문:** [제목](https://...)` → `<p class="src-line">`.
- `**출처**` 한 줄 + 다음 줄부터 `- 이름 (날짜): URL` 또는 `- 이름 — URL` → 섹션별 출처 목록(본문 계속).
- 카드를 직접 지정: 한 줄로 `<!-- card: 02_issue1.png | alt 텍스트 | 캡션 -->` 또는 `![alt 텍스트](02_issue1.png)`. 명시 카드가 하나라도 있으면 자동 배치를 끈다.
- 카드 alt 를 지정하고 싶으면 `--cards-dir` 안에 `cards.json`(선택)을 둔다 → 아래 "cards.json" 참고.

### 대화형(dialogue) 마크다운 규칙

`**후배군**: ...` 같은 줄이 있으면 자동으로 dialogue 모드가 된다.

- 화자: `후배군`(sinip, 민트·왼쪽) · `선배군`(seonbae, 앰버·오른쪽) · `기획군`(gihoek, 앰버·왼쪽) · `개발팀`(devteam, 그레이·오른쪽). 아바타는 `../../assets/characters/*.png`.
- 같은 화자의 연속 대화(빈 줄로 나뉜 것 포함)는 하나의 `.dialog` 묶음이 된다.
- 첫 문단(또는 `*...*` 한 줄) → 장면 지문 `.narration`.
- `### 1부. 제목` / `### 마무리. 제목` → h2 파트 제목, `#### ① 제목` → `h3.step` (①②③ 자동).
- 장표:

  ```markdown
  > **📌 장표 1 · 오늘 볼 것**
  > **1부 · 소스 역추적 5단계**
  > ① 화면 URL·배치로 진입점 찾기
  > ② 상태코드는 어디서 생기고 바뀌나
  > **2부 · 현업 소통 4가지**
  > 사건 1건으로 묻기 · 현업 용어로 통역
  ```

  그룹 라벨(`**...**`), 번호 항목(①…), 체크 항목(`□ ...`), 그룹 라벨 없는 장표의 마지막 일반 줄은 `.slide-note`(또는 `> ※ ...` 로 명시).
- 예시 박스: 첫 줄이 `**... 예시 ...**` 인 인용 블록 → `.example`. 끝의 `(괄호)` 는 `.example-note`, 본문이 `1. 2. 3.` 이면 `ol.example-steps`.
- 출처: `## 참고한 현장 기록 (본문 끝 출처)` → `h2.sources-head` + `ul.sources`, 이후 나오는 X 훅 후보 등은 발행하지 않는다.

## `--spec` JSON

`examples/cards-spec.example.json`, `examples/dialogue-spec.example.json` 참고.

```json
{
  "slug": "2026-12-20-lunch", "category": "insight", "date": "2026-12-20", "time": "13:30",
  "title": "본문 h1", "short_title": "[2026.12.20] 점심 AI 인사이트 — 헤드라인",
  "summary": "홈 카드 요약", "description": "meta description", "og_description": "og:description",
  "twitter_description": "twitter:description",
  "eyebrow": "점심 인사이트", "kicker": "인사이트 4단", "read_time": "읽는 데 약 9분",
  "tags": ["#인사이트", "#AI개발"],
  "cover": {"file": "01_cover.png", "alt": "표지 alt", "gallery_alt": "표지 — …", "width": 1080, "height": 1350, "thumb_pos": "50% 30%", "thumb_alt": "홈 썸네일 alt"},
  "home": {"meta": "2026.12.20 (일) · 점심 인사이트 · 인사이트 4단", "title": "홈 카드 제목", "summary": "홈 카드 요약", "thumb_pos": "50% 30%", "thumb_alt": "홈 썸네일 alt"},
  "lead_md": "첫 문단 마크다운",
  "sections": [
    {"num": "①", "title": "절 제목", "id": "section-1",
     "card": {"file": "02_point1.png", "alt": "1절 카드 alt", "caption": "탭하면 크게 볼 수 있어요"},
     "md": "본문 마크다운(### 소제목, 표, 인용, 콜아웃, 목록 모두 가능)"},
    {"heading": {"num": "1부", "title": "파트 제목", "id": "part-1"},
     "blocks": [{"type": "step", "no": "①", "title": "…"}, {"type": "dialog", "lines": [{"who": "후배군", "text": "…"}]}]}
  ],
  "sources": [{"name": "출처 이름", "url": "https://…", "label": "표시 라벨(선택)"}],
  "sources_heading": "출처", "article_end": "읽어 주셔서 고맙습니다.", "extra_css": "…"
}
```

- `sections[]`: `num`·`title`·`id`(h2), `card`(파일·alt·caption), `md`/`body_md`(마크다운 본문), `blocks`(블록 배열). `heading` 객체로 묶어도 됨.
- `lead_md` / `lead_blocks` / `lead` → 첫 섹션 앞 내용. `blocks` 만 최상위에 두면 섹션 없이 순서대로 렌더.
- 카드가 명시돼 있지 않고 `auto_cards` 가 `true`(기본)면 섹션마다 `--cards-dir` 카드를 순서대로 배치. `"auto_cards": false` 로 끔.
- 블록 `type`:
  - `p` / `paragraph`: `{text}`
  - `md`: `{text}` (마크다운 일괄 파싱)
  - `h2`: `{num, title, id}` / `h3`·`sub`: `{title}` / `step`: `{no, title, id}`
  - `card`·`figure`: `{file, alt, caption, width, height}`
  - `dialog`·`dialogue`: `{lines: [{who, text}]}` (who: 후배군/선배군/기획군/개발팀 또는 sinip/seonbae/gihoek/devteam)
  - `narration`: `{text}` / `callout`: `{title, text, class}` / `quote`: `{text, who}` / `table`: `{head, rows, class}` / `sources`: `{items}`
  - `slide`: `{tag, title, groups: [{label, list_type: "num"|"chk"|"plain", items: [...] }], note}` (items 는 문자열 또는 `{type, mk, text}`)
  - `example`: `{title, note, paragraphs: [...], steps: [...], ordered: true}`
  - `series_next`: `{label, text}` / `html`: `{html}`(원문 그대로)
- `sources` 의 `name` 에는 마크다운 강조(`*제목*`)가 먹는다. `<em>` 같은 원시 HTML 은 이스케이프된다.

### `cards.json` (선택, `--cards-dir` 안)

파일명 키로 alt·표지 메타를 미리 적어 두면 자동 배치 카드에도 바로 적용된다.

```json
{
  "01_cover.png": {"alt": "표지 alt", "gallery_alt": "표지 — …", "thumb_alt": "홈 썸네일 alt", "thumb_pos": "50% 45%", "width": 1344, "height": 756},
  "02_issue1.png": {"alt": "이슈 1 카드 alt"},
  "03_issue2.png": {"alt": "이슈 2 카드 alt", "caption": "탭하면 크게 볼 수 있어요"}
}
```

값을 문자열로 주면 alt 하나로 취급한다. `{"cover": {...}, "cards": {"파일명": {...}}}` 형식도 지원.

## 검증 항목 (실패 시 종료 코드 4, 저장 전 차단)

- HTML 태그 균형(`HTMLParser`) · `id` 중복 · 필수 라이트박스 요소/스크립트
- `<title>`, `<h1>`, `meta description`, `canonical`, `og:*`(type/url/title/description/image 절대 URL/width/height), `twitter:*`
- 모든 로컬 `<img src>`·`<a href>` 대상 파일 존재(표지·카드 포함) · alt 누락 경고
- `data-gallery` 인덱스와 라이트박스 `imgs` 배열 일치(표지=0), 멀티 이미지일 때 prev/next/키보드/스와이프 존재
- 홈 카드: 정확히 1개, `.posts` 의 최상단, `data-category` 일치, 썸네일 경로·제목·요약·태그
- 금지 문구 lint: `<audio>`·`.mp3`·`검토 메모`·`[검토`·`초안을 먼저 보여`·`발행 전에 보여`·AI 면책/작성 고지 등
- 실제 반영 후: 디스크 파일 재검증 + `sitemap.xml` 에 `/posts/<slug>/` 포함 확인
- 하단 공통 안내 박스: `<!-- post-cta:start --> ... <!-- post-cta:end -->` 블록과
  X(`https://x.com/DevScalper`) · RSS(`../../feed.xml`) 링크 존재 확인
- 실제 반영 후(연동): 새 글 하단에 `<!-- post-nav:start -->` 이전/다음 글 내비게이션 존재,
  `feed.xml` 에 새 글 URL 포함 확인. 실패하면 저장 전 스냅샷(모든 포스트 index·feed·sitemap)으로 롤백한다.

## 이전/다음 글 내비게이션 & RSS 피드 (`build_nav_and_feed.py`)

`publish_post.py`가 실제 발행 완료 시 `update_sitemap.py`와 함께 자동 호출한다. 단독 실행도 가능:

```bash
python3 scripts/build_nav_and_feed.py            # 모든 글 내비게이션·안내 박스·맨 위로 버튼 + feed.xml 갱신
python3 scripts/build_nav_and_feed.py --check    # 최신 상태가 아니면 종료코드 1
python3 scripts/build_nav_and_feed.py --dry-run  # 변경 요약만 출력
```

- 기준은 홈 `index.html`의 `.post-card` 순서(최신 글 먼저)다. 목록에 없는 `posts/*/index.html`은 경고를 내고 건너뛴다.
- 각 글 하단(`</main>` 앞 `.wrap` 안)에 `<!-- post-nav:start --> ... <!-- post-nav:end -->` 블록으로
  이전 글(더 예전 글, 왼쪽) · 다음 글(더 나중 글, 오른쪽) 카드(제목·날짜)와 `↑ 맨 위로` 버튼을 멱등하게 삽입·갱신한다.
  스타일은 `assets/style.css`의 `.post-nav` · `.to-top`을 쓴다.
- 같은 위치의 `post-nav` 바로 위에 **공통 안내 박스**를 `<!-- post-cta:start --> ... <!-- post-cta:end -->`
  블록으로 멱등하게 삽입·갱신한다. 내용은 한 줄 안내 + `X(@DevScalper) 팔로우 · DM`
  (`https://x.com/DevScalper`) · `RSS 구독`(`../../feed.xml`) 버튼이며, 스타일은 `assets/style.css`의
  `.post-cta-box`다. 블록 내용은 이 스크립트의 `build_cta_block()`이 정하고 `publish_post.py`도 같은 함수를
  새 글 템플릿에 직접 넣는다.
- `feed.xml`: RSS 2.0 · UTF-8 · 절대 URL(`https://scalper86.github.io/posts/<slug>/`) · 최근 글 순.
  제목·날짜는 홈 카드, 설명은 글의 `meta description`, 발행 시각은 `article:published_time`을 쓴다.
  `lastBuildDate`는 최신 글 시각으로 고정해 몇 번을 돌려도 같은 파일이 나온다.

## 발행 글 인덱스 (`data/post-index.json` · `build_post_index.py`)

- `python3 scripts/build_post_index.py --write` 로 `posts/*/index.html` 전체를 훑어
  `data/post-index.json`(`slug, date, time, category, title, tags, url, source_urls`)을 만든다.
- `publish_post.py` 는 **실제 발행 성공 직후**(`--dry-run` 제외) `upsert_entry()` 로 그 글 항목을 인덱스에 자동 누적한다
  (같은 slug 는 교체, 날짜·시각 내림차순 정렬). 실패 시 다른 발행 산출물과 함께 롤백한다.
- `--check` 는 인덱스가 `posts/` 와 최신 상태인지 확인한다(다르면 종료코드 1).

## 발행 전 0토큰 검증 (`check_post.py` · `.vale.ini` · `lychee.toml`)

| 도구 | 역할 | 설정 |
|---|---|---|
| `vale` v3.33.1 | 문체·AI 티 린트 (금지 과장어·검토 메모·AI 면책·이중 피동·상투 도입·번역투·메타 날짜 중복) | `.vale.ini`, `styles/BlogKo/*.yml` |
| `lychee` v0.24.2 | 글 본문 외부 출처 링크 깨짐 점검(403/429 봇 차단 예외) | `lychee.toml` |
| `check_post.py` | 위 둘을 한 번에 실행하는 러너 | — |

```bash
cd github-blog
python3 scripts/check_post.py 2026-12-24-lunch   # slug 하나
python3 scripts/check_post.py --all              # 전체 글
python3 scripts/check_post.py --changed          # HEAD~1..HEAD 에서 바뀐 글
python3 scripts/check_post.py --style            # 문체만
python3 scripts/check_post.py --links            # 링크만
```

종료코드: `0` 통과(경고만 있으면 통과), `1` 실패(Vale error 또는 깨진 링크), `2` 입력 오류, `3` 도구 없음.
Vale 규칙 수준: `error` = post-guide.md 금지 목록(과장어·검토 메모·AI 면책·이중 피동), `warning` = 상투 도입·번역투·메타 날짜 중복.

- 도구는 GitHub 공개 릴리즈 바이너리를 `~/.local/bin` 에 설치해 쓴다(`vale`, `lychee`).
- CI 워크플로(`.github/workflows/post-checks.yml`)는 `posts/**/index.html`·린트 설정이 바뀔 때만 돌고 git diff 로 바뀐 글만 검사한다.
  현재 GitHub 연결(Pickle 앱)에 Workflows 권한이 없어 이 파일만 `.gitignore` 로 빼 두었고, 사본은 `workflows/github-post-checks/post-checks.yml` 에 있다.

## 테스트 후 원복 예시

스크립트 자체는 rollback 옵션을 CLI 로 제공하지 않지만(검증 실패·저장 실패 시 자동 롤백),
수동 테스트 뒤에는 아래처럼 원복한다.

```bash
cp /tmp/index.backup.html github-blog/index.html
cp /tmp/sitemap.backup.xml github-blog/sitemap.xml
rm -rf github-blog/posts/<테스트-slug>
git -C github-blog status --porcelain
```
