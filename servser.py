"""korea-stock MCP 서버
OpenDART + 네이버 증권 기반 한국 주식 조회 도구 모음 (표준 라이브러리만 사용)
필요 환경변수: DART_API_KEY, (선택) PORT
"""
import io
import json
import math
import os
import re
import statistics
import time
import zipfile
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from datetime import date, datetime, timedelta, timezone

from mcp.server.fastmcp import FastMCP

import datastats as ds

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


DART_HINT = {"010": "등록되지 않은 인증키입니다. Render의 DART_API_KEY 값을 다시 확인하세요.",
             "011": "사용할 수 없는 인증키입니다.", "012": "접근할 수 없는 IP입니다.",
             "020": "DART 하루 요청 한도를 넘었습니다. 내일 다시 시도하세요.",
             "800": "DART 시스템 점검 중입니다.", "901": "인증키 기간이 만료됐습니다."}


class DartError(RuntimeError):
    """DART가 오류를 돌려줌('자료 없음'과 구별해야 함)"""

    def __init__(self, code, msg=""):
        super().__init__(f"DART 오류 {code}: {msg or ''} {DART_HINT.get(str(code), '')}".strip()
                         + " (자료가 없는 것이 아니라 조회에 실패했습니다.)")
        self.code = str(code)


def _dart(path, **params):
    """OpenDART JSON 호출. 데이터 없으면 None, 한도 초과·인증키 문제 등은 DartError"""
    params["crtfc_key"] = os.environ["DART_API_KEY"]
    data = json.loads(_http(f"{DART}/{path}", params))
    status = str(data.get("status"))
    if status == "000":
        return data
    if status == "013":  # 조회된 데이터 없음
        return None
    raise DartError(status, data.get("message"))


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


def _name_key(name):
    """이름 비교용: 공백·(주)·대소문자 차이를 없앰"""
    return re.sub(r"\(주\)|㈜|주식회사|\s", "", name or "").lower()


class AmbiguousCompany(ValueError):
    """이름이 여러 회사에 걸려 하나로 정할 수 없음"""

    def __init__(self, query, hits):
        hits = sorted(hits, key=lambda r: len(r[0]))
        more = f" 외 {len(hits) - 10}곳" if len(hits) > 10 else ""
        super().__init__(f"'{query}'에 회사 {len(hits)}곳이 걸립니다. 정확한 회사명이나 종목코드로 다시 조회하세요: "
                         + ", ".join(f"{n}({s})" for n, _, s in hits[:10]) + more)


def _find(company):
    """회사명 또는 6자리 종목코드 → (회사명, corp_code, 종목코드). 못 찾으면 (None, None, None).
    일부만 맞는 회사가 여럿이면 아무거나 고르지 않고 AmbiguousCompany로 후보를 알림"""
    c = (company or "").strip()
    if not c:
        return None, None, None
    corps = _corps()
    row = next((r for r in corps if c == r[2]), None)
    if row:
        return row
    key = _name_key(c)
    hits = [r for r in corps if r[0] == c] or [r for r in corps if key and _name_key(r[0]) == key] or [
        r for r in corps if key and key in _name_key(r[0])]
    if len(hits) > 1:
        raise AmbiguousCompany(c, hits)
    return hits[0] if hits else (None, None, None)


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

def _disclosure_full(rn):
    """공시 원문 전체 텍스트 (오류면 dict 반환)"""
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
    return "\n\n".join(texts)


