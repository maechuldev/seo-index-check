# seo-index-check

사이트 주소 하나를 넘기면 검색엔진 크롤러가 읽는 순서(주소 → robots.txt → 사이트맵 → 개별 페이지)대로 실제로 요청해 색인 설정의 빈틈을 찾습니다. 파이썬 스크립트 하나이고, Claude Skill로 넣어 쓸 수도 있습니다.

## 확인하는 것

- www와 https 주소 통일, 리다이렉트
- robots.txt와 사이트맵 (수정일이 전부 오늘 날짜인지 포함)
- canonical, noindex, title과 meta description 중복, H1
- hreflang, html lang 속성, 구조화 데이터

## 바로 돌리기

```bash
git clone https://github.com/maechuldev/seo-index-check
python3 seo-index-check/scripts/check_site.py https://example.com --sample 12 --out report.json
```

파이썬 3.9 이상이면 되고 따로 설치할 것은 없습니다. 공개 페이지만 읽고 요청은 80회를 넘지 않습니다.

화면에는 요약이 나오고, 전체 결과는 `report.json`에 남습니다.

```text
대표 주소 https://maechul.dev | 사이트맵 주소 1개 | 본 페이지 1개 | 요청 11회
찾은 것: 낮음 1, 참고 2
 [낮음] 리다이렉트를 2번 거친다. 한 번에 가게 한다 (http://www.maechul.dev/) → 개발자, 4장
 [참고] 네이버 검색 로봇(Yeti) 규칙이 따로 없다. 공통 규칙으로 충분한지 확인한다 (https://maechul.dev/robots.txt) → 직접, 4장
 [참고] AI 크롤러 규칙이 따로 없다. 검색 허용과 학습용 수집 허용을 나눌지 정한다 (https://maechul.dev/robots.txt) → 직접, 8장
```

줄마다 급한 정도(높음, 중간, 낮음, 참고), 문제가 난 주소, 누가 고칠 일인지(직접, 개발자)가 붙습니다. 항목별 뜻과 고치는 법은 [references/findings.md](references/findings.md)에 있습니다.

## Claude Skill로 쓰기

Claude Code에서는 스킬 폴더에 그대로 받으면 됩니다.

```bash
git clone https://github.com/maechuldev/seo-index-check ~/.claude/skills/seo-index-check
```

그다음 "example.com 색인 점검해 줘"라고 하면 스크립트를 돌리고 보고서를 씁니다.

- 여러 페이지에 같은 문제가 나오면 "페이지 템플릿에 canonical이 빠졌다"처럼 한 줄로 묶습니다.
- 직접 할 일과 개발자에게 넘길 일로 나눕니다.
- canonical이 자기 주소와 다르거나 noindex가 걸린 경우처럼 의도일 수 있는 항목은 단정하지 않고 확인이 필요하다고만 적습니다.

Claude 앱처럼 바깥 사이트 접속이 막힌 환경에서는 터미널에서 스크립트를 돌린 뒤 `report.json`을 올리고 "이 결과로 색인 점검 보고서를 써 줘"라고 하면 됩니다.

## 보지 못하는 것

- 실제로 색인됐는지는 알 수 없습니다. Google Search Console과 네이버 서치어드바이저에서만 확인됩니다.
- 사이트맵에서 뽑은 표본만 봅니다. 주소가 1,000개여도 기본은 12개입니다.
- 로그인이 필요한 화면은 읽지 않습니다.

## 만든 사람

매출 보는 개발자. 결과에 붙는 "4장", "8장"은 전자책 「순위 말고 매출」의 장 번호입니다. 책이 없어도 점검과 보고서는 그대로 쓸 수 있습니다. https://maechul.dev

MIT License
