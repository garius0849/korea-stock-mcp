"""한국은행 ECOS 경제지표 + 저평가 종목 순위 MCP 서버 (Render 배포용)

환경변수
  ECOS_API_KEY  한국은행 ECOS 인증키 (경제지표 도구에만 필요, 없어도 서버는 뜸)
  DART_API_KEY  OpenDART 인증키 (저평가 순위 도구, 주식 MCP와 같은 키)
"""
import asyncio
import io
import os
import re
import time
import zipfile
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone

import httpx
from mcp.server.fastmcp import FastMCP

ECOS_KEY = os.environ.get("ECOS_API_KEY", "")
BASE = "https://ecos.bok.or.kr/api"
KST = timezone(timedelta(hours=9))

mcp = FastMCP(
    "korea-econ",
    host="0.0.0.0",
    port=int(os.environ.get("PORT", 8000)),
)


def _call(service: str, *parts: str, start: int = 1, end: int = 1000) -> list[dict]:
    """ECOS API 호출 후 row 목록을 돌려준다. 오류면 예외를 던진다."""
    if not ECOS_KEY:
        raise RuntimeError("ECOS_API_KEY 환경변수가 설정되지 않았습니다.")
    path = "/".join([service, ECOS_KEY, "json", "kr", str(start), str(end), *[p for p in parts if p]])
    r = httpx.get(f"{BASE}/{path}", timeout=30)
    r.raise_for_status()
    data = r.json()
    if service in data:
        return data[service].get("row", [])
    result = data.get("RESULT", {})
    if result.get("CODE") == "INFO-200":  # 데이터 없음
        return []
    raise RuntimeError(f"ECOS 오류 {result.get('CODE')}: {result.get('MESSAGE')}")


@mcp.tool()
def key_statistics(keyword: str = "") -> list[dict]:
    """한국은행 100대 통계지표의 최신값(기준금리, 환율, 물가, GDP, 실업률 등).
    keyword를 주면 지표명/분류에 그 단어가 들어간 것만 돌려준다. 가장 먼저 써볼 도구."""
    rows = _call("KeyStatisticList")
    out = [
        {
            "분류": r.get("CLASS_NAME"),
            "지표": r.get("KEYSTAT_NAME"),
            "값": r.get("DATA_VALUE"),
            "단위": r.get("UNIT_NAME"),
            "시점": r.get("CYCLE"),
        }
        for r in rows
    ]
    if keyword:
        out = [o for o in out if keyword in (o["지표"] or "") or keyword in (o["분류"] or "")]
    return out


@mcp.tool()
def search_tables(keyword: str) -> list[dict]:
    """통계표 이름으로 검색해 통계표코드(stat_code)를 찾는다. 예: '기준금리', '환율', '소비자물가'.
    결과의 stat_code를 list_items, get_series에 넘긴다."""
    rows = _call("StatisticTableList", end=10000)
    out = [
        {"stat_code": r.get("STAT_CODE"), "이름": r.get("STAT_NAME"), "주기": r.get("CYCLE")}
        for r in rows
        if r.get("SRCH_YN") == "Y" and keyword in (r.get("STAT_NAME") or "")
    ]
    return out[:50]


@mcp.tool()
def list_items(stat_code: str) -> list[dict]:
    """통계표 안의 세부 항목코드(item_code)와 조회 가능한 주기·기간을 보여준다."""
    rows = _call("StatisticItemList", stat_code)
    return [
        {
            "item_code": r.get("ITEM_CODE"),
            "항목": r.get("ITEM_NAME"),
            "그룹": r.get("GRP_NAME"),
            "주기": r.get("CYCLE"),
            "시작": r.get("START_TIME"),
            "끝": r.get("END_TIME"),
        }
        for r in rows
    ][:200]


