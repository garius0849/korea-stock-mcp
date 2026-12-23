"""KOSIS(국가통계포털) 경제지표 + 저평가 종목 순위 MCP 서버 (Render 배포용)

환경변수
  KOSIS_API_KEY  KOSIS 공유서비스(OpenAPI) 인증키 (경제지표 도구에만 필요, 없어도 서버는 뜸)
  DART_API_KEY   OpenDART 인증키 (저평가 순위 도구, 주식 MCP와 같은 키)
"""
import asyncio
import io
import json
import os
import re
import statistics
import tempfile
import time
import zipfile
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone

import httpx
from mcp.server.fastmcp import FastMCP

import datastats as ds

KOSIS_KEY = os.environ.get("KOSIS_API_KEY", "")
KOSIS = "https://kosis.kr/openapi"
KST = timezone(timedelta(hours=9))

mcp = FastMCP(
    "korea-econ",
    host="0.0.0.0",
    port=int(os.environ.get("PORT", 8000)),
)


# ─────────────────────────── KOSIS 기본 호출 ───────────────────────────

class KosisError(RuntimeError):
    def __init__(self, code, msg):
        super().__init__(f"KOSIS 오류 {code}: {msg}")
        self.code = str(code)


_ERR_HELP = {
    "10": "인증키가 없다(KOSIS_API_KEY 확인)", "11": "인증키 기간 만료", "20": "필수 요청변수 누락",
    "21": "잘못된 요청변수", "30": "조회 결과 없음", "31": "결과가 너무 많다(기간·항목을 좁혀라)",
    "40": "호출 횟수 제한(분당)", "41": "조회 건수 제한", "42": "사용자 이용 제한", "50": "KOSIS 서버 오류",
}

# 수록주기: 입력은 Y/H/Q/M/D/IR, 응답은 A/S/Q/M/D/IR
_CYCLE_IN = {"A": "Y", "Y": "Y", "S": "H", "H": "H", "Q": "Q", "M": "M", "D": "D", "IR": "IR",
             "년": "Y", "연": "Y", "반기": "H", "분기": "Q", "월": "M", "일": "D", "부정기": "IR"}
_CYCLE_NAME = {"Y": "연", "H": "반기", "Q": "분기", "M": "월", "D": "일", "IR": "부정기"}
_CYCLE_OUT = {"Y": "A", "H": "S", "Q": "Q", "M": "M", "D": "D", "IR": "IR"}


async def _kget(client: httpx.AsyncClient, path: str, params: dict) -> list[dict]:
    """KOSIS 호출 → 행 목록. 오류면 KosisError."""
    if not KOSIS_KEY:
        raise RuntimeError("KOSIS_API_KEY 환경변수가 설정되지 않았습니다. Render 서비스 Environment에 넣어주세요.")
    q = {"apiKey": KOSIS_KEY, "format": "json", "jsonVD": "Y", **{k: v for k, v in params.items() if v not in (None, "")}}
    r = await client.get(f"{KOSIS}/{path}", params=q)
    r.raise_for_status()
    try:
        data = r.json()
    except ValueError:
        raise RuntimeError(f"KOSIS 응답을 읽지 못했다: {r.text[:200]}")
    if isinstance(data, dict):
        code = data.get("err") or data.get("errCd") or data.get("ERR_CODE")
        if code is not None:
            code = str(code)
            if code == "30":
                return []
            raise KosisError(code, data.get("errMsg") or _ERR_HELP.get(code, ""))
        for v in data.values():  # 혹시 {"list":[...]} 형태면
            if isinstance(v, list):
                return v
        return [data]
    return data or []


def _client():
    return httpx.AsyncClient(timeout=40, follow_redirects=True)


async def _search(client, keyword: str, n: int = 20) -> list[dict]:
    rows = await _kget(client, "statisticsSearch.do", {
        "method": "getList", "searchNm": keyword, "sort": "RANK", "startCount": 1, "resultCount": n})
    return rows


async def _cycles(client, org_id: str, tbl_id: str) -> list[str]:
    """통계표에 수록된 주기(입력 형식 Y/H/Q/M/D/IR). 못 읽으면 빈 목록."""
    try:
        rows = await _kget(client, "statisticsData.do", {"method": "getMeta", "type": "PRD", "orgId": org_id, "tblId": tbl_id})
    except Exception:
        return []
    out = []
    for r in rows:
        c = _CYCLE_IN.get(str(r.get("PRD_SE", "")).strip())
        if c and c not in out:
            out.append(c)
    return out


