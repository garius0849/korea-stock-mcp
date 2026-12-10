import os, io, zipfile, datetime
import xml.etree.ElementTree as ET
import httpx
from mcp.server.fastmcp import FastMCP

DART_KEY = os.environ["DART_API_KEY"]
mcp = FastMCP("korea-stock", host="0.0.0.0",
              port=int(os.environ.get("PORT", 8000)), stateless_http=True)
_corps = []

def corps():
    if not _corps:
        r = httpx.get("https://opendart.fss.or.kr/api/corpCode.xml",
                      params={"crtfc_key": DART_KEY}, timeout=60)
        z = zipfile.ZipFile(io.BytesIO(r.content))
        root = ET.fromstring(z.read(z.namelist()[0]))
        for e in root.iter("list"):
            sc = (e.findtext("stock_code") or "").strip()
            if sc:
                _corps.append({"name": e.findtext("corp_name"),
                               "corp_code": e.findtext("corp_code"),
                               "stock_code": sc})
    return _corps

def find(q):
    q = q.strip()
    for c in corps():
        if q in (c["name"], c["stock_code"]):
            return c
    for c in corps():
        if q in c["name"]:
            return c

@mcp.tool()
def search_company(name: str) -> list:
    """회사명 일부로 상장사를 찾아 종목코드를 알려줍니다."""
    return [c for c in corps() if name in c["name"]][:20]

@mcp.tool()
def get_disclosures(company: str, days: int = 30) -> list:
    """회사명이나 종목코드로 최근 공시 목록을 가져옵니다."""
    c = find(company)
    if not c:
        return [{"error": "회사를 찾지 못했어요"}]
    end = datetime.date.today()
    start = end - datetime.timedelta(days=days)
    r = httpx.get("https://opendart.fss.or.kr/api/list.json", params={
        "crtfc_key": DART_KEY, "corp_code": c["corp_code"],
        "bgn_de": start.strftime("%Y%m%d"), "end_de": end.strftime("%Y%m%d"),
        "page_count": 100}, timeout=30).json()
    items = [{"날짜": x["rcept_dt"], "제목": x["report_nm"],.strip()
              "제출인": x["flr_nm"],
              "링크": "https://dart.fss.or.kr/dsaf001/main.do?rcpNo=" + x["rcept_no"]}
             for x in r.get("list", [])]
    return items or [{"message": r.get("message")}]

@mcp.tool()
def get_price(company: str) -> dict:
    """회사명이나 종목코드로 현재 주가를 가져옵니다(지연 시세일 수 있음)."""
    c = find(company)
    code = c["stock_code"] if c else company
    d = httpx.get(f"https://m.stock.naver.com/api/stock/{code}/basic",
                  headers={"User-Agent": "Mozilla/5.0"}, timeout=15).json()
    keys = ["stockName", "closePrice", "compareToPreviousClosePrice",
            "fluctuationsRatio", "marketStatus", "localTradedAt"]
    return {k: d.get(k) for k in keys}

if __name__ == "__main__":
    mcp.run(transport="streamable-http")
