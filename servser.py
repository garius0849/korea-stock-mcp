"""korea-stock MCP 서버
OpenDART + 네이버 증권 기반 한국 주식 조회 도구 모음 (표준 라이브러리만 사용)
필요 환경변수: DART_API_KEY, (선택) PORT
"""
import io
import json
import os
import re
import time
import zipfile
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from datetime import date, datetime, timedelta

from mcp.server.fastmcp import FastMCP

PORT = int(os.environ.get("PORT", 8000))
mcp = FastMCP("korea-stock", host="0.0.0.0", port=PORT)

DART = "https://opendart.fss.or.kr/api"
UA = {"User-Agent": "Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X)"}
REPORTS = {4: ("11011", "사업보고서(연간)"), 3: ("11014", "3분기"), 2: ("11012", "반기"), 1: ("11013", "1분기")}

# ---------------------------------------------------------------- 공통 함수

def _http(url, params=None, timeout=20):
    if params:
        url = f"{url}?{urllib.parse.urlencode(params)}"
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


def _dart(path, **params):
    """OpenDART JSON 호출. 데이터 없으면 None"""
    params["crtfc_key"] = os.environ["DART_API_KEY"]
    data = json.loads(_http(f"{DART}/{path}", params))
    if data.get("status") != "000":
        return None
    return data


_CORPS = None


def _corps():
    """상장사 목록 [(회사명, corp_code, 종목코드)] — 첫 호출 때 한 번만 내려받음"""
    global _CORPS
    if _CORPS is None:
        raw = _http(f"{DART}/corpCode.xml", {"crtfc_key": os.environ["DART_API_KEY"]}, timeout=60)
        with zipfile.ZipFile(io.BytesIO(raw)) as z:
            root = ET.fromstring(z.read(z.namelist()[0]))
        _CORPS = [
            (e.findtext("corp_name", "").strip(), e.findtext("corp_code", "").strip(), e.findtext("stock_code", "").strip())
            for e in root.iter("list")
            if e.findtext("stock_code", "").strip()
        ]
    return _CORPS


def _find(company):
    """회사명 또는 6자리 종목코드 → (회사명, corp_code, 종목코드). 못 찾으면 (None, None, None)"""
    c = company.strip()
    corps = _corps()
    for row in corps:
        if c == row[2] or c == row[0]:
            return row
    for row in corps:
        if c in row[0]:
            return row
    return None, None, None


def _num(v):
    try:
        return int(str(v).replace(",", "").strip())
    except (ValueError, TypeError):
        return None


def _eok(v):
    n = _num(v)
    return None if n is None else round(n / 1e8, 1)


def _report_candidates(year=0, quarter=0):
    """조회할 (연도, 보고서코드, 보고서명) 후보 — 최근 것부터"""
    if year and quarter:
        code, name = REPORTS[quarter]
        return [(year, code, name)]
    y = year or date.today().year
    return [(yy, *REPORTS[q]) for yy in (y, y - 1) for q in (4, 3, 2, 1)]


def _naver_basic(stock_code):
    return json.loads(_http(f"https://m.stock.naver.com/api/stock/{stock_code}/basic"))


def _not_found(company):
    return {"error": f"'{company}'에 해당하는 상장사를 찾지 못했습니다. search_company로 이름을 먼저 확인해 보세요."}


# ---------------------------------------------------------------- 1. 회사 검색

@mcp.tool()
def search_company(name: str) -> list:
    """회사명 일부로 상장사를 찾아 종목코드를 알려줍니다."""
    q = name.strip()
    hits = [{"name": n, "corp_code": c, "stock_code": s} for n, c, s in _corps() if q in n or q == s]
    hits.sort(key=lambda h: (h["name"] != q, len(h["name"])))
    return hits[:20] or [{"error": f"'{name}'이 들어간 상장사가 없습니다."}]


# ---------------------------------------------------------------- 2. 현재가

@mcp.tool()
def get_price(company: str) -> dict:
    """회사명이나 종목코드로 현재 주가를 가져옵니다(지연 시세일 수 있음)."""
    name, _, stock = _find(company)
    if not stock:
        return _not_found(company)
    d = _naver_basic(stock)
    return {
        "stockName": d.get("stockName"),
        "closePrice": d.get("closePrice"),
        "compareToPreviousClosePrice": d.get("compareToPreviousClosePrice"),
        "fluctuationsRatio": d.get("fluctuationsRatio"),
        "marketStatus": d.get("marketStatus"),
        "localTradedAt": d.get("localTradedAt"),
    }


