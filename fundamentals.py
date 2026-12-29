"""실적 모으기: 회사마다 '최근 1년 실적'을 한 가지 방법으로 계산한다.

순위(site/update_rank.py)와 조건 검색·리뷰(web_api.py)가 이 파일의 결과 하나를 같이 쓴다.
그래서 같은 종목의 POR·PBR·신호가 화면마다 달라지지 않는다.

최근 1년 = 지난 사업보고서 1년치 - 작년 같은 기간 누적 + 올해 누적
  예) 2025년 전체 - 2025년 1~9월 + 2026년 1~9월 = 2025년 10월 ~ 2026년 9월
자본과 부채는 가장 최근 보고서의 잔액이다. 올해 분기·반기 보고서가 없으면 지난 사업보고서를 그대로 쓴다.

쓰는 법
  python fundamentals.py collect          지난번 뒤로 보고서를 낸 회사만 다시 읽어 data/fin_ttm.json에 저장 (DART_API_KEY 필요)
  python fundamentals.py collect --all    모든 회사를 다시 읽음
  python fundamentals.py collect 005930   그 종목만 다시 읽음
금액 단위는 백만 원.
"""
import json
import os
import re
import sys
import time
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
PATH = os.path.join(HERE, "data", "fin_ttm.json")
STATUS_PATH = os.path.join(HERE, "data", "status.json")
CB_PATH = os.path.join(HERE, "data", "cb.json")  # 회사마다 남은 전환사채 (site/update_cb.py)
KST = timezone(timedelta(hours=9))
DART = "https://opendart.fss.or.kr/api"
REPORT = {1: "11013", 2: "11012", 3: "11014", 4: "11011"}
QNAME = {1: "1분기", 2: "상반기", 3: "3분기"}
FLOWS = ("sales", "op", "ni")   # 기간 동안 쌓이는 값
STOCKS = ("eq", "debt")         # 그날의 잔액
UA = {"User-Agent": "Mozilla/5.0 korea-stock-mcp"}


# ------------------------------------------------------------ 읽기

def num(v):
    try:
        return float(str(v).replace(",", "").strip())
    except (TypeError, ValueError):
        return None


def acc_key(name):
    n = (name or "").replace(" ", "")
    if n in ("매출액", "수익(매출액)", "영업수익", "매출"):
        return "sales"
    if n in ("영업이익", "영업이익(손실)"):
        return "op"
    if n.startswith("당기순이익"):
        return "ni"
    return {"부채총계": "debt", "자본총계": "eq"}.get(n)


def end_day(text):
    """'2026.01.01 ~ 2026.09.30'이나 '2026.09.30 현재'에서 마지막 날짜 → '2026-09-30'"""
    days = [w.strip(".") for w in (text or "").replace("~", " ").split() if w[:2] in ("19", "20") and len(w) >= 10]
    return days[-1][:10].replace(".", "-") if days else None


def end_of(rep):
    """parse()의 회사 한 곳 몫에서 잔액 날짜."""
    return next((d["end"] for d in (rep or {}).values() if d.get("end")), None)


def month(day, add=0):
    """'2025-12-31' → 달 번호. add만큼 옮긴다."""
    return int(day[:4]) * 12 + int(day[5:7]) + add if day else None


def parse(rows, q):
    """다중회사 주요계정 응답 → {corp_code: {연결|별도: {항목: 값 묶음}}}"""
    out = {}
    for r in rows:
        k = acc_key(r.get("account_nm"))
        if not k:
            continue
        d = out.setdefault(r["corp_code"], {}).setdefault("연결" if r.get("fs_div") == "CFS" else "별도", {})
        if k in d:
            continue  # 같은 이름이 두 번 오면 앞의 것(표의 맨 위)을 쓴다
        now, add = num(r.get("thstrm_amount")), num(r.get("thstrm_add_amount"))
        prev, padd = num(r.get("frmtrm_amount")), num(r.get("frmtrm_add_amount"))
        if k in STOCKS:
            d[k] = {"now": now}
            d["end"] = end_day(r.get("thstrm_dt")) or d.get("end")
        elif q == 4:
            d[k] = {"now": now, "prev": prev}
        else:
            # 1분기 보고서는 누적 칸을 비워 두기도 한다. 그때는 석 달 값이 곧 누적이다
            d[k] = {"q": now, "cum": add if add is not None else (now if q == 1 else None),
                    "pcum": padd if padd is not None else (prev if q == 1 else None)}
    return out