async def _data(client, org_id, tbl_id, cycle="", start="", end="", recent=0, item_ids="", objs=()):
    """통계표 자료 조회. 분류 단계 수를 몰라도 되도록 objL1부터 하나씩 늘려가며 시도한다.
    cycle을 비우면 통계표 수록주기에서 고른다(월→분기→연 순 선호). 돌려주는 값: (행 목록, 사용한 주기)"""
    cands = [_CYCLE_IN.get(cycle.upper() if cycle.isascii() else cycle, cycle.upper())] if cycle else []
    if not cands:
        have = await _cycles(client, org_id, tbl_id)
        cands = [c for c in ("M", "Q", "Y", "H", "D", "IR") if c in have] or ["M", "Q", "Y"]
    period = {"startPrdDe": start, "endPrdDe": end} if (start or end) else {"newEstPrdCnt": recent or 1}
    last_err = None
    for cyc in cands:
        for levels in range(max(1, len(objs)), 9):
            objp = {f"objL{i + 1}": (objs[i] if i < len(objs) and objs[i] else "ALL") for i in range(levels)}
            try:
                rows = await _kget(client, "Param/statisticsParameterData.do", {
                    "method": "getList", "orgId": org_id, "tblId": tbl_id, "itmId": item_ids or "ALL",
                    "prdSe": cyc, **objp, **period})
                return rows, cyc
            except KosisError as e:
                last_err = e
                if e.code == "20":      # 분류 단계가 더 있다 → 한 단계 늘려서 다시
                    continue
                if e.code == "21":      # 주기·시점이 안 맞을 수 있다 → 다음 주기
                    break
                raise
    if last_err:
        raise last_err
    return [], cands[0]


def _label(r: dict) -> str:
    cls = [r.get(f"C{i}_NM") for i in range(1, 9) if r.get(f"C{i}_NM")]
    return " / ".join([*cls, r.get("ITM_NM") or ""]).strip(" /")


def _match(r: dict, keyword: str) -> bool:
    """keyword의 단어(공백으로 구분)가 모두 분류명·항목명에 들어 있으면 True. '!'로 시작하는 단어는 제외."""
    text = _label(r)
    for w in keyword.split():
        if w.startswith("!"):
            if w[1:] and w[1:] in text:
                return False
        elif w not in text:
            return False
    return True


def _num(s) -> float | None:
    s = str(s).replace(",", "").replace("%", "").strip()
    try:
        return float(s)
    except ValueError:
        return None


# ─────────────────────────── 주요 지표 ───────────────────────────
# (분류, 지표명, 검색어(표를 못 찾을 때), orgId, tblId, 항목·분류 이름 필터)
# 표 번호가 바뀌거나 틀려도 검색어로 다시 찾는다. 필터는 _match 규칙(공백=AND, !=제외).
KEY_INDICATORS = [
    ("물가", "소비자물가지수(총지수)", "소비자물가지수", "101", "DT_1J22003", "총지수"),
    ("물가", "생산자물가지수(총지수)", "생산자물가지수", "301", "DT_404Y014", "총지수"),
    ("고용", "실업률", "경제활동인구 실업률", "101", "DT_1DA7002S", "실업률 계"),
    ("고용", "고용률", "경제활동인구 고용률", "101", "DT_1DA7002S", "고용률 계"),
    ("생산", "전산업생산지수", "전산업생산지수", "101", "DT_1JH20201", "전산업생산지수 원지수"),
    ("소비", "소매판매액지수", "소매판매액지수", "101", "DT_1K41012", "총지수 불변"),
    ("경기", "경기종합지수 동행지수 순환변동치", "경기종합지수", "101", "DT_1C8015", "동행지수 순환변동치"),
    ("무역", "수출액(천달러)", "수출입총괄", "134", "DT_134001_001", "수출금액"),
    ("무역", "수입액(천달러)", "수출입총괄", "134", "DT_134001_001", "수입금액"),
    # 기준금리: KOSIS에는 한국은행 원표가 없어 OECD 수록표(분기)를 쓴다. 미래 분기(전망치)는 잘라낸다.
    ("금리", "한국은행 기준금리(OECD 수록, 분기)", "중앙은행 기준금리", "101", "DT_2OEEO032", "대한민국"),
    # 환율: OECD 수록 월평균 명목환율(원/달러)
    ("환율", "원/달러 환율(월평균)", "명목 환율", "101", "DT_2STES020", "대한민국"),
    ("인구", "주민등록인구", "주민등록인구", "101", "DT_1B040A3", "전국 총인구수"),
]


