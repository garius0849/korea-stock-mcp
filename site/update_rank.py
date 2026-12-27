"""순위 만들기: 시세 + 최근 1년 실적(data/fin_ttm.json) + 거래소 상태(data/status.json) → site/data/ranking.json

쓰는 법 (순서대로. GitHub Actions '순위 갱신'이 평일마다 저절로 한다)
  python fundamentals.py collect         최근 1년 실적
  python site/update_rank.py status      관리종목 목록, 관리종목 지정 우려 공지
  python site/update_rank.py rank        순위 30곳과 시장 비교 100곳
  python site/update_rank.py cb          전환사채가 모두 주식이 되면 몇 배가 되는지 (순위권부터, 하루에 일부씩)
  python site/update_rank.py rank        CB 결과를 넣어 다시
  python site/update_rank.py fin         새로 오른 종목의 3년 실적
  python site/build.py                   화면
"""
import json
import os
import re
import sys
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
import fundamentals as fu

RANKING = os.path.join(HERE, "data", "ranking.json")
FIN = os.path.join(HERE, "data", "fin.json")
MAXCAP, MIN_ROE, TOP, UNIV = 500, 5, 30, 100
NAVER = "https://m.stock.naver.com/api/stocks/marketValue/{}"
UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
      "Referer": "https://m.stock.naver.com/"}
# 이름에 '홀딩스·지주'가 없는 주요 지주회사 (server.py, web_api.py와 같은 목록)
HOLDING_CODES = {
    "023590", "032190", "001040", "034730", "003550", "078930", "006260", "000880",
    "000150", "004800", "002020", "267250", "180640", "000240",
    "006040", "003090", "008930", "084110", "006120", "402340",
}
HOLDING_WORDS = ("홀딩스", "지주", "Holdings", "HOLDINGS")


def company_server():
    """저장소의 분석 함수(calc_dilution, get_profitability)를 그대로 쓴다. 서버로 켜는 데만 필요한 mcp 패키지는
    설치하지 않아도 되게 빈 껍데기로 대신한다(GitHub Actions에서 따로 설치할 것이 없다)."""
    try:
        import mcp.server.fastmcp  # noqa: F401
    except ImportError:
        import types

        class FastMCP:
            def __init__(self, *a, **k):
                pass

            def tool(self, *a, **k):
                return lambda fn: fn

        for n in ("mcp", "mcp.server", "mcp.server.fastmcp"):
            sys.modules[n] = types.ModuleType(n)
        sys.modules["mcp.server.fastmcp"].FastMCP = FastMCP
    import company_server as ca
    return ca


def today():
    return datetime.now(fu.KST).date()


# ------------------------------------------------------------ 시세

def quotes():
    """코스피·코스닥 전 종목: 코드, 이름, 시장, 종가, 시가총액(억), 거래정지 여부, 마지막 거래일."""
    out = []
    for m in ("KOSPI", "KOSDAQ"):
        page = 1
        while page <= 40:
            q = urllib.request.Request(f"{NAVER.format(m)}?page={page}&pageSize=100", headers=UA)
            d = json.loads(urllib.request.urlopen(q, timeout=30).read())
            items = d.get("stocks") or []
            for it in items:
                if it.get("stockEndType", "stock") != "stock":
                    continue
                out.append({"code": it.get("itemCode") or "", "name": it.get("stockName") or "", "market": m,
                            "price": fu.num(it.get("closePrice")), "cap": fu.num(it.get("marketValue")),
                            "halt": (it.get("tradeStopType") or {}).get("name", "TRADING") != "TRADING",
                            "day": (it.get("localTradedAt") or "")[:10]})
            if len(items) < 100:
                break
            page += 1
    if len(out) < 2000:
        raise SystemExit(f"시세를 다 읽지 못해 멈춥니다: {len(out)}곳")
    return out


# ------------------------------------------------------------ 거래소 상태

