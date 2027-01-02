"""저평가 주식찾기 웹사이트용 API 서버 (Render 배포용)

MCP 서버(servser.py, company_server.py)의 도구 함수를 그대로 불러 써서
웹페이지가 부를 수 있는 일반 주소(JSON)로 내보낸다.

필요 환경변수: DART_API_KEY, (선택) PORT, ALLOW_ORIGIN(기본 *)
Render 시작 명령: python web_api.py

주소
  GET /api/ping                     서버 깨우기·상태
  GET /api/screen?...               조건 검색 (전 종목, 시가총액 실시간·실적 최근 1년)
                                    ind=업종 이름(쉼표로 여러 개), q=회사 이름·종목코드 일부
                                    cb=low 남은 CB가 많은 회사 빼기 | has CB 남은 회사만 | high 많은 회사만
  GET /api/stock/{code}/summary     종목 기본 정보와 지표
  GET /api/stock/{code}/quote       지금 주가 하나만 (CB 이론가가 장중에 따라가는 값)
  GET /api/stock/{code}/price       주가 3년치(일별)
  GET /api/stock/{code}/fin         최근 5년 실적·현금흐름·이익률
  GET /api/stock/{code}/capital     CB·유상증자·희석·주요사항 공시
  GET /api/stock/{code}/holders     최대주주·5% 보고·임원 지분 변동·최근 공시
  GET /api/stock/{code}/trend       6년 재무 추세 통계 (get_financial_trend 그대로)
  GET /api/stock/{code}/anomaly     회계 이상 신호 점검 (check_financial_anomalies 그대로)
  GET /api/stock/{code}/peers       동종 회사 비교 (최근 1년 실적과 지금 시가총액 + 동종 고른 방법. 실적 자료에 없는 회사는 compare_peers)
  GET /api/stock/{code}/pstats      1년 주가 통계 (get_price_stats 그대로)
  GET /api/stock/{code}/position    같은 시장 전체·비슷한 시총 사이 POR·PBR·영업ROE 백분위 (compare_to_market과 같은 계산)
  GET /api/search?q=이름·코드 일부    상장사 전체(적자 회사 포함)에서 회사 후보 찾기 (종목 리뷰 화면)
  GET /api/stock/{code}/profile     회사 개요(DART 기업개황)·업종·상장 유지 기준·관리종목 지정 위험 (종목 리뷰 화면)
  /api/member/*, /api/quotes, /api/alerts/run   회원·관심 종목·알림 (members.py). 환경변수 DATABASE_URL이 있어야 켜진다
  /api/holdem/*                     홀덤 연습 앱의 친구와 같이 하는 방 (holdem_rooms.py). 메모리에만 있고 저장하지 않는다
  /api/baduki/*                     청담동 바둑이 앱의 친구와 같이 하는 방 (baduki_rooms.py). 메모리에만 있고 저장하지 않는다
"""
import contextlib
import io
import json
import math
import os
import re
import threading
import time
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
import zipfile
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone

import uvicorn
from starlette.applications import Starlette
from starlette.concurrency import run_in_threadpool
from starlette.middleware import Middleware
from starlette.middleware.cors import CORSMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.routing import Route

import baduki_rooms
import company_server as ca
import fundamentals as fu
import holdem_rooms
import industry as ind
import members
import server as ec
import servser as ks

# ------------------------------------------------------------ 상장사 목록 (메모리 절약)
# servser.py와 company_server.py는 각자 DART corpCode.xml(전체 회사 약 10만 곳, 풀면 30MB 안팎)을
# 통째로 트리로 읽는다. 서버가 막 깨어났을 때 요청 여러 개가 한꺼번에 오면 두 모듈이 동시에, 그것도 여러 번
# 읽어서 무료 Render 512MB를 넘겼다(2026-12-25 메모리 초과). 여기서는 한 번만, 한 줄씩 흘려 읽어
# 상장사만 남기고 두 모듈이 같은 목록을 쓰게 한다. 결과 모양(회사명, corp_code, 종목코드)은 그대로.
_CORP_LOCK = threading.Lock()
_CORP_LIST = None


def _shared_corps():
    global _CORP_LIST
    if _CORP_LIST is not None:
        return _CORP_LIST
    with _CORP_LOCK:
        if _CORP_LIST is not None:
            return _CORP_LIST
        raw = ks._http(f"{ks.DART}/corpCode.xml", {"crtfc_key": os.environ["DART_API_KEY"].strip()}, timeout=60)
        if not raw.startswith(b"PK"):
            try:
                d = json.loads(raw)
            except ValueError:
                d = {}
            raise ks.DartError(d.get("status", "?"), d.get("message", "상장사 목록을 받지 못했습니다."))
        out = []
        with zipfile.ZipFile(io.BytesIO(raw)) as z, z.open(z.namelist()[0]) as f:
            root = None
            for ev, el in ET.iterparse(f, events=("start", "end")):
                if ev == "start":
                    if root is None:
                        root = el
                    continue
                if el.tag == "list":
                    stock = (el.findtext("stock_code") or "").strip()
                    if stock:
                        out.append(((el.findtext("corp_name") or "").strip(), (el.findtext("corp_code") or "").strip(), stock))
                    el.clear()
                    root.clear()  # 지나간 회사는 트리에서 바로 버린다
        del raw
        _CORP_LIST = out
        ks._CORPS = ca._CORPS = out
        return out