def _now_period(cyc: str) -> str:
    """주기별 '현재' 시점 문자열(KOSIS PRD_DE 형식). 이보다 뒤는 전망치로 보고 버린다."""
    t = datetime.now(KST)
    if cyc == "M":
        return f"{t.year}{t.month:02d}"
    if cyc == "Q":
        return f"{t.year}{(t.month - 1) // 3 + 1:02d}"
    if cyc == "H":
        return f"{t.year}{(t.month - 1) // 6 + 1:02d}"
    if cyc == "D":
        return t.strftime("%Y%m%d")
    return str(t.year)


async def _one_indicator(client, sem, ind):
    cls, name, kw, org, tbl, flt = ind
    async with sem:
        tries = [(org, tbl)]
        rows, cyc, err = [], "", None
        for i in range(2):
            for o, t in tries:
                try:
                    rows, cyc = await _data(client, o, t, recent=13)
                    rows = [r for r in rows if _match(r, flt)] if flt else rows
                    if rows:
                        org, tbl = o, t
                        break
                except Exception as e:  # noqa: BLE001
                    err = e
            if rows or i == 1:
                break
            # 표를 못 찾았으면 검색해서 상위 3개 표로 다시
            try:
                found = await _search(client, kw, 5)
                tries = [(f.get("ORG_ID"), f.get("TBL_ID")) for f in found[:3] if f.get("TBL_ID")]
            except Exception as e:  # noqa: BLE001
                err = e
                break
    if not rows:
        return {"분류": cls, "지표": name, "오류": str(err) if err else "값을 찾지 못함(search_tables로 직접 찾기)"}
    # 첫 번째 계열(이름이 같은 행들)만 사용
    first = _label(rows[0])
    series = sorted((r for r in rows if _label(r) == first), key=lambda r: r.get("PRD_DE", ""))
    now = _now_period(cyc)
    series = [r for r in series if str(r.get("PRD_DE", "")) <= now] or series
    last = series[-1]
    out = {"분류": cls, "지표": name, "값": last.get("DT"), "단위": last.get("UNIT_NM"),
           "시점": last.get("PRD_DE"), "세부": first, "org_id": org, "tbl_id": tbl}
    lag = {"M": 12, "Q": 4, "H": 2, "Y": 1}.get(cyc)
    if lag and len(series) > lag:
        a, b = _num(last.get("DT")), _num(series[-1 - lag].get("DT"))
        if a is not None and b:
            out["전년동기 대비(%)"] = round((a - b) / abs(b) * 100, 2)
    return out


@mcp.tool()
async def key_statistics(keyword: str = "") -> list[dict]:
    """주요 경제지표 최신값(KOSIS): 소비자·생산자물가, 실업률·고용률, 산업생산, 소매판매, 경기동행지수,
    수출·수입, 기준금리, 원/달러 환율, 인구. 전년동기 대비 변화율도 준다.
    keyword를 주면 지표명/분류에 그 단어가 들어간 것만 조회한다. 가장 먼저 써볼 도구.
    결과의 org_id·tbl_id를 get_series, series_stats에 넘기면 시계열을 볼 수 있다."""
    inds = [i for i in KEY_INDICATORS if not keyword or keyword in i[0] or keyword in i[1]]
    if not inds:
        return [{"안내": f"'{keyword}'에 맞는 주요지표가 없다. search_tables로 검색하라."}]
    sem = asyncio.Semaphore(4)
    async with _client() as client:
        return list(await asyncio.gather(*(_one_indicator(client, sem, i) for i in inds)))


@mcp.tool()
async def search_tables(keyword: str, count: int = 20) -> list[dict]:
    """KOSIS 통계표 검색. 예: '소비자물가지수', '실업률', '가계부채', '주택가격'.
    결과의 org_id·tbl_id를 list_items, get_series, series_stats에 넘긴다."""
    async with _client() as client:
        rows = await _search(client, keyword, max(1, min(count, 50)))
    return [{
        "org_id": r.get("ORG_ID"), "tbl_id": r.get("TBL_ID"), "통계표": r.get("TBL_NM"),
        "기관": r.get("ORG_NM"), "통계명": r.get("STAT_NM"),
        "수록기간": f"{r.get('STRT_PRD_DE', '')} ~ {r.get('END_PRD_DE', '')}",
        "링크": r.get("TBL_VIEW_URL") or r.get("LINK_URL"),
    } for r in rows]


