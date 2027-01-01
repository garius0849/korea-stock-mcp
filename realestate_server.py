"""부동산 정보 MCP 서버 (Render 배포용)
국토교통부 실거래가(매매·전월세) 공개 API로 지역·단지별 시세를 조회합니다. 표준 라이브러리 + mcp만 사용.
필요 환경변수: DATA_GO_KR_KEY (공공데이터포털 일반 인증키, Decoding/Encoding 둘 다 가능), (선택) PORT

공공데이터포털에서 '활용신청'이 필요한 API (같은 인증키로 각각 신청)
  - 국토교통부_아파트 매매 실거래가 상세 자료
  - 국토교통부_아파트 전월세 실거래가 자료
  - (선택) 오피스텔 매매/전월세, 연립다세대 매매/전월세, 단독/다가구 매매/전월세, 토지 매매
  - 행정안전부_법정동코드 (지역 이름 → 코드 찾기용. 없으면 서울 25개 구만 이름으로 찾음)

도구
  1. find_region       지역 이름 → 시군구 코드(5자리)
  2. get_trades        매매 실거래 목록 (아파트·오피스텔·연립다세대·단독다가구·토지)
  3. get_rents         전세·월세 실거래 목록
  4. price_trend       단지(또는 지역 전체)의 월별 매매가 중앙값·평당가 추이
  5. jeonse_ratio      단지별·면적별 전세가율(전세 중앙값 ÷ 매매 중앙값)
  6. region_summary    한 달 지역 요약: 거래량·가격 분포·거래 많은 단지·최고가·해제 건수

지도 앱(docs/map)용 웹 주소 /api/building, /api/nearby(매매), /api/rents(전월세), /api/price(시세 찾기) 도 같이 엽니다(아래 '지도 앱용' 부분).
  - 건축물대장: 국토교통부_건축HUB_건축물대장정보 서비스 활용신청 필요(자동승인)
"""
import os
import re
import json
import statistics as st
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from datetime import date

from mcp.server.fastmcp import FastMCP

PORT = int(os.environ.get("PORT", 8000))
mcp = FastMCP("korea-realestate", host="0.0.0.0", port=PORT)

BASE = "https://apis.data.go.kr/1613000"
PYEONG = 3.305785
NOTE = "국토교통부 실거래 신고 자료 기준(신고 기한 30일이라 최근 한 달은 덜 들어와 있을 수 있음). 참고용이며 투자 자문이 아닙니다."

# 종류별 (매매 경로, 전월세 경로)
KINDS = {
    "아파트": ("RTMSDataSvcAptTradeDev/getRTMSDataSvcAptTradeDev", "RTMSDataSvcAptRent/getRTMSDataSvcAptRent"),
    "오피스텔": ("RTMSDataSvcOffiTrade/getRTMSDataSvcOffiTrade", "RTMSDataSvcOffiRent/getRTMSDataSvcOffiRent"),
    # 연립다세대 매매만 끝에 2가 붙은 새 주소(2026년 12월에 바뀜). 옛 주소는 활용신청을 해도 403
    "연립다세대": ("RTMSDataSvcRHTrade2/getRTMSDataSvcRHTrade2", "RTMSDataSvcRHRent/getRTMSDataSvcRHRent"),
    "단독다가구": ("RTMSDataSvcSHTrade/getRTMSDataSvcSHTrade", "RTMSDataSvcSHRent/getRTMSDataSvcSHRent"),
    "토지": ("RTMSDataSvcLandTrade/getRTMSDataSvcLandTrade", None),
    "상업업무용": ("RTMSDataSvcNrgTrade/getRTMSDataSvcNrgTrade", None),
    "공장창고": ("RTMSDataSvcInduTrade/getRTMSDataSvcInduTrade", None),
}
ALIAS = {"아파트": "아파트", "apt": "아파트", "오피스텔": "오피스텔", "빌라": "연립다세대", "연립": "연립다세대",
         "다세대": "연립다세대", "연립다세대": "연립다세대", "단독": "단독다가구", "다가구": "단독다가구",
         "단독다가구": "단독다가구", "주택": "단독다가구", "토지": "토지", "땅": "토지",
         "대지": "토지", "임야": "토지", "전": "토지", "답": "토지",
         "상업업무용": "상업업무용", "상업": "상업업무용", "업무": "상업업무용", "상가": "상업업무용",
         "빌딩": "상업업무용", "근린생활": "상업업무용",
         "공장창고": "공장창고", "공장": "공장창고", "창고": "공장창고", "공장·창고": "공장창고", "공장/창고": "공장창고"}

# 지목 이름 → 실거래 자료에 적힌 지목
JIMOK = {"대지": "대", "대": "대", "임야": "임야", "산": "임야", "전": "전", "밭": "전", "답": "답", "논": "답",
         "잡종지": "잡종지", "공장용지": "공장용지", "창고용지": "창고용지", "과수원": "과수원", "목장용지": "목장용지",
         "도로": "도로", "주차장": "주차장", "주유소용지": "주유소용지", "학교용지": "학교용지", "구거": "구거",
         "하천": "하천", "제방": "제방", "유지": "유지", "묘지": "묘지", "종교용지": "종교용지", "체육용지": "체육용지"}

# 법정동코드 API가 안 될 때 쓰는 서울 25개 구 코드
SEOUL = {"종로구": "11110", "중구": "11140", "용산구": "11170", "성동구": "11200", "광진구": "11215",
         "동대문구": "11230", "중랑구": "11260", "성북구": "11290", "강북구": "11305", "도봉구": "11320",
         "노원구": "11350", "은평구": "11380", "서대문구": "11410", "마포구": "11440", "양천구": "11470",
         "강서구": "11500", "구로구": "11530", "금천구": "11545", "영등포구": "11560", "동작구": "11590",
         "관악구": "11620", "서초구": "11650", "강남구": "11680", "송파구": "11710", "강동구": "11740"}

# ================================================================ 공통 함수


def _key():
    k = os.environ.get("DATA_GO_KR_KEY", "").strip().strip("'\"").strip()
    if not k:
        raise RuntimeError("Render 환경변수 DATA_GO_KR_KEY가 비어 있습니다.")
    # Encoding 키(%2B 등 포함)를 넣었어도 한 번 풀어서 쓰면 이중 인코딩이 안 됨
    return urllib.parse.unquote(k) if "%" in k else k