# ------------------------------------------------------------ 계산

def combine(reports):
    """{(연도, 1~4): parse()의 회사 한 곳 몫} → 최근 1년 기록. 사업보고서가 없으면 None.

    기록: fs 연결|별도, y 사업보고서 연도, qy·q 더한 분기(없으면 0), end 잔액 날짜,
          sales·op·ni 최근 1년, eq·debt 잔액, a 지난 사업연도, b 그 전 사업연도(op·sales),
          c 올해 누적, p 작년 같은 기간 누적, lq 가장 최근 석 달(op·ni)
    """
    anns = [(end_of(r), y, r) for (y, q), r in reports.items() if q == 4 and end_of(r)]
    if not anns:
        return None
    end, y, ann = max(anns, key=lambda t: t[:2])
    # 이어 붙일 분기: 사업보고서 마감에서 꼭 3·6·9개월 뒤에 끝난 것. 3월 결산 회사는 사업연도 번호가 한 해씩 달라 날짜로 맞춘다
    q, rep = 0, {}
    for (yy, n), r in reports.items():
        if n < 4 and n > q and month(end_of(r)) == month(end, 3 * n):
            q, rep = n, r
    fs = "연결" if ann.get("연결") and (not rep or rep.get("연결")) else "별도" if ann.get("별도") and (not rep or rep.get("별도")) else None
    if fs is None:  # 연결만 있던 회사가 별도로 바뀐 경우처럼 이어 붙일 수 없으면 사업보고서만 쓴다
        fs, q, rep = ("연결" if ann.get("연결") else "별도"), 0, {}
    a, c = ann.get(fs) or {}, rep.get(fs) or {}
    if q and not (c.get("end") and c.get("op") and c["op"]["cum"] is not None and c["op"]["pcum"] is not None and c.get("eq") and c["eq"]["now"] is not None):
        q, c = 0, {}  # 올해 숫자에서 영업이익 누적이나 자본을 읽지 못함
    m = lambda v: None if v is None else round(v / 1e6)
    now = lambda k: (a.get(k) or {}).get("now")
    out = {"fs": fs, "y": y, "q": q, "end": c.get("end") if q else a.get("end"),
           "a": {k: m(now(k)) for k in FLOWS}, "b": {k: m((a.get(k) or {}).get("prev")) for k in ("op", "sales")}}
    if not q:
        for k in FLOWS + STOCKS:
            out[k] = m(now(k))
        # 사업보고서가 가장 최근이면 석 달 값은 1년치에서 9개월 누적을 뺀 것
        q3 = next((r.get(fs) for (_, n), r in reports.items() if n == 3 and r.get(fs) and month(end_of(r)) == month(end, -3)), {})
        out["lq"] = {k: m(now(k) - q3[k]["cum"]) if now(k) is not None and (q3.get(k) or {}).get("cum") is not None else None
                     for k in ("op", "ni")}
        return out
    cum = lambda k, w: (c.get(k) or {}).get(w)
    for k in FLOWS:
        parts = (m(now(k)), m(cum(k, "pcum")), m(cum(k, "cum")))  # 화면에 적은 세 숫자를 더하면 꼭 맞게 백만 원으로 맞춘 뒤 계산
        out[k] = None if None in parts else parts[0] - parts[1] + parts[2]
    for k in STOCKS:
        out[k] = m((c.get(k) or {}).get("now"))
    out["c"] = {k: m(cum(k, "cum")) for k in FLOWS}
    out["p"] = {k: m(cum(k, "pcum")) for k in FLOWS}
    out["lq"] = {k: m(cum(k, "q")) for k in ("op", "ni")}
    return out