@mcp.tool()
async def list_items(org_id: str, tbl_id: str) -> dict:
    """통계표의 분류·항목 목록(코드와 이름)과 수록주기를 보여준다.
    get_series의 item_ids(항목코드)·class_codes(분류코드)나 keyword(이름) 필터를 정할 때 쓴다."""
    async with _client() as client:
        rows = await _kget(client, "statisticsData.do", {"method": "getMeta", "type": "ITM", "orgId": org_id, "tblId": tbl_id})
        cycles = await _cycles(client, org_id, tbl_id)
    groups: dict = {}
    for r in rows:
        g = groups.setdefault(r.get("OBJ_ID"), {"이름": r.get("OBJ_NM"), "값": []})
        if len(g["값"]) < 150:
            g["값"].append({"코드": r.get("ITM_ID"), "이름": r.get("ITM_NM"),
                           **({"상위코드": r["UP_ITM_ID"]} if r.get("UP_ITM_ID") else {}),
                           **({"단위": r["UNIT_NM"]} if r.get("UNIT_NM") else {})})
    return {
        "수록주기(cycle)": [f"{_CYCLE_NAME.get(c, c)}({c})" for c in cycles] or "확인 못 함",
        "분류·항목": [{"구분": "항목(item_ids)" if k == "ITEM" else f"분류 {k}", **v} for k, v in groups.items()],
        "참고": "OBJ_ID가 ITEM인 것이 항목(item_ids)이고 나머지는 분류다. 분류 순서대로 class_codes에 넣는다(예: 'T10' 또는 'T10,11').",
    }


def _period_args(cycle, start, end, recent, default_recent):
    if not (start or end or recent):
        recent = default_recent
    return dict(cycle=cycle, start=start, end=end, recent=recent)


async def _fetch(org_id, tbl_id, cycle, start, end, recent, item_ids, class_codes, keyword, default_recent):
    objs = tuple(c.strip() for c in class_codes.split(",")) if class_codes else ()
    async with _client() as client:
        rows, cyc = await _data(client, org_id, tbl_id, item_ids="+".join(x for x in re.split(r"[,\s+]+", item_ids) if x),
                                objs=objs, **_period_args(cycle, start, end, recent, default_recent))
    if keyword:
        rows = [r for r in rows if _match(r, keyword)]
    return rows, cyc


@mcp.tool()
async def get_series(
    org_id: str,
    tbl_id: str,
    cycle: str = "",
    start: str = "",
    end: str = "",
    recent: int = 0,
    item_ids: str = "",
    class_codes: str = "",
    keyword: str = "",
) -> list[dict]:
    """KOSIS 통계 시계열 조회.
    cycle: M(월) Q(분기) Y(연) H(반기) D(일). 비우면 통계표 주기에서 자동 선택.
    start/end 형식: 월 202401, 분기 202401(=1분기), 연 2024, 반기 202401, 일 20240101.
    start/end를 비우면 최근 recent개(기본 12) 시점.
    item_ids: 항목코드(쉼표 구분, 비우면 전체). class_codes: 분류코드를 분류 순서대로 쉼표 구분(비우면 전체).
    keyword: 분류·항목 이름 필터(공백=모두 포함, '!단어'=제외). 예: '총지수', '실업률 계 !남자'.
    결과는 최대 300행."""
    rows, _ = await _fetch(org_id, tbl_id, cycle, start, end, recent, item_ids, class_codes, keyword, 12)
    rows.sort(key=lambda r: (_label(r), r.get("PRD_DE", "")))
    return [{"시점": r.get("PRD_DE"), "항목": _label(r), "값": r.get("DT"), "단위": r.get("UNIT_NM")}
            for r in rows[:300]]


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
_load_lock = asyncio.Lock()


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


# DART 고유번호 파일(corpCode.xml)은 압축을 풀면 수십 MB라, 통째로 읽어 트리를 만들면
# Render 무료 플랜(메모리 512MB)에서 서버가 꺼질 수 있다. 그래서 파일로 받아 한 줄씩 읽고
# 상장사(종목코드 있는 회사)만 남기며, 결과는 하루 동안 메모리·파일에 둔다.
_CORP_TTL = 86400
_CORP_FILE = os.path.join(tempfile.gettempdir(), "korea_econ_corp_codes.json")
_corp_cache: dict = {}


def _parse_corp_zip(path: str) -> dict[str, str]:
    """corpCode.xml 압축 파일 → {종목코드: 고유번호}. 한 항목씩 읽고 바로 버린다."""
    try:
        z = zipfile.ZipFile(path)
    except zipfile.BadZipFile:
        with open(path, "rb") as f:
            head = f.read(300).decode("utf-8", "replace")
        raise RuntimeError(f"DART 고유번호 조회 실패(키 확인): {head[:200]}")
    out: dict[str, str] = {}
    with z, z.open(z.namelist()[0]) as fp:
        it = ET.iterparse(fp, events=("start", "end"))
        _, root = next(it)
        for ev, el in it:
            if ev == "end" and el.tag == "list":
                sc = (el.findtext("stock_code") or "").strip()
                if sc:
                    out[sc] = el.findtext("corp_code")
                root.clear()
    return out