@mcp.tool()
def get_series(
    stat_code: str,
    cycle: str,
    start: str,
    end: str,
    item_code1: str = "",
    item_code2: str = "",
    item_code3: str = "",
) -> list[dict]:
    """통계 시계열 조회.
    cycle: A(연) S(반년) Q(분기) M(월) SM(반월) D(일)
    start/end 형식: A=2024, S=2024S1, Q=2024Q1, M=202401, D=20240101
    item_code는 list_items로 확인. 비우면 전체 항목(최대 300건)."""
    rows = _call(
        "StatisticSearch", stat_code, cycle, start, end,
        item_code1, item_code2, item_code3,
        end=300,
    )
    return [
        {
            "시점": r.get("TIME"),
            "항목": " / ".join(x for x in [r.get("ITEM_NAME1"), r.get("ITEM_NAME2"), r.get("ITEM_NAME3")] if x),
            "값": r.get("DATA_VALUE"),
            "단위": r.get("UNIT_NAME"),
        }
        for r in rows
    ]


# ─────────────────────────── 저평가 종목 순위 ───────────────────────────
# 시가총액: 네이버 증권 모바일 API(키 불필요)
# 영업이익·자본: OpenDART 다중회사 주요계정 (DART_API_KEY 필요 — 주식 MCP와 같은 키)

NAVER_LIST = "https://m.stock.naver.com/api/stocks/marketValue/{market}"
DART = "https://opendart.fss.or.kr/api"
DART_KEY = os.environ.get("DART_API_KEY", "")
HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                  "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
    "Referer": "https://m.stock.naver.com/",
}
_cache: dict = {}


def _num(s) -> float | None:
    s = str(s).replace(",", "").replace("%", "").strip()
    try:
        return float(s)
    except ValueError:
        return None


def _pick(d: dict, *keys):
    for k in keys:
        if d.get(k) not in (None, ""):
            return d[k]
    return None


async def _naver_list(client: httpx.AsyncClient, market: str) -> list[dict]:
    """시가총액 순 전 종목 목록. 시총 단위는 억원."""
    rows, page = [], 1
    while page <= 40:
        r = await client.get(NAVER_LIST.format(market=market), params={"page": page, "pageSize": 100})
        r.raise_for_status()
        data = r.json()
        items = data.get("stocks") if isinstance(data, dict) else data
        if not items:
            break
        for it in items:
            end_type = it.get("stockEndType", "stock")
            if end_type not in ("stock", None):
                continue  # ETF·ETN·리츠 등 제외
            rows.append({
                "코드": str(_pick(it, "itemCode", "reutersCode", "code") or ""),
                "종목명": _pick(it, "stockName", "itemName", "name") or "",
                "시장": market,
                "종가": _num(_pick(it, "closePrice", "nowPrice", "price")),
                "시총억": _num(_pick(it, "marketValue", "marketCap", "marketSum")),
            })
        total = data.get("totalCount") if isinstance(data, dict) else None
        if len(items) < 100 or (total and page * 100 >= int(total)):
            break
        page += 1
    return rows


async def _corp_codes(client: httpx.AsyncClient) -> dict[str, str]:
    r = await client.get(f"{DART}/corpCode.xml", params={"crtfc_key": DART_KEY})
    try:
        z = zipfile.ZipFile(io.BytesIO(r.content))
    except zipfile.BadZipFile:
        raise RuntimeError(f"DART 고유번호 조회 실패(키 확인): {r.text[:200]}")
    root = ET.fromstring(z.read(z.namelist()[0]))
    return {(el.findtext("stock_code") or "").strip(): el.findtext("corp_code")
            for el in root.iter("list") if (el.findtext("stock_code") or "").strip()}


