"""회사마다 남은 전환사채(CB) 모으기 → data/cb.json. 순위와 조건 검색이 이 파일 하나를 같이 쓴다.

쓰는 법 (GitHub Actions 'CB 자료 모으기'가 날마다 저절로 한다. DART_API_KEY 필요)
  python site/update_cb.py [이번에 쓸 DART 요청 수]

회사 한 곳의 기록: x 남은 CB가 지금 전환가로 모두 주식이 되면 주식 수가 몇 배인지 (종목 리뷰의 calc_dilution과 같은 셈)
                아직 돈이 들어오지 않은(납입 전) 회차는 세지 않는다
                n 잔액이 남은 회차 수, u 납입 전이라 뺀 회차 수, p 뺀 회차를 다시 볼 날, h 그중 회사가 되사서 들고 있는 CB가 차지하는 몫(지금 주식 수에 견준 비율)
                d 계산한 날, s 그 뒤에 새 CB 공시가 나와 다시 계산해야 하는 회사
기록이 없는 회사는 'CB 없음'이 아니라 '아직 확인 안 됨'이다.

DART는 인증키 하나로 하루 2만 번까지 답하고 종목 리뷰와 알림도 같은 키를 쓴다. 그래서 한 번에 LIMIT번까지만 묻고,
남은 회사는 다음 날 이어서 읽는다. 다 모은 뒤에는 새 CB 공시가 나온 회사와 오래된 기록만 다시 읽는다.
"""
import os
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import update_rank as ur
from update_rank import fu

LIMIT = 6000       # 한 번에 쓰는 DART 요청 수
MINUTES = 30       # 이 시간이 지나면 저장하고 다음번에 이어서
FRESH, IDLE = 14, 60   # CB가 남은 회사는 14일, 없는 회사는 60일마다 다시 확인 (그 사이에는 새 공시가 나오면 바로)


class Unknown(Exception):
    """공시는 읽었지만 셈할 값이 없음. 다시 물어도 같다."""


STOP = {"010", "011", "012", "020", "800", "901"}  # 한도 초과·인증키·점검: 더 물어도 소용없다


def eligible(fin):
    """조건 검색에 나올 수 있는 회사(영업흑자, 자본 양수, 보통주). 영업ROE가 높은 회사부터."""
    ok = [(c, f["op"] / f["eq"]) for c, f in fin.items()
          if c[-1:] == "0" and (f.get("op") or 0) > 0 and (f.get("eq") or 0) > 0]
    return [c for c, _ in sorted(ok, key=lambda t: (t[1] * 100 < ur.MIN_ROE, t[0]))]


def about_cb(ca, title):
    """CB 물량이 달라질 수 있는 공시인지: 발행, 전환가 조정, 전환청구, 회사의 매입·매도."""
    t = title.replace(" ", "")
    return "철회" not in t and ("전환사채권발행결정" in t or ca._cb_kind(title) is not None)


def mark(ca, codes, last):
    """지난번에 읽은 날 뒤로 CB 공시를 낸 회사에 표시한다."""
    start = max(datetime.strptime(last, "%Y-%m-%d").date(), ur.today() - timedelta(days=85))
    n = 0
    for kind in ("B", "I"):  # 주요사항보고서, 거래소 공시
        for r in ur.pages(start, pblntf_ty=kind):
            code, day = (r.get("stock_code") or "").strip(), r["rcept_dt"]
            day = f"{day[:4]}-{day[4:6]}-{day[6:]}"
            if code in codes and day >= codes[code]["d"] and about_cb(ca, r["report_nm"]):
                codes[code]["s"] = day
                n += 1
    return n


def order(want, codes, now):
    """다시 읽을 회사, 급한 순서로: 새 공시가 나왔거나 납입예정일이 지난 곳, 회차 수나 납입 여부가 없는 예전 기록, 아직 모르는 곳, 오래된 곳."""
    def rank(c):
        r = codes.get(c)
        if not r:
            return 2, 0
        if r.get("s") or r.get("p", "9") <= now.isoformat():
            return 0, 0
        if "n" not in r or (r["n"] and "u" not in r):
            return 1, 0
        age = (now - datetime.strptime(r["d"], "%Y-%m-%d").date()).days
        return (3, -age) if age >= (FRESH if r["n"] else IDLE) else None
    todo = [(rank(c), i, c) for i, c in enumerate(want)]
    return [c for k, _, c in sorted(t for t in todo if t[0])]