ks._corps = _shared_corps
ca._corps = _shared_corps

KST = timezone(timedelta(hours=9))
DART = "https://opendart.fss.or.kr/api"
NAVER_LIST = "https://m.stock.naver.com/api/stocks/marketValue/{market}"
HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
    "Referer": "https://m.stock.naver.com/",
}
POOL = ThreadPoolExecutor(max_workers=8)

# 이름에 '홀딩스·지주'가 없는 주요 지주회사 (server.py와 같은 목록)
HOLDING_CODES = {
    "023590", "032190", "001040", "034730", "003550", "078930", "006260", "000880",
    "000150", "004800", "002020", "267250", "180640", "000240",
    "006040", "003090", "008930", "084110", "006120", "402340",
}
HOLDING_WORDS = ("홀딩스", "지주", "Holdings", "HOLDINGS")


# ------------------------------------------------------------ 캐시

class Cache:
    """키별 유효시간 캐시. 같은 키를 동시에 요청하면 한 번만 계산한다."""

    def __init__(self):
        self.data, self.locks, self.guard = {}, {}, threading.Lock()

    def get(self, key, ttl, fn):
        hit = self.data.get(key)
        if hit and time.time() - hit[0] < ttl:
            return hit[1]
        with self.guard:
            lock = self.locks.setdefault(key, threading.Lock())
        with lock:
            hit = self.data.get(key)
            if hit and time.time() - hit[0] < ttl:
                return hit[1]
            val = fn()
            self.data[key] = (time.time(), val)
            if len(self.data) > 600:  # 오래된 것부터 정리
                for k, _ in sorted(self.data.items(), key=lambda kv: kv[1][0])[:200]:
                    self.data.pop(k, None)
            return val


CACHE = Cache()


def _cache_ok(key, ttl, fn):
    """항목 중 하나라도 조회에 실패했으면 캐시에 남기지 않는다(다음 요청 때 다시 시도)."""
    val = CACHE.get(key, ttl, fn)
    if any(isinstance(v, dict) and (v.get("error") or any("조회에 실패" in k for k in v)) for v in val.values()):
        CACHE.data.pop(key, None)
    return val


# ------------------------------------------------------------ 전 종목 데이터

def _get(url, params=None, timeout=30):
    if params:
        url = f"{url}?{urllib.parse.urlencode(params)}"
    req = urllib.request.Request(url, headers=HEADERS)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


def _f(v):
    try:
        return float(str(v).replace(",", "").replace("%", "").strip())
    except (TypeError, ValueError):
        return None


def _naver_page(market, page):
    data = json.loads(_get(NAVER_LIST.format(market=market), {"page": page, "pageSize": 100}))
    items = data.get("stocks") if isinstance(data, dict) else data
    total = data.get("totalCount") if isinstance(data, dict) else None
    rows = []
    for it in items or []:
        if it.get("stockEndType", "stock") not in ("stock", None):
            continue  # ETF·ETN·리츠 제외
        rows.append({
            "code": str(it.get("itemCode") or it.get("reutersCode") or ""),
            "name": it.get("stockName") or it.get("itemName") or "",
            "market": market,
            "price": _f(it.get("closePrice")),
            "chg": _f(it.get("fluctuationsRatio")),
            "cap": _f(it.get("marketValue")),  # 억 원
            "halt": (it.get("tradeStopType") or {}).get("name", "TRADING") != "TRADING",
            "day": (it.get("localTradedAt") or "")[:10],
        })
    return rows, (int(total) if total else None), len(items or [])