async def _financials(client, corp_codes: list[str], year: int) -> dict[str, dict]:
    sem = asyncio.Semaphore(5)

    async def batch(codes):
        async with sem:
            r = await client.get(f"{DART}/fnlttMultiAcnt.json", params={
                "crtfc_key": DART_KEY, "corp_code": ",".join(codes),
                "bsns_year": str(year), "reprt_code": "11011",
            })
        data = r.json()
        if data.get("status") not in ("000", "013"):
            raise RuntimeError(f"DART 오류 {data.get('status')}: {data.get('message')}")
        return data.get("list", [])

    chunks = [corp_codes[i:i + 100] for i in range(0, len(corp_codes), 100)]
    raw: dict = {}
    for rows in await asyncio.gather(*(batch(c) for c in chunks)):
        for row in rows:
            acc = row.get("account_nm", "")
            key = "영업이익" if acc == "영업이익" else "자본" if acc == "자본총계" else None
            if key:
                raw.setdefault(row["corp_code"], {}).setdefault(row.get("fs_div"), {})[key] = \
                    _num(row.get("thstrm_amount"))
    return {c: (d.get("CFS") or d.get("OFS") or {}) for c, d in raw.items()}


async def _load(year: int) -> list[dict]:
    if not DART_KEY:
        raise RuntimeError("DART_API_KEY 환경변수가 없습니다. 주식 MCP 서비스에 넣은 DART 키를 이 서비스에도 넣어주세요.")
    c = _cache.get(year)
    if c and time.time() - c["at"] < 3600:
        return c["rows"]
    async with httpx.AsyncClient(timeout=60, headers=HEADERS, follow_redirects=True) as client:
        kospi, kosdaq, corp = await asyncio.gather(
            _naver_list(client, "KOSPI"), _naver_list(client, "KOSDAQ"), _corp_codes(client))
        listed = [r for r in kospi + kosdaq if r["코드"] in corp]
        if not listed:
            raise RuntimeError("네이버 종목 목록을 읽지 못했습니다.")
        fin = await _financials(client, [corp[r["코드"]] for r in listed], year)
    rows = []
    for r in listed:
        f = fin.get(corp[r["코드"]], {})
        rows.append({**r, "영업이익": f.get("영업이익"), "자본": f.get("자본")})
    _cache[year] = {"rows": rows, "at": time.time()}
    return rows


# 이름에 '홀딩스·지주'가 없는 주요 지주회사(연결 실적에 자회사가 통째로 잡히는 회사)
HOLDING_CODES = {
    "023590", "032190",  # 다우기술, 다우데이타
    "001040", "034730", "003550", "078930", "006260", "000880",  # CJ, SK, LG, GS, LS, 한화
    "000150", "004800", "002020", "267250", "180640", "000240",  # 두산, 효성, 코오롱, HD현대, 한진칼, 한국앤컴퍼니
    "006040", "003090", "008930", "084110", "006120", "402340",  # 동원산업, 대웅, 한미사이언스, 휴온스글로벌, SK디스커버리, SK스퀘어
}
HOLDING_WORDS = ("홀딩스", "지주", "Holdings", "HOLDINGS")


def _is_holding(code: str, name: str) -> bool:
    return code in HOLDING_CODES or any(w in name for w in HOLDING_WORDS)


def _rank(rows, market, min_cap_eok, min_roe, sort_by, top_n, exclude_holdings=True, max_cap_eok=0):
    cand = []
    for r in rows:
        cap, op, eq, code, name = r["시총억"], r["영업이익"], r["자본"], r["코드"], r["종목명"]
        if not cap or not op or not eq or op <= 0 or eq <= 0:
            continue
        if market != "ALL" and r["시장"] != market:
            continue
        if code[-1:] != "0" or "스팩" in name or cap < min_cap_eok:
            continue
        if max_cap_eok and cap >= max_cap_eok:
            continue
        if exclude_holdings and _is_holding(code, name):
            continue
        roe = op / eq * 100
        if roe < min_roe:
            continue
        cap_won = cap * 1e8
        cand.append({**r, "POR": cap_won / op, "PBR": cap_won / eq, "ROE": roe})
    if not cand:
        return []
    n = len(cand)

    def pct(key, reverse=False):
        order = sorted(range(n), key=lambda i: cand[i][key], reverse=reverse)
        for rank, i in enumerate(order):
            cand[i].setdefault("_s", []).append(100 * (1 - rank / max(n - 1, 1)))

    pct("POR"); pct("PBR"); pct("ROE", reverse=True)
    for c in cand:
        c["점수"] = sum(c.pop("_s")) / 3
    sort_key = {"score": (lambda c: -c["점수"]), "por": (lambda c: c["POR"]),
                "pbr": (lambda c: c["PBR"]), "roe": (lambda c: -c["ROE"])}[sort_by]
    cand.sort(key=sort_key)
    return [{
        "순위": i + 1, "종목명": c["종목명"], "코드": c["코드"], "시장": c["시장"],
        "현재가": c["종가"], "시가총액(억)": c["시총억"],
        "영업이익(억)": round(c["영업이익"] / 1e8), "자본총계(억)": round(c["자본"] / 1e8),
        "POR": round(c["POR"], 2), "PBR": round(c["PBR"], 2), "영업ROE(%)": round(c["ROE"], 1),
        "종합점수": round(c["점수"], 1),
    } for i, c in enumerate(cand[:top_n])]