def _snippets(full, keywords, window=400, max_hits=40):
    """키워드 주변 글을 겹치지 않게 잘라 모음"""
    spans = []
    for kw in [k.strip() for k in keywords if k.strip()]:
        for m in re.finditer(re.escape(kw), full):
            spans.append((max(0, m.start() - window // 3), min(len(full), m.end() + window), kw))
    spans.sort()
    merged = []
    for a, b, kw in spans:
        if merged and a <= merged[-1][1]:
            merged[-1][1] = max(merged[-1][1], b)
            merged[-1][2].add(kw)
        else:
            merged.append([a, b, {kw}])
    return [{"위치": a, "키워드": sorted(k), "내용": full[a:b]} for a, b, k in merged[:max_hits]], len(merged)


@mcp.tool()
def get_disclosure_text(rcept_no: str, max_chars: int = 6000, offset: int = 0, keyword: str = "") -> dict:
    """공시 접수번호(rcept_no, get_disclosures 결과에 있음)로 공시 원문 본문 텍스트를 가져옵니다.
    긴 보고서는 offset(시작 글자 위치)으로 이어 읽거나, keyword(쉼표로 여러 개, 예: '토지,담보')로
    그 단어 주변만 모아 볼 수 있습니다."""
    rn = re.sub(r"\D", "", rcept_no)
    full = _disclosure_full(rn)
    if isinstance(full, dict):
        return full
    base = {"rcept_no": rn, "링크": f"https://dart.fss.or.kr/dsaf001/main.do?rcpNo={rn}", "전체 글자수": len(full)}
    if keyword:
        hits, n = _snippets(full, keyword.split(","))
        return {**base, "찾은 곳": n, "결과": hits or None}
    limit = max(1000, min(max_chars, 20000))
    off = max(0, min(int(offset), len(full)))
    return {**base, "시작": off, "본문": full[off:off + limit], "다음 offset": off + limit if off + limit < len(full) else None}


PROPERTY_KW = ["유형자산의 변동", "유형자산 변동", "토지", "건물", "투자부동산", "사용권자산", "담보제공", "담보로 제공",
               "근저당", "질권", "공정가치", "재평가", "감정평가", "처분예정", "매각예정", "소재지"]


@mcp.tool()
def get_property_notes(rcept_no: str, extra: str = "") -> dict:
    """사업·분기·반기보고서에서 부동산 관련 부분(유형자산 변동, 토지·건물 장부가, 투자부동산, 사용권자산,
    담보 제공·근저당, 재평가·공정가치, 매각예정)만 모아 보여 줍니다. extra에 쉼표로 단어를 더 넣을 수 있습니다(예: '강릉,평택')."""
    rn = re.sub(r"\D", "", rcept_no)
    full = _disclosure_full(rn)
    if isinstance(full, dict):
        return full
    kws = PROPERTY_KW + [k for k in extra.split(",") if k.strip()]
    hits, n = _snippets(full, kws, window=500, max_hits=30)
    return {"rcept_no": rn, "링크": f"https://dart.fss.or.kr/dsaf001/main.do?rcpNo={rn}", "전체 글자수": len(full),
            "찾은 곳": n, "결과": hits or None,
            "참고": "찾은 곳이 많으면 앞 30곳만 보여 줍니다. 더 보려면 get_disclosure_text의 keyword로 좁혀 보세요."}


# ---------------------------------------------------------------- 8. 기간별 주가

def _price_rows(stock, n):
    """네이버 차트에서 최근 n거래일 일봉 [{날짜, 시가, 고가, 저가, 종가, 거래량}] (오래된 날부터)"""
    raw = _http("https://fchart.stock.naver.com/sise.nhn",
                {"symbol": stock, "timeframe": "day", "count": n, "requestType": 0}).decode("euc-kr", "ignore")
    rows = []
    for m in re.finditer(r'data="([^"]+)"', raw):
        p = m.group(1).split("|")
        if len(p) >= 6:
            rows.append({"날짜": p[0], "시가": _num(p[1]), "고가": _num(p[2]), "저가": _num(p[3]),
                         "종가": _num(p[4]), "거래량": _num(p[5])})
    return rows


@mcp.tool()
def get_price_history(company: str, days: int = 250) -> dict:
    """최근 N거래일(기본 250일, 최대 1000일)의 일별 시가·고가·저가·종가·거래량을 가져옵니다. 요약 통계도 함께 줍니다."""
    name, _, stock = _find(company)
    if not stock:
        return _not_found(company)
    rows = _price_rows(stock, max(5, min(days, 1000)))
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
    out, failed = {"회사": name, "기간": f"{start} ~ {end}"}, []
    for label, path in _EVENTS.items():
        try:
            data = _dart(path, corp_code=corp, bgn_de=start.strftime("%Y%m%d"), end_de=end.strftime("%Y%m%d"))
        except Exception as ex:
            failed.append(f"{label}: {ex}")
            continue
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
    if failed:
        out["조회에 실패한 항목(없다는 뜻이 아님)"] = failed
    elif len(out) == 2:
        out["info"] = "해당 기간에 증자·사채·소송 주요사항보고서가 없습니다."
    out["참고"] = "항목 이름은 OpenDART 원본 필드명입니다. 자세한 내용은 rcept_no로 get_disclosure_text를 호출하세요."
    return out


# ---------------------------------------------------------------- 10. 상장 유지 점검

PROFIT_RULE_FROM = date(2027, 1, 1)   # 시가총액+이익 복합요건 시행일(2026-12-16 금융위 의결)
CAP_RAISE_FROM = date(2028, 1, 1)     # 시가총액 기준 상향일
PROFIT_LINE = {"코스피": 30, "코스닥": 10}  # 법인세차감전계속사업이익, 억 원 이상


def _today_kst():
    """Render 서버 시계는 UTC라 한국 날짜로 바꿈"""
    return datetime.now(timezone(timedelta(hours=9))).date()


def cap_line(market, day):
    """그날 적용되는 상장 유지 시가총액 기준(억 원)"""
    return ({"코스피": 500, "코스닥": 300} if day >= CAP_RAISE_FROM else {"코스피": 300, "코스닥": 200}).get(market)


def profit_test(market, cfs, ofs):
    """세전이익(억 원)이 이익요건을 충족하는지 True/False, 자료가 없거나 갈리면 None.
    코스피는 연결 우선. 코스닥은 연결·별도 적용을 확인하지 못해 둘의 결과가 다르면 None"""
    line = PROFIT_LINE[market]
    if market == "코스피":
        v = cfs if cfs is not None else ofs
        return None if v is None else v >= line
    res = {v >= line for v in (cfs, ofs) if v is not None}
    return res.pop() if len(res) == 1 else None


def listing_verdict(cap, line, day, profit_ok):
    """시가총액·이익요건 → 판정 문장"""
    if cap >= line:
        return "주의 (여유 20% 미만)" if cap < line * 1.2 else "기준 충족"
    if day < PROFIT_RULE_FROM:
        after = {True: "이익요건 충족으로 지정 제외 대상", False: "이익요건도 미달", None: "이익요건 확인 필요"}[profit_ok]
        return f"기준 미달 (2027-01-01 새 규정에서는 {after})"
    return {True: "시가총액은 미달이지만 이익요건 충족 (관리종목 지정 제외 대상)",
            False: "기준 미달 (시가총액·이익요건 모두 미달)",
            None: "시가총액 미달, 이익요건 확인 필요"}[profit_ok]


def _pretax_profit(corp):
    """가장 최근 사업보고서의 법인세차감전 순이익 → (연도, 연결 억 원, 별도 억 원)"""
    this = _today_kst().year
    for y in (this - 1, this - 2):
        data = _dart("fnlttSinglAcnt.json", corp_code=corp, bsns_year=str(y), reprt_code="11011")
        if not data:
            continue
        got = {}
        for r in data["list"]:
            nm = re.sub(r"\s|\(손실\)", "", r.get("account_nm", ""))
            if nm in ("법인세차감전순이익", "법인세비용차감전순이익", "법인세비용차감전계속사업이익", "법인세차감전계속사업이익"):
                got.setdefault(r.get("fs_div"), _eok(r.get("thstrm_amount")))
        return y, got.get("CFS"), got.get("OFS")
    return None, None, None


@mcp.tool()
def check_listing_risk(company: str) -> dict:
    """현재 시가총액을 시장별 상장 유지 기준과 비교해 여유가 얼마나 되는지 계산합니다.
    2027-01-01부터 시행되는 이익요건(세전이익 코스피 30억·코스닥 10억 원 이상이면 시총 미달이어도 지정 제외)도 함께 봅니다."""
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
    today = _today_kst()
    out = {"회사": name, "시장": market, "현재가": price, "시가총액(억 원)": cap}
    line = cap_line(market, today)
    if line and cap:
        year, cfs, ofs = _pretax_profit(corp)
        ok = profit_test(market, cfs, ofs)
        out["현재 기준(억 원)"] = line
        out["기준 대비 여유(%)"] = round((cap / line - 1) * 100, 1)
        if price:
            out["기준선 주가(추정)"] = round(price * line / cap)
        out["이익요건"] = {
            "사업연도": year, "세전이익 연결(억 원)": cfs, "세전이익 별도(억 원)": ofs, "기준(억 원 이상)": PROFIT_LINE[market],
            "충족": {True: "충족", False: "미달", None: "확인 필요(자료 없음 또는 연결·별도 결과가 다름)"}[ok],
            "시행": "시행 중" if today >= PROFIT_RULE_FROM else "2027-01-01부터",
        }
        out["판정"] = listing_verdict(cap, line, today, ok)
        if today < CAP_RAISE_FROM:
            up = cap_line(market, CAP_RAISE_FROM)
            out["2028-01-01 상향 기준(억 원)"] = up
            out["상향 기준 대비 여유(%)"] = round((cap / up - 1) * 100, 1)
    if price and price < 1000:
        out["동전주 주의"] = "주가 1,000원 미만 요건은 따로 적용되며, 이익요건을 충족해도 면제되지 않습니다."
    out["참고"] = ("오늘 하루 시가총액으로 본 판정입니다. 실제 지정은 30거래일 연속 미달 기준입니다. "
                 "2027-01-01부터 지정 후 120거래일 안에 '10거래일 연속'과 '누적 30거래일' 기준 이상을 모두 채우면 회복으로 봅니다. "
                 "이익은 DART의 법인세차감전 순이익으로, 규정의 '계속사업이익'과 다를 수 있습니다(중단사업이 있는 회사). "
                 "관리종목 지정 여부는 공시 목록과 한국거래소에서 확인하세요.")
    return out


# ---------------------------------------------------------------- 10-1. 관리종목 지정 위험 예측 (학습 모델)

@mcp.tool()
def predict_listing_risk(company: str) -> dict:
    """최근 사업보고서 재무로 앞으로 약 1년 안에 관리종목으로 지정될 확률을 학습 모델로 계산합니다.
    과거 관리종목 지정 사례로 학습한 로지스틱 회귀 모델이며, 위험을 높인 요인도 함께 보여 줍니다."""
    import listing_model as lm

    model = lm.load_model()
    if not model:
        return {"error": "아직 학습된 모델이 없습니다. GitHub Actions의 '관리종목 위험 모델 학습'을 먼저 실행하세요."}
    name, corp, stock = _find(company)
    if not corp:
        return _not_found(company)
    info = _dart("company.json", corp_code=corp) or {}
    cls = info.get("corp_cls")
    rows, year = None, None
    for y in (date.today().year - 1, date.today().year - 2):
        data = _dart("fnlttMultiAcnt.json", corp_code=corp, bsns_year=y, reprt_code="11011")
        if data and data.get("list"):
            rows, year = data["list"], y
            break
    if not rows:
        return {"회사": name, "error": "최근 2년 사업보고서 재무를 찾지 못했습니다."}
    amts = lm.amounts_from_rows(rows)
    feat = lm.features(amts, cls)
    if feat is None:
        return {"회사": name, "error": "매출·영업이익·자본 등 필요한 재무 항목이 빠져 있어 계산할 수 없습니다."}
    p, contrib = lm.predict(feat, model)
    base = model["base_rate"]

    recent = []
    lst = _dart("list.json", corp_code=corp, bgn_de=(date.today() - timedelta(days=400)).strftime("%Y%m%d"),
                end_de=date.today().strftime("%Y%m%d"), page_count=100) or {}
    for r in lst.get("list", []):
        n = r.get("report_nm", "").replace(" ", "")
        if "관리종목" in n:
            recent.append(f"{r['rcept_dt']} {r['report_nm'].strip()}")

    cur = amts.get(0, {})
    out = {
        "회사": name,
        "시장": {"Y": "코스피", "K": "코스닥"}.get(cls, "기타"),
        "기준 사업보고서": f"{year}년",
        "지정 확률(%)": round(p * 100, 1),
        "전체 평균(%)": round(base * 100, 1),
        "평균 대비(배)": round(p / base, 1) if base else None,
        "위험 등급": lm.grade(p, base),
        "위험을 높인 요인": [f"{lm.describe(n, feat, model)} ({c:+.2f})" for n, c in contrib[:3] if c > 0],
        "위험을 낮춘 요인": [f"{lm.describe(n, feat, model)} ({c:+.2f})" for n, c in contrib[::-1][:3] if c < 0],
        "사용한 재무(억 원)": {kr: round(cur[k], 1) for k, kr in (("rev", "매출액"), ("op", "영업이익"), ("pbt", "세전이익"),
                                                    ("equity", "자본총계"), ("capital", "자본금"), ("assets", "자산총계")) if k in cur},
        "모델": {
            "학습일": model["trained_at"],
            "학습 기간": f"{model['years'][0]}~{model['years'][1]}년 사업보고서",
            "학습 표본": f"{model['samples']}건 (지정 {model['positives']}건)",
            "검증 AUC": model["validation"]["auc"],
            "상위 10% 포착률": model["validation"]["top10pct_capture"],
        },
        "참고": ("과거 재무 패턴으로 낸 통계적 추정입니다. 감사의견, 불성실공시, 시가총액 미달, 횡령·배임처럼 "
                 "재무에 안 나타나는 사유는 반영되지 않습니다. 시가총액 기준은 check_listing_risk로 따로 확인하세요."),
    }
    if recent:
        out["최근 관리종목 관련 공시"] = recent[:5]
        out["주의"] = "최근 1년 안에 관리종목 관련 공시가 있어, 모델 확률보다 실제 공시를 우선 보세요."
    return out


# ---------------------------------------------------------------- 11. 여러 해 재무 추세

_TREND_KEYS = [
    ("매출액", ["매출액", "수익(매출액)", "영업수익"]),
    ("영업이익", ["영업이익", "영업이익(손실)"]),
    ("당기순이익", ["당기순이익", "당기순이익(손실)"]),
    ("자산총계", ["자산총계"]),
    ("부채총계", ["부채총계"]),
    ("자본총계", ["자본총계"]),
]
_TREND_COLS = (("thstrm_amount", 0), ("frmtrm_amount", 1), ("bfefrmtrm_amount", 2))


def trend_table(reports):
    """reports: [(사업연도, rows)] 최신 보고서부터. 한 보고서에 3개년이 들어 있으므로 연도별 표로 합침.
    같은 연도가 여러 보고서에 있으면 최신 보고서 값(재작성 반영)을 씀. → ({연도: {항목: 억 원}}, 기준, 재작성 목록)"""
    if not reports:
        return {}, None, []
    first = reports[0][1]
    basis = "CFS" if any(r.get("fs_div") == "CFS" for r in first) else "OFS"
    table, used, restated = {}, set(), []
    for yy, rows in reports:
        pick = [r for r in rows if r.get("fs_div") == basis]
        if not pick:
            pick = [r for r in rows if r.get("fs_div") != basis]
            if pick:
                used.add(pick[0].get("fs_div"))
        else:
            used.add(basis)
        for label, names in _TREND_KEYS:
            row = next((r for r in pick if r.get("account_nm", "").replace(" ", "") in names), None)
            if not row:
                continue
            for col, back in _TREND_COLS:
                v = _eok(row.get(col))
                if v is None:
                    continue
                y = yy - back
                cur = table.setdefault(y, {}).get(label)
                if cur is None:
                    table[y][label] = v
                elif label in ("매출액", "영업이익", "당기순이익", "자본총계") and abs(cur - v) > max(abs(cur), 1) * 0.01:
                    restated.append(f"{y}년 {label}: 처음 보고 {v} → 나중 보고 {cur}")
    label = {"CFS": "연결", "OFS": "별도"}
    basis_txt = "·".join(label[b] for b in sorted(used, key=lambda b: b != basis) if b in label) or label[basis]
    return table, basis_txt, restated


def trend_analysis(table, n_years):
    """연도별 표 → (연도별 지표, 요약, 눈여겨볼 점)"""
    years = sorted(table)[-n_years:]
    rows, flags = [], []
    prev = table.get(years[0] - 1, {}) if years else {}
    for y in years:
        v = table[y]
        rev, op, ni, eq, debt = (v.get(k) for k in ("매출액", "영업이익", "당기순이익", "자본총계", "부채총계"))
        eq_avg = (eq + prev["자본총계"]) / 2 if eq is not None and prev.get("자본총계") else eq
        rows.append({
            "연도": y, **v,
            "매출 증가율(%)": ds.rnd(ds.growth(rev, prev.get("매출액")), 1),
            "영업이익 증가율(%)": ds.rnd(ds.growth(op, prev.get("영업이익")), 1),
            "영업이익률(%)": ds.rnd(ds.ratio(op, rev, 100), 1),
            "순이익률(%)": ds.rnd(ds.ratio(ni, rev, 100), 1),
            "ROE(%)": ds.rnd(ds.ratio(ni, eq_avg, 100), 1) if eq_avg and eq_avg > 0 else None,
            "부채비율(%)": ds.rnd(ds.ratio(debt, eq, 100), 1) if eq and eq > 0 else None,
        })
        prev = v
    if not rows:
        return [], {}, []
    col = lambda k: [r.get(k) for r in rows]
    span = years[-1] - years[0]
    margins = ds.clean(col("영업이익률(%)"))
    rev_slope = ds.slope(col("매출액"))
    m_slope = ds.slope(col("영업이익률(%)"))
    summary = {
        "기간": f"{years[0]}~{years[-1]} ({len(years)}년)",
        "매출 연평균 성장률(CAGR, %)": ds.rnd(ds.cagr(rows[0].get("매출액"), rows[-1].get("매출액"), span), 1),
        "영업이익 연평균 성장률(CAGR, %)": ds.rnd(ds.cagr(rows[0].get("영업이익"), rows[-1].get("영업이익"), span), 1),
        "자본 연평균 성장률(CAGR, %)": ds.rnd(ds.cagr(rows[0].get("자본총계"), rows[-1].get("자본총계"), span), 1),
        "영업흑자 연수": f"{sum(1 for x in col('영업이익') if (x or 0) > 0)}/{len(rows)}년",
        "영업이익률 분포(%)": {k: v for k, v in ds.describe(margins, 1).items()
                          if k in ("개수", "평균", "중앙값", "표준편차", "최소", "최대")},
        "매출 추세(직선 기울기, 억 원/년)": ds.rnd(rev_slope, 1),
        "영업이익률 추세(%p/년)": ds.rnd(m_slope, 2),
        "매출 연속 증감": ds.streak(col("매출액")),
        "영업이익 연속 증감": ds.streak(col("영업이익")),
    }
    if len(margins) >= 3:
        sd = summary["영업이익률 분포(%)"].get("표준편차") or 0
        summary["이익 안정성"] = "안정적" if sd < 3 else "보통" if sd < 7 else "들쭉날쭉"
    # 눈여겨볼 점
    for r, p in zip(rows[1:], rows[:-1]):
        g = r["매출 증가율(%)"]
        if g is not None and abs(g) >= 50:
            flags.append(f"{r['연도']}년 매출이 {g:+.0f}% 바뀌었습니다(인수·합병, 사업 정리, 일회성 매출 여부 확인).")
        a, b = p.get("영업이익"), r.get("영업이익")
        if a is not None and b is not None and (a > 0) != (b > 0) and (a or b):
            flags.append(f"{r['연도']}년 영업이익이 {'흑자→적자' if a > 0 else '적자→흑자'}로 바뀌었습니다.")
        e0, e1 = p.get("자본총계"), r.get("자본총계")
        if e0 and e1 is not None and e0 > 0 and e1 < e0 * 0.8:
            flags.append(f"{r['연도']}년 자본이 {e0}억 → {e1}억으로 20% 넘게 줄었습니다.")
    for r in rows:
        op, ni = r.get("영업이익"), r.get("당기순이익")
        if op and ni and op > 0 and ni > op * 1.5:
            flags.append(f"{r['연도']}년 순이익({ni}억)이 영업이익({op}억)보다 훨씬 큽니다(영업외 일회성 이익 가능성).")
        if op and ni is not None and op > 0 and ni < 0:
            flags.append(f"{r['연도']}년 영업흑자인데 순손실입니다(영업외 손실·손상차손 확인).")
        if r.get("자본총계") is not None and r["자본총계"] <= 0:
            flags.append(f"{r['연도']}년 자본총계가 0 이하입니다(완전 자본잠식).")
    if len(margins) >= 4:
        last = rows[-1].get("영업이익률(%)")
        prior = margins[:-1]
        # 몇 해 값이 거의 같으면 퍼짐이 0에 가까워 z가 과장되므로 최소 1%p로 잡음
        sc = max(ds.robust_scale(prior) or 0, 1.0)
        z = (last - statistics.median(prior)) / sc if last is not None else None
        if z is not None and abs(z) >= 3 and abs(last - statistics.median(prior)) >= 3:
            flags.append(f"최근 영업이익률 {last}%가 지난 몇 해와 동떨어진 값입니다(강건 z점수 {z:+.1f}). "
                         "일회성 요인인지 확인하세요.")
    s = summary["매출 연속 증감"]
    if s <= -3:
        flags.append(f"매출이 {-s}년 연속 줄었습니다.")
    s = summary["영업이익 연속 증감"]
    if s <= -3:
        flags.append(f"영업이익이 {-s}년 연속 줄었습니다.")
    return rows, summary, flags or ["특별히 튀는 값은 없습니다."]


@mcp.tool()
def get_financial_trend(company: str, years: int = 6) -> dict:
    """여러 해(기본 6년, 3~9년) 연간 재무 추세를 한 표로 보여주고 통계로 요약합니다.
    매출·영업이익·순이익·자산·부채·자본(억 원)과 증가율·영업이익률·순이익률·ROE·부채비율,
    연평균 성장률(CAGR), 영업이익률의 평균·중앙값·표준편차(이익 안정성), 직선 추세, 연속 증감,
    급변·흑자/적자 전환·영업외 이익·자본 감소·튀는 값 같은 눈여겨볼 점을 함께 줍니다."""
    name, corp, _ = _find(company)
    if not corp:
        return _not_found(company)
    n = max(3, min(years, 9))
    latest = None
    for y in (date.today().year, date.today().year - 1, date.today().year - 2):
        data = _dart("fnlttSinglAcnt.json", corp_code=corp, bsns_year=str(y), reprt_code="11011")
        if data:
            latest = (y, data["list"])
            break
    if not latest:
        return {"error": f"{name}의 사업보고서 재무제표를 찾지 못했습니다."}
    reports = [latest]
    # 한 보고서에 3개년 → 2년 간격으로 한 해씩 겹치게 받아 재작성(수정) 여부도 확인.
    # 첫 해 증가율을 내려고 n+1년치를 모음
    low, y = latest[0] - 2, latest[0] - 2
    while latest[0] - low + 1 < n + 1 and y >= 2015:
        data = _dart("fnlttSinglAcnt.json", corp_code=corp, bsns_year=str(y), reprt_code="11011")
        if data:
            reports.append((y, data["list"]))
        low, y = y - 2, y - 2
        time.sleep(0.1)
    table, basis, restated = trend_table(reports)
    rows, summary, flags = trend_analysis(table, n)
    if restated:
        flags.append("이전 보고서와 숫자가 달라진(재작성된) 해가 있습니다: " + "; ".join(restated[:5]))
    if basis and "·" in basis:
        flags.append(f"연도에 따라 {basis} 재무제표가 섞여 있어 추세 비교에 주의하세요.")
    return {
        "회사": name, "기준": f"사업보고서({basis} 재무제표)", "단위": "억 원",
        "연도별": rows, "요약": summary, "눈여겨볼 점": flags,
        "참고": ("CAGR은 처음·끝 해가 모두 양수일 때만 계산합니다. 증가율은 직전 해가 적자면 비우고, "
               "ROE는 순이익 ÷ 기초·기말 평균 자본입니다. 같은 해 숫자는 가장 최근 보고서(재작성 반영) 값을 씁니다. "
               "추세·이상값은 과거 몇 해만으로 본 통계라 원인은 공시로 확인하세요."),
    }


# ---------------------------------------------------------------- 12. 주가 통계

def price_stats(rows):
    """일봉 rows(오래된 날부터) → 변동성·최대낙폭·이동평균·이상 거래일 등"""
    rows = [r for r in rows if r.get("종가")]
    if len(rows) < 20:
        return {"error": "통계를 내기에 거래일이 너무 적습니다(20일 미만)."}
    closes = [r["종가"] for r in rows]
    vols = [r.get("거래량") or 0 for r in rows]
    rets = [closes[i] / closes[i - 1] - 1 for i in range(1, len(closes))]
    logs = [math.log(1 + x) for x in rets if x > -1]
    last = closes[-1]
    # 최대 낙폭
    peak_i, mdd, mdd_peak, mdd_low = 0, 0.0, 0, 0
    for i, c in enumerate(closes):
        if c > closes[peak_i]:
            peak_i = i
        dd = c / closes[peak_i] - 1
        if dd < mdd:
            mdd, mdd_peak, mdd_low = dd, peak_i, i
    recovered = max(closes[mdd_low:]) >= closes[mdd_peak] if mdd < 0 else None
    top = max(range(len(closes)), key=lambda i: closes[i])
    ma = {}
    for w in (20, 60, 120):
        if len(closes) >= w:
            m = sum(closes[-w:]) / w
            ma[f"{w}일"] = {"이동평균": round(m), "현재가 괴리(%)": round((last / m - 1) * 100, 1)}
    order = ""
    if len(ma) == 3:
        a, b, c = (ma[k]["이동평균"] for k in ("20일", "60일", "120일"))
        order = "정배열(20>60>120, 상승 흐름)" if a > b > c else "역배열(20<60<120, 하락 흐름)" if a < b < c else "섞임"
    lo, hi = min(closes), max(closes)
    # 큰 가격 변동일: 수익률의 강건 z점수
    sc = ds.robust_scale(rets)
    med = sorted(rets)[len(rets) // 2]
    big = []
    for i, x in enumerate(rets, start=1):
        z = (x - med) / sc if sc else None
        if z is not None and abs(z) >= 4:
            base = sorted(vols[max(0, i - 20):i])
            vm = base[len(base) // 2] if base else 0
            big.append({"날짜": rows[i]["날짜"], "등락률(%)": round(x * 100, 1), "강건 z": round(z, 1),
                        "거래량 배수(직전 20일 중앙값 대비)": round(vols[i] / vm, 1) if vm else None})
    big.sort(key=lambda b: -abs(b["강건 z"]))
    # 거래량 급증일: 직전 20거래일 중앙값의 3배 이상
    spikes = []
    for i in range(20, len(rows)):
        base = sorted(vols[i - 20:i])
        vm = base[10]
        if vm and vols[i] >= vm * 3:
            spikes.append({"날짜": rows[i]["날짜"], "거래량": vols[i], "배수": round(vols[i] / vm, 1),
                           "등락률(%)": round(rets[i - 1] * 100, 1)})
    spikes.sort(key=lambda s: -s["배수"])
    # 데이터 점검
    checks = []
    zero = [r["날짜"] for r in rows if not r.get("거래량")]
    if zero:
        checks.append(f"거래량 0인 날 {len(zero)}일(거래정지 가능성): {', '.join(zero[-5:])}")
    jumps = [rows[i]["날짜"] for i, x in enumerate(rets, start=1) if abs(x) > 0.31]
    if jumps:
        checks.append(f"하루 ±30%를 넘는 변동 {len(jumps)}일(가격제한폭 초과 → 감자·분할·권리락 조정 여부 확인): "
                      + ", ".join(jumps[-5:]))
    dates = [r["날짜"] for r in rows]
    if len(set(dates)) != len(dates):
        checks.append("같은 날짜가 두 번 들어 있습니다(원본 데이터 오류).")
    vol20 = sum(vols[-20:]) / 20
    vmed = ds.pctile(vols, 50) or 0
    return {
        "기간": f"{rows[0]['날짜']} ~ {rows[-1]['날짜']} ({len(rows)}거래일)",
        "현재가": last,
        "수익률·위험": {
            "기간 수익률(%)": round((last / closes[0] - 1) * 100, 1),
            "연환산 변동성(%)": round(statistics.stdev(logs) * math.sqrt(252) * 100, 1) if len(logs) > 1 else None,
            "상승일 비율(%)": round(sum(1 for x in rets if x > 0) / len(rets) * 100, 1),
            "일간 등락률 분포(%)": {k: ds.rnd(v * 100 if isinstance(v, float) else v, 2)
                              for k, v in ds.describe(rets, 6).items()
                              if k in ("중앙값", "하위10%", "상위10%", "최소", "최대")},
        },
        "최대 낙폭": {
            "낙폭(%)": round(mdd * 100, 1),
            "고점 날짜": rows[mdd_peak]["날짜"] if mdd < 0 else None,
            "저점 날짜": rows[mdd_low]["날짜"] if mdd < 0 else None,
            "고점 회복": recovered,
            "현재 기간 고점 대비(%)": round((last / closes[top] - 1) * 100, 1),
        },
        "기간 내 위치(%)": round((last - lo) / (hi - lo) * 100, 1) if hi > lo else None,
        "이동평균": ma, "이동평균 배열": order or None,
        "거래량": {"기간 중앙값": round(vmed), "최근 20일 평균": round(vol20),
                "최근 20일 ÷ 기간 중앙값": round(vol20 / vmed, 2) if vmed else None},
        "큰 가격 변동일(상위 10)": big[:10],
        "거래량 급증일(상위 10)": spikes[:10],
        "데이터 점검": checks or ["이상 없음"],
    }


@mcp.tool()
def get_price_stats(company: str, days: int = 250) -> dict:
    """최근 N거래일(기본 250일, 60~1000일) 주가를 통계로 요약합니다.
    연환산 변동성, 최대 낙폭(MDD)과 고점 회복 여부, 20·60·120일 이동평균 괴리와 배열, 기간 내 위치,
    평소와 동떨어진 큰 가격 변동일(강건 z점수 4 이상), 거래량 급증일(직전 20일 중앙값의 3배 이상),
    거래정지·가격 조정 의심 같은 데이터 점검을 줍니다. 일별 원자료는 get_price_history로 보세요."""
    name, _, stock = _find(company)
    if not stock:
        return _not_found(company)
    rows = _price_rows(stock, max(60, min(days, 1000)))
    if not rows:
        return {"error": f"{name}의 주가 이력을 가져오지 못했습니다."}
    out = {"회사": name, **price_stats(rows)}
    out["참고"] = ("수정주가 기준입니다. 강건 z점수는 평균 대신 중앙값과 중앙값 절대편차로 계산해 몇몇 큰 날에 휘둘리지 않습니다. "
                 "큰 변동일·거래량 급증일은 공시(get_disclosures)와 날짜를 맞춰 보세요. 투자 권유가 아닙니다.")
    return out


# ---------------------------------------------------------------- 실행

if __name__ == "__main__":
    mcp.run(transport="streamable-http")