# ---------------------------------------------------------------- 3. 공시 목록

@mcp.tool()
def get_disclosures(company: str, days: int = 30) -> list:
    """회사명이나 종목코드로 최근 공시 목록을 가져옵니다. rcept_no는 get_disclosure_text에 넣어 원문을 볼 수 있습니다."""
    name, corp, _ = _find(company)
    if not corp:
        return [_not_found(company)]
    end = date.today()
    start = end - timedelta(days=max(1, min(days, 3650)))
    data = _dart("list.json", corp_code=corp, bgn_de=start.strftime("%Y%m%d"),
                 end_de=end.strftime("%Y%m%d"), page_count=100)
    if not data:
        return [{"info": f"{name}: 최근 {days}일 동안 공시가 없습니다."}]
    return [
        {
            "날짜": r["rcept_dt"],
            "제목": re.sub(r"\s+", " ", r["report_nm"]).strip(),
            "제출인": r["flr_nm"],
            "rcept_no": r["rcept_no"],
            "링크": f"https://dart.fss.or.kr/dsaf001/main.do?rcpNo={r['rcept_no']}",
        }
        for r in data["list"]
    ]


# ---------------------------------------------------------------- 4. 재무제표

@mcp.tool()
def get_financials(company: str, year: int = 0, quarter: int = 0) -> dict:
    """회사명이나 종목코드로 재무제표 핵심 수치(매출액·영업이익·순이익·자산·부채·자본)를 가져옵니다.
    year/quarter를 비우면 가장 최근 보고서를 찾습니다. quarter: 1=1분기, 2=반기, 3=3분기, 4=연간. 단위 억 원."""
    name, corp, _ = _find(company)
    if not corp:
        return _not_found(company)
    keys = [
        ("매출액", ["매출액", "수익(매출액)", "영업수익"]),
        ("영업이익", ["영업이익", "영업이익(손실)"]),
        ("당기순이익", ["당기순이익", "당기순이익(손실)"]),
        ("자산총계", ["자산총계"]),
        ("부채총계", ["부채총계"]),
        ("자본총계", ["자본총계"]),
    ]
    for yy, rcode, rname in _report_candidates(year, quarter):
        data = _dart("fnlttSinglAcnt.json", corp_code=corp, bsns_year=str(yy), reprt_code=rcode)
        if not data:
            continue
        rows = data["list"]
        cfs = [r for r in rows if r.get("fs_div") == "CFS"]
        rows, basis = (cfs, "연결") if cfs else ([r for r in rows if r.get("fs_div") == "OFS"], "별도")
        out = {}
        for label, names in keys:
            row = next((r for r in rows if r.get("account_nm", "").replace(" ", "") in names), None)
            if not row:
                continue
            item = {"당기": _eok(row.get("thstrm_amount")), "전기": _eok(row.get("frmtrm_amount"))}
            if row.get("thstrm_add_amount"):
                item["당기누적"] = _eok(row.get("thstrm_add_amount"))
                item["전기누적"] = _eok(row.get("frmtrm_add_amount"))
            out[label] = item
        eq, debt = out.get("자본총계", {}).get("당기"), out.get("부채총계", {}).get("당기")
        if eq and debt is not None and eq > 0:
            out["부채비율(%)"] = round(debt / eq * 100, 1)
        return {
            "회사": name, "보고서": f"{yy}년 {rname}", "기준": basis, "단위": "억 원", "재무": out,
            "참고": "손익 '당기'는 해당 분기(3개월), '당기누적'은 연초부터 누적. 재무상태 '전기'는 직전 사업연도 말.",
        }
    return {"error": f"{name}의 재무제표를 찾지 못했습니다. 연도·분기를 지정해 보세요."}


# ---------------------------------------------------------------- 5. 주식 수와 시가총액

