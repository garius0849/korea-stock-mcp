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
"""
import os
import re
import json
import statistics as st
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
    "연립다세대": ("RTMSDataSvcRHTrade/getRTMSDataSvcRHTrade", "RTMSDataSvcRHRent/getRTMSDataSvcRHRent"),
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
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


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


# ================================================================ 실행

if __name__ == "__main__":
    mcp.run(transport="streamable-http")
