# 저평가 주식찾기 (GitHub Pages)

`docs/` 폴더가 사이트이고, 이 `site/` 폴더가 사이트를 만드는 코드와 데이터다.
주소: https://garius0849.github.io/korea-stock-mcp/

## 매일 갱신: 저절로 된다

GitHub Actions `순위 갱신`(.github/workflows/rank.yml)이 평일 오후 3시 50분과 저녁 8시 30분에 돈다. 손으로 `rank.json`이나 `universe.json`을 만들 필요가 없고, 만들어도 사이트는 읽지 않는다.
지금 바로 돌리려면 GitHub의 Actions 탭 → 순위 갱신 → Run workflow.

1. `python fundamentals.py collect`: 지난번 뒤로 보고서를 낸 회사만 DART 다중회사 주요계정으로 다시 읽어 최근 1년 실적을 `data/fin_ttm.json`에 둔다.
   한꺼번에 많이 읽으면 DART가 응답을 붙잡아 느려지므로 모두 다시 읽기(`--all`)는 꼭 필요할 때만 한다.
   최근 1년 = 지난 사업보고서 1년치 − 작년 같은 기간 누적 + 올해 누적. 자본·부채는 가장 최근 보고서의 잔액.
2. `python site/update_rank.py status`: KIND 관리종목 목록과 거래소의 관리종목 지정 우려 공지를 `data/status.json`에 둔다.
3. `python site/update_rank.py rank`: 네이버 시세와 1·2번, 남은 CB(`data/cb.json`)로 순위 30곳을 계산해 `site/data/ranking.json`에 둔다.
4. `python site/update_rank.py fin`: 새로 순위에 오른 종목의 3년 실적을 `site/data/fin.json`에 더한다.
5. `python site/update_rates.py`: CB·신주인수권 이론가에 쓰는 국고채 3년, 회사채 BBB- 3년 금리를 한국은행 ECOS에서 받아 `site/data/rates.json`에 둔다.
   GitHub 저장소의 Actions 비밀값 `ECOS_API_KEY`가 있어야 받는다. 없거나 실패하면 지난 금리가 날짜와 함께 그대로 남고, 열흘이 넘으면 화면과 PDF에 안내가 붙는다. 인증키는 2년마다 연장한다.
6. `python site/build.py`: docs/ 를 다시 만든다. 바뀐 것이 있으면 main에 커밋하고 Pages를 부른다.

읽은 회사 수가 갑자기 줄거나 DART가 답하지 않으면 저장하지 않고 멈춘다(지난 순위가 그대로 남는다). 며칠째 멈추면 첫 화면에 안내가 뜬다(app.js의 `.stale`).

### 남은 CB는 따로 모은다

GitHub Actions `CB 자료 모으기`(.github/workflows/cb.yml)가 매일 새벽 5시 10분에 `python site/update_cb.py`를 돌려 `data/cb.json`에 둔다.
조건 검색에 나올 수 있는 회사(영업흑자, 자본 양수)마다 남은 CB가 모두 주식이 되면 주식 수가 몇 배인지 종목 리뷰와 같은 함수로 셈한다.
DART 하루 한도(2만 번)를 종목 리뷰와 나눠 쓰므로 한 번에 6,000번까지만 묻고, 다 모일 때까지 다음 날 이어서 읽는다. 그 뒤에는 새 CB 공시가 나온 회사와 오래된 기록(CB 있음 14일, 없음 60일)만 다시 읽는다.
기록이 없는 회사는 'CB 없음'이 아니라 '확인 안 됨'이다. '많은 회사'의 기준(10%)은 `fundamentals.py`의 `CB_LINE` 한 곳에 있다.

조건 검색·종목 리뷰(web_api.py)도 `data/`의 자료를 GitHub에서 3시간마다 읽으므로 화면끼리 숫자와 신호가 같다. 신호의 기준은 `fundamentals.py`의 `flags()` 한 곳에 있다.
시험: `python -m unittest tests.test_fundamentals tests.test_web_rank -v`

## 파일

- `build.py`: ranking.json과 fin.json으로 docs/ 전체(홈, 종목 상세, 기준·용어, sitemap.xml)를 다시 만든다.
- `data/ranking.json`: 순위 30곳(`결과`), 나머지 후보 코드(`다음`). `site/update_rank.py`가 만든다.
- `data/fin.json`: 종목코드별 3년 재무 캐시. `y` 행 = [연도, 매출액, 영업이익, 지배주주순이익(없으면 당기순이익), 영업현금흐름, FCF, 영업이익률%, 부채비율%]. `n`은 점검할 점 문장.
- `data/rates.json`: 이론가에 쓰는 금리와 그 날짜.
- `data/verify.json`(선택): `{"google": "...", "naver": "..."}` 검색엔진 소유 확인 코드. 홈 페이지 head에 들어간다.
- `style.css`: 사이트 스타일. build.py가 docs/assets/로 복사한다. 색은 맨 위 `:root`(밝은 화면)와 바로 아래(어두운 화면)에서만 바꾸고, 버튼은 `.btn`(초록)·`.btn.ghost`(회색)·`.seg`·`.chips` 네 가지만 쓴다. 글꼴은 Wanted Sans(jsDelivr).
- 메뉴: 왼쪽 위 세 줄 버튼을 누르면 왼쪽에서 나온다. 항목은 build.py의 `MENU`, 여닫기는 app.js, 모양은 style.css의 '메뉴 서랍'.
- `app.js`: 메뉴 여닫기, 화면에 들어올 때 그래프 움직임·숫자 카운트업. build.py가 docs/assets/로 복사한다.
- `icons/`: 아이폰 홈 화면 아이콘(180·192·512 PNG). build.py가 docs/ 맨 위로 복사하고 `docs/manifest.webmanifest`도 만든다.