def one(ca, code, now):
    """회사 한 곳. 셈할 수 없으면 예외를 낸다(틀린 값이나 '없음'으로 남기지 않으려고)."""
    corp = ca._find(code)[1]
    if not corp:
        raise Unknown("DART 회사 목록에 없음")
    rep = ca._cb_report(corp)
    rows = rep["rows"]
    if not rows:
        return {"x": 1.0, "n": 0, "d": now.isoformat()}
    if any(r["전환 가능 주식 수"] is None for r in rows):
        raise Unknown("전환가를 읽지 못함")
    if any(r.get("주의") for r in rows):
        raise Unknown("주식병합·분할 반영을 확인하지 못함")
    wait = [r for r in rows if ca.pay_wait(r, now)]
    rows = [r for r in rows if r not in wait]
    base, _ = ca._shares_after_splits(*ca._issued_shares(corp), rep["splits"])
    if not base:
        raise Unknown("발행주식 수를 찾지 못함")
    out = {"x": round(1 + sum(r["전환 가능 주식 수"] for r in rows) / base, 4), "n": len(rows), "u": len(wait), "d": now.isoformat()}
    if wait:  # 연기되면 새 공시가 나와 다시 읽고, 안 나오면 이날 납입된 것으로 센다
        out["p"] = min((ca._date(r["납입일"]) + timedelta(days=ca.PAY_DAYS + 1)).isoformat() for r in wait)
    held = sum(r["전환 가능 주식 수"] - (r["외부 보유분 전환 가능 주식 수"] or 0) for r in rows)
    if held:
        out["h"] = round(held / base, 4)
    return out


def collect(limit=LIMIT):
    ca, now = ur.company_server(), ur.today()
    data, want = fu.load(fu.CB_PATH), eligible(fu.load(fu.PATH)["codes"])
    codes = data.get("codes") or {}
    ca._corps()  # 회사 목록을 먼저 한 번만 받는다
    try:
        n = mark(ca, codes, data.get("seen") or now.isoformat())
        seen = now.isoformat()
        print(f"새 CB 공시 {n}건")
    except Exception as ex:  # 못 읽었으면 다음번에 같은 날부터 다시 읽는다
        seen = data.get("seen") or now.isoformat()
        print("새 공시 목록을 못 읽음:", type(ex).__name__)

    used, stop, lock, http, t0 = [0], [], threading.Lock(), ca._http, time.time()

    def counted(url, *a, **k):
        with lock:
            used[0] += "opendart" in url
        return http(url, *a, **k)

    def work(code):
        if stop or used[0] >= limit or time.time() - t0 > MINUTES * 60:
            return code, None, None
        for again in (True, False):
            try:
                return code, one(ca, code, now), None
            except Unknown as ex:
                return code, None, str(ex)
            except Exception as ex:  # 주소에 인증키가 들어 있어 예외 문장은 남기지 않는다
                if getattr(ex, "code", None) in STOP:
                    stop.append(str(ex.code))
                if stop or not again:
                    return code, None, type(ex).__name__
                time.sleep(3)  # DART가 잠깐 끊은 것일 수 있어 한 번만 더

    todo, fail, done = order(want, codes, now), [], 0
    ca._http = counted
    try:
        with ThreadPoolExecutor(max_workers=4) as ex:
            for code, rec, why in ex.map(work, todo):
                if rec:
                    codes[code] = rec
                    done += 1
                elif why:
                    fail.append(f"{code} {why}")
    finally:
        ca._http = http
    keep = set(want)
    codes = {c: r for c, r in sorted(codes.items()) if c in keep}
    fu.save(fu.CB_PATH, {"asof": now.isoformat(), "seen": seen, "codes": codes})
    has = sum(1 for r in codes.values() if r.get("n"))
    big = sum(1 for c in codes if fu.cb_much({"cb": codes}, c))
    print(f"이번에 {done}곳 계산, 못 읽음 {len(fail)}곳 {fail[:8]}, DART 요청 {used[0]}번, {round(time.time() - t0)}초" + (f", DART 오류 {stop[0]}로 멈춤" if stop else ""))
    print(f"조건 검색 회사 {len(want)}곳 중 확인 {len(codes)}곳, 아직 {len(want) - len(codes)}곳, CB 남은 회사 {has}곳, 10% 이상 {big}곳")


if __name__ == "__main__":
    collect(int(sys.argv[1]) if len(sys.argv) > 1 else LIMIT)