def _get(url, params, timeout=25):
    q = urllib.parse.urlencode(params)
    req = urllib.request.Request(f"{url}?{q}", headers={"User-Agent": "Mozilla/5.0"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.read()
    except urllib.error.HTTPError as e:  # 포털이 본문에 적어 준 거절 이유를 오류에 붙임(인증키는 가림)
        try:
            why = re.sub(r"<[^>]*>|\s+", " ", e.read(2000).decode("utf-8", "ignore")).strip()
        except Exception:
            why = ""
        key = str(params.get("serviceKey") or "")
        for k in {key, urllib.parse.quote(key, safe=""), urllib.parse.quote_plus(key)} - {""}:
            why = why.replace(k, "(인증키)")
        if why:
            e.msg = f"{e.msg} ({why[:200]})"
        raise


GW_HINT = {
    "SERVICE_KEY_IS_NOT_REGISTERED_ERROR": "등록되지 않은 인증키입니다. DATA_GO_KR_KEY 값을 확인하세요(승인 직후면 1~2시간 뒤 다시).",
    "SERVICE_ACCESS_DENIED_ERROR": "이 API를 활용신청하지 않았습니다. 공공데이터포털에서 해당 API 활용신청을 하세요.",
    "PERMISSION_DENIED": "이 API를 활용신청하지 않았습니다. 공공데이터포털에서 해당 API 활용신청을 하세요.",
    "LIMITED_NUMBER_OF_SERVICE_REQUESTS_EXCEEDS_ERROR": "오늘 호출 한도를 넘었습니다.",
}


def _check_error(raw):
    """XML 응답에서 오류를 찾아 사람이 읽을 문장으로 예외를 냄"""
    txt = raw[:2000].decode("utf-8", "ignore")
    for tag in ("returnAuthMsg", "errMsg"):
        m = re.search(rf"<{tag}>([^<]+)</{tag}>", txt)
        if m and m.group(1).strip() not in ("NORMAL SERVICE", "NORMAL_SERVICE"):
            msg = m.group(1).strip()
            raise RuntimeError(f"공공데이터포털 오류: {msg}. {GW_HINT.get(msg, '')}".strip())
    code = re.search(r"<resultCode>([^<]+)</resultCode>", txt)
    if code and code.group(1) not in ("000", "00"):
        msg = re.search(r"<resultMsg>([^<]+)</resultMsg>", txt)
        m = msg.group(1) if msg else ""
        raise RuntimeError(f"실거래가 API 오류 {code.group(1)}: {m}. {GW_HINT.get(m, '')}".strip())
    if not txt.lstrip().startswith("<"):
        raise RuntimeError(f"예상하지 못한 응답: {txt[:200]}")


def _fetch(path, lawd, ym):
    """한 지역·한 달 거래를 모두 가져와 dict 목록으로. lawd에 '41591,41593'처럼 여러 코드를 주면 합칩니다."""
    codes = [c for c in str(lawd).split(",") if c]
    if len(codes) > 1:
        out = []
        for c in codes:
            out += _fetch(path, c, ym)
        return out
    rows, page = [], 1
    while True:
        raw = _get(f"{BASE}/{path}", {"serviceKey": _key(), "LAWD_CD": lawd, "DEAL_YMD": ym,
                                      "pageNo": page, "numOfRows": 1000})
        _check_error(raw)
        root = ET.fromstring(raw)
        items = [{c.tag: (c.text or "").strip() for c in it} for it in root.iter("item")]
        rows += items
        total = int((root.findtext(".//totalCount") or "0").strip() or 0)
        if not items or len(rows) >= total or page >= 20:
            return rows
        page += 1


def _num(v):
    try:
        return float(str(v).replace(",", "").strip())
    except (TypeError, ValueError):
        return None


def _name(r):
    return (r.get("aptNm") or r.get("offiNm") or r.get("mhouseNm") or r.get("houseType") or r.get("jimok")
            or r.get("buildingUse") or "")


def _area(r):
    return _num(r.get("excluUseAr") or r.get("totalFloorAr") or r.get("dealArea") or r.get("buildingAr"))


def _date(r):
    y, m, d = r.get("dealYear", ""), r.get("dealMonth", ""), r.get("dealDay", "")
    return f"{y}-{int(m):02d}-{int(d):02d}" if y and m and d else ""


def _won(manwon):
    """만원 → '12억 3,500만' 같은 글자"""
    if manwon is None:
        return None
    m = int(round(manwon))
    eok, rest = divmod(m, 10000)
    if eok and rest:
        return f"{eok}억 {rest:,}만"
    return f"{eok}억" if eok else f"{rest:,}만"


def _kind(kind):
    k = ALIAS.get((kind or "아파트").strip().lower(), ALIAS.get((kind or "").strip()))
    if not k:
        raise ValueError(f"종류는 {', '.join(KINDS)} 중 하나로 써 주세요.")
    return k


def _months(ym, months):
    """ym(YYYYMM)부터 거꾸로 months개 달"""
    if not ym:
        t = date.today()
        ym = f"{t.year}{t.month:02d}"
    y, m = int(ym[:4]), int(ym[4:6])
    out = []
    for _ in range(max(1, min(int(months), 36))):
        out.append(f"{y}{m:02d}")
        m -= 1
        if m == 0:
            y, m = y - 1, 12
    return out


def _region_api(name):
    """행정안전부 법정동코드 API로 시군구 후보 찾기"""
    raw = _get("https://apis.data.go.kr/1741000/StanReginCd/getStanReginCdList",
               {"serviceKey": _key(), "type": "json", "pageNo": 1, "numOfRows": 300, "locatadd_nm": name})
    txt = raw.decode("utf-8", "ignore")
    if not txt.lstrip().startswith("{"):
        _check_error(raw)
        raise RuntimeError(txt[:200])
    data = json.loads(txt)
    rows = []
    for block in data.get("StanReginCd", []):
        rows += block.get("row", [])
    out = {}
    for r in rows:
        cd = str(r.get("region_cd", ""))
        if len(cd) == 10 and cd[5:] == "00000" and cd[2:5] != "000":  # 시군구 단위만
            out[cd[:5]] = r.get("locatadd_nm", "").strip()
    return out


def _resolve(region):
    """'강남구', '성남시 분당구', '11680' 등을 5자리 코드로"""
    region = str(region).strip()
    if re.fullmatch(r"\d{5}", region):
        return region, region
    if re.fullmatch(r"\d{10}", region):
        return region[:5], region
    found = {}
    try:
        found = _region_api(region)
    except Exception:
        pass
    if not found:
        short = region.replace("서울특별시", "").replace("서울시", "").replace("서울", "").strip()
        found = {c: f"서울특별시 {n}" for n, c in SEOUL.items() if n == short}
    if not found:
        raise ValueError(f"'{region}' 지역 코드를 찾지 못했습니다. find_region으로 먼저 찾거나 5자리 코드를 넣어 주세요.")
    if len(found) > 1:
        exact = [c for c, n in found.items() if n.endswith(region) or n == region]
        if len(exact) == 1:
            c = exact[0]
            subs = sorted(x for x in found if x != c and x[:4] == c[:4])
            if c.endswith("0") and subs:  # 화성시·수원시처럼 구로 나뉜 시: 구 코드를 모두 합침
                return ",".join(subs), f"{found[c]} 전체({len(subs)}개 구 합산)"
            return c, found[c]
        raise ValueError("여러 지역이 걸립니다. 더 자세히 써 주세요: " +
                         ", ".join(f"{n}({c})" for c, n in list(found.items())[:15]))
    c = next(iter(found))
    return c, found[c]


def _jimok_ok(r, jimok):
    """토지는 지목(대·임야·전·답 등), 상업업무용·공장창고는 건물 주용도로 거름"""
    if not jimok:
        return True
    q = jimok.strip()
    if r.get("jimok") is not None:
        return r.get("jimok", "").strip() == JIMOK.get(q, q)
    use = (r.get("buildingUse") or "") + (r.get("landUse") or "")
    return q.replace(" ", "") in use.replace(" ", "")


def _match(name, q):
    return not q or q.replace(" ", "") in name.replace(" ", "")


def _in_area(a, lo, hi):
    return a is not None and (lo is None or a >= lo) and (hi is None or a <= hi)


def _trade_rows(lawd, ym, kind, name, area_min, area_max, include_cancelled=False, jimok=""):
    out = []
    for r in _fetch(KINDS[kind][0], lawd, ym):
        if not include_cancelled and r.get("cdealType", "").strip():
            continue
        if not _jimok_ok(r, jimok):
            continue
        a = _area(r)
        if (area_min or area_max) and not _in_area(a, area_min, area_max):
            continue
        if not _match(_name(r), name):
            continue
        out.append(r)
    return out


def _bucket(a):
    """전용면적 묶음(비교용)"""
    if a is None:
        return "?"
    for lo, hi, lab in ((0, 40, "~40㎡"), (40, 50, "40~50㎡(15평형)"), (50, 66, "50~66㎡(20평형)"),
                        (66, 76, "66~76㎡(25평형)"), (76, 90, "76~90㎡(33평형)"), (90, 115, "90~115㎡(40평형)"),
                        (115, 1e9, "115㎡~(대형)")):
        if lo <= a < hi:
            return lab
    return "?"


def _stats(xs):
    xs = [x for x in xs if x is not None]
    if not xs:
        return None
    return {"건수": len(xs), "중앙값": _won(st.median(xs)), "최저": _won(min(xs)), "최고": _won(max(xs)),
            "평균": _won(st.fmean(xs))}


# ================================================================ 도구


@mcp.tool()
def find_region(name: str) -> dict:
    """지역 이름으로 실거래가 조회용 시군구 코드(5자리)를 찾습니다. 예: '강남구', '성남시 분당구', '부산 해운대구'"""
    try:
        found = _region_api(name)
        src = "행정안전부 법정동코드"
    except Exception as e:
        found, src = {}, f"법정동코드 API 실패({e}) → 서울 목록으로 찾음"
    if not found:
        short = name.replace("서울특별시", "").replace("서울", "").strip()
        found = {c: f"서울특별시 {n}" for n, c in SEOUL.items() if short and short in n}
    return {"검색어": name, "결과": [{"지역": n, "코드": c} for c, n in found.items()] or None, "출처": src}


@mcp.tool()
def get_trades(region: str, ym: str = "", kind: str = "아파트", name: str = "",
               area_min: float = None, area_max: float = None, months: int = 1,
               include_cancelled: bool = False, limit: int = 50, jimok: str = "") -> dict:
    """매매 실거래 목록. region=지역 이름 또는 5자리 코드(화성시·수원시처럼 구로 나뉜 시는 구를 모두 합침),
    ym=계약년월 YYYYMM(비우면 이번 달),
    kind=아파트/오피스텔/연립다세대(빌라)/단독다가구/토지/상업업무용/공장창고, name=단지명 일부,
    jimok=토지 지목(대지·임야·전·답·잡종지 등) 또는 상업업무용·공장창고의 건물 용도(예: 근린생활, 공장, 창고),
    area_min·area_max=면적(㎡: 주택은 전용, 토지는 거래면적, 상업·공장은 건물면적),
    months=ym부터 거꾸로 몇 달, include_cancelled=계약 해제 건 포함 여부. 가격 단위는 만원."""
    k = _kind(kind)
    if not jimok and k == "토지" and (kind or "").strip() in JIMOK:
        jimok = kind.strip()
    lawd, rname = _resolve(region)
    rows = []
    for m in _months(ym, months):
        rows += _trade_rows(lawd, m, k, name, area_min, area_max, include_cancelled, jimok)
    rows.sort(key=_date, reverse=True)
    out = []
    for r in rows[:max(1, min(limit, 300))]:
        p, a = _num(r.get("dealAmount")), _area(r)
        out.append({
            "계약일": _date(r), "이름": _name(r), "동": r.get("umdNm"), "지번": r.get("jibun"),
            "면적㎡": a, "층": r.get("floor"), "건축년도": r.get("buildYear"),
            "가격": _won(p), "가격(만원)": p,
            "평당가(만원)": round(p / (a / PYEONG)) if p and a else None,
            "거래유형": r.get("dealingGbn"), "해제": r.get("cdealType") or None,
            "등기일": r.get("rgstDate") or None,
        })
        extra = {"용도지역": r.get("landUse"), "대지㎡": _num(r.get("plottageAr")),
                 "건물유형": r.get("buildingType"), "지분거래": r.get("shareDealingType")}
        out[-1].update({kk: v for kk, v in extra.items() if v})
    prices = [_num(r.get("dealAmount")) for r in rows]
    return {"지역": rname, "종류": k + (f"({jimok})" if jimok else ""),
            "기간": _months(ym, months)[-1] + "~" + _months(ym, months)[0],
            "전체 건수": len(rows), "가격 요약": _stats(prices), "거래": out, "참고": NOTE}


@mcp.tool()
def get_rents(region: str, ym: str = "", kind: str = "아파트", name: str = "", rent_type: str = "전체",
              area_min: float = None, area_max: float = None, months: int = 1, limit: int = 50) -> dict:
    """전세·월세 실거래 목록. rent_type=전체/전세/월세. 보증금·월세 단위는 만원.
    갱신계약 여부와 종전 보증금도 함께 보여 줍니다."""
    k = _kind(kind)
    if not KINDS[k][1]:
        raise ValueError(f"{k}는 전월세 자료가 없습니다.")
    lawd, rname = _resolve(region)
    rows = []
    for m in _months(ym, months):
        for r in _fetch(KINDS[k][1], lawd, m):
            mr = _num(r.get("monthlyRent")) or 0
            if rent_type == "전세" and mr > 0 or rent_type == "월세" and mr == 0:
                continue
            a = _area(r)
            if (area_min or area_max) and not _in_area(a, area_min, area_max):
                continue
            if _match(_name(r), name):
                rows.append(r)
    rows.sort(key=_date, reverse=True)
    out = []
    for r in rows[:max(1, min(limit, 300))]:
        dep, mr = _num(r.get("deposit")), _num(r.get("monthlyRent")) or 0
        out.append({
            "계약일": _date(r), "이름": _name(r), "동": r.get("umdNm"), "전용㎡": _area(r), "층": r.get("floor"),
            "구분": "월세" if mr else "전세", "보증금": _won(dep), "월세(만원)": mr or None,
            "계약기간": r.get("contractTerm") or None, "신규/갱신": r.get("contractType") or None,
            "종전보증금": _won(_num(r.get("preDeposit"))) if r.get("preDeposit") else None,
            "종전월세": r.get("preMonthlyRent") or None,
        })
    jeonse = [_num(r.get("deposit")) for r in rows if not (_num(r.get("monthlyRent")) or 0)]
    return {"지역": rname, "종류": k, "전체 건수": len(rows), "전세 보증금 요약": _stats(jeonse),
            "거래": out, "참고": NOTE}


@mcp.tool()
def price_trend(region: str, name: str = "", kind: str = "아파트", months: int = 12, ym: str = "",
                area_min: float = None, area_max: float = None, jimok: str = "") -> dict:
    """월별 매매가 추이(중앙값·평당가·거래량). name을 비우면 지역 전체, 넣으면 그 단지만.
    같은 평형끼리 보려면 area_min·area_max(전용㎡)를 지정하세요(예: 84㎡면 80~86).
    kind=토지일 때 jimok=대지/임야/전/답 등으로 지목별 평당가 추이를 봅니다."""
    k = _kind(kind)
    lawd, rname = _resolve(region)
    table, all_pp = [], []
    for m in reversed(_months(ym, months)):
        rows = _trade_rows(lawd, m, k, name, area_min, area_max, jimok=jimok)
        ps = [_num(r.get("dealAmount")) for r in rows]
        pp = [_num(r.get("dealAmount")) / (_area(r) / PYEONG) for r in rows if _area(r) and _num(r.get("dealAmount"))]
        ps = [p for p in ps if p]
        all_pp.append(st.median(pp) if pp else None)
        table.append({"월": f"{m[:4]}-{m[4:]}", "거래량": len(rows),
                      "중앙값": _won(st.median(ps)) if ps else None,
                      "중앙값(만원)": round(st.median(ps)) if ps else None,
                      "평당가 중앙값(만원)": round(st.median(pp)) if pp else None,
                      "최고": _won(max(ps)) if ps else None})
    valid = [x for x in all_pp if x]
    change = None
    if len(valid) >= 2:
        first = st.median(valid[:3])
        last = st.median(valid[-3:])
        change = f"{(last / first - 1) * 100:+.1f}% (앞 3개월 대비 최근 3개월 평당가 중앙값)"
    return {"지역": rname, "대상": name or "지역 전체", "종류": k + (f"({jimok})" if jimok else ""),
            "면적": f"{area_min or ''}~{area_max or ''}㎡" if (area_min or area_max) else "전체",
            "월별": table, "변화": change,
            "참고": "거래가 적은 달은 중앙값이 크게 흔들립니다. 평형이 섞이면 가격이 왜곡되니 면적을 지정해 보세요. " + NOTE}


@mcp.tool()
def jeonse_ratio(region: str, name: str = "", months: int = 6, ym: str = "", kind: str = "아파트") -> dict:
    """단지·면적별 전세가율 = 전세 보증금 중앙값 ÷ 매매가 중앙값. 갭(매매-전세)도 함께.
    name을 비우면 지역 안 단지 중 매매·전세가 모두 있는 곳을 전세가율 높은 순으로."""
    k = _kind(kind)
    if k not in ("아파트", "오피스텔", "연립다세대"):
        raise ValueError("전세가율은 아파트·오피스텔·연립다세대만 계산합니다.")
    lawd, rname = _resolve(region)
    sale, rent = {}, {}
    for m in _months(ym, months):
        for r in _trade_rows(lawd, m, k, name, None, None):
            sale.setdefault((_name(r), _bucket(_area(r))), []).append(_num(r.get("dealAmount")))
        for r in _fetch(KINDS[k][1], lawd, m):
            if (_num(r.get("monthlyRent")) or 0) == 0 and _match(_name(r), name):
                rent.setdefault((_name(r), _bucket(_area(r))), []).append(_num(r.get("deposit")))
    out = []
    for key in sale.keys() & rent.keys():
        s = [x for x in sale[key] if x]
        j = [x for x in rent[key] if x]
        if not s or not j:
            continue
        ms, mj = st.median(s), st.median(j)
        out.append({"단지": key[0], "면적": key[1], "매매 중앙값": _won(ms), "전세 중앙값": _won(mj),
                    "전세가율(%)": round(mj / ms * 100, 1), "갭": _won(ms - mj),
                    "매매 건수": len(s), "전세 건수": len(j)})
    out.sort(key=lambda x: -x["전세가율(%)"])
    return {"지역": rname, "기간": f"최근 {months}개월", "결과": out[:100] or None,
            "참고": "전세가율 80% 이상은 깡통전세 위험 신호로 흔히 봅니다. 거래가 1~2건이면 신뢰도가 낮습니다. " + NOTE}


@mcp.tool()
def region_summary(region: str, ym: str = "", kind: str = "아파트", jimok: str = "") -> dict:
    """한 달 지역 매매 요약: 거래량, 가격 분포, 동별 거래, 거래 많은 단지(토지는 지목, 상업·공장은 용도), 최고가 거래, 계약 해제 건수.
    kind=토지/상업업무용/공장창고도 됩니다. jimok으로 지목·용도를 좁힐 수 있습니다."""
    k = _kind(kind)
    lawd, rname = _resolve(region)
    m = _months(ym, 1)[0]
    allrows = _trade_rows(lawd, m, k, "", None, None, include_cancelled=True, jimok=jimok)
    cancelled = [r for r in allrows if r.get("cdealType", "").strip()]
    rows = [r for r in allrows if not r.get("cdealType", "").strip()]
    ps = [_num(r.get("dealAmount")) for r in rows]
    pp = [_num(r.get("dealAmount")) / (_area(r) / PYEONG) for r in rows if _area(r) and _num(r.get("dealAmount"))]
    by_cx, by_dong = {}, {}
    for r in rows:
        by_cx[_name(r)] = by_cx.get(_name(r), 0) + 1
        by_dong[r.get("umdNm", "")] = by_dong.get(r.get("umdNm", ""), 0) + 1
    top = sorted(rows, key=lambda r: -(_num(r.get("dealAmount")) or 0))[:5]
    return {
        "지역": rname, "종류": k, "계약월": f"{m[:4]}-{m[4:]}",
        "거래량": len(rows), "해제 건수": len(cancelled),
        "가격 요약": _stats(ps),
        "평당가 중앙값(만원)": round(st.median(pp)) if pp else None,
        "동별 거래량": dict(sorted(by_dong.items(), key=lambda x: -x[1])[:15]),
        "거래 많은 단지": [{"단지": n, "건수": c} for n, c in sorted(by_cx.items(), key=lambda x: -x[1])[:10]],
        "최고가 거래": [{"단지": _name(r), "동": r.get("umdNm"), "면적㎡": _area(r), "층": r.get("floor"), "가격": _won(_num(r.get("dealAmount"))),
                     "계약일": _date(r)} for r in top],
        "참고": NOTE,
    }


# ================================================================ 지도 앱용 웹 주소 (/api/...)
# 지도·건물 정보 웹앱(docs/map)이 부르는 주소. 인증키는 서버에만 있고 웹 페이지에는 안 나갑니다.
#   GET /api/ping
#   GET /api/building?sgg=서울특별시 강남구&dong=역삼동&jibun=364        (지번을 알 때, 빠름)
#   GET /api/building?sgg=서울특별시 강남구&dong=역삼1동&road=테헤란로&num=152&name=…  (도로명만 알 때, 동 전체를 훑어 찾음)
#   GET /api/nearby?sgg=서울특별시 강남구&dong=역삼동&months=3&jibun=364   (그 동 최근 매매 실거래)
#   GET /api/price?sgg=서울특별시 강남구&dong=역삼동&kind=아파트&name=…&jibun=364  (단지·동네·토지 시세, 최근 1년)
#   GET /api/rents?sgg=서울특별시 강남구&dong=역삼동&months=3&jibun=364    (그 동 최근 전세·월세, 같은 지번은 따로)
# 건축물대장은 공공데이터포털 '국토교통부_건축HUB_건축물대장정보 서비스' 활용신청이 필요합니다(같은 인증키, 자동승인).
import sys as _sys
import time as _time
import threading as _threading
from concurrent.futures import ThreadPoolExecutor as _Pool
from difflib import SequenceMatcher as _SM

HUB = "https://apis.data.go.kr/1613000/BldRgstHubService/getBrTitleInfo"
_CACHE, _CLOCK = {}, _threading.Lock()


def _cached(key, ttl, fn):
    now = _time.time()
    with _CLOCK:
        hit = _CACHE.get(key)
        if hit and now - hit[0] < (hit[2] if len(hit) > 2 else ttl):
            return hit[1]
    val = fn()
    with _CLOCK:
        if len(_CACHE) > 400:  # 무료 서버 메모리 아끼기: 오래된 것부터 버림
            for k, _ in sorted(_CACHE.items(), key=lambda kv: kv[1][0])[:200]:
                _CACHE.pop(k, None)
        _CACHE[key] = (now, val)
    return val


def _sp(t):
    return re.sub(r"\s+", "", str(t or ""))


def _dongs(lawd5, sgg_name):
    """시군구 안의 법정동(읍·면의 리 포함) 이름 → 건축물대장용 5자리 법정동 코드"""
    def work():
        out, page = {}, 1
        while page <= 6:
            raw = _get("https://apis.data.go.kr/1741000/StanReginCd/getStanReginCdList",
                       {"serviceKey": _key(), "type": "json", "pageNo": page, "numOfRows": 1000, "locatadd_nm": sgg_name})
            txt = raw.decode("utf-8", "ignore")
            if not txt.lstrip().startswith("{"):
                _check_error(raw)
                raise RuntimeError(txt[:200])
            data = json.loads(txt)
            rows, total = [], 0
            for block in data.get("StanReginCd", []):
                rows += block.get("row", [])
                for h in block.get("head", []):
                    if isinstance(h, dict) and "totalCount" in h:
                        total = int(h["totalCount"] or 0)
            for r in rows:
                cd = str(r.get("region_cd", ""))
                nm = str(r.get("locatadd_nm", "")).strip()
                if len(cd) == 10 and cd[:5] == lawd5 and cd[5:8] != "000":
                    short = nm[len(sgg_name):].strip() if nm.startswith(sgg_name) else " ".join(nm.split()[-2:])
                    if short:
                        out[short] = cd[5:]
            if not rows or page * 1000 >= total:
                break
            page += 1
        return out
    return _cached(("dongs", lawd5), 86400, work)


def _hub_raw(q, tries=4):
    """건축HUB는 같은 요청에도 가끔 빈 응답이나 503을 줘서(실서버에서 확인) 잠깐 쉬고 다시 받음"""
    last = None
    for i in range(tries):
        try:
            raw = _get(HUB, q)
            if raw.strip():
                return raw
            last = RuntimeError(f"건축물대장 서버가 빈 응답을 줬어요(한 번에 {q['numOfRows']}줄).")
        except urllib.error.HTTPError as e:
            if e.code < 500:
                raise RuntimeError(f"건축물대장 서버 오류 {e.code}") from e
            last = RuntimeError(f"건축물대장 서버가 잠시 응답하지 않아요({e.code}).")
        except (urllib.error.URLError, TimeoutError, OSError) as e:
            last = RuntimeError(f"건축물대장 서버에 닿지 못했어요({type(e).__name__}).")
        _time.sleep(0.6 * (i + 1))
    raise last


def _hub_items(params):
    q = {"serviceKey": _key(), "_type": "json", "numOfRows": 100, "pageNo": 1}
    q.update(params)
    raw = _hub_raw(q)
    txt = raw.decode("utf-8", "ignore").strip()
    if not txt.startswith("{"):
        _check_error(raw)
        raise RuntimeError(f"건축물대장 응답을 읽지 못했습니다: {txt[:120]}")
    data = json.loads(txt).get("response", {})
    head = data.get("header", {})
    if str(head.get("resultCode", "00")) not in ("00", "000"):
        msg = head.get("resultMsg", "")
        raise RuntimeError(f"건축물대장 오류 {head.get('resultCode')}: {msg}. {GW_HINT.get(msg, '')}".strip())
    body = data.get("body") or {}
    items = (body.get("items") or {}) if isinstance(body.get("items"), dict) else {}
    it = items.get("item") or []
    if isinstance(it, dict):
        it = [it]
    return it, int(body.get("totalCount") or 0)


def _hub_all(sgg5, bj5):
    """한 법정동의 표제부 전체(도로명으로 찾을 때). 하루 동안 기억."""
    # 100줄씩, 동시에 두 쪽까지만(많이 동시에 부르면 503이 잦음). 쪽마다 다시 받기는 _hub_raw가 함.
    # 몇 쪽이 끝내 안 오면 받은 만큼으로 찾고, 그때는 10분만 기억(다음에 다시 받게).
    hit = _CACHE.get(("hub", sgg5, bj5))
    if hit and _time.time() - hit[0] < hit[2]:
        return hit[1]

    def page(n):
        it, total = _hub_items({"sigunguCd": sgg5, "bjdongCd": bj5, "numOfRows": 100, "pageNo": n})
        return [{k: r.get(k) for k in _BLD_KEYS} for r in it], total

    rows, total = page(1)
    last = min((total + 99) // 100, 80)
    complete = True

    def safe(n):
        try:
            return page(n)[0]
        except Exception:
            return None
    if last > 1:
        with _Pool(max_workers=2) as pool:
            for more in pool.map(safe, range(2, last + 1)):
                if more is None:
                    complete = False
                else:
                    rows += more
    with _CLOCK:
        _CACHE[("hub", sgg5, bj5)] = (_time.time(), rows, 86400 if complete else 600)
    return rows
    return _cached(("hub", sgg5, bj5), 86400, work)


_BLD_KEYS = ("bldNm", "dongNm", "mainAtchGbCdNm", "mainPurpsCdNm", "etcPurps", "strctCdNm", "grndFlrCnt", "ugrndFlrCnt",
             "heit", "totArea", "platArea", "archArea", "bcRat", "vlRat", "hhldCnt", "fmlyCnt", "hoCnt", "rideUseElvtCnt",
             "emgenUseElvtCnt", "useAprDay", "platPlc", "newPlatPlc", "regstrKindCdNm", "platGbCd", "bun", "ji")


def _n(v):
    x = _num(v)
    return None if x is None else (int(x) if x == int(x) else round(x, 2))


def _bld_out(r):
    d = str(r.get("useAprDay") or "").strip()
    elev = (_num(r.get("rideUseElvtCnt")) or 0) + (_num(r.get("emgenUseElvtCnt")) or 0)
    return {
        "건물명": (r.get("bldNm") or "").strip(), "동": (r.get("dongNm") or "").strip(),
        "주부속": (r.get("mainAtchGbCdNm") or "").strip(), "대장": (r.get("regstrKindCdNm") or "").strip(),
        "주용도": (r.get("mainPurpsCdNm") or "").strip(), "기타용도": (r.get("etcPurps") or "").strip(),
        "구조": (r.get("strctCdNm") or "").strip(),
        "지상층": _n(r.get("grndFlrCnt")), "지하층": _n(r.get("ugrndFlrCnt")), "높이m": _n(r.get("heit")),
        "연면적": _n(r.get("totArea")), "대지면적": _n(r.get("platArea")), "건축면적": _n(r.get("archArea")),
        "건폐율": _n(r.get("bcRat")), "용적률": _n(r.get("vlRat")),
        "세대": _n(r.get("hhldCnt")), "가구": _n(r.get("fmlyCnt")), "호": _n(r.get("hoCnt")), "승강기": int(elev) or None,
        "사용승인일": f"{d[:4]}-{d[4:6]}-{d[6:8]}" if re.fullmatch(r"\d{8}", d) else (d or None),
        "지번주소": (r.get("platPlc") or "").strip(), "도로명주소": (r.get("newPlatPlc") or "").strip(),
    }


def _sort_blds(rows):
    rows = [_bld_out(r) for r in rows]
    rows.sort(key=lambda b: (b["주부속"] != "주건축물", -(b["연면적"] or 0)))
    return rows[:40]


def _strip_hdong(name):
    """행정동 이름(역삼1동, 상계3·4동)을 법정동 이름(역삼동, 상계동) 모양으로"""
    n = _sp(name)
    n = re.sub(r"제?\d+([·.,]\d+)*동$", "동", n)
    n = re.sub(r"\d+([·.,]\d+)*가동$", "동", n)
    return n


def _pick_dongs(dongs, dong):
    d = _sp(dong)
    if not d:
        return []
    exact = [k for k in dongs if _sp(k) == d or _sp(k).endswith(d)]
    if exact:
        return exact[:1]
    base = _strip_hdong(d)
    stem = base[:-1] if base.endswith(("동", "리", "가")) else base
    cands = [k for k in dongs if _sp(k) == base]
    cands += [k for k in dongs if k not in cands and stem and _sp(k).startswith(stem)]
    return cands[:3]


def _parse_jibun(j):
    m = re.fullmatch(r"(산)?\s*(\d{1,4})(?:\s*-\s*(\d{1,4}))?(?:번지)?", str(j or "").strip())
    if not m:
        return None
    return ("1" if m.group(1) else "0", m.group(2).zfill(4), (m.group(3) or "0").zfill(4))


def _jibun_text(r):
    """표제부의 bun·ji('0364','0001') → '364-1' (산이면 '산 364-1')"""
    try:
        b, j = int(str(r.get("bun") or "0")), int(str(r.get("ji") or "0"))
    except ValueError:
        return ""
    if not b:
        return ""
    return ("산 " if str(r.get("platGbCd")) == "1" else "") + str(b) + (f"-{j}" if j else "")


def _sgg(sgg):
    """'서울특별시 강남구' → (5자리 코드, 정식 이름). 구로 나뉜 시 전체는 받지 않음."""
    code, name = _cached(("sgg", _sp(sgg)), 86400, lambda: _resolve(sgg))
    if "," in code:
        raise ValueError(f"{name}: 구까지 알려 주세요.")
    return code, re.sub(r"\s*전체.*$", "", name)


def building_info(sgg, dong="", jibun="", road="", num="", name=""):
    sgg5, sname = _sgg(sgg)
    dongs = _dongs(sgg5, sname)
    picks = _pick_dongs(dongs, dong)
    pj = _parse_jibun(jibun)
    if pj and picks:
        it, _ = _hub_items({"sigunguCd": sgg5, "bjdongCd": dongs[picks[0]], "platGbCd": pj[0], "bun": pj[1], "ji": pj[2]})
        return {"찾음": bool(it), "방법": "지번", "지역": f"{sname} {picks[0]} {jibun}", "법정동": picks[0],
                "건물": _sort_blds(it), "동목록": sorted(dongs)}
    scan_err = None
    if road and num:
        want = _sp(road) + _sp(num)
        for dn in picks:
            try:
                rows = _hub_all(sgg5, dongs[dn])
            except Exception as e:  # 동 전체 목록을 못 받으면 번지 입력으로 넘김
                scan_err = str(e)
                continue
            hit = [r for r in rows if re.search(re.escape(want) + r"(?!\d|-\d)", _sp(r.get("newPlatPlc")))]
            if not hit and name:
                hit = [r for r in rows if _sp(name) and _sp(name) in _sp(r.get("bldNm"))]
            if hit:
                jb = _jibun_text(hit[0])
                return {"찾음": True, "방법": "도로명", "지역": f"{sname} {dn}", "법정동": dn, "지번": jb,
                        "건물": _sort_blds(hit), "동목록": sorted(dongs)}
    return {"찾음": False, "지역": sname, "법정동": picks[0] if picks else "", "동목록": sorted(dongs),
            "안내": "이 건물의 지번을 찾지 못했어요. 법정동을 고르고 번지를 넣어 주세요.", "사유": scan_err}


def _same_dong(umd, d):
    """실거래의 법정동(umdNm)이 찾는 동과 같은지. 행정동(역삼1동)으로 와도 법정동(역삼동)으로 맞춤."""
    u = _sp(umd)
    if not u:
        return False
    return u == d or u.endswith(d) or d.endswith(u) or u == _strip_hdong(d)


NEAR_KINDS = ("아파트", "오피스텔", "연립다세대", "단독다가구", "상업업무용")


def nearby_trades(sgg, dong, months=3, jibun=""):
    sgg5, sname = _sgg(sgg)
    d = _sp(dong)
    if not d:
        raise ValueError("동 이름이 필요해요.")
    pj = _parse_jibun(jibun)
    yms = _months("", max(1, min(int(months or 3), 6)))

    def one(kind, ym):
        return _cached(("tr", kind, sgg5, ym), 21600, lambda: _fetch(KINDS[kind][0], sgg5, ym))

    jobs = [(k, m) for k in NEAR_KINDS for m in yms]
    res, errs = {}, {}
    with _Pool(max_workers=5) as pool:
        futs = {pool.submit(one, k, m): (k, m) for k, m in jobs}
        for f, (k, m) in futs.items():
            try:
                res.setdefault(k, []).extend(f.result())
            except Exception as e:  # 활용신청 안 한 종류 등
                errs[k] = "활용신청 안 됨" if "403" in str(e) else str(e)[:160]
    out = []
    for k in NEAR_KINDS:
        rows = [r for r in res.get(k, []) if not r.get("cdealType", "").strip() and _same_dong(r.get("umdNm"), d)]
        if not rows:
            continue
        rows.sort(key=lambda r: _date(r), reverse=True)
        ps = [_num(r.get("dealAmount")) for r in rows]
        items = []
        for r in rows[:12]:
            jb = str(r.get("jibun") or "").strip()
            same = False
            if pj and jb:
                pr = _parse_jibun(jb)
                same = bool(pr and pr[1:] == pj[1:])
            items.append({"이름": _name(r), "면적": _area(r), "층": (r.get("floor") or "").strip() or None,
                          "가격": _won(_num(r.get("dealAmount"))), "계약일": _date(r), "지번": jb or None, "같은지번": same})
            if k == "단독다가구" and _num(r.get("plottageAr")):
                items[-1]["대지"] = _num(r.get("plottageAr"))
        out.append({"종류": k, "건수": len(rows), "가격": _stats(ps), "최근": items})
    return {"지역": f"{sname} {dong}", "기간": f"최근 {len(yms)}개월", "결과": out,
            "실패": errs or None, "참고": NOTE}


RENT_KINDS = ("아파트", "오피스텔", "연립다세대", "단독다가구")
_RENT_KEEP = ("umdNm", "jibun", "aptNm", "offiNm", "mhouseNm", "houseType", "excluUseAr", "totalFloorAr", "floor",
              "deposit", "monthlyRent", "contractType", "dealYear", "dealMonth", "dealDay")


def _rent_month(kind, sgg5, ym):
    """한 시군구·한 달 전월세. 건수가 많아서 화면에 쓰는 칸만 남기고, 오래된 달은 버려 메모리를 아낌."""
    rows = [{k: r[k] for k in _RENT_KEEP if r.get(k)} for r in _fetch(KINDS[kind][1], sgg5, ym)]
    with _CLOCK:
        old = sorted((v[0], k) for k, v in _CACHE.items() if k[0] == "rt")
        for _, k in old[:max(0, len(old) - 47)]:
            _CACHE.pop(k, None)
    return rows


def _denied(e):
    """활용신청을 안 한 종류인지(HTTP 403 또는 포털의 권한 오류)"""
    if isinstance(e, urllib.error.HTTPError):
        return e.code == 403
    return any(w in str(e) for w in ("SERVICE_ACCESS_DENIED", "PERMISSION_DENIED", "활용신청하지 않았"))


def _rent_group(rows, limit):
    """[(행, 종류)] → 건수, 중앙값, 최근 목록"""
    deps = [d for d in (_num(r.get("deposit")) for r, _ in rows) if d is not None]
    mons = [m for m in (_num(r.get("monthlyRent")) for r, _ in rows) if m]
    return {"건수": len(rows), "보증금": _won(st.median(deps)) if deps else None,
            "월세": _won(st.median(mons)) if mons else None,
            "최근": [{"이름": _name(r), "종류": k, "면적": _area(r), "층": (r.get("floor") or "").strip() or None,
                    "보증금": _won(_num(r.get("deposit"))), "월세": _won(_num(r.get("monthlyRent")) or None),
                    "갱신": "갱신" in (r.get("contractType") or ""), "계약일": _date(r),
                    "지번": (r.get("jibun") or "").strip() or None} for r, k in rows[:limit]]}


def nearby_rents(sgg, dong, months=3, jibun=""):
    """그 동의 최근 전세·월세. 같은 지번(누른 건물)은 '이건물'에, 나머지는 종류별로 '동네'에.
    활용신청 안 한 종류는 '미신청'에 이름만 넣고 넘어감. 오류는 기억하지 않아서 승인되면 바로 나옴."""
    sgg5, sname = _sgg(sgg)
    d = _sp(dong)
    if not d:
        raise ValueError("동 이름이 필요해요.")
    pj = _parse_jibun(jibun)
    yms = _months("", max(1, min(int(months or 3), 6)))
    res, denied, errs = {k: [] for k in RENT_KINDS}, set(), {}
    with _Pool(max_workers=5) as pool:
        futs = [(k, pool.submit(_cached, ("rt", k, sgg5, m), 21600, lambda k=k, m=m: _rent_month(k, sgg5, m)))
                for k in RENT_KINDS for m in yms]
        for k, f in futs:
            try:
                res[k] += f.result()
            except Exception as e:
                if _denied(e):
                    denied.add(k)
                else:
                    errs[k] = f"{type(e).__name__}"
    out = {}
    for label in ("전세", "월세"):
        mine, town = [], {}
        for k in RENT_KINDS:
            for r in res[k]:
                if bool(_num(r.get("monthlyRent"))) != (label == "월세") or not _same_dong(r.get("umdNm"), d):
                    continue
                if pj and _parse_jibun(r.get("jibun")) == pj:
                    mine.append((r, k))
                else:
                    town.setdefault(k, []).append((r, k))
        for xs in (mine, *town.values()):
            xs.sort(key=lambda x: _date(x[0]), reverse=True)
        out[label] = {"이건물": _rent_group(mine, 20) if mine else None,
                      "동네": [dict(종류=k, **_rent_group(town[k], 10)) for k in RENT_KINDS if town.get(k)]}
    return {"지역": f"{sname} {dong}", "기간": f"최근 {len(yms)}개월", **out,
            "미신청": [k for k in RENT_KINDS if k in denied], "실패": [k for k in RENT_KINDS if k in errs], "참고": NOTE}

# ---------------------------------------------------------------- 시세 찾기 (/api/price)
# 단지 하나: 전용면적별 매매·전세·월세 중간값과 월별 흐름. 동네: 단지 목록과 평당가 흐름. 토지: 지목별 평당가.
# 금액은 모두 만원 단위 숫자로 주고, 화면에서 '12억 3,500만'으로 바꿉니다.
PRICE_MONTHS = 12   # 월별 흐름과 거래 목록
RECENT_MONTHS = 6   # '지금 시세'로 보는 중간값
PRICE_KINDS = ("아파트", "오피스텔", "연립다세대")
_PX_MAX = 72        # 무료·소형 서버 메모리 아끼기: 기억해 두는 (지역·종류·달) 개수
_shared = _sys.intern


def _px_month(code, kind, ym, rent):
    """한 시군구·한 달 거래를 쓰는 칸만 남긴 작은 dict 목록으로"""
    rows = []
    for r in _fetch(KINDS[kind][1 if rent else 0], code, ym):
        if r.get("cdealType", "").strip():  # 계약 해제
            continue
        x = {"동": _shared(r.get("umdNm") or ""), "지번": _shared((r.get("jibun") or "").strip()), "이름": _shared(_name(r)),
             "면적": _area(r), "층": _shared((r.get("floor") or "").strip()), "날짜": _shared(_date(r))}
        if rent:
            x.update(보증금=_num(r.get("deposit")), 월세=_num(r.get("monthlyRent")) or 0,
                     갱신="갱신" in (r.get("contractType") or ""))
            ok = x["보증금"] is not None
        else:
            x["값"] = _num(r.get("dealAmount"))
            ok = bool(x["값"])
            if kind == "토지":
                x.update(용도=_shared((r.get("landUse") or "").strip()), 지분=bool((r.get("shareDealingType") or "").strip()))
            else:
                x["년"] = _shared((r.get("buildYear") or "").strip())
                if kind == "단독다가구":
                    x["대지"] = _num(r.get("plottageAr"))
        if ok:
            rows.append(x)
    with _CLOCK:
        old = sorted((v[0], k) for k, v in _CACHE.items() if k[0] == "px")
        for _, k in old[:max(0, len(old) - _PX_MAX + 1)]:
            _CACHE.pop(k, None)
    return rows


def _px_rows(codes, kind, rent, months=PRICE_MONTHS):
    """여러 시군구 코드의 최근 거래 → (거래 목록, 활용신청 안 됨, 못 가져온 달 목록)"""
    yms = _months("", months)

    def one(c, m):
        for last in (False, True):  # 포털이 잠깐 실패하면 한 번 더
            try:
                return _cached(("px", kind, rent, c, m), 21600, lambda: _px_month(c, kind, m, rent))
            except Exception as e:
                if last or _denied(e):
                    raise
                _time.sleep(0.7)

    rows, bad = [], []
    try:  # 막힌 자료면 첫 번째에서 바로 알고 멈춤
        rows += one(codes[0], yms[0])
    except Exception as e:
        if _denied(e):
            return [], True, []
        bad.append(yms[0])
    with _Pool(max_workers=5) as pool:
        futs = [(m, pool.submit(one, c, m)) for c in codes for m in yms if (c, m) != (codes[0], yms[0])]
        for m, f in futs:
            try:
                rows += f.result()
            except Exception:
                bad.append(m)
    return rows, False, [f"{m[:4]}-{m[4:]}" for m in sorted(set(bad))]


def _in_dong(umd, d):
    """실거래의 법정동이 찾는 동·읍·면·리에 드는지. '남양읍'이면 '남양읍 문호리'도 듦."""
    return not d or _same_dong(umd, d) or (d.endswith(("읍", "면")) and _sp(umd).startswith(d))


def _price_codes(sgg, dong):
    """지역 이름 → (코드 목록, 이름). 구로 나뉜 시(화성시 등)는 그 동이 있는 구만 남김."""
    code, name = _cached(("sgg", _sp(sgg)), 86400, lambda: _resolve(sgg))
    codes = code.split(",")
    name = re.sub(r"\s*전체.*$", "", name)
    if len(codes) > 1 and dong:
        def find():
            raw = _get("https://apis.data.go.kr/1741000/StanReginCd/getStanReginCdList",
                       {"serviceKey": _key(), "type": "json", "pageNo": 1, "numOfRows": 1000, "locatadd_nm": dong.split()[0]})
            out = set()
            for block in json.loads(raw.decode("utf-8", "ignore")).get("StanReginCd", []):
                for r in block.get("row", []):
                    cd, nm = str(r.get("region_cd", "")), str(r.get("locatadd_nm", ""))
                    if cd[:5] in codes and cd[5:8] != "000" and _in_dong(" ".join(nm.split()[-len(dong.split()):]), _sp(dong)):
                        out.add(cd[:5])
            return sorted(out)
        try:
            codes = _cached(("dgu", code, _sp(dong)), 86400, find) or codes
        except Exception:
            pass
    return codes, name


def _mid(xs):
    xs = [x for x in xs if x is not None]
    return round(st.median(xs)) if xs else None


def _per_py(x):
    return x["값"] / (x["면적"] / PYEONG) if x.get("면적") and x.get("값") else None


def _since(months):
    m = _months("", months)[-1]
    return f"{m[:4]}-{m[4:]}"


def _flow(rows, val):
    """월별 건수와 중간값. 거래 없는 달은 값이 None."""
    by = {}
    for x in rows:
        by.setdefault(x["날짜"][:7], []).append(val(x))
    return [{"월": k, "건수": len(by.get(k, [])), "값": _mid(by.get(k, []))}
            for k in (f"{m[:4]}-{m[4:]}" for m in reversed(_months("", PRICE_MONTHS)))]


def _sizes(areas):
    """전용면적을 비슷한 것끼리 묶음(84.93과 84.99, 28.0과 28.71). 면적 → 묶음 번호"""
    out, start, i = {}, None, -1
    for a in sorted({a for a in areas if a}):
        if start is None or a - start > 1.2:
            start, i = a, i + 1
        out[a] = i
    return out


def _dedupe(rents):
    """같은 계약이 두 번 들어온 것(면적만 28.0/28.71로 다르거나 똑같은 줄)을 하나로"""
    seen, out = set(), []
    for x in sorted(rents, key=lambda x: (x["날짜"], x["면적"] or 0), reverse=True):
        k = (x["동"], x["지번"], x["이름"], x["날짜"], x["층"], x["보증금"], x["월세"], int(x["면적"] or 0))
        if k not in seen:
            seen.add(k)
            out.append(x)
    return out


def _plain(name):
    """단지 이름 비교용: '효자촌(동아)'과 '효자촌동아아파트'를 같게"""
    n = re.sub(r"[^0-9A-Za-z가-힣]", "", str(name or "")).lower()
    return re.sub(r"(아파트|오피스텔|주상복합|단지|마을|시범(?=.)|제(?=\d))", "", n) or n


def _alike(a, b):
    """이름이 얼마나 비슷한지 0~1"""
    a, b = _plain(a), _plain(b)
    if not a or not b:
        return 0
    if a == b:
        return 1
    if min(len(a), len(b)) >= 2 and (a in b or b in a):
        return 0.9
    return _SM(None, a, b).ratio()


def _pick_complex(keys, name, jibun):
    """(동, 지번, 이름) 목록에서 찾는 단지 고르기 → (고른 것, 같은 번지의 다른 단지)"""
    pj = _parse_jibun(jibun)
    same = [k for k in keys if pj and _parse_jibun(k[1]) == pj]
    # 큰 단지는 누른 자리의 번지가 신고된 번지와 다를 수 있어서, 이름이 딱 맞는 곳이 따로 있으면 그쪽이 먼저
    exact = [k for k in keys if name and _alike(k[2], name) == 1]
    if same and not (exact and max(_alike(k[2], name) for k in same) < 0.5):
        same.sort(key=lambda k: (-_alike(k[2], name), -keys[k]) if name else (-keys[k],))
        return same[0], same[1:]
    if name:
        # 정확한 이름이 먼저, 그다음 비슷한 이름. 번지가 다른데 이름만 조금 비슷한 곳은 고르지 않음
        hit = sorted((k for k in keys if _alike(k[2], name) >= 0.8), key=lambda k: (-_alike(k[2], name), -keys[k]))
        if hit:
            return hit[0], []
    return None, []


def _key3(x):
    return x["동"], x["지번"], x["이름"]


def _price_complex(kind, sales, rents, key, others):
    """한 단지의 전용면적별 시세"""
    mine = [x for x in sales if _key3(x) == key]
    lease = [x for x in rents if x["동"] == key[0] and x["지번"] == key[1]]
    names = sorted({x["이름"] for x in sales if (x["동"], x["지번"]) == key[:2]} | {key[2]})
    if len(names) > 1:  # 한 번지에 단지가 여럿이면 이름까지 봄(시범한신·시범삼성 등)
        lease = [x for x in lease if max(names, key=lambda n: _alike(n, x["이름"])) == key[2]]
    grp = _sizes([x["면적"] for x in mine + lease])
    since = _since(RECENT_MONTHS)
    out = []
    for g in sorted(set(grp.values())):
        s = sorted((x for x in mine if grp.get(x["면적"]) == g), key=lambda x: x["날짜"], reverse=True)
        l = sorted((x for x in lease if grp.get(x["면적"]) == g), key=lambda x: x["날짜"], reverse=True)
        jeon, wol = [x for x in l if not x["월세"]], [x for x in l if x["월세"]]
        areas = [x["면적"] for x in (s or l)]
        area = max(set(areas), key=lambda a: (areas.count(a), a))
        now = [x["값"] for x in s if x["날짜"][:7] >= since]
        jn, wn = [x for x in jeon if x["날짜"][:7] >= since], [x for x in wol if x["날짜"][:7] >= since]
        out.append({
            "면적": area, "평": round(area / PYEONG, 1),
            "매매": {"건수": len(now), "중간값": _mid(now), "최저": min(now), "최고": max(now)} if now else None,
            "전세": {"건수": len(jn), "중간값": _mid([x["보증금"] for x in jn]),
                   "최저": min(x["보증금"] for x in jn), "최고": max(x["보증금"] for x in jn)} if jn else None,
            "월세": {"건수": len(wn), "보증금": _mid([x["보증금"] for x in wn]), "월": _mid([x["월세"] for x in wn])} if wn else None,
            "흐름": {"매매": _flow(s, lambda x: x["값"]), "전세": _flow(jeon, lambda x: x["보증금"])},
            "최근": {"매매": [{k: x[k] for k in ("날짜", "층", "면적", "값")} for x in s[:10]],
                   "전세": [{"날짜": x["날짜"], "층": x["층"], "면적": x["면적"], "값": x["보증금"], "갱신": x["갱신"]} for x in jeon[:10]],
                   "월세": [{"날짜": x["날짜"], "층": x["층"], "면적": x["면적"], "값": x["보증금"], "월": x["월세"], "갱신": x["갱신"]} for x in wol[:10]]},
            "거래수": len(s) + len(l)})
    years = [x["년"] for x in mine if x.get("년")]
    return {"보기": "단지", "종류": kind, "이름": key[2], "동": key[0], "지번": key[1], "준공": years[0] if years else None,
            "평형": out, "같은번지": [k[2] for k in others]}


def _price_town(kind, sales, rents, limit=40):
    """동네의 단지 목록. 매매 자료가 막힌 종류는 전세로 보여 줌."""
    use, val = (sales, lambda x: x["값"]) if sales else ([x for x in rents if not x["월세"]], lambda x: x["보증금"])
    since, groups = _since(RECENT_MONTHS), {}
    for x in use:
        groups.setdefault(_key3(x), []).append(x)
    out = []
    for key, xs in groups.items():
        grp = _sizes([x["면적"] for x in xs])
        recent = [x for x in xs if x["날짜"][:7] >= since] or xs
        ids = [grp.get(x["면적"]) for x in recent]
        top = max(set(ids), key=lambda i: (ids.count(i), -(i or 0)))  # 가장 많이 거래된 면적을 대표로
        rep = [x for x in recent if grp.get(x["면적"]) == top]
        out.append({"이름": key[2], "동": key[0], "지번": key[1], "건수": len(xs), "면적": rep[0]["면적"],
                    "값": _mid([val(x) for x in rep]), "최근": max(x["날짜"] for x in xs)})
    out.sort(key=lambda x: (-x["건수"], x["이름"]))
    per = [x for x in sales if x["날짜"][:7] >= since]
    return {"보기": "동네", "종류": kind, "기준": "매매" if sales else "전세", "단지": out[:limit], "단지수": len(out),
            "평당가": _mid([_per_py(x) for x in per]), "건수": len(per),
            "흐름": _flow(sales, _per_py) if sales else None}


def _price_land(rows):
    """지목별 토지 평당가. 지분만 사고판 거래는 값이 튀어서 계산에서 빼고 건수만 알려 줌."""
    share, rows = sum(1 for x in rows if x["지분"]), [x for x in rows if not x["지분"]]
    since, groups = _since(RECENT_MONTHS), {}
    for x in rows:
        groups.setdefault(x["이름"] or "기타", []).append(x)
    out = []
    for jm, xs in groups.items():
        xs.sort(key=lambda x: x["날짜"], reverse=True)
        recent = [p for p in (_per_py(x) for x in xs if x["날짜"][:7] >= since) if p]
        out.append({"지목": jm, "거래수": len(xs),
                    "평당가": {"건수": len(recent), "중간값": _mid(recent), "최저": round(min(recent)), "최고": round(max(recent))} if recent else None,
                    "흐름": _flow(xs, _per_py),
                    "최근": [{"날짜": x["날짜"], "동": x["동"], "지번": x["지번"], "용도": x["용도"], "면적": x["면적"], "값": x["값"],
                            "평당": round(_per_py(x)) if _per_py(x) else None} for x in xs[:12]]})
    out.sort(key=lambda x: (x["지목"] != "대", -x["거래수"]))  # 집 지을 수 있는 '대'가 먼저
    return {"보기": "토지", "종류": "토지", "지목": out, "지분": share}


def _spread(xs):
    xs = [x for x in xs if x]
    return {"건수": len(xs), "중간값": _mid(xs), "최저": round(min(xs)), "최고": round(max(xs))} if xs else None


def _price_house(sales, rents):
    """단독·다가구: 단지가 없고 번지도 일부 가려져 나와서, 동네 단위로 대지 평당가와 거래 목록을 보여 줌.
    집값은 땅 크기에 크게 좌우돼서 대지 평당가를 앞에 둠. 6개월 안에 거래가 없으면 1년치로 계산."""
    def land_py(x):
        return x["값"] / (x["대지"] / PYEONG) if x.get("대지") else None

    def recent(xs):
        now = [x for x in xs if x["날짜"][:7] >= _since(RECENT_MONTHS)]
        return (now, RECENT_MONTHS) if now else (xs, PRICE_MONTHS)

    out = []
    for name in sorted({x["이름"] for x in sales + rents}, key=lambda n: (n != "단독", n != "다가구", n)):
        s, l = (sorted((x for x in xs if x["이름"] == name), key=lambda x: x["날짜"], reverse=True) for xs in (sales, rents))
        jeon, wol = [x for x in l if not x["월세"]], [x for x in l if x["월세"]]
        (sn, sm), (jn, jm), (wn, wm) = recent(s), recent(jeon), recent(wol)
        out.append({
            "유형": name or "단독·다가구", "거래수": len(s) + len(l),
            "매매": {**_spread([x["값"] for x in sn]), "개월": sm, "대지평당": _spread([land_py(x) for x in sn]),
                   "연면적평당": _spread([_per_py(x) for x in sn])} if sn else None,
            "전세": {"건수": len(jn), "개월": jm, "중간값": _mid([x["보증금"] for x in jn]),
                   "최저": min(x["보증금"] for x in jn), "최고": max(x["보증금"] for x in jn)} if jn else None,
            "월세": {"건수": len(wn), "개월": wm, "보증금": _mid([x["보증금"] for x in wn]), "월": _mid([x["월세"] for x in wn])} if wn else None,
            "흐름": _flow([x for x in s if x.get("대지")], land_py),
            "최근": {"매매": [{"날짜": x["날짜"], "동": x["동"], "지번": x["지번"], "대지": x["대지"], "면적": x["면적"], "준공": x["년"],
                            "값": x["값"], "대지평당": round(land_py(x)) if x["대지"] else None} for x in s[:15]],
                   "전세": [{"날짜": x["날짜"], "동": x["동"], "면적": x["면적"], "값": x["보증금"], "갱신": x["갱신"]} for x in jeon[:15]],
                   "월세": [{"날짜": x["날짜"], "동": x["동"], "면적": x["면적"], "값": x["보증금"], "월": x["월세"], "갱신": x["갱신"]} for x in wol[:15]]}})
    return {"보기": "단독", "종류": "단독다가구", "유형": out}


def price_view(sgg, dong="", kind="", name="", jibun=""):
    """시세 화면용 자료. 단지(이름·번지)를 못 찾으면 그 동네 목록을 줌."""
    if not _sp(sgg):
        raise ValueError("시·군·구 이름이 필요해요.")
    k0 = _kind(kind) if (kind or "").strip() else ""
    if k0 and k0 not in PRICE_KINDS + ("단독다가구", "토지"):
        raise ValueError("시세는 아파트·오피스텔·빌라·단독주택·토지만 볼 수 있어요.")
    dong = re.sub(r"\s+", " ", str(dong or "")).strip()
    d = _sp(dong)
    codes, rname = _price_codes(sgg, dong)
    base = {"지역": f"{rname} {dong}".strip(), "참고": NOTE}
    want = bool(name or _parse_jibun(jibun))
    if k0 == "토지":
        rows, no, bad = _px_rows(codes, "토지", False)
        out = _price_land([x for x in rows if _in_dong(x["동"], d)])
        return {**base, **out, "미신청": ["토지 매매"] if no else [], "못가져옴": bad}
    if k0 == "단독다가구":
        sales, no_s, bad = _px_rows(codes, k0, False)
        rents, no_r, bad_r = _px_rows(codes, k0, True)
        out = _price_house([x for x in sales if _in_dong(x["동"], d)], [x for x in rents if _in_dong(x["동"], d)])
        if want:
            out["안내"] = "단독주택은 국토부가 번지를 일부 가려서 줘서, 이 집만 따로 볼 수 없어요. 동네 거래를 보여 줘요."
        return {**base, **out, "미신청": [f"단독·다가구 {t}" for t, n in (("매매", no_s), ("전월세", no_r)) if n],
                "못가져옴": sorted(set(bad + bad_r))}
    first = None
    for kd in ([k0] if k0 else PRICE_KINDS if want else ["아파트"]):  # 종류를 모르면 차례로 찾음
        sales, no_s, bad = _px_rows(codes, kd, False)
        sales = [x for x in sales if _in_dong(x["동"], d)]
        rents, no_r = [], False
        if want or no_s:  # 동네 목록은 매매만으로 되니 전월세는 필요할 때만 받음
            rents, no_r, bad_r = _px_rows(codes, kd, True)
            rents = _dedupe([x for x in rents if _in_dong(x["동"], d)])
            bad = sorted(set(bad + bad_r))
        label = "빌라" if kd == "연립다세대" else kd
        extra = {"미신청": [f"{label} {t}" for t, n in (("매매", no_s), ("전월세", no_r)) if n], "못가져옴": bad}
        if want:
            keys = {}
            for x in sales:
                keys[_key3(x)] = keys.get(_key3(x), 0) + 1
            sold = {k[:2] for k in keys}
            for x in rents:  # 전월세 자료의 이름이 조금 달라도 같은 번지면 매매 쪽 이름을 씀
                if (x["동"], x["지번"]) not in sold:
                    keys[_key3(x)] = keys.get(_key3(x), 0) + 1
            key, others = _pick_complex(keys, name, jibun)
            if key:
                return {**base, **_price_complex(kd, sales, rents, key, others), **extra}
        if first is None:
            first = {**base, **_price_town(kd, sales, rents), **extra}
    if want:
        first["안내"] = f"{name or jibun}의 최근 1년 거래를 찾지 못해서 동네 단지를 보여 줘요."
    return first


_HITS = {}


def _web_limited(request, per_min=40):
    ip = (request.headers.get("x-forwarded-for") or (request.client.host if request.client else "?")).split(",")[0].strip()
    now = _time.time()
    with _CLOCK:
        xs = [t for t in _HITS.get(ip, []) if now - t < 60]
        xs.append(now)
        _HITS[ip] = xs
        if len(_HITS) > 2000:
            _HITS.clear()
    return len(xs) > per_min


def _web(fn_name):
    from starlette.concurrency import run_in_threadpool
    from starlette.responses import JSONResponse
    hdr = {"Access-Control-Allow-Origin": "*", "Cache-Control": "no-store"}

    async def handler(request):
        if _web_limited(request):
            return JSONResponse({"error": "잠시 뒤에 다시 해 주세요(요청이 너무 많아요)."}, status_code=429, headers=hdr)
        q = request.query_params
        try:
            if fn_name == "ping":
                data = {"ok": True, "키": bool(os.environ.get("DATA_GO_KR_KEY", "").strip())}
            elif fn_name == "hubtest":  # 건축HUB가 동 전체 목록을 주는지 점검(키는 안 보여 줌)
                def probe():
                    sgg5, sname = _sgg(q.get("sgg", ""))
                    dongs = _dongs(sgg5, sname)
                    pk = _pick_dongs(dongs, q.get("dong", ""))
                    out = {"동": pk[:1], "결과": []}
                    for size in (100, 10):
                        for extra in ({}, {"platGbCd": "0"}):
                            prm = {"serviceKey": _key(), "_type": "json", "numOfRows": size, "pageNo": 1,
                                   "sigunguCd": sgg5, "bjdongCd": dongs[pk[0]] if pk else ""}
                            prm.update(extra)
                            try:
                                raw = _get(HUB, prm)
                                txt = raw.decode("utf-8", "ignore")
                                out["결과"].append({"줄": size, "추가": extra, "길이": len(raw),
                                                  "앞": re.sub(r"serviceKey=[^&\s\"]+", "serviceKey=***", txt[:160])})
                            except Exception as e:
                                out["결과"].append({"줄": size, "추가": extra, "오류": f"{type(e).__name__}: {str(e)[:120]}"})
                    return out
                data = await run_in_threadpool(probe)
            elif fn_name == "building":
                data = await run_in_threadpool(building_info, q.get("sgg", ""), q.get("dong", ""), q.get("jibun", ""),
                                               q.get("road", ""), q.get("num", ""), q.get("name", ""))
            elif fn_name == "rents":
                data = await run_in_threadpool(nearby_rents, q.get("sgg", ""), q.get("dong", ""),
                                               q.get("months", "3"), q.get("jibun", ""))
            elif fn_name == "price":
                data = await run_in_threadpool(price_view, q.get("sgg", ""), q.get("dong", ""), q.get("kind", ""),
                                               q.get("name", ""), q.get("jibun", ""))
            else:
                data = await run_in_threadpool(nearby_trades, q.get("sgg", ""), q.get("dong", ""),
                                               q.get("months", "3"), q.get("jibun", ""))
            return JSONResponse(data, headers=hdr)
        except (ValueError, RuntimeError) as e:
            return JSONResponse({"error": str(e)}, status_code=400, headers=hdr)
        except Exception as e:
            return JSONResponse({"error": f"서버 오류: {type(e).__name__}"}, status_code=502, headers=hdr)
    return handler


if hasattr(mcp, "custom_route"):
    for _p, _f in (("/api/ping", "ping"), ("/api/building", "building"), ("/api/nearby", "nearby"),
                   ("/api/rents", "rents"), ("/api/price", "price"), ("/api/hubtest", "hubtest")):
        mcp.custom_route(_p, methods=["GET"])(_web(_f))


# ================================================================ 실행

if __name__ == "__main__":
    mcp.run(transport="streamable-http")