@mcp.tool()
async def rank_undervalued(
    market: str = "ALL",
    sort_by: str = "score",
    min_market_cap_eok: int = 500,
    min_roe: float = 5.0,
    top_n: int = 30,
    fiscal_year: int = 0,
    exclude_holdings: bool = True,
    max_market_cap_eok: int = 0,
) -> dict:
    """코스피·코스닥 전 종목을 영업이익 기준으로 저평가 순위를 매긴다(일회성 이익 배제 목적).
    POR = 시가총액 ÷ 영업이익, PBR = 시가총액 ÷ 자본총계, 영업ROE = 영업이익 ÷ 자본총계.
    시가총액은 네이버(실시간), 영업이익·자본은 최근 사업보고서(DART, 연결 우선).
    market: ALL | KOSPI | KOSDAQ / sort_by: score(POR·PBR 낮고 영업ROE 높은 순) | por | pbr | roe
    min_market_cap_eok: 최소 시가총액(억원). max_market_cap_eok: 최대 시가총액(억원, 이 값 미만만, 0이면 제한 없음). min_roe: 최소 영업ROE(%).
    fiscal_year: 0이면 자동(4월 이후 작년, 그 전엔 재작년).
    exclude_holdings: True면 지주사(이름에 홀딩스·지주 포함 + 주요 지주회사 목록) 제외.
    영업적자·자본잠식·ETF·우선주·스팩 제외. 첫 호출은 30~60초 걸릴 수 있다(1시간 캐시).
    단순 지표 순위이며 투자 권유가 아니다."""
    now = datetime.now(KST)
    year = fiscal_year or (now.year - 1 if now.month >= 4 else now.year - 2)
    market = market.upper()
    if market not in ("ALL", "KOSPI", "KOSDAQ"):
        raise ValueError("market은 ALL, KOSPI, KOSDAQ 중 하나")
    if sort_by not in ("score", "por", "pbr", "roe"):
        raise ValueError("sort_by는 score, por, pbr, roe 중 하나")
    rows = await _load(year)
    return {
        "조회시각": now.strftime("%Y-%m-%d %H:%M"),
        "재무기준": f"{year}년 사업보고서",
        "조건": {"시장": market, "정렬": sort_by, "최소시총(억)": min_market_cap_eok, "최대시총(억)": max_market_cap_eok or None, "최소영업ROE": min_roe, "지주사제외": exclude_holdings},
        "결과": _rank(rows, market, min_market_cap_eok, min_roe, sort_by, max(1, min(top_n, 100)), exclude_holdings, max_market_cap_eok),
    }


@mcp.tool()
async def naver_probe(path: str) -> str:
    """(점검용) 네이버 증권 API 응답 앞부분을 그대로 보여준다. path 예: /api/stocks/marketValue/KOSPI?page=1&pageSize=2"""
    if not path.startswith("/"):
        raise ValueError("path는 /로 시작해야 합니다")
    async with httpx.AsyncClient(timeout=30, headers=HEADERS) as client:
        r = await client.get("https://m.stock.naver.com" + path)
    return f"{r.status_code} {r.headers.get('location', '')}\n{r.text[:3000]}"


if __name__ == "__main__":
    mcp.run(transport="streamable-http")