def _naver_all():
    """코스피·코스닥 전 종목 시가총액 (5분 캐시)."""
    def market_rows(m):
        first, total, n = _naver_page(m, 1)
        pages = range(2, (total + 99) // 100 + 1) if total else range(2, 41)
        rows = list(first)
        if total:
            for r, _, _ in POOL.map(lambda p: _naver_page(m, p), pages):
                rows += r
        else:
            for p in pages:
                r, _, k = _naver_page(m, p)
                rows += r
                if k < 100:
                    break
        return rows
    return market_rows("KOSPI") + market_rows("KOSDAQ")


INDUSTRY_URL = os.environ.get(
    "INDUSTRY_URL", "https://raw.githubusercontent.com/garius0849/korea-stock-mcp/main/data/industry.json")


def _industry_map():
    """종목코드 → 표준산업분류 코드. GitHub에 매일 갱신되는 data/industry.json을 읽고, 안 되면 배포된 파일을 쓴다."""
    try:
        return json.loads(_get(INDUSTRY_URL, timeout=20)).get("codes", {})
    except Exception as ex:
        print("industry download failed:", ex)
    try:
        return json.load(open(ind.PATH, encoding="utf-8")).get("codes", {})
    except Exception:
        return {}


DATA_URL = os.environ.get("DATA_URL", "https://raw.githubusercontent.com/garius0849/korea-stock-mcp/main/data/")


def _data_file(path):
    """GitHub Actions '순위 갱신'이 평일마다 고쳐 두는 자료. GitHub에서 읽고, 안 되면 배포된 파일을 쓴다."""
    try:
        d = json.loads(_get(DATA_URL + os.path.basename(path), timeout=30))
        if isinstance(d, dict) and d:
            return d
    except Exception as ex:
        print("data download failed:", os.path.basename(path), type(ex).__name__)
    return fu.load(path)


def _fin_all():
    """종목코드 → 최근 1년 실적 기록(fundamentals.py). 순위 화면과 같은 자료다."""
    d = CACHE.get("fin_ttm", 10800, lambda: _data_file(fu.PATH))
    if not d.get("codes"):
        CACHE.data.pop("fin_ttm", None)
        raise RuntimeError("실적 자료를 읽지 못했습니다. 잠시 뒤 다시 시도해 주세요.")
    return d


def _status():
    """관리종목 목록, 관리종목 지정 우려 공지, 회사마다 남은 전환사채."""
    def read():
        d = _data_file(fu.STATUS_PATH)
        return d and {**d, "cb": _data_file(fu.CB_PATH).get("codes") or {}}
    d = CACHE.get("status", 10800, read)
    if not d or not d["cb"]:
        CACHE.data.pop("status", None)  # 못 받은 것이 있으면 다음 요청 때 다시 시도
    return d


def _eok(v):
    return None if v is None else round(v / 100, 1)  # 백만 원 → 억 원


def universe():
    """전 종목 지표 목록과 실적 기준 이름."""
    caps = CACHE.get("naver", 300, _naver_all)
    fin, st = _fin_all(), _status()
    ksic = _ksic()
    rows = []
    for r in caps:
        f = fin["codes"].get(r["code"])
        if not f:
            continue
        op, eq, debt, cap = f["op"], f["eq"], f["debt"], r["cap"]
        row = dict(r)
        row.update({
            "ind": ind.group(ksic.get(r["code"])), "ksic": ksic.get(r["code"]), "fs": f["fs"],
            "sales": _eok(f["sales"]), "op": _eok(op), "op_prev": _eok(f["a"]["op"]), "ni": _eok(f["ni"]), "eq": _eok(eq),
            "debt_ratio": round(debt / eq * 100, 1) if debt is not None and eq and eq > 0 else None,
            "fiscal": fu.label(f),
        })
        if f.get("q") and op is not None:  # 최근 1년이 어떻게 나온 값인지: 지난해, 작년 같은 기간, 올해 누적 영업이익(억 원)
            row["calc"] = {"year": f["y"], "q": f["q"], "span": fu.span(f),
                           "a": f["a"]["op"] / 100, "p": f["p"]["op"] / 100, "c": f["c"]["op"] / 100, "t": op / 100}
        if cap and op and op > 0 and eq and eq > 0:
            row["por"] = round(cap * 100 / op, 2)
            row["pbr"] = round(cap * 100 / eq, 2)
            row["roe"] = round(op / eq * 100, 1)
        row["flags"] = (["거래정지"] if r["halt"] else []) + fu.flags(f, cap, r["market"], st, r["code"], r["price"])
        row["cb"] = fu.cb_info(st, r["code"])
        row["holding"] = r["code"] in HOLDING_CODES or any(w in r["name"] for w in HOLDING_WORDS)
        rows.append(row)
    return rows, fin.get("label") or ""


# ------------------------------------------------------------ 요청 제한

class NoData(Exception):
    """도구가 '자료 없음'을 알려 온 경우(오류 문장을 그대로 화면에 보여 줌)."""


_hits, _hit_lock = {}, threading.Lock()


def _limited(request, cost=1, per_min=90):
    ip = members.client_ip(request)
    now = time.time()
    with _hit_lock:
        q = [t for t in _hits.get(ip, []) if now - t < 60]
        if len(q) + cost > per_min:
            _hits[ip] = q
            return True
        q += [now] * cost
        _hits[ip] = q
        if len(_hits) > 5000:
            _hits.clear()
    return False


def _ok(data, max_age=60):
    return JSONResponse(data, headers={"Cache-Control": f"public, max-age={max_age}"})


def _err(msg, status=502):
    return JSONResponse({"error": msg}, status_code=status)


async def _run(request, fn, cost=1):
    if _limited(request, cost):
        return None, _err("요청이 너무 많습니다. 1분 뒤 다시 시도해 주세요.", 429)
    if not os.environ.get("DART_API_KEY"):
        return None, _err("서버에 DART_API_KEY가 설정되지 않았습니다.", 500)
    try:
        return await run_in_threadpool(fn), None
    except NoData as ex:
        return None, _err(str(ex), 404)
    except Exception as ex:  # 외부 API 오류는 메시지로 돌려준다
        return None, _err(f"데이터를 가져오지 못했습니다: {type(ex).__name__}: {ex}")


def _code(request):
    c = request.path_params["code"].strip().upper()
    return c if re.fullmatch(r"[0-9A-Z]{6}", c) else None


# ------------------------------------------------------------ 주소별 처리

async def ping(request):
    ready = "fin_ttm" in CACHE.data and "naver" in CACHE.data
    return JSONResponse({"ok": True, "ready": ready, "time": datetime.now(KST).strftime("%Y-%m-%d %H:%M")})


def _qf(q, k, default=None):
    v = q.get(k)
    try:
        return float(v) if v not in (None, "") else default
    except ValueError:
        return default


async def screen(request):
    q = request.query_params
    market = (q.get("market") or "ALL").upper()
    cap_min, cap_max = _qf(q, "cap_min", 0), _qf(q, "cap_max", 0)
    por_max, pbr_max, roe_min = _qf(q, "por_max"), _qf(q, "pbr_max"), _qf(q, "roe_min", 0)
    excl = set((q.get("exclude") or "").split(","))
    holding = q.get("holding", "1") != "0"
    sort = q.get("sort") or "score"
    inds = {x.strip() for x in (q.get("ind") or "").split(",") if x.strip()}
    word = (q.get("q") or "").strip().replace(" ", "").upper()[:30]
    # low 많은 회사 빼기, has 남은 회사만, high 많은 회사만. 예전 주소의 exclude=cb는 low와 같다
    want_cb = q.get("cb") if q.get("cb") in ("low", "has", "high") else "low" if "cb" in excl else ""
    limit = int(max(1, min(_qf(q, "limit", 50), 100)))

    def work():
        rows, basis = universe()
        cand, unknown = [], 0
        for r in rows:
            if "por" not in r:
                continue  # 영업적자·자본잠식·시총 없음
            if r["code"][-1:] != "0" or "스팩" in r["name"]:
                continue  # 우선주·스팩
            if market != "ALL" and r["market"] != market:
                continue
            if inds and r.get("ind") not in inds:
                continue
            if word and word not in r["name"].replace(" ", "").upper() and not r["code"].startswith(word):
                continue
            if r["cap"] < cap_min or (cap_max and r["cap"] >= cap_max):
                continue
            if por_max is not None and r["por"] > por_max:
                continue
            if pbr_max is not None and r["pbr"] > pbr_max:
                continue
            if r["roe"] < roe_min:
                continue
            if holding and r["holding"]:
                continue
            if "loss" in excl and "순손실" in r["flags"]:
                continue
            if "debt" in excl and "부채비율 200%+" in r["flags"]:
                continue
            if "opdown" in excl and "영업이익 감소" in r["flags"]:
                continue
            if "qloss" in excl and "최근 분기 적자" in r["flags"]:
                continue
            if "admin" in excl and ("관리종목" in r["flags"] or r["halt"]):
                continue
            if "line" in excl and {"관리종목 지정 우려", "시총 상장 기준 미달", "주가 1,000원 미만"} & set(r["flags"]):
                continue
            if want_cb:
                cb = r["cb"]
                much = bool(cb) and cb["up"] >= fu.CB_LINE
                unknown += cb is None
                # 아직 확인하지 못한 회사: 뺄 때는 남겨 두고, 고를 때는 넣지 않는다. 화면이 몇 곳인지 알린다
                if much if want_cb == "low" else not (cb and cb["n"]) if want_cb == "has" else not much:
                    continue
            cand.append(dict(r))
        n = len(cand)
        if n:
            for key, rev in (("por", False), ("pbr", False), ("roe", True)):
                order = sorted(range(n), key=lambda i: cand[i][key], reverse=rev)
                for rank, i in enumerate(order):
                    cand[i]["_s"] = cand[i].get("_s", 0) + 100 * (1 - rank / max(n - 1, 1)) / 3
            for c in cand:
                c["score"] = round(c.pop("_s"), 1)
        keyf = {"score": lambda c: -c["score"], "por": lambda c: c["por"], "pbr": lambda c: c["pbr"],
                "roe": lambda c: -c["roe"], "cap": lambda c: c["cap"], "cap_desc": lambda c: -c["cap"]}.get(sort, lambda c: -c["score"])
        cand.sort(key=keyf)
        for c in cand:
            for k in ("holding", "calc", "halt", "day"):
                c.pop(k, None)
        # v: 화면이 새 조건을 아는 서버인지 본다. 2 최근 분기 적자·관리종목·상장 유지 기준, 3 CB 조건(cb)과 회사마다 cb 값
        return {"asof": datetime.now(KST).strftime("%Y-%m-%d %H:%M"), "fiscal": basis, "v": 3,
                "cb": want_cb, "cb_unknown": unknown, "total": n, "results": cand[:limit]}

    data, err = await _run(request, work)
    return err or _ok(data, 120)


async def summary(request):
    code = _code(request)
    if not code:
        return _err("종목코드 6자리가 필요합니다.", 400)

    def work():
        rows, basis = universe()
        r = next((x for x in rows if x["code"] == code), None)
        if not r:
            name, _, _ = ks._find(code)
            if not name:
                raise ValueError("해당 종목을 찾지 못했습니다.")
            r = {"code": code, "name": name}
        r = {k: v for k, v in r.items() if k != "holding"}
        try:
            p = ks.get_price(code)
            r["price"] = _f(p.get("closePrice")) or r.get("price")
            r["chg"] = _f(p.get("fluctuationsRatio"))
            r["traded_at"] = p.get("localTradedAt")
        except Exception:
            pass
        return r

    data, err = await _run(request, work)
    return err or _ok(data, 60)


def _quote(code):
    """네이버 금융의 지금 주가. open은 정규장이 열려 있는지(장이 닫혀 있으면 price는 마지막 종가)."""
    p = ks.get_price(code)
    px = _f(p.get("closePrice"))
    if not px:
        raise NoData("지금 주가를 찾지 못했습니다.")
    return {"price": px, "chg": _f(p.get("fluctuationsRatio")), "traded_at": p.get("localTradedAt"),
            "open": p.get("marketStatus") == "OPEN"}


async def quote(request):
    code = _code(request)
    if not code:
        return _err("종목코드 6자리가 필요합니다.", 400)
    data, err = await _run(request, lambda: CACHE.get(f"q{code}", 15, lambda: _quote(code)))
    return err or _ok(data, 0)


async def price(request):
    code = _code(request)
    if not code:
        return _err("종목코드 6자리가 필요합니다.", 400)
    data, err = await _run(request, lambda: CACHE.get(f"px{code}", 600, lambda: ks.get_price_history(code, 750)))
    if err:
        return err
    if "error" in data:
        return _err(data["error"], 404)
    rows = [[r["날짜"], r["종가"], r["거래량"], r["고가"], r["저가"]] for r in data["일별"] if r["종가"]]
    return _ok({"name": data["회사"], "rows": rows, "note": data.get("참고")}, 600)


def _fin(code):
    a = ca.get_profitability(code)
    if a.get("error") or not a.get("기간별"):
        return a
    m = re.match(r"(\d{4})년", a.get("기준", ""))
    periods = list(a["기간별"])
    if m:
        try:
            b = ca.get_profitability(code, year=int(m.group(1)) - 2)
            have = {p["기간"] for p in periods}
            periods += [p for p in b.get("기간별", []) if p["기간"] not in have]
        except Exception:
            pass
    periods.sort(key=lambda p: p["기간"])
    return {"name": a["회사"], "basis": a.get("기준"), "periods": periods, "notes": a.get("눈여겨볼 점")}


async def fin(request):
    code = _code(request)
    if not code:
        return _err("종목코드 6자리가 필요합니다.", 400)
    data, err = await _run(request, lambda: CACHE.get(f"fin{code}", 43200, lambda: _fin(code)), cost=3)
    if err:
        return err
    if data.get("error"):
        return _err(data["error"], 404)
    return _ok(data, 3600)


def _capital(code):
    jobs = {
        "cb": POOL.submit(ca.get_cb_status, code),
        "bw": POOL.submit(ca.get_bw_status, code),
        "dilution": POOL.submit(ca.calc_dilution, code),
        "rights": POOL.submit(ca.get_rights_issue_timeline, code, 1095),
        "events": POOL.submit(ks.get_capital_events, code, 1095),
    }
    out = {}
    for k, j in jobs.items():
        try:
            out[k] = j.result(timeout=120)
        except Exception as ex:
            out[k] = {"error": f"{type(ex).__name__}: {ex}"}
    return out


async def capital(request):
    code = _code(request)
    if not code:
        return _err("종목코드 6자리가 필요합니다.", 400)
    data, err = await _run(request, lambda: _cache_ok(f"cap{code}", 3600, lambda: _capital(code)), cost=5)
    return err or _ok(data, 1800)


def _holders(code):
    a, b = POOL.submit(ks.get_major_shareholders, code), POOL.submit(ks.get_disclosures, code, 120)
    out = {}
    for k, j in (("holders", a), ("disclosures", b)):
        try:
            out[k] = j.result(timeout=90)
        except Exception as ex:
            out[k] = {"error": f"{type(ex).__name__}: {ex}"}
    return out


async def holders(request):
    code = _code(request)
    if not code:
        return _err("종목코드 6자리가 필요합니다.", 400)
    data, err = await _run(request, lambda: _cache_ok(f"hold{code}", 3600, lambda: _holders(code)), cost=2)
    return err or _ok(data, 1800)


# ------------------------------------------------------------ 깊이 보기 (새 분석 도구)

def _tool(fn, *args):
    """MCP 도구를 불러 오류를 예외로 바꾼다(캐시에 오류가 남지 않게)."""
    out = fn(*args)
    if isinstance(out, dict) and out.get("error"):
        raise NoData(out["error"])
    return out


async def _simple(request, key, ttl, fn, cost, max_age):
    code = _code(request)
    if not code:
        return _err("종목코드 6자리가 필요합니다.", 400)
    data, err = await _run(request, lambda: CACHE.get(f"{key}{code}", ttl, lambda: fn(code)), cost=cost)
    return err or _ok(data, max_age)


async def trend(request):
    return await _simple(request, "trend", 43200, lambda c: _tool(ks.get_financial_trend, c, 6), 3, 3600)


async def anomaly(request):
    return await _simple(request, "anom", 43200, lambda c: _tool(ca.check_financial_anomalies, c), 3, 3600)


async def pstats(request):
    return await _simple(request, "pst", 600, lambda c: _tool(ks.get_price_stats, c, 250), 1, 600)


PEER_N = 8  # 업종 자료에서 고를 때 비교할 회사 수


def _industry_peers(code):
    """상장사 전체에서 DART 업종이 같은 회사를 시가총액이 가까운 순서로 고른다.
    세분류(앞 3자리)가 같은 곳이 4곳 미만이면 중분류(앞 2자리)로 넓힌다. 지주사·관리종목·거래정지·실적 자료 없는 회사는 뺀다."""
    caps, fin = CACHE.get("naver", 300, _naver_all), _fin_all()["codes"]
    ksic = _ksic()
    cap = next((r["cap"] for r in caps if r["code"] == code), None)
    mine = ksic.get(code) or ""
    if not cap or len(mine) < 2:
        return None, []
    admin = _status().get("admin") or {}
    pool = [r for r in caps if r["code"] != code and r["code"] not in admin and r["code"] in fin and r["cap"] and not r["halt"]
            and r["code"] not in HOLDING_CODES and not any(w in r["name"] for w in HOLDING_WORDS)]
    for n in (3, 2):
        same = [r for r in pool if len(mine) >= n and (ksic.get(r["code"]) or "")[:n] == mine[:n]]
        if len(same) >= 4:
            same.sort(key=lambda r: abs(math.log(r["cap"] / cap)))
            how = f"DART 업종(표준산업분류 앞 {n}자리)이 같은 상장사 {len(same)}곳 중 시가총액이 가까운 회사"
            return how, [{"code": r["code"], "name": r["name"], "ksic": ksic.get(r["code"])} for r in same[:PEER_N]]
    return None, []


def _ksic():
    m = CACHE.get("industry", 21600, _industry_map)
    if not m:
        CACHE.data.pop("industry", None)  # 못 받았으면 다음 요청 때 다시 시도
    return m


def _pick_peers(code):
    """동종 회사 고르기: 네이버 동일업종 목록에서 DART 표준산업분류 앞 2자리(중분류)가 같은 곳만.
    같은 중분류가 3곳 미만이면 업종이 다른 회사와 견주게 되므로 _industry_peers로 다시 고르고, 그마저 없을 때만 네이버 목록을 쓴다."""
    name, corp, stock = ca._find(code)
    if not corp:
        raise NoData("해당 종목을 찾지 못했습니다.")
    cand = [(c, n) for c, n in ca._naver_peers(stock) if c]
    ksic = _ksic()

    def kind(c):  # 업종 자료에 없으면(갓 상장한 회사 등) DART에 묻는다
        cc = None if ksic.get(c) else ca._find(c)[1]
        return ksic.get(c) or ((ca._dart("company.json", corp_code=cc) or {}).get("induty_code") if cc else None)
    kinds = list(POOL.map(kind, [stock] + [c for c, _ in cand]))
    mine = (kinds[0] or "")[:2]
    rows = [{"code": c, "name": n, "ksic": k} for (c, n), k in zip(cand, kinds[1:])]
    same = [r for r in rows if mine and (r["ksic"] or "")[:2] == mine]
    size = False  # 시가총액이 비슷한 회사끼리 골랐는지(화면 안내 글이 달라진다)
    if len(same) >= 3:
        keep, how = same, "네이버 동일업종 목록 중 DART 업종(표준산업분류 중분류)이 같은 회사"
    else:
        how, keep = _industry_peers(stock)
        size = bool(keep)
        if not keep:
            keep, how = rows, "네이버 동일업종 목록 그대로(DART 업종이 같은 회사를 찾지 못함)"
    kept = {r["code"] for r in keep}
    return {"method": how, "ksic": kinds[0], "size": size, "kept": keep, "dropped": [r for r in rows if r["code"] not in kept]}


def _peer_row(f):
    """fin_ttm.json 기록 → company_server.peer_metrics가 받는 모양(원). 증가율은 같은 달수끼리: 올해 누적과 작년 같은 기간."""
    won = lambda v: None if v is None else v * 1e6
    v = {"매출액": won(f["sales"]), "영업이익": won(f["op"]), "당기순이익": won(f["ni"]), "자본총계": won(f["eq"]), "부채총계": won(f["debt"])}
    now, before = ((f.get("c") or {}, f.get("p") or {}) if f.get("q") else (f.get("a") or {}, f.get("b") or {}))
    return v, won(now.get("sales")), won(before.get("sales"))


def _peer_ttm(code, pick):
    """순위·종목 요약과 같은 자료(최근 1년 실적, 지금 시가총액)로 동종 비교표를 만든다. 자료에 없는 회사면 None."""
    caps = {r["code"]: r for r in CACHE.get("naver", 300, _naver_all)}
    fin = _fin_all()["codes"]
    if code not in caps or code not in fin:
        return None
    table, mets, gone = [], [], []
    for c, n, k in [(code, caps[code]["name"], pick["ksic"])] + [(r["code"], r["name"], r["ksic"]) for r in pick["kept"]]:
        f, cap = fin.get(c), (caps.get(c) or {}).get("cap")
        if not f or not cap:
            gone.append(n)
            continue
        v, now, before = _peer_row(f)
        m = ca.peer_metrics(v, cap)
        m["매출 증가율(%)"] = ca.ds.growth(now, before)
        mets.append(m)
        table.append({"회사": n, "종목코드": c, "업종코드": k, "기준": f["fs"], "실적 기준": fu.label(f), "시가총액(억)": cap, "매출액(억)": _eok(f["sales"]),
                      **{x: ca.ds.rnd(y, 1) for x, y in m.items()}})
    if len(table) < 3:
        return None
    me, flags = fin[code], []
    if gone:
        flags.append(f"실적 자료가 없어 빠진 회사: {', '.join(gone)}")
    other = [t["회사"] for t in table[1:] if (t["업종코드"] or "")[:2] != (pick["ksic"] or "")[:2]]
    if other:
        flags.append(f"DART 업종이 이 회사와 다른 곳: {', '.join(other)}")
    late = [t["회사"] for t in table[1:] if t["실적 기준"] != table[0]["실적 기준"]]
    if late:
        flags.append(f"실적 기간이 이 회사와 다른 곳: {', '.join(late)}")
    if len({t["기준"] for t in table}) > 1:
        flags.append("연결·별도 재무제표가 섞여 있습니다(지주사·자회사 많은 회사는 차이가 큼).")
    grow = f"올해 {fu.span(me)} 매출을 작년 같은 기간과 비교" if me.get("q") else "지난 사업연도 매출을 그 전해와 비교"
    return {
        "회사": table[0]["회사"], "기준": f"{fu.label(me)} 실적과 네이버 금융 시가총액", "비교 대상": f"{len(table) - 1}곳",
        "계산식": {"매출 증가율(%)": grow, "ROE(%)": "순이익 ÷ 가장 최근 분기 말 자본", "PER(배)": "시가총액 ÷ 순이익", "POR(배)": "시가총액 ÷ 영업이익", "PBR(배)": "시가총액 ÷ 자본"},
        "지표별 비교": ca.peer_compare(mets[0], mets[1:]), "회사별 표": table,
        "동종 안의 이상값(사분위 범위 밖)": ca.peer_outliers([t["회사"] for t in table[1:]], mets[1:]),
        "눈여겨볼 점": flags or None,
    }


def _peers(code):
    pick = CACHE.get(f"pick{code}", 43200, lambda: _pick_peers(code))  # 고른 회사는 반나절, 숫자는 5분마다 새로
    if len(pick["kept"]) < 2:
        raise NoData("비교할 동종 회사를 2곳 이상 찾지 못했습니다.")
    res = _peer_ttm(code, pick) or _tool(ca.compare_peers, code, ",".join(r["code"] for r in pick["kept"]))
    return {"pick": pick, "result": res}


async def peers(request):
    return await _simple(request, "peer", 300, _peers, 4, 300)


def _market_rows():
    """server.py(stock_position)가 쓰는 모양의 전 종목 행. 재무 단위는 원."""
    caps, fin = CACHE.get("naver", 300, _naver_all), _fin_all()
    won = lambda v: None if v is None else v * 1e6
    rows = [{"코드": r["code"], "종목명": r["name"], "시장": r["market"], "종가": r["price"], "시총억": r["cap"],
             "영업이익": won(f["op"]), "자본": won(f["eq"])}
            for r in caps for f in [fin["codes"].get(r["code"])] if f]
    return rows, fin["codes"]


def _position(code):
    rows, fin = _market_rows()
    out = ec.stock_position(rows, code)
    if out.get("error"):
        raise NoData(out["error"])
    return {"조회시각": datetime.now(KST).strftime("%Y-%m-%d %H:%M"), "재무기준": fu.label(fin[out["코드"]]), **out}


async def position(request):
    return await _simple(request, "pos", 300, _position, 1, 300)


# ------------------------------------------------------------ 종목 리뷰

def _market_of(code):
    """네이버 전 종목 캐시가 이미 있으면 거기서 시장을 읽는다(없으면 새로 받지 않음)."""
    hit = CACHE.data.get("naver")
    if not hit:
        return None
    return next((r["market"] for r in hit[1] if r["code"] == code), None)


async def search(request):
    q = (request.query_params.get("q") or "").strip()[:30]
    if not q:
        return _err("회사 이름이나 종목코드를 넣어 주세요.", 400)

    def work():
        key, up = ks._name_key(q), q.upper()
        hits = []
        for n, _, s in ks._corps():
            nk = ks._name_key(n)
            if s == up or nk == key:
                rank = 0
            elif nk.startswith(key) or s.startswith(up):
                rank = 1
            elif key in nk:
                rank = 2
            else:
                continue
            hits.append((rank, len(n), n, s))
        hits.sort()
        return {"q": q, "total": len(hits),
                "results": [{"code": s, "name": n, "market": _market_of(s)} for _, _, n, s in hits[:15]]}

    data, err = await _run(request, work)
    return err or _ok(data, 3600)


def _profile(code):
    name, corp, stock = ks._find(code)
    if not corp:
        raise NoData("해당 종목을 찾지 못했습니다.")
    info = ks._dart("company.json", corp_code=corp) or {}
    ksic = info.get("induty_code")
    out = {
        "code": stock, "name": name,
        "market": {"Y": "코스피", "K": "코스닥", "N": "코넥스"}.get(info.get("corp_cls")),
        "ind": ind.group(ksic) if ksic else None, "ksic": ksic,
        "ceo": info.get("ceo_nm"), "est": info.get("est_dt"), "acc_mt": info.get("acc_mt"),
        "home": info.get("hm_url"), "addr": " ".join((info.get("adres") or "").split()[:2]) or None,
        "eng": info.get("corp_name_eng"),
    }
    for key, fn in (("listing", ks.check_listing_risk), ("predict", ks.predict_listing_risk)):
        try:
            out[key] = fn(code)
        except Exception as ex:
            out[key] = {"error": f"{type(ex).__name__}: {ex}", "fail": True}
    return out


def _profile_cached(code):
    val = CACHE.get(f"prof{code}", 3600, lambda: _profile(code))
    if any(isinstance(v, dict) and v.get("fail") for v in val.values()):
        CACHE.data.pop(f"prof{code}", None)  # 조회 실패는 다음 요청 때 다시 시도
    return val


async def profile(request):
    code = _code(request)
    if not code:
        return _err("종목코드 6자리가 필요합니다.", 400)
    data, err = await _run(request, lambda: _profile_cached(code), cost=2)
    return err or _ok(data, 1800)


def _quotes(codes):
    """관심 종목 시세: 전 종목 시가총액 목록(5분 캐시)에서 고른다."""
    want = set(codes)
    return [{k: r[k] for k in ("code", "name", "market", "price", "chg", "cap", "halt", "day")}
            for r in CACHE.get("naver", 300, _naver_all) if r["code"] in want]


def _warm():
    """서버가 깨어나면 전 종목 데이터를 미리 받아 둔다."""
    try:
        if os.environ.get("DART_API_KEY"):
            universe()
    except Exception as ex:
        print("warmup failed:", ex)


@contextlib.asynccontextmanager
async def _lifespan(app):
    threading.Thread(target=_warm, daemon=True).start()
    yield


app = Starlette(
    routes=[
        Route("/", ping), Route("/api/ping", ping), Route("/api/screen", screen),
        Route("/api/stock/{code}/summary", summary), Route("/api/stock/{code}/price", price),
        Route("/api/stock/{code}/quote", quote),
        Route("/api/stock/{code}/fin", fin), Route("/api/stock/{code}/capital", capital),
        Route("/api/stock/{code}/holders", holders),
        Route("/api/stock/{code}/trend", trend), Route("/api/stock/{code}/anomaly", anomaly),
        Route("/api/stock/{code}/peers", peers), Route("/api/stock/{code}/pstats", pstats),
        Route("/api/stock/{code}/position", position),
        Route("/api/search", search), Route("/api/stock/{code}/profile", profile),
        *members.routes(_limited, lambda c: ks._find(c), lambda c: ca.get_cb_status(c), lambda p, **k: ks._dart(p, **k), _quotes),
        *holdem_rooms.routes(members.client_ip),
        *baduki_rooms.routes(members.client_ip),
    ],
    middleware=[Middleware(CORSMiddleware, allow_origins=[o.strip() for o in os.environ.get("ALLOW_ORIGIN", "*").split(",")],
                           allow_methods=["GET", "POST"], allow_headers=["*"])],
    lifespan=_lifespan,
)

if __name__ == "__main__":
    uvicorn.run(app, host="0.0.0.0", port=int(os.environ.get("PORT", 8000)))