def label(rec):
    """화면에 적는 실적 기준. 결산월이 12월이 아닌 회사도 있어 분기 이름 대신 달로 적는다."""
    return f"최근 1년({rec['end'][:4]}년 {int(rec['end'][5:7])}월까지)" if rec.get("q") else f"{rec['y']}년 사업보고서"


def span(rec):
    """올해 더한 기간: '1~9월'. 3월 결산 회사의 반기면 '4~9월'."""
    b = int(rec["end"][5:7])
    a = b - 3 * rec["q"] + 1
    return f"{a}~{b}월" if a > 0 else f"{a + 12}월~{b}월"


def common_label(recs):
    """여러 회사를 한꺼번에 부를 때의 기준: 가장 많은 것."""
    n = {}
    for r in recs:
        n[label(r)] = n.get(label(r), 0) + 1
    return max(n, key=n.get) if n else ""


def flags(rec, cap=None, market=None, status=None, code=None, price=None):
    """점검할 신호. 순위와 조건 검색이 똑같이 쓴다."""
    out = []
    st = status or {}
    if code in (st.get("admin") or {}):
        out.append("관리종목")
    elif warned(st, code, cap, market, price):
        out.append("관리종목 지정 우려")
    elif cap and cap_line(market) and cap < cap_line(market):
        out.append("시총 상장 기준 미달")
    elif price and price < 1000:
        out.append("주가 1,000원 미만")
    if (rec["lq"].get("op") or 0) < 0:
        out.append("최근 분기 적자")
    if (rec.get("ni") or 0) < 0:
        out.append("순손실")
    if rec.get("debt") is not None and rec.get("eq") and rec["eq"] > 0 and rec["debt"] / rec["eq"] > 2:
        out.append("부채비율 200%+")
    now, before = (rec["c"]["op"], rec["p"]["op"]) if rec.get("q") else (rec["a"]["op"], rec["b"]["op"])
    if now is not None and before is not None and now < before:
        out.append("영업이익 감소")
    if cb_much(st, code):
        out.append("CB 물량 %d%%" % round(cb_info(st, code)["up"]))
    return out


CB_LINE = 10  # 남은 전환사채가 모두 주식이 되면 주식 수가 10% 이상 늘어나는 회사를 'CB가 많이 남은 회사'로 본다


def cb_info(status, code):
    """화면에 적을 남은 CB. 아직 읽지 못한 회사는 None이고, 'CB 없음'(n=0)과 다르다.
    n 잔액이 남은 회차 수, wait 아직 돈이 안 들어와 세지 않은 회차 수, up 모두 주식이 되면 늘어나는 주식 수(%), held 그중 회사가 들고 있는 몫(%p), d 계산한 날"""
    r = ((status or {}).get("cb") or {}).get(code)
    if not r:
        return None
    return {"n": r["n"] if "n" in r else int(r["x"] > 1), "wait": r.get("u", 0), "up": round((r["x"] - 1) * 100, 1), "held": round(r.get("h", 0) * 100, 1), "d": r["d"]}


def cb_much(status, code):
    """남은 CB가 많은 회사인지. 아직 확인하지 못했으면 False."""
    return (cb_info(status, code) or {"up": 0})["up"] >= CB_LINE


# ------------------------------------------------------------ 상장 유지 기준과 거래소 공지

def cap_line(market, day=None):
    """그날의 상장 유지 시가총액 기준(억 원). servser.cap_line과 같은 값이어야 한다(tests가 확인)."""
    day = day or datetime.now(KST).date().isoformat()
    t = {"KOSPI": 500, "KOSDAQ": 300} if day >= "2028-01-01" else {"KOSPI": 300, "KOSDAQ": 200}
    return t.get(market)


def warned(status, code, cap, market, price=None):
    """거래소가 관리종목 지정 우려를 알렸고 아직 풀리지 않은 것으로 보이면 그 공지, 아니면 None."""
    w = ((status or {}).get("warn") or {}).get(code)
    if not w:
        return None
    line = cap_line(market)
    if w.get("why") == "cap" and cap and line and cap >= line:
        return None  # 시가총액 때문에 나온 공지인데 지금은 기준을 넘는다
    if w.get("why") == "price" and price and price >= 1000:
        return None
    return w


