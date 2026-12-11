"""한국은행 ECOS 경제지표 + 저평가 종목 순위 MCP 서버 (Render 배포용)

환경변수
  ECOS_API_KEY  한국은행 ECOS 인증키 (경제지표 도구에만 필요, 없어도 서버는 뜸)
  저평가 순위 도구는 인증키가 필요 없음
"""
import asyncio
import os
import re
import time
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


# ─────────────────────────── 저평가 종목 순위 (인증키 불필요) ───────────────────────────
# 네이버 금융 '시가총액' 페이지에서 전 종목의 시가총액·PER·ROE를 읽어 온다.
# 공식 API가 아니라 웹페이지를 읽는 방식이라, 네이버가 화면 구조를 바꾸면 수정이 필요할 수 있다.

NAVER_URL = "https://finance.naver.com/sise/sise_market_sum.naver"
HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                  "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
    "Referer": "https://finance.naver.com/",
}
_cache: dict = {}  # {market: {"rows": [...], "at": epoch}}


def _num(s) -> float | None:
    s = str(s).replace(",", "").replace("%", "").strip()
    try:
        return float(s)
    except ValueError:
        return None


def _parse_page(html: str, market: str) -> list[dict]:
    rows = []
    for tr in re.findall(r"<tr[^>]*>(.*?)</tr>", html, re.S):
        m = re.search(r'code=(\d{6})"[^>]*>([^<]+)</a>', tr)
        if not m:
            continue
        tds = [re.sub(r"<[^>]+>|\s+", " ", td).strip() for td in re.findall(r"<td[^>]*>(.*?)</td>", tr, re.S)]
        if len(tds) < 12:
            continue
        # N | 종목명 | 현재가 | 전일비 | 등락률 | 액면가 | 시가총액(억) | 상장주식수 | 외국인비율 | 거래량 | PER | ROE
        rows.append({
            "코드": m.group(1), "종목명": m.group(2).strip(), "시장": market,
            "종가": _num(tds[2]), "시총억": _num(tds[6]),
            "PER": _num(tds[10]), "ROE": _num(tds[11]),
        })
    return rows


def _last_page(html: str) -> int:
    pages = [int(p) for p in re.findall(r"page=(\d+)", html)]
    return max(pages) if pages else 1


async def _load_market(market: str) -> list[dict]:
    c = _cache.get(market)
    if c and time.time() - c["at"] < 3600:
        return c["rows"]
    sosok = "0" if market == "KOSPI" else "1"
    async with httpx.AsyncClient(timeout=30, headers=HEADERS) as client:
        async def page(p: int) -> str:
            r = await client.get(NAVER_URL, params={"sosok": sosok, "page": p})
            r.raise_for_status()
            return r.content.decode("euc-kr", errors="replace")

        first = await page(1)
        last = min(_last_page(first), 60)
        sem = asyncio.Semaphore(6)

        async def limited(p):
            async with sem:
                return await page(p)

        rest = await asyncio.gather(*(limited(p) for p in range(2, last + 1)))
    rows = []
    for html in [first, *rest]:
        rows += _parse_page(html, market)
    if not rows:
        raise RuntimeError("네이버 금융에서 데이터를 읽지 못했습니다(화면 구조 변경 또는 접속 차단 가능).")
    _cache[market] = {"rows": rows, "at": time.time()}
    return rows


def _rank(rows, min_cap_eok, min_roe, sort_by, top_n):
    cand = []
    for r in rows:
        per, roe, cap, code, name = r["PER"], r["ROE"], r["시총억"], r["코드"], r["종목명"]
        if per is None or roe is None or cap is None or per <= 0:
            continue  # 적자·ETF·데이터 없음 제외
        if code[-1] != "0" or "스팩" in name:
            continue  # 우선주·스팩 제외
        if cap < min_cap_eok or roe < min_roe:
            continue
        cand.append({**r, "PBR": per * roe / 100})  # PBR = PER × ROE
    if not cand:
        return []

    n = len(cand)

    def pct(key, reverse=False):  # 0~100, 높을수록 좋음
        order = sorted(range(n), key=lambda i: cand[i][key], reverse=reverse)
        for rank, i in enumerate(order):
            cand[i].setdefault("_s", []).append(100 * (1 - rank / max(n - 1, 1)))

    pct("PER")
    pct("PBR")
    pct("ROE", reverse=True)
    for c in cand:
        c["점수"] = sum(c.pop("_s")) / 3

    sort_key = {"score": (lambda c: -c["점수"]), "per": (lambda c: c["PER"]),
                "pbr": (lambda c: c["PBR"]), "roe": (lambda c: -c["ROE"])}[sort_by]
    cand.sort(key=sort_key)
    return [{
        "순위": i + 1, "종목명": c["종목명"], "코드": c["코드"], "시장": c["시장"],
        "현재가": c["종가"], "시가총액(억)": c["시총억"],
        "PER": c["PER"], "PBR(추정)": round(c["PBR"], 2), "ROE(%)": c["ROE"],
        "종합점수": round(c["점수"], 1),
    } for i, c in enumerate(cand[:top_n])]


@mcp.tool()
async def rank_undervalued(
    market: str = "ALL",
    sort_by: str = "score",
    min_market_cap_eok: int = 500,
    min_roe: float = 5.0,
    top_n: int = 30,
) -> dict:
    """코스피·코스닥 전 종목을 PER·PBR·ROE로 비교해 저평가 순위를 매긴다(네이버 금융 데이터, 인증키 불필요).
    market: ALL | KOSPI | KOSDAQ
    sort_by: score(PER·PBR 낮고 ROE 높은 순 종합) | per | pbr | roe
    min_market_cap_eok: 최소 시가총액(억원). min_roe: 최소 ROE(%).
    적자·ETF·우선주·스팩은 제외. PBR은 PER×ROE로 추정한 값.
    첫 호출은 전 종목 페이지를 읽느라 10~30초 걸릴 수 있다(1시간 캐시).
    단순 지표 순위이며 투자 권유가 아니다(일회성 이익, 업종 특성은 반영 안 됨)."""
    market = market.upper()
    if market not in ("ALL", "KOSPI", "KOSDAQ"):
        raise ValueError("market은 ALL, KOSPI, KOSDAQ 중 하나")
    if sort_by not in ("score", "per", "pbr", "roe"):
        raise ValueError("sort_by는 score, per, pbr, roe 중 하나")
    markets = ["KOSPI", "KOSDAQ"] if market == "ALL" else [market]
    rows = []
    for m in await asyncio.gather(*(_load_market(m) for m in markets)):
        rows += m
    return {
        "기준": datetime.now(KST).strftime("%Y-%m-%d %H:%M") + " 조회 (장중이면 실시간 가격 기준)",
        "조건": {"시장": market, "정렬": sort_by, "최소시총(억)": min_market_cap_eok, "최소ROE": min_roe},
        "결과": _rank(rows, min_market_cap_eok, min_roe, sort_by, max(1, min(top_n, 100))),
    }


if __name__ == "__main__":
    mcp.run(transport="streamable-http")