## 조건 검색 화면 (finder.html)

- 화면: `site/finder.js`(build.py가 docs/assets/로 복사), 페이지 틀은 build.py의 `finder()`.
- 데이터: 저장소 루트의 `web_api.py`(Render 별도 서비스)를 실시간으로 부른다. web_api.py나 members.py를 고치면 Render에서 다시 배포해야 화면에 반영된다. 주소는 build.py의 `API_BASE`.
- web_api.py는 servser.py·company_server.py의 MCP 도구 함수를 그대로 불러 JSON으로 내보낸다.
  Render 설정: Start Command `python web_api.py`, 환경변수 `DART_API_KEY`(필수), `ALLOW_ORIGIN=https://garius0849.github.io`(선택).
- 업종: 저장소 루트의 `industry.py`가 DART 기업개황의 표준산업분류(induty_code)를 `data/industry.json`에 모은다.
  GitHub Actions `업종 자료 갱신`(.github/workflows/industry.yml)이 매일 오전 6시 30분에 돌고(새 상장사 + 전체의 1/7), 손으로 실행하면 전부 다시 읽는다.
  web_api.py는 이 파일을 GitHub에서 6시간마다 다시 읽어 `/api/screen`의 `ind`(업종 이름) 필터와 결과의 `ind`에 쓴다. 업종 이름 묶음은 `industry.py`의 `RULES`.

## 종목 리뷰 페이지 (review.html)

- 화면: `site/review.js`(build.py가 docs/assets/로 복사), 페이지 틀은 build.py의 `review()`.
- 회사 이름(일부)이나 종목코드 6자리를 넣으면 web_api.py를 불러 한 화면에 정리한다: 한 줄 요약, 주가·PER·PBR·POR, 회사 개요, 6년 재무 추세, 전환사채·유상증자·희석, CB·신주인수권 이론가, 대주주 지분, 상장 위험·회계 이상 신호·1년 주가, 최근 120일 주요 공시.
- 쓰는 주소: 기존 `summary`·`trend`·`capital`·`holders`·`anomaly`·`pstats`에 새 주소 두 개 `/api/search?q=`(상장사 전체 이름 찾기)와 `/api/stock/{code}/profile`(DART 기업개황·상장 유지 기준·관리종목 지정 위험).
- 동종 회사 비교(`peers`): 네이버 동일업종 목록에서 DART 업종 앞 2자리가 같은 곳이 3곳 이상이면 그 회사들, 아니면 상장사 전체에서 업종(앞 3자리, 모자라면 2자리)이 같고 시가총액이 가까운 8곳을 고른다(`web_api.py`의 `_pick_peers`).
  숫자는 요약과 같은 최근 1년 실적(`data/fin_ttm.json`)과 지금 시가총액으로 계산하고(`_peer_ttm`), 계산식도 함께 보낸다. 실적 자료에 없는 회사만 예전처럼 사업보고서로 계산한다.
- CB·신주인수권 이론가: `site/cbvalue.js`. `capital` 응답과 주가·변동성(`pstats`)으로 휴대폰에서 블랙숄즈 계산을 한다. 서버는 계산하지 않는다.
  CB 금액은 모두 전환가만큼의 CB(주식 1주로 바뀌는 몫) 기준이고, 신주인수권은 1주를 살 권리 기준이다. 화면과 PDF가 같다.
  주가는 새 주소 `/api/stock/{code}/quote`(네이버 금융의 지금 주가 하나, 서버 15초 캐시)를 따라간다: 장중 30초, 장이 닫혔으면 3분마다, 화면을 보고 있을 때만. 직접 고친 칸은 덮어쓰지 않는다. PDF는 만들기 직전에 한 번 받는다.
  계산만 쓰려면 `KSValue.calc(capital, {price, vol})`를 부르면 되고(PDF 등), 빠진 조건 안내 글은 `KSValue.LIMITS`, `KSValue.SCOPE`에 있다.
  처음에 넣어 두는 국고채·회사채 금리는 `site/data/rates.json`(평일마다 `update_rates.py`가 갱신)을 build.py가 종목 리뷰와 PDF 화면에 함께 넣은 값이다. 이용자가 고친 칸은 건드리지 않는다.
  검증: `node tests/test_cbvalue.js`(교과서 답, 실제 공시의 만기상환율), `python tests/test_cb_bw.py`(공시 읽기).
