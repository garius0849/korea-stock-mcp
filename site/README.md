# 소형주 저평가 레이더 (GitHub Pages)

`docs/` 폴더가 사이트이고, 이 `site/` 폴더가 사이트를 만드는 코드와 데이터다.
주소: https://garius0849.github.io/korea-stock-mcp/

## 매일 갱신 순서

1. `rank_undervalued`(Korea-econ-mcp)를 `top_n=120`, 나머지는 기본값으로 호출한다.
2. 받은 JSON 전체를 그대로 `site/data/rank.json`에 저장한다. 키 이름(`조회시각`, `재무기준`, `결과` 등)을 바꾸지 않는다.
3. `python3 site/build.py`를 실행한다.
   - `MISSING_FIN: 이름(코드), ...`이 나오면 그 종목마다 `get_profitability`(Company-analysis MCP)를 종목명으로 호출하고, 결과 JSON을 임시 파일에 저장한 뒤
     `python3 site/add_fin.py <코드> <임시파일> "<rank.json의 재무기준>"`을 실행한다. 그다음 3번을 다시 실행한다.
4. `docs/`와 `site/data/`의 변경을 main에 커밋하고 푸시한다.

## 파일

- `build.py`: rank.json과 fin.json으로 docs/ 전체(홈, 종목 상세, 시장 비교, 기준·용어, sitemap.xml)를 다시 만든다.
- `data/rank.json`: rank_undervalued 원본 결과. 시가총액 2,000억 이하 상위 30곳이 순위에 오르고, 전체 행은 시장 비교에 쓰인다.
- `data/fin.json`: 종목코드별 3년 재무 캐시. `y` 행 = [연도, 매출액, 영업이익, 지배주주순이익(없으면 당기순이익), 영업현금흐름, FCF, 영업이익률%, 부채비율%]. `n`은 점검할 점 문장.
- `data/verify.json`(선택): `{"google": "...", "naver": "..."}` 검색엔진 소유 확인 코드. 홈 페이지 head에 들어간다.
- `style.css`: 사이트 스타일. build.py가 docs/assets/로 복사한다.