def _shares(corp):
    """가장 최근 정기보고서의 발행주식 총수 정보"""
    for yy, rcode, rname in _report_candidates():
        data = _dart("stockTotqySttus.json", corp_code=corp, bsns_year=str(yy), reprt_code=rcode)
        if not data:
            continue
        rows = data["list"]
        row = next((r for r in rows if "보통" in r.get("se", "")), None) or next(
            (r for r in rows if "합계" in r.get("se", "")), None)
        if row and _num(row.get("istc_totqy")):
            return {
                "기준보고서": f"{yy}년 {rname}",
                "발행주식총수": _num(row.get("istc_totqy")),
                "자기주식": _num(row.get("tesstk_co")),
                "유통주식수": _num(row.get("distb_stock_co")),
            }
    return None


def _market_cap(stock):
    """네이버 종목 정보에서 시가총액(억 원)과 현재가를 가져옴"""
    price = _num(_naver_basic(stock).get("closePrice"))
    cap = None
    try:
        integ = json.loads(_http(f"https://m.stock.naver.com/api/stock/{stock}/integration"))
        for info in integ.get("totalInfos", []):
            if info.get("code") == "marketValue":
                txt = info.get("value", "").replace(",", "")
                jo = re.search(r"(\d+)조", txt)
                eok = re.search(r"(\d+)억", txt)
                cap = (int(jo.group(1)) * 10000 if jo else 0) + (int(eok.group(1)) if eok else 0)
                break
    except Exception:
        pass
    return price, cap


@mcp.tool()
def get_shares(company: str) -> dict:
    """발행주식 수, 자기주식, 유통주식 수와 현재 시가총액을 알려줍니다."""
    name, corp, stock = _find(company)
    if not corp:
        return _not_found(company)
    sh = _shares(corp) or {}
    price, cap = _market_cap(stock)
    out = {"회사": name, "현재가": price, **sh}
    if cap:
        out["시가총액(억 원, 네이버 기준)"] = cap
    if price and sh.get("발행주식총수"):
        out["시가총액(억 원, 보고서 주식 수 × 현재가)"] = round(price * sh["발행주식총수"] / 1e8, 1)
    out["참고"] = ("보고서 주식 수는 마지막 정기보고서 기준이라 이후 증자·감자·CB 전환이 빠져 있을 수 있습니다. "
                 "두 시가총액이 크게 다르면 네이버 기준이 최신입니다.")
    return out


# ---------------------------------------------------------------- 6. 최대주주·대량보유

@mcp.tool()
def get_major_shareholders(company: str) -> dict:
    """최대주주와 특수관계인 지분, 최근 5% 대량보유 보고, 최근 임원·주요주주 지분 변동을 보여줍니다."""
    name, corp, _ = _find(company)
    if not corp:
        return _not_found(company)
    out = {"회사": name}
    for yy, rcode, rname in _report_candidates():
        data = _dart("hyslrSttus.json", corp_code=corp, bsns_year=str(yy), reprt_code=rcode)
        if data:
            out["최대주주 현황"] = {
                "기준보고서": f"{yy}년 {rname}",
                "명단": [
                    {"이름": r.get("nm"), "관계": r.get("relate"), "주식종류": r.get("stock_knd"),
                     "보유주식수": _num(r.get("trmend_posesn_stock_co")),
                     "지분율(%)": r.get("trmend_posesn_stock_qota_rt")}
                    for r in data["list"] if r.get("nm") and r.get("nm") != "계"
                ],
            }
            break
    data = _dart("majorstock.json", corp_code=corp)
    if data:
        rows = sorted(data["list"], key=lambda r: r.get("rcept_dt", ""), reverse=True)[:8]
        out["5% 대량보유 보고 (최근)"] = [
            {"날짜": r.get("rcept_dt"), "보고자": r.get("repror"), "보유주식수": _num(r.get("stkqy")),
             "지분율(%)": r.get("stkrt"), "증감(%p)": r.get("stkrt_irds"), "사유": r.get("report_resn")}
            for r in rows
        ]
    data = _dart("elestock.json", corp_code=corp)
    if data:
        rows = sorted(data["list"], key=lambda r: r.get("rcept_dt", ""), reverse=True)[:8]
        out["임원·주요주주 지분 변동 (최근)"] = [
            {"날짜": r.get("rcept_dt"), "보고자": r.get("repror"), "직위": r.get("isu_exctv_ofcps"),
             "주요주주": r.get("isu_main_shrholdr"), "보유주식수": _num(r.get("sp_stock_lmp_cnt")),
             "증감": _num(r.get("sp_stock_lmp_irds_cnt")), "지분율(%)": r.get("sp_stock_lmp_rate")}
            for r in rows
        ]
    out["참고"] = "최대주주 현황은 정기보고서 기준, 대량보유·임원 보고는 수시 공시 기준이라 더 최신입니다."
    return out


