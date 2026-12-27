# 소형주 저평가 레이더 (GitHub Pages)

`docs/` 폴더가 사이트이고, 이 `site/` 폴더가 사이트를 만드는 코드와 데이터다.
주소: https://garius0849.github.io/korea-stock-mcp/

## 매일 갱신 순서

1. `rank_undervalued`(Korea-econ-mcp)를 `min_market_cap_eok=0, max_market_cap_eok=500, top_n=30`으로 호출하고, 받은 JSON 전체를 그대로 `site/data/rank.json`에 저장한다.
2. `rank_undervalued`를 `min_market_cap_eok=0, top_n=100`으로 한 번 더 호출하고(시가총액 제한 없음), JSON 전체를 그대로 `site/data/universe.json`에 저장한다. 두 파일 모두 키 이름(`조회시각`, `재무기준`, `결과` 등)을 바꾸지 않는다.
3. `python3 site/build.py`를 실행한다.
   - `MISSING_FIN: 이름(코드), ...`이 나오면 그 종목마다 `get_profitability`(Company-analysis MCP)를 종목명으로 호출하고, 결과 JSON을 임시 파일에 저장한 뒤
     `python3 site/add_fin.py <코드> <임시파일> "<rank.json의 재무기준>"`을 실행한다. 그다음 3번을 다시 실행한다.
4. `docs/`와 `site/data/`의 변경을 main에 커밋하고 푸시한다.

## 파일

- `build.py`: rank.json과 fin.json으로 docs/ 전체(홈, 종목 상세, 시장 비교, 기준·용어, sitemap.xml)를 다시 만든다.
- `data/rank.json`: 시가총액 500억 미만 순위 원본(사이트 순위표·상세 페이지).
- `data/universe.json`: 시가총액 제한 없는 상위 100곳 원본(시장 비교 페이지).
- `data/fin.json`: 종목코드별 3년 재무 캐시. `y` 행 = [연도, 매출액, 영업이익, 지배주주순이익(없으면 당기순이익), 영업현금흐름, FCF, 영업이익률%, 부채비율%]. `n`은 점검할 점 문장.
- `data/verify.json`(선택): `{"google": "...", "naver": "..."}` 검색엔진 소유 확인 코드. 홈 페이지 head에 들어간다.
- `style.css`: 사이트 스타일. build.py가 docs/assets/로 복사한다. 색은 맨 위 `:root`(밝은 화면)와 바로 아래(어두운 화면)에서만 바꾸고, 버튼은 `.btn`(초록)·`.btn.ghost`(회색)·`.seg`·`.chips` 네 가지만 쓴다. 글꼴은 Wanted Sans(jsDelivr).
- 메뉴: 왼쪽 위 세 줄 버튼을 누르면 왼쪽에서 나온다. 항목은 build.py의 `MENU`, 여닫기는 app.js, 모양은 style.css의 '메뉴 서랍'.
- `app.js`: 메뉴 여닫기, 화면에 들어올 때 그래프 움직임·숫자 카운트업. build.py가 docs/assets/로 복사한다.
- `icons/`: 아이폰 홈 화면 아이콘(180·192·512 PNG). build.py가 docs/ 맨 위로 복사하고 `docs/manifest.webmanifest`도 만든다.

## 종목 찾기 페이지 (finder.html)

- 화면: `site/finder.js`(build.py가 docs/assets/로 복사), 페이지 틀은 build.py의 `finder()`.
- 데이터: 저장소 루트의 `web_api.py`(Render 별도 서비스)를 실시간으로 부른다. 주소는 build.py의 `API_BASE`.
- web_api.py는 servser.py·company_server.py의 MCP 도구 함수를 그대로 불러 JSON으로 내보낸다.
  Render 설정: Start Command `python web_api.py`, 환경변수 `DART_API_KEY`(필수), `ALLOW_ORIGIN=https://garius0849.github.io`(선택).
- 업종: 저장소 루트의 `industry.py`가 DART 기업개황의 표준산업분류(induty_code)를 `data/industry.json`에 모은다.
  GitHub Actions `업종 자료 갱신`(.github/workflows/industry.yml)이 매일 오전 6시 30분에 돌고(새 상장사 + 전체의 1/7), 손으로 실행하면 전부 다시 읽는다.
  web_api.py는 이 파일을 GitHub에서 6시간마다 다시 읽어 `/api/screen`의 `ind`(업종 이름) 필터와 결과의 `ind`에 쓴다. 업종 이름 묶음은 `industry.py`의 `RULES`.

## 종목 리뷰 페이지 (review.html)

- 화면: `site/review.js`(build.py가 docs/assets/로 복사), 페이지 틀은 build.py의 `review()`.
- 회사 이름(일부)이나 종목코드 6자리를 넣으면 web_api.py를 불러 한 화면에 정리한다: 한 줄 요약, 주가·PER·PBR·POR, 회사 개요, 6년 재무 추세, 전환사채·유상증자·희석, 대주주 지분, 상장 위험·회계 이상 신호·1년 주가, 최근 120일 주요 공시.
- 쓰는 주소: 기존 `summary`·`trend`·`capital`·`holders`·`anomaly`·`pstats`에 새 주소 두 개 `/api/search?q=`(상장사 전체 이름 찾기)와 `/api/stock/{code}/profile`(DART 기업개황·상장 유지 기준·관리종목 지정 위험).
- 새 주소가 Render에 아직 없으면: 이름 찾기는 `/api/screen?q=`(흑자 회사만)로 대신하고, 회사 개요·상장 위험 칸은 "서버 업데이트 뒤에 보여요"라고 띄운다.

## 내 종목: 회원·관심 종목·알림 (member.html)

- 화면: `site/member.js`(모든 화면에 실림. 종목 화면의 `data-star` 자리에 '관심 종목 담기' 버튼도 만든다), 알림 받기: `site/sw.js`(사이트 맨 위 `docs/sw.js`로 복사).
- 서버: 저장소 루트의 `members.py`를 `web_api.py`가 불러 주소를 붙인다. 주소 목록은 `members.py` 맨 위에 있다.
- 가입하면 16자리 회원 코드를 주고, 다른 기기에서는 그 코드로 로그인한다(패스키 창 없이 버튼 한 번으로 시작하려고 이 방식을 쓴다). 이름·이메일·비밀번호를 받지 않고, 탈퇴하면 그 회원의 자료를 모두 지운다.
- 저장소는 Postgres(Neon 무료). Render `korea-stock-web-api`에 환경변수 `DATABASE_URL`을 넣으면 켜지고, 표는 서버가 알아서 만든다. 없으면 '준비하고 있어요'만 보인다.
  이 주소는 비밀번호와 같으니 저장소(GitHub)에 적지 않는다.
- 알림: GitHub Actions `관심 종목 알림 확인`(.github/workflows/alerts.yml)이 평일 오전 7시~저녁 8시에 30분마다 `/api/alerts/run`을 부른다.
  서버는 DART 전체 공시 목록에서 관심 종목 것만 골라 보내고, CB 공시면 `get_cb_status`로 전환가·남은 금액이 얼마나 달라졌는지 함께 적는다.
  한 번 못 돌면 다음번에 빠진 날짜부터(최대 7일) 다시 본다.
- 시험: `TEST_DATABASE_URL=<시험용 빈 Postgres> python -m unittest tests.test_members -v`