def parse_admin(html):
    """KIND 관리종목 엑셀(HTML 표) → {종목코드: {d: 지정일, why: 사유}}"""
    out = {}
    for tr in re.findall(r"<tr[^>]*>(.*?)</tr>", html, re.S):
        c = [re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", td)).strip() for td in re.findall(r"<td[^>]*>(.*?)</td>", tr, re.S)]
        if len(c) >= 4 and re.fullmatch(r"[0-9A-Z]{6}", c[1]):
            out[c[1]] = {"d": c[2], "why": c[3]}
    return out


def admin_list():
    body = urllib.parse.urlencode({"method": "searchAdminIssueSub", "currentPageSize": "3000", "pageIndex": "1",
                                   "orderMode": "1", "orderStat": "D", "forward": "adminissue_down", "marketType": ""}).encode()
    q = urllib.request.Request("https://kind.krx.co.kr/investwarn/adminissue.do", data=body, headers={
        "User-Agent": UA["User-Agent"], "Referer": "https://kind.krx.co.kr/investwarn/adminissue.do?method=searchAdminIssueMain"})
    return parse_admin(urllib.request.urlopen(q, timeout=40).read().decode("euc-kr", "replace"))


def admin_codes():
    """KIND가 막혔을 때: 네이버 관리종목 목록(코드만, 사유 없음)."""
    out = set()
    for m in ("KOSPI", "KOSDAQ"):
        for page in range(1, 11):
            q = urllib.request.Request(f"https://m.stock.naver.com/api/stocks/management/{m}?page={page}&pageSize=100", headers=UA)
            items = json.loads(urllib.request.urlopen(q, timeout=30).read()).get("stocks") or []
            out |= {it.get("itemCode") for it in items}
            if len(items) < 100:
                break
    return out


def warn_kind(title):
    """거래소 공지 제목 → cap(시가총액) | price(주가) | other, 지정 우려 공지가 아니면 None."""
    t = re.sub(r"\s", "", title)
    if "관리종목" not in t or "우려" not in t or "우선주" in t or "추가우려" in t:
        return None  # '지정사유 추가 우려'는 이미 관리종목인 회사에 나온다
    return "cap" if "시가총액" in t else "price" if "1,000원" in t or "주가" in t else "other"


def pages(start, **kind):
    """DART 공시 목록을 끝까지. 첫 장에서 쪽수를 알고 나머지는 한꺼번에 읽는다."""
    def one(page):
        d = fu.dart("list.json", bgn_de=start.strftime("%Y%m%d"), end_de=today().strftime("%Y%m%d"), page_no=page, page_count=100, **kind)
        return (d or {}).get("list", []), int((d or {}).get("total_page", 0))
    rows, last = one(1)
    with ThreadPoolExecutor(max_workers=3) as ex:
        for more, _ in ex.map(one, range(2, last + 1)):
            rows += more
    return rows


def warn_list(old, admin, last=""):
    """관리종목 지정 우려 공지. 90일 안의 것만 남긴다(시가총액 기준은 30거래일이면 지정되거나 풀린다)."""
    keep = (today() - timedelta(days=90)).strftime("%Y-%m-%d")
    out = {c: w for c, w in old.items() if w["d"] >= keep}
    start = today() - timedelta(days=90)
    if last:  # 지난번에 읽은 날부터. 며칠 못 돌았어도 빠진 날이 없다
        start = max(start, datetime.strptime(last, "%Y-%m-%d").date() - timedelta(days=3))
    # 코스닥 공지는 '시장조치/안내'(I003)에 모이고, 유가증권시장의 투자유의안내는 거래소공시 전체에서 찾아야 나온다
    for kind in ({"pblntf_detail_ty": "I003"}, {"pblntf_ty": "I", "corp_cls": "Y"}):
        for r in pages(start, **kind):
            why, code = warn_kind(r["report_nm"]), (r.get("stock_code") or "").strip()
            day = "{0}-{1}-{2}".format(r["rcept_dt"][:4], r["rcept_dt"][4:6], r["rcept_dt"][6:])
            if why and code and day >= out.get(code, {}).get("d", ""):
                out[code] = {"d": day, "why": why, "no": r["rcept_no"]}
    # 유가증권시장 공지는 제목에 사유가 없어 본문에서 찾는다
    for c, w in out.items():
        if w["why"] == "other" and c not in admin and not w.get("read"):
            w["read"] = 1
            try:
                t = company_server()._doc_text(w["no"])
                w["why"] = "cap" if "시가총액" in t else "price" if "1,000원" in t or "동전주" in t else "other"
            except Exception as ex:
                print("공지 본문을 못 읽음", c, type(ex).__name__)
    return {c: w for c, w in sorted(out.items()) if c not in admin}


def status():
    st = fu.load(fu.STATUS_PATH)
    old, admin = st.get("admin") or {}, None
    try:
        admin = admin_list()
    except Exception as ex:
        print("KIND 관리종목 목록을 못 읽어 네이버 목록을 씁니다:", type(ex).__name__, ex)
        try:
            admin = {c: old.get(c) or {"d": "", "why": ""} for c in admin_codes()}
        except Exception as ex2:
            print("네이버 목록도 못 읽음:", type(ex2).__name__)
    if admin and len(admin) >= max(20, len(old) * 0.7):
        st["admin"], st["admin_asof"] = dict(sorted(admin.items())), today().isoformat()
    elif not old:
        raise SystemExit("관리종목 목록이 한 번도 없습니다.")
    else:
        print("관리종목은 지난 목록을 씁니다:", st.get("admin_asof"))
    st.setdefault("cb", {})
    write_status(st)  # 공지를 못 읽더라도 관리종목 목록은 새것을 쓴다
    st["warn"] = warn_list(st.get("warn") or {}, st["admin"], st.get("warn_asof"))
    st["warn_asof"] = today().isoformat()
    write_status(st)
    print(f"관리종목 {len(st['admin'])}곳, 지정 우려 {len(st['warn'])}곳")


def write_status(st):
    fu.save(fu.STATUS_PATH, {k: st.get(k) for k in ("admin_asof", "warn_asof", "admin", "warn", "cb")})


# ------------------------------------------------------------ 순위

def candidates(rows, fin, st, max_cap=0):
    """순위에 올릴 수 있는 종목과 지표. 점수는 이 안에서의 상대 순위다(web_api.py 조건 검색과 같은 계산)."""
    out = []
    for r in rows:
        f = fin.get(r["code"])
        if not f or not r["cap"] or (max_cap and r["cap"] >= max_cap):
            continue
        if r["code"][-1:] != "0" or "스팩" in r["name"]:
            continue
        if r["code"] in HOLDING_CODES or any(w in r["name"] for w in HOLDING_WORDS):
            continue
        if r["halt"] or r["code"] in st.get("admin", {}):
            continue
        op, eq = f.get("op"), f.get("eq")
        # 화면에 적는 자리까지 맞춘 값으로 거르고 줄 세운다. 조건 검색과 같은 점수가 나오게
        if not op or op <= 0 or not eq or eq <= 0 or round(op / eq * 100, 1) < MIN_ROE:
            continue
        out.append({**r, "f": f, "por": round(r["cap"] * 100 / op, 2), "pbr": round(r["cap"] * 100 / eq, 2), "roe": round(op / eq * 100, 1)})
    n = len(out)
    for key, rev in (("por", False), ("pbr", False), ("roe", True)):
        for i, r in enumerate(sorted(out, key=lambda r: r[key], reverse=rev)):
            r["s"] = r.get("s", 0) + 100 * (1 - i / max(n - 1, 1)) / 3
            r.setdefault("place", {})[key] = i + 1
    return sorted(out, key=lambda r: -round(r["s"], 1))


def entry(i, r, st):
    f = r["f"]
    e = lambda v: None if v is None else round(v / 100, 2)  # 백만 원 → 억 원
    return {"순위": i + 1, "종목명": r["name"], "코드": r["code"], "시장": r["market"], "현재가": r["price"],
            "시가총액(억)": r["cap"], "영업이익(억)": e(f["op"]), "순이익(억)": e(f["ni"]), "자본총계(억)": e(f["eq"]),
            "부채총계(억)": e(f["debt"]), "POR": round(r["por"], 2), "PBR": round(r["pbr"], 2), "영업ROE(%)": round(r["roe"], 1),
            "종합점수": round(r["s"], 1),
            "지표순위": {"POR": r["place"]["por"], "PBR": r["place"]["pbr"], "영업ROE(%)": r["place"]["roe"]}, "신호": fu.flags(f, r["cap"], r["market"], st, r["code"], r["price"]),
            "실적": {"기준": fu.label(f), "재무제표": f["fs"], "잔액일": f["end"], "연도": f["y"], "분기": f["q"], "기간": fu.span(f) if f["q"] else "",
                   "작년": e(f["a"]["op"]), "작년누적": e((f.get("p") or {}).get("op")), "올해누적": e((f.get("c") or {}).get("op")),
                   "석달": e(f["lq"].get("op"))},
            "우려공지": fu.warned(st, r["code"], r["cap"], r["market"], r["price"]), "CB배수": (st["cb"].get(r["code"]) or {}).get("x")}


def rank():
    rows, fin, st = quotes(), fu.load(fu.PATH), fu.load(fu.STATUS_PATH)
    small = candidates(rows, fin["codes"], st, MAXCAP)
    wide = candidates(rows, fin["codes"], st)
    if len(small) < 60:
        raise SystemExit(f"후보가 너무 적어 저장하지 않습니다: {len(small)}곳")
    day = max(r["day"] for r in rows)
    data = {"시세일": day, "갱신시각": datetime.now(fu.KST).strftime("%Y-%m-%d %H:%M"), "재무기준": fin["label"],
            "후보수": len(small), "결과": [entry(i, r, st) for i, r in enumerate(small[:TOP])],
            "시장비교": [{"종목명": r["name"], "코드": r["code"], "시장": r["market"], "시가총액(억)": r["cap"], "POR": round(r["por"], 2),
                       "PBR": round(r["pbr"], 2), "영업ROE(%)": round(r["roe"], 1)} for r in wide[:UNIV]],
            "다음": [r["code"] for r in small[TOP:]]}
    old = fu.load(RANKING)
    if {k: v for k, v in old.items() if k != "갱신시각"} == {k: v for k, v in data.items() if k != "갱신시각"}:
        print("바뀐 것 없음")
        return
    with open(RANKING, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
    print(f"{day} 시세, 후보 {len(small)}곳")
    for x in data["결과"]:
        print(x["순위"], x["종목명"], x["POR"], x["PBR"], x["영업ROE(%)"], x["종합점수"], x["실적"]["기준"], ",".join(x["신호"]))


# ------------------------------------------------------------ 전환사채

def cb(limit=60):
    """후보(500억 미만) 가운데 순위 40위까지는 3일마다, 나머지는 오래된 것부터 하루 limit곳씩 다시 계산."""
    ca = company_server()
    d, st = fu.load(RANKING), fu.load(fu.STATUS_PATH)
    top = [x["코드"] for x in d["결과"]] + d["다음"][:10]
    rest = d["다음"][10:]
    old = {c: v for c, v in (st.get("cb") or {}).items() if c in set(top + rest)}
    age = lambda c: (today() - datetime.strptime(old[c]["d"], "%Y-%m-%d").date()).days if c in old else 999
    todo = [c for c in top if age(c) >= 3]
    todo += sorted((c for c in rest if age(c) >= 7), key=lambda c: -age(c))[:max(0, limit - len(todo))]
    ca._corps()  # 회사 목록을 먼저 한 번만 받는다

    def one(code):
        try:
            r = ca.calc_dilution(code)
            if r.get("현재 대비 배수"):
                return code, r["현재 대비 배수"], ""
            return code, None, str(r.get("error"))[:80]
        except Exception as ex:
            return code, None, type(ex).__name__

    fail = []
    with ThreadPoolExecutor(max_workers=4) as ex:
        for code, x, why in ex.map(one, todo):
            if x:
                old[code] = {"x": x, "d": today().isoformat()}
            else:
                fail.append(f"{code} {why}")
    st["cb"] = dict(sorted(old.items()))
    write_status(st)
    print(f"CB 계산 {len(todo) - len(fail)}곳, 실패 {len(fail)}곳 {fail[:5]}, 저장 {len(old)}/{len(top + rest)}곳")


# ------------------------------------------------------------ 3년 실적

def fin():
    """순위 30곳의 3년 실적(종목 화면의 그래프와 표). 새 사업보고서가 나왔거나 처음 오른 종목만 읽는다."""
    ca = company_server()
    from add_fin import convert
    d = fu.load(RANKING)
    have = json.load(open(FIN, encoding="utf-8"))
    todo = [(x["코드"], f"{x['실적']['연도']}년 사업보고서") for x in d["결과"]
            if (have.get(x["코드"]) or {}).get("basis") != f"{x['실적']['연도']}년 사업보고서"]
    for code, basis in todo:
        r = ca.get_profitability(code, int(basis[:4]))
        if not r.get("기간별"):
            raise SystemExit(f"{code} 3년 실적을 읽지 못했습니다: {str(r)[:200]}")
        have[code] = convert(code, r, basis)
        print("3년 실적", code, have[code]["name"])
    if todo:
        with open(FIN, "w", encoding="utf-8") as f:
            json.dump(have, f, ensure_ascii=False, indent=1)


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else ""
    if cmd == "cb":
        cb(int(sys.argv[2]) if len(sys.argv) > 2 else 60)
    elif cmd in ("status", "rank", "fin"):
        globals()[cmd]()
    else:
        print(__doc__)