# ---------------------------------------------------------------- 7. 공시 원문

@mcp.tool()
def get_disclosure_text(rcept_no: str, max_chars: int = 6000) -> dict:
    """공시 접수번호(rcept_no, get_disclosures 결과에 있음)로 공시 원문 본문 텍스트를 가져옵니다."""
    rn = re.sub(r"\D", "", rcept_no)
    raw = _http(f"{DART}/document.xml", {"crtfc_key": os.environ["DART_API_KEY"], "rcept_no": rn}, timeout=60)
    if not raw.startswith(b"PK"):
        return {"error": "원문을 가져오지 못했습니다. 접수번호를 확인해 주세요.", "응답": raw[:200].decode("utf-8", "ignore")}
    texts = []
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        for fn in sorted(z.namelist()):
            body = z.read(fn)
            for enc in ("utf-8", "euc-kr", "cp949"):
                try:
                    s = body.decode(enc)
                    break
                except UnicodeDecodeError:
                    continue
            else:
                s = body.decode("utf-8", "ignore")
            # 화면 꾸밈용 CSS 덩어리 지우기 (<style>…</style> 와 .xforms { … } 규칙)
            s = re.sub(r"<style[^>]*>.*?</style>", "", s, flags=re.I | re.S)
            s = re.sub(r"\.xforms[^{}<>]*\{[^{}]*\}", "", s)
            s = s.replace("\r", "")
            s = re.sub(r"<(TD|TH|TE|TU)[^>]*>", " | ", s, flags=re.I)
            s = re.sub(r"<(P|BR|TR|TITLE)[^>]*>", "\n", s, flags=re.I)
            s = re.sub(r"<[^>]+>", "", s)
            s = re.sub(r"&nbsp;|&#160;", " ", s)
            s = re.sub(r"&gt;", ">", s)
            s = re.sub(r"&lt;", "<", s)
            s = re.sub(r"&amp;", "&", s)
            s = re.sub(r"[ \t]+", " ", s)
            s = re.sub(r"\n\s*\n+", "\n", s)
            texts.append(s.strip())
    full = "\n\n".join(texts)
    limit = max(1000, min(max_chars, 20000))
    return {
        "rcept_no": rn,
        "링크": f"https://dart.fss.or.kr/dsaf001/main.do?rcpNo={rn}",
        "전체 글자수": len(full),
        "본문": full[:limit],
        "잘림": len(full) > limit,
    }


# ---------------------------------------------------------------- 8. 기간별 주가

@mcp.tool()
def get_price_history(company: str, days: int = 250) -> dict:
    """최근 N거래일(기본 250일, 최대 1000일)의 일별 시가·고가·저가·종가·거래량을 가져옵니다. 요약 통계도 함께 줍니다."""
    name, _, stock = _find(company)
    if not stock:
        return _not_found(company)
    n = max(5, min(days, 1000))
    raw = _http("https://fchart.stock.naver.com/sise.nhn",
                {"symbol": stock, "timeframe": "day", "count": n, "requestType": 0}).decode("euc-kr", "ignore")
    rows = []
    for m in re.finditer(r'data="([^"]+)"', raw):
        p = m.group(1).split("|")
        if len(p) >= 6:
            rows.append({"날짜": p[0], "시가": _num(p[1]), "고가": _num(p[2]), "저가": _num(p[3]),
                         "종가": _num(p[4]), "거래량": _num(p[5])})
    if not rows:
        return {"error": f"{name}의 주가 이력을 가져오지 못했습니다."}
    closes = [r["종가"] for r in rows if r["종가"]]
    hi = max(rows, key=lambda r: r["고가"] or 0)
    lo = min(rows, key=lambda r: r["저가"] or 10**12)
    return {
        "회사": name,
        "기간": f"{rows[0]['날짜']} ~ {rows[-1]['날짜']} ({len(rows)}거래일)",
        "요약": {
            "시작 종가": closes[0], "마지막 종가": closes[-1],
            "기간 수익률(%)": round((closes[-1] / closes[0] - 1) * 100, 1),
            "최고가": hi["고가"], "최고가 날짜": hi["날짜"],
            "최저가": lo["저가"], "최저가 날짜": lo["날짜"],
            "평균 거래량": round(sum(r["거래량"] or 0 for r in rows) / len(rows)),
        },
        "일별": rows,
        "참고": "수정주가 기준이며, 감자·무상증자 이전 가격은 조정돼 보일 수 있습니다.",
    }


