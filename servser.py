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
    items = [{"날짜": x["rcept_dt"], "제목": x["report_nm"].strip(),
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


  # ===== get_financials: 재무제표 조회 (servser.py 맨 아래, 서버 실행 코드 바로 위에 붙여넣기) =====
import io as _io
import json as _json
import os as _os
import zipfile as _zipfile
import urllib.parse as _uparse
import urllib.request as _ureq
import xml.etree.ElementTree as _ET
from datetime import date as _date

_FIN_CORPS = None  # 회사 목록 캐시 (이 도구 전용)

_REPORTS = {1: ("11013", "1분기"), 2: ("11012", "반기"), 3: ("11014", "3분기"), 4: ("11011", "사업보고서(연간)")}

_KEYS = [
    ("매출액", ["매출액", "수익(매출액)", "영업수익"]),
    ("영업이익", ["영업이익", "영업이익(손실)"]),
    ("당기순이익", ["당기순이익", "당기순이익(손실)"]),
    ("자산총계", ["자산총계"]),
    ("부채총계", ["부채총계"]),
    ("자본총계", ["자본총계"]),
]


def _dart_get(url, params):
    q = _uparse.urlencode({"crtfc_key": _os.environ["DART_API_KEY"], **params})
    with _ureq.urlopen(f"{url}?{q}", timeout=20) as r:
        return r.read()


def _fin_find_corp(company):
    """회사명 또는 6자리 종목코드 → (회사명, corp_code)"""
    global _FIN_CORPS
    if _FIN_CORPS is None:
        raw = _dart_get("https://opendart.fss.or.kr/api/corpCode.xml", {})
        with _zipfile.ZipFile(_io.BytesIO(raw)) as z:
            root = _ET.fromstring(z.read(z.namelist()[0]))
        _FIN_CORPS = [
            (e.findtext("corp_name").strip(), e.findtext("corp_code").strip(), e.findtext("stock_code").strip())
            for e in root.iter("list")
            if e.findtext("stock_code", "").strip()  # 상장사만
        ]
    c = company.strip()
    for name, code, stock in _FIN_CORPS:
        if c == stock or c == name:
            return name, code
    for name, code, stock in _FIN_CORPS:
        if c in name:
            return name, code
    return None, None


def _to_eok(v):
    """원 단위 문자열 → 억 원 (소수 1자리)"""
    try:
        return round(int(str(v).replace(",", "")) / 1e8, 1)
    except (ValueError, TypeError):
        return None


@mcp.tool()
def get_financials(company: str, year: int = 0, quarter: int = 0) -> dict:
    """회사명이나 종목코드로 재무제표 핵심 수치(매출액·영업이익·순이익·자산·부채·자본)를 가져옵니다.
    year/quarter를 비우면 가장 최근 보고서를 찾습니다. quarter: 1=1분기, 2=반기, 3=3분기, 4=연간.
    금액 단위는 억 원이며, 분기 손익은 해당 분기(3개월)와 누적 값을 함께 줍니다."""
    name, corp_code = _fin_find_corp(company)
    if not corp_code:
        return {"error": f"'{company}'에 해당하는 상장사를 찾지 못했습니다."}

    # 조회할 (연도, 분기) 후보: 지정했으면 그것만, 아니면 최근부터 거꾸로
    if year and quarter:
        candidates = [(year, quarter)]
    else:
        y = year or _date.today().year
        candidates = [(yy, qq) for yy in (y, y - 1) for qq in (4, 3, 2, 1)]

    for yy, qq in candidates:
        rcode, rname = _REPORTS[qq]
        data = _json.loads(_dart_get(
            "https://opendart.fss.or.kr/api/fnlttSinglAcnt.json",
            {"corp_code": corp_code, "bsns_year": str(yy), "reprt_code": rcode},
        ))
        if data.get("status") != "000" or not data.get("list"):
            continue

        rows = data["list"]
        cfs = [r for r in rows if r.get("fs_div") == "CFS"]
        rows, basis = (cfs, "연결") if cfs else ([r for r in rows if r.get("fs_div") == "OFS"], "별도")

        result = {}
        for label, names in _KEYS:
            row = next((r for r in rows if r.get("account_nm", "").replace(" ", "") in names), None)
            if not row:
                continue
            item = {"당기": _to_eok(row.get("thstrm_amount")), "전기": _to_eok(row.get("frmtrm_amount"))}
            if row.get("thstrm_add_amount"):  # 분기·반기 보고서의 누적 손익
                item["당기누적"] = _to_eok(row.get("thstrm_add_amount"))
                item["전기누적"] = _to_eok(row.get("frmtrm_add_amount"))
            result[label] = item

        a, d = result.get("자본총계", {}).get("당기"), result.get("부채총계", {}).get("당기")
        if a and d is not None and a > 0:
            result["부채비율(%)"] = round(d / a * 100, 1)

        return {
            "회사": name,
            "보고서": f"{yy}년 {rname}",
            "기준": basis,
            "단위": "억 원",
            "재무": result,
            "참고": "손익의 '당기'는 해당 분기(3개월) 값, '당기누적'은 연초부터 누적 값입니다. 재무상태 항목의 '전기'는 직전 사업연도 말 값입니다.",
        }

    return {"error": f"{name}의 재무제표를 찾지 못했습니다. 연도·분기를 지정해 다시 시도해 보세요."}
# ===== get_financials 끝 =====
       if __name__ == "__main__"

    mcp.run(transport="streamable-http")