# ------------------------------------------------------------ DART에서 모으기

def get(url, params=None, timeout=20, limit=45):
    """timeout은 응답이 끊긴 채 기다리는 시간, limit은 조금씩 흘려보내며 끝나지 않는 응답을 끊는 시간(초)."""
    if params:
        url = f"{url}?{urllib.parse.urlencode(params)}"
    t, buf = time.time(), []
    with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=timeout) as r:
        while chunk := r.read(65536):
            buf.append(chunk)
            if time.time() - t > limit:
                raise TimeoutError
    return b"".join(buf)


def dart(path, **params):
    """DART JSON. 자료가 없으면 None. 여러 번 안 되면 멈춘다(빠진 채로 저장하지 않으려고)."""
    params["crtfc_key"] = os.environ["DART_API_KEY"].strip()
    why = ""
    for attempt in range(5):
        if attempt:
            time.sleep((3, 10, 30, 60)[attempt - 1])  # DART가 잠깐 막거나 점검 화면을 줄 때가 있다
        try:
            raw = get(f"{DART}/{path}", params)
        except Exception as ex:
            why = type(ex).__name__  # 주소에 인증키가 들어 있어 예외 문장은 남기지 않는다
            print("  다시 시도", path, params.get("bsns_year", ""), why, flush=True)
            continue
        try:
            d = json.loads(raw)
        except ValueError:
            why = "JSON이 아닌 응답: " + " ".join(re.sub(r"<[^>]+>", " ", raw.decode("utf-8", "replace")).split())[:80]
            print("  다시 시도", path, params.get("bsns_year", ""), why, flush=True)
            continue
        st = d.get("status")
        if st == "000":
            return d
        if st == "013":
            return None
        why = f"{st} {d.get('message')}"
        if st in ("010", "011", "012", "020", "901"):
            break
    raise RuntimeError(f"DART {path} 조회 실패: {why}")


def gather(ids, today, fetch):
    """회사마다 꼭 필요한 보고서만 읽는다 → {corp_code: {(연도, 분기): parse() 한 곳 몫}}.
    fetch(ids, 연도, 분기) → parse() 결과. 가장 새 사업보고서를 찾고, 그다음 해 분기를 3 → 2 → 1 순서로 찾는다."""
    y, by = today.year, {}

    def take(want, yy, q):
        """want 가운데 (yy, q) 보고서가 있는 회사 것을 담고, 없는 회사를 돌려준다."""
        got = fetch(want, yy, q) if want else {}
        for c, v in got.items():
            by.setdefault(c, {})[(yy, q)] = v
        return [c for c in want if c not in got]

    left = take(ids, y - 1, 4)
    odd = [c for c in ids if c in by and (end_of(by[c][(y - 1, 4)]) or "")[5:7] != "12"]
    take(left + odd, y, 4)  # 3월·6월 결산 회사는 올해 번호의 사업보고서가 이미 있을 수 있다
    take([c for c in left if c not in by], y - 2, 4)
    groups = {}
    for c, reps in by.items():
        yy = max(k[0] for k in reps)
        groups.setdefault((yy, (end_of(reps[(yy, 4)]) or "")[5:7] == "12"), []).append(c)
    first = {3: 10, 2: 7, 1: 4}  # 그 해 분기 보고서가 나올 수 있는 달
    for (base, dec), want in sorted(groups.items()):
        if dec:
            for q in (3, 2, 1):
                if base + 1 < y or today.month >= first[q]:
                    want = take(want, base + 1, q)
            take(want, base, 3)  # 이어 붙일 분기가 없는 회사: 사업보고서의 마지막 석 달을 구하려면 9개월 누적이 필요하다
        else:  # 수십 곳뿐이라 가능한 분기를 모두 읽고 combine()이 날짜로 고른다
            for yy in (base - 1, base, base + 1):
                if yy <= y:
                    for q in (3, 2, 1):
                        take(want, yy, q)
    return by