# ---------------------------------------------------------------- 9. 증자·CB·소송 공시 정리

_EVENTS = {
    "유상증자": "piicDecsn.json",
    "무상증자": "fricDecsn.json",
    "감자": "crDecsn.json",
    "전환사채(CB) 발행": "cvbdIsDecsn.json",
    "신주인수권부사채(BW) 발행": "bdwtIsDecsn.json",
    "자기주식 취득": "tsstkAqDecsn.json",
    "소송": "lwstLg.json",
}
_SKIP = {"rcept_no", "corp_cls", "corp_code", "corp_name"}


@mcp.tool()
def get_capital_events(company: str, days: int = 365) -> dict:
    """최근 N일(기본 365일) 동안의 유상·무상증자, 감자, CB·BW 발행, 자사주 취득, 소송 주요사항보고서를 항목별로 정리합니다."""
    name, corp, _ = _find(company)
    if not corp:
        return _not_found(company)
    end = date.today()
    start = end - timedelta(days=max(30, min(days, 1825)))
    out = {"회사": name, "기간": f"{start} ~ {end}"}
    for label, path in _EVENTS.items():
        try:
            data = _dart(path, corp_code=corp, bgn_de=start.strftime("%Y%m%d"), end_de=end.strftime("%Y%m%d"))
        except Exception:
            data = None
        if not data:
            continue
        items = []
        for r in data["list"][:10]:
            item = {"rcept_no": r.get("rcept_no"),
                    "링크": f"https://dart.fss.or.kr/dsaf001/main.do?rcpNo={r.get('rcept_no')}"}
            item.update({k: v for k, v in r.items() if k not in _SKIP and v not in ("", "-", None)})
            items.append(item)
        out[label] = items
        time.sleep(0.1)
    if len(out) == 2:
        out["info"] = "해당 기간에 증자·사채·소송 주요사항보고서가 없습니다."
    out["참고"] = "항목 이름은 OpenDART 원본 필드명입니다. 자세한 내용은 rcept_no로 get_disclosure_text를 호출하세요."
    return out


# ---------------------------------------------------------------- 10. 상장 유지 점검

@mcp.tool()
def check_listing_risk(company: str) -> dict:
    """현재 시가총액을 시장별 상장 유지 시가총액 기준과 비교해 여유가 얼마나 되는지 계산합니다."""
    name, corp, stock = _find(company)
    if not corp:
        return _not_found(company)
    info = _dart("company.json", corp_code=corp) or {}
    market = {"Y": "코스피", "K": "코스닥", "N": "코넥스"}.get(info.get("corp_cls"), "알 수 없음")
    price, cap = _market_cap(stock)
    if not cap:
        sh = _shares(corp)
        if price and sh:
            cap = round(price * sh["발행주식총수"] / 1e8, 1)
    # 2026년 하반기 기준. 2027년 이후 기준은 거래소 규정 개정 결과에 따라 달라질 수 있음
    rules = {"코스피": 300, "코스닥": 200}
    out = {"회사": name, "시장": market, "현재가": price, "시가총액(억 원)": cap}
    if market in rules and cap:
        line = rules[market]
        out["현재 기준(억 원)"] = line
        out["기준 대비 여유(%)"] = round((cap / line - 1) * 100, 1)
        if price:
            out["기준선 주가(추정)"] = round(price * line / cap)
        out["판정"] = "기준 미달" if cap < line else ("주의 (여유 20% 미만)" if cap < line * 1.2 else "기준 충족")
    out["참고"] = ("2026년 하반기 기준(코스피 300억, 코스닥 200억 원)으로 계산했습니다. 30거래일 연속 미달 시 관리종목 지정, "
                 "이후 회복하지 못하면 상장폐지될 수 있습니다. 2027년 이후 기준은 거래소 개정안 확정 여부에 따라 달라지니 "
                 "한국거래소 공지를 확인하세요. 관리종목 지정 여부 자체는 공시 목록에서 확인하세요.")
    return out


# ---------------------------------------------------------------- 실행

if __name__ == "__main__":
    mcp.run(transport="streamable-http")