- 새 주소가 Render에 아직 없으면: 이름 찾기는 `/api/screen?q=`(흑자 회사만)로 대신하고, 회사 개요·상장 위험 칸은 "서버 업데이트 뒤에 보여요"라고 띄운다.

## PDF 리포트 (report.html)

- 회사를 고르면 종목 리뷰와 같은 주소들을 불러 A4 몇 쪽짜리 PDF를 만든다. PDF는 서버가 아니라 휴대폰 안에서 만든다(무료 서버 메모리를 쓰지 않고, 바깥 라이브러리도 없다).
- 저장은 공유 창(`navigator.share`)으로 한다. 아이폰 홈 화면 앱에서는 새 창이나 내려받기로 열면 돌아올 길이 없기 때문이다. 공유 창이 없는 브라우저에서는 내려받기 단추가 나온다.
- `report.js`: 내용과 화면. 항목은 `layout()` 안에 차례대로 있고, `part('주소 이름', '제목', …)` 하나가 절 하나다. 새 주소를 쓰면 맨 위 `KINDS`에도 더한다.
- `pdf.js`: 글·선·네모를 PDF와 화면 미리보기에 똑같이 그리는 도구. 쓴 글자만 골라 파일에 담는다.
- 마지막 쪽에 몇 줄만 남지 않게, `build()`가 간격 네 단계(`GAP`)로 쌓아 보고 고른다.
- CB·신주인수권 이론가는 `cbvalue.js`의 `KSValue.calc`로 계산하고, 빠진 조건 글도 거기 것을 쓴다(문서 말투로만 바꾼다).
- 회사 찾기, 서버 부르기, 한 줄 요약 문장, 공시 고르는 규칙은 `review.js` 것을 그대로 쓴다(`report.js`가 먼저 실려 있으면 `review.js`가 `KSReport.open`으로 넘긴다).
- `fonts/`: PDF에 넣는 글꼴(Wanted Sans에서 자주 쓰는 글자만, SIL OFL). 다시 만들 때는 `fonts/make_report_font.py`. 여기에 없는 글자는 휴대폰 글꼴로 그려 그림으로 넣는다.

## 내 종목: 회원·관심 종목·알림 (member.html)

- 화면: `site/member.js`(모든 화면에 실림. 종목 화면의 `data-star` 자리에 '관심 종목 담기' 버튼도 만든다), 알림 받기: `site/sw.js`(사이트 맨 위 `docs/sw.js`로 복사).
- 서버: 저장소 루트의 `members.py`를 `web_api.py`가 불러 주소를 붙인다. 주소 목록은 `members.py` 맨 위에 있다.
- 가입하면 16자리 회원 코드를 주고, 다른 기기에서는 그 코드로 로그인한다(패스키 창 없이 버튼 한 번으로 시작하려고 이 방식을 쓴다). 이름·이메일·비밀번호를 받지 않고, 탈퇴하면 그 회원의 자료를 모두 지운다.
- 저장소는 Postgres(Neon 무료). Render `korea-stock-web-api`에 환경변수 `DATABASE_URL`을 넣으면 켜지고, 표는 서버가 알아서 만든다. 없으면 '준비하고 있어요'만 보인다.
  이 주소는 비밀번호와 같으니 저장소(GitHub)에 적지 않는다.
- 알림: GitHub Actions `관심 종목 알림 확인`(.github/workflows/alerts.yml)이 평일 오전 7시~저녁 8시에 30분마다 `/api/alerts/run`을 부른다.
  서버는 DART 전체 공시 목록에서 관심 종목 것만 골라 보내고, CB 공시면 `get_cb_status`로 전환가·남은 금액이 얼마나 달라졌는지 함께 적는다.
  한 번 못 돌면 다음번에 빠진 날짜부터(최대 7일) 다시 본다.
- 전환가 알림: 같은 확인에서 공시 알림을 보낸 뒤 네이버 시세(`_quotes`)를 받아, 주가가 CB 전환가 아래에서 전환가 이상으로 올라선 회차를 알린다(`members.py`의 `check_touch`, `touch_step`).
  처음 볼 때 이미 전환가 위면 알리지 않는다. 한 번 알린 뒤에는 주가가 전환가의 95%(`REARM`) 이하로 내려갔다가 다시 닿아야 또 알리고, 같은 회차는 하루 한 번까지다.
  전환청구 기간 안이고 회사 밖에 남은 CB가 있는 회차만 본다(`live`). 감자·액면분할로 기준가가 바뀐 날은 알리지 않고 상태만 새로 잡는다. 상태는 표 `cb_touch`에 종목·회차별로만 두고 회원 정보는 없다. 켜고 끄기는 `member.touch`.
- 시험: `TEST_DATABASE_URL=<시험용 빈 Postgres> python -m unittest tests.test_members -v`