def fetch(ids, y, q):
    t, out = time.time(), {}
    chunks = [ids[i:i + 100] for i in range(0, len(ids), 100)]
    call = lambda ch: dart("fnlttMultiAcnt.json", corp_code=",".join(ch), bsns_year=str(y), reprt_code=REPORT[q])
    with ThreadPoolExecutor(max_workers=3) as ex:
        for d in ex.map(call, chunks):
            out.update(parse((d or {}).get("list", []), q))
    print(f"{y}년 {QNAME.get(q, '사업보고서')}: {len(ids)}곳 중 {len(out)}곳, {time.time() - t:.0f}초", flush=True)
    return out


def filers(since, today):
    """그동안 사업·반기·분기보고서(정정 포함)를 낸 상장사의 corp_code."""
    out = set()
    for cls in ("Y", "K"):
        page, last = 1, 1
        while page <= last:
            d = dart("list.json", bgn_de=since.strftime("%Y%m%d"), end_de=today.strftime("%Y%m%d"),
                     pblntf_ty="A", corp_cls=cls, page_no=page, page_count=100)
            if not d:
                break
            out |= {r["corp_code"] for r in d["list"]}
            page, last = page + 1, int(d.get("total_page", 1))
    return out


def collect(only=None, full=False):
    """평소에는 지난번 뒤로 보고서를 낸 회사만 다시 읽는다(전부 읽으면 40MB가 넘어 DART가 느려진다).
    처음이거나 두 달 넘게 멈췄거나 --all이면 전부, 종목코드를 주면 그 회사만."""
    import industry
    today = datetime.now(KST).date()
    corps = industry._corps(os.environ["DART_API_KEY"].strip())   # {종목코드: corp_code}
    old = load(PATH)
    codes = dict(old.get("codes") or {})
    last = datetime.strptime(old["checked"], "%Y-%m-%d").date() if old.get("checked") else None
    if only:
        ids = {corps[c] for c in only if c in corps}
    elif full or len(codes) < 1500 or not last or (today - last).days > 60:
        ids, codes = set(corps.values()), {}
    else:
        ids = filers(last - timedelta(days=3), today) & set(corps.values())
    by = gather(sorted(ids), today, fetch) if ids else {}
    for stock, c in corps.items():
        if c in ids:
            codes.pop(stock, None)
            rec = combine(by.get(c) or {})
            if rec:
                codes[stock] = rec
    fresh = (today - timedelta(days=400)).isoformat()  # 보고서를 오래 못 낸 회사는 뺀다
    codes = {c: codes[c] for c in sorted(codes) if c in corps and (codes[c]["end"] or "") >= fresh}
    if len(codes) < 1500 or len(codes) < 0.9 * len(old.get("codes") or {}):
        raise SystemExit(f"읽은 회사가 너무 적어 저장하지 않습니다: {len(codes)}곳")
    n = sum(1 for c, r in codes.items() if (old.get("codes") or {}).get(c) != r)
    print(f"다시 읽은 회사 {len(ids)}곳, 숫자가 바뀐 회사 {n}곳, 모두 {len(codes)}곳, 기준 {common_label(codes.values())}")
    save(PATH, {"checked": (last if only and last else today).isoformat(), "label": common_label(codes.values()),
                "source": "DART 다중회사 주요계정, 백만 원", "codes": codes})


def load(path):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def save(path, data):
    """회사마다 한 줄: 바뀐 회사만 기록에 남게."""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    j = lambda v: json.dumps(v, ensure_ascii=False, separators=(",", ":"))
    parts = []
    for k, v in data.items():
        if isinstance(v, dict) and v:
            parts.append(f"{j(k)}:{{\n" + ",\n".join(f"{j(a)}:{j(b)}" for a, b in v.items()) + "\n}")
        else:
            parts.append(f"{j(k)}:{j(v)}")
    with open(path, "w", encoding="utf-8") as f:
        f.write("{" + ",\n".join(parts) + "}\n")


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "collect":
        collect([a for a in sys.argv[2:] if a != "--all"], "--all" in sys.argv)
    else:
        print(__doc__)