async def _corp_codes(client: httpx.AsyncClient) -> dict[str, str]:
    if _corp_cache and time.time() - _corp_cache["at"] < _CORP_TTL:
        return _corp_cache["map"]
    try:
        if time.time() - os.path.getmtime(_CORP_FILE) < _CORP_TTL:
            with open(_CORP_FILE, encoding="utf-8") as f:
                m = json.load(f)
            if m:
                _corp_cache.update(map=m, at=os.path.getmtime(_CORP_FILE))
                return m
    except (OSError, ValueError):
        pass
    zpath = _CORP_FILE + ".zip"
    async with client.stream("GET", f"{DART}/corpCode.xml", params={"crtfc_key": DART_KEY}) as r:
        with open(zpath, "wb") as f:
            async for chunk in r.aiter_bytes():
                f.write(chunk)
    try:
        m = await asyncio.to_thread(_parse_corp_zip, zpath)
    finally:
        try:
            os.remove(zpath)
        except OSError:
            pass
    try:
        with open(_CORP_FILE, "w", encoding="utf-8") as f:
            json.dump(m, f)
    except OSError:
        pass
    _corp_cache.update(map=m, at=time.time())
    return m


async def _financials(client, corp_codes: list[str], year: int) -> dict[str, dict]:
    """100개사씩 DART 주요계정을 받는다. 응답마다 영업이익·자본총계만 뽑고 나머지는 바로 버려
    (응답 전체를 모아 두면 수백 MB가 된다) 메모리를 적게 쓴다."""
    sem = asyncio.Semaphore(5)

    async def batch(codes):
        async with sem:
            r = await client.get(f"{DART}/fnlttMultiAcnt.json", params={
                "crtfc_key": DART_KEY, "corp_code": ",".join(codes),
                "bsns_year": str(year), "reprt_code": "11011",
            })
            data = r.json()
            del r
        if data.get("status") not in ("000", "013"):
            raise RuntimeError(f"DART 오류 {data.get('status')}: {data.get('message')}")
        part: dict = {}
        for row in data.get("list", []):
            acc = row.get("account_nm", "")
            key = "영업이익" if acc == "영업이익" else "자본" if acc == "자본총계" else None
            if key:
                part.setdefault(row["corp_code"], {}).setdefault(row.get("fs_div"), {})[key] = \
                    _num(row.get("thstrm_amount"))
        return part

    chunks = [corp_codes[i:i + 100] for i in range(0, len(corp_codes), 100)]
    raw: dict = {}
    for part in await asyncio.gather(*(batch(c) for c in chunks)):
        for corp, d in part.items():
            for fs, vals in d.items():
                raw.setdefault(corp, {}).setdefault(fs, {}).update(vals)
    return {c: (d.get("CFS") or d.get("OFS") or {}) for c, d in raw.items()}


async def _load(year: int) -> list[dict]:
    if not DART_KEY:
        raise RuntimeError("DART_API_KEY 환경변수가 없습니다. 주식 MCP 서비스에 넣은 DART 키를 이 서비스에도 넣어주세요.")
    c = _cache.get(year)
    if c and time.time() - c["at"] < 3600:
        return c["rows"]
    async with _load_lock:  # 동시에 여러 번 불려도 무거운 계산은 한 번만 돈다
        c = _cache.get(year)
        if c and time.time() - c["at"] < 3600:
            return c["rows"]
        return await _load_fresh(year)


async def _load_fresh(year: int) -> list[dict]:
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


# ─────────────────────────── 통계 도구 ───────────────────────────

def _valid(rows, market="ALL", min_cap=0, max_cap=0, exclude_holdings=False):
    """보통주(우선주·스팩 제외) 중 조건에 맞는 행과 지표. (전체 보통주, 지표 계산된 행)"""
    base = []
    for r in rows:
        code, name = r["코드"], r["종목명"]
        if code[-1:] != "0" or "스팩" in name:
            continue
        if market != "ALL" and r["시장"] != market:
            continue
        cap = r["시총억"]
        if cap is not None and (cap < min_cap or (max_cap and cap >= max_cap)):
            continue
        if exclude_holdings and _is_holding(code, name):
            continue
        base.append(r)
    ok = []
    for r in base:
        cap, op, eq = r["시총억"], r["영업이익"], r["자본"]
        if cap and op and eq and op > 0 and eq > 0:
            ok.append({**r, "POR": cap * 1e8 / op, "PBR": cap * 1e8 / eq, "ROE": op / eq * 100})
    return base, ok


def _dist(xs):
    d = ds.describe(xs, 2)
    lo, hi = ds.iqr_bounds(xs, 3.0)
    if lo is not None:
        d["극단값 수(사분위 범위 3배 밖)"] = sum(1 for x in ds.clean(xs) if x < lo or x > hi)
    return d


def market_summary(rows, market, min_cap, max_cap, exclude_holdings):
    base, ok = _valid(rows, market, min_cap, max_cap, exclude_holdings)
    caps = [r["시총억"] for r in base if r["시총억"]]
    out = {
        "데이터 점검": {
            "대상 보통주": len(base),
            "시가총액 없음": sum(1 for r in base if not r["시총억"]),
            "재무 없음(사업보고서 미제출·금융업 등)": sum(1 for r in base if r["영업이익"] is None or r["자본"] is None),
            "영업적자": sum(1 for r in base if r["영업이익"] is not None and r["영업이익"] <= 0),
            "자본잠식(자본 0 이하)": sum(1 for r in base if r["자본"] is not None and r["자본"] <= 0),
            "지표 계산된 종목": len(ok),
        },
        "시가총액(억)": _dist(caps),
        "POR(시총÷영업이익)": _dist([r["POR"] for r in ok]),
        "PBR(시총÷자본)": _dist([r["PBR"] for r in ok]),
        "영업ROE(%)": _dist([r["ROE"] for r in ok]),
    }
    if len(ok) >= 25:
        ok_sorted = sorted(ok, key=lambda r: r["시총억"])
        n = len(ok_sorted)
        buckets = []
        for i in range(5):
            part = ok_sorted[i * n // 5:(i + 1) * n // 5]
            buckets.append({
                "구간": f"{i + 1}분위({'소형' if i == 0 else '대형' if i == 4 else '중간'})",
                "시총 범위(억)": [round(part[0]["시총억"]), round(part[-1]["시총억"])],
                "종목 수": len(part),
                "POR 중앙값": round(statistics.median(r["POR"] for r in part), 2),
                "PBR 중앙값": round(statistics.median(r["PBR"] for r in part), 2),
                "영업ROE 중앙값(%)": round(statistics.median(r["ROE"] for r in part), 1),
            })
        out["시가총액 5분위별 중앙값"] = buckets
    return out


@mcp.tool()
async def market_stats(
    market: str = "ALL",
    min_market_cap_eok: int = 0,
    max_market_cap_eok: int = 0,
    fiscal_year: int = 0,
    exclude_holdings: bool = False,
) -> dict:
    """시장 전체의 POR·PBR·영업ROE·시가총액 분포(평균·중앙값·사분위·10/90%·극단값 수)와
    시가총액 5분위별 중앙값(소형주가 정말 싼지), 데이터 점검(재무 없음·영업적자·자본잠식 종목 수)을 보여준다.
    저평가 순위의 '싸다'가 시장 기준으로 어느 정도인지 볼 때 쓴다. 조건 인자는 rank_undervalued와 같다.
    첫 호출은 30~60초 걸릴 수 있다(1시간 캐시)."""
    now = datetime.now(KST)
    year = fiscal_year or (now.year - 1 if now.month >= 4 else now.year - 2)
    market = market.upper()
    if market not in ("ALL", "KOSPI", "KOSDAQ"):
        raise ValueError("market은 ALL, KOSPI, KOSDAQ 중 하나")
    rows = await _load(year)
    return {
        "조회시각": now.strftime("%Y-%m-%d %H:%M"),
        "재무기준": f"{year}년 사업보고서",
        "조건": {"시장": market, "최소시총(억)": min_market_cap_eok, "최대시총(억)": max_market_cap_eok or None,
               "지주사제외": exclude_holdings},
        **market_summary(rows, market, min_market_cap_eok, max_market_cap_eok, exclude_holdings),
        "참고": ("지표 분포는 영업흑자·자본 양수인 보통주만으로 계산했다(적자 기업은 POR이 정의되지 않음 → 생존 기업만 본 분포). "
               "치우친 분포라 평균보다 중앙값을 보라. 극단값은 사분위 범위의 3배 밖에 있는 종목 수다."),
    }


def stock_position(rows, query, exclude_holdings=False):
    q = query.strip()
    me = next((r for r in rows if r["코드"] == q or r["종목명"] == q), None)
    if not me and q:
        hits = [r for r in rows if q in r["종목명"]]
        if len(hits) > 1:
            names = ", ".join(f"{r['종목명']}({r['코드']})" for r in sorted(hits, key=lambda r: len(r["종목명"]))[:10])
            return {"error": f"'{query}'에 종목 {len(hits)}개가 걸린다. 정확한 종목명이나 코드로 다시 조회하라: {names}"}
        me = hits[0] if hits else None
    if not me:
        return {"error": f"'{query}'를 시장 목록에서 찾지 못했다(코스피·코스닥 보통주만)."}
    out = {"종목명": me["종목명"], "코드": me["코드"], "시장": me["시장"], "시가총액(억)": me["시총억"],
           "영업이익(억)": round(me["영업이익"] / 1e8) if me["영업이익"] is not None else None,
           "자본총계(억)": round(me["자본"] / 1e8) if me["자본"] is not None else None}
    op, eq, cap = me["영업이익"], me["자본"], me["시총억"]
    if not (cap and op and eq and op > 0 and eq > 0):
        why = ("재무 자료가 없어" if op is None or eq is None else "영업적자라서" if op <= 0
               else "자본잠식이라서" if eq <= 0 else "시가총액이 없어")
        out["판정"] = f"{why} POR·PBR·영업ROE를 비교할 수 없다."
        return out
    mine = {"POR": cap * 1e8 / op, "PBR": cap * 1e8 / eq, "ROE": op / eq * 100}
    _, mk = _valid(rows, me["시장"], exclude_holdings=exclude_holdings)
    caps = sorted(r["시총억"] for r in mk)
    n = len(caps)
    # 같은 시장에서 시총이 비슷한 종목(시총 순위 ±10% 구간)
    i = sum(1 for c in caps if c < cap)
    lo_i, hi_i = max(0, i - n // 10), min(n, i + n // 10 + 1)
    band = [r for r in mk if caps[lo_i] <= r["시총억"] <= caps[hi_i - 1]]
    comp = {}
    for k, label, higher in (("POR", "POR", False), ("PBR", "PBR", False), ("ROE", "영업ROE(%)", True)):
        allv = [r[k] for r in mk]
        bv = [r[k] for r in band]
        pr, prb = ds.pct_rank(mine[k], allv), ds.pct_rank(mine[k], bv)
        good = pr if higher else 100 - pr
        comp[label] = {
            "이 종목": round(mine[k], 2),
            f"{me['시장']} 중앙값": round(statistics.median(allv), 2),
            f"{me['시장']} 내 백분위": round(pr),
            "비슷한 시총 중앙값": round(statistics.median(bv), 2),
            "비슷한 시총 내 백분위": round(prb),
            "판정": "시장보다 매력적" if good >= 75 else "시장보다 덜 매력적" if good <= 25 else "시장 평균권",
        }
    ranked = _rank(rows, "ALL", 0, -1e9, "score", 100000, exclude_holdings, 0)
    pos = next((r for r in ranked if r["코드"] == me["코드"]), None)
    out["지표 비교"] = comp
    out["비교 범위"] = {f"{me['시장']} 흑자 보통주": len(mk), "비슷한 시총 구간(억)": [round(caps[lo_i]), round(caps[hi_i - 1])],
                    "구간 종목 수": len(band)}
    if pos:
        out["종합점수 순위(전체 흑자 보통주)"] = f"{pos['순위']}/{len(ranked)}위 (점수 {pos['종합점수']})"
    return out


@mcp.tool()
async def compare_to_market(company: str, fiscal_year: int = 0, exclude_holdings: bool = False) -> dict:
    """한 종목의 POR·PBR·영업ROE가 같은 시장 전체와 시가총액이 비슷한 종목들 사이에서 몇 % 위치인지(백분위) 보여준다.
    종합점수(rank_undervalued 방식) 전체 순위도 함께 준다. company: 종목명 또는 6자리 코드."""
    now = datetime.now(KST)
    year = fiscal_year or (now.year - 1 if now.month >= 4 else now.year - 2)
    rows = await _load(year)
    return {
        "조회시각": now.strftime("%Y-%m-%d %H:%M"), "재무기준": f"{year}년 사업보고서",
        **stock_position(rows, company, exclude_holdings),
        "참고": ("백분위는 비교 종목 중 이 종목보다 값이 작은 곳의 비율이다. POR·PBR은 낮을수록, 영업ROE는 높을수록 매력적으로 본다. "
               "비슷한 시총 구간은 같은 시장에서 시총 순위 앞뒤 10%다. 단순 지표 비교이며 투자 권유가 아니다."),
    }


_LAG = {"A": 1, "S": 2, "Q": 4, "M": 12, "SM": 24}
_PER_YEAR = {"A": 1, "S": 2, "Q": 4, "M": 12, "SM": 24, "D": 250}


def analyze_series(points, cycle):
    """points: [(시점, 값)] 시간순 → 통계 요약"""
    pts = [(t, v) for t, v in points if v is not None]
    if len(pts) < 3:
        return {"error": "값이 3개 미만이라 통계를 낼 수 없다."}
    ts, xs = [p[0] for p in pts], [p[1] for p in pts]
    last, prev = xs[-1], xs[-2]
    out = {"기간": f"{ts[0]} ~ {ts[-1]} ({len(xs)}개)", "최신값": last, "최신 시점": ts[-1],
           "직전 대비": {"변화": round(last - prev, 4), "변화율(%)": ds.rnd(ds.ratio(last - prev, abs(prev), 100), 2)}}
    lag = _LAG.get(cycle)
    if lag and len(xs) > lag:
        out["전년 같은 때 대비"] = {"비교 시점": ts[-1 - lag], "변화": round(last - xs[-1 - lag], 4),
                              "변화율(%)": ds.rnd(ds.ratio(last - xs[-1 - lag], abs(xs[-1 - lag]), 100), 2)}
    years = (len(xs) - 1) / _PER_YEAR.get(cycle, 1)
    if years >= 1:
        out["연평균 증가율(CAGR, %)"] = ds.rnd(ds.cagr(xs[0], last, years), 2)
    w = {"M": 12, "Q": 4, "D": 20, "SM": 6}.get(cycle, 3)
    if len(xs) >= w:
        ma = sum(xs[-w:]) / w
        out[f"최근 {w}개 이동평균"] = round(ma, 4)
        out["이동평균 대비(%)"] = ds.rnd(ds.ratio(last - ma, abs(ma), 100), 2)
    out["분포"] = ds.describe(xs, 4)
    out["역사적 위치(백분위)"] = round(ds.pct_rank(last, xs))
    hi, lo = max(range(len(xs)), key=xs.__getitem__), min(range(len(xs)), key=xs.__getitem__)
    out["최고"], out["최저"] = {"값": xs[hi], "시점": ts[hi]}, {"값": xs[lo], "시점": ts[lo]}
    k = min(len(xs), 12)
    s = ds.slope(xs[-k:])
    out[f"최근 {k}개 추세(한 칸당 변화)"] = ds.rnd(s, 4)
    diffs = [xs[i] - xs[i - 1] for i in range(1, len(xs))]
    sc = ds.robust_scale(diffs)
    if sc:
        med = statistics.median(diffs)
        jumps = [{"시점": ts[i], "변화": round(d, 4), "강건 z": round((d - med) / sc, 1)}
                 for i, d in enumerate(diffs, start=1) if abs((d - med) / sc) >= 3.5]
        jumps.sort(key=lambda j: -abs(j["강건 z"]))
        out["평소와 다른 급변(강건 z 3.5 이상)"] = jumps[:8] or "없음"
    return out


@mcp.tool()
async def series_stats(
    org_id: str,
    tbl_id: str,
    cycle: str = "",
    start: str = "",
    end: str = "",
    recent: int = 0,
    item_ids: str = "",
    class_codes: str = "",
    keyword: str = "",
) -> dict:
    """KOSIS 통계 시계열(get_series와 같은 인자, start/end를 비우면 최근 60개 시점)을 통계로 요약한다.
    최신값, 직전 대비·전년 같은 때 대비 변화, 연평균 증가율(CAGR), 이동평균 대비 괴리, 분포·역사적 백분위,
    최고·최저 시점, 최근 추세 기울기, 평소와 다른 급변 시점(변화량의 강건 z점수)을 준다.
    계열이 여러 개면 계열별로(최대 10개) 나눠 계산한다. keyword로 좁히는 것을 권한다."""
    rows, cyc = await _fetch(org_id, tbl_id, cycle, start, end, recent, item_ids, class_codes, keyword, 60)
    groups: dict = {}
    for r in rows:
        groups.setdefault(_label(r), {"단위": r.get("UNIT_NM"), "pts": []})["pts"].append((r.get("PRD_DE"), _num(r.get("DT"))))
    if not groups:
        return {"error": "조회된 값이 없다. org_id·tbl_id·주기·기간·필터를 확인하라(list_items)."}
    c = _CYCLE_OUT.get(cyc, cyc)
    out = {name: {"단위": g["단위"], **analyze_series(sorted(g["pts"]), c)}
           for name, g in list(groups.items())[:10]}
    if len(groups) > 10:
        out["참고"] = f"계열이 {len(groups)}개라 앞 10개만 계산했다. keyword·item_ids·class_codes로 좁혀라."
    return out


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


