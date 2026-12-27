import json, csv, os, sys, math, re, shutil, hashlib, statistics as st
from html import escape as E, unescape

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
import industry  # 업종 이름 목록(조건 검색 화면의 업종 고르기)
OUT = os.path.join(HERE, "..", "docs")
# 화면 버전: 화면을 만드는 코드(build.py와 assets 원본)가 바뀔 때만 바뀐다. 매일 데이터 갱신으로는 안 바뀜.
# 파일 주소 뒤에 ?v=버전을 붙여 아이폰(사파리·홈 화면 아이콘)이 예전 파일을 다시 쓰지 않게 하고, 맨 아래에 보여 준다.
BUILD = hashlib.sha1(b"".join(open(os.path.join(HERE, f), "rb").read()
                             for f in ("build.py", "style.css", "app.js", "finder.js", "insight.js", "detail.js", "review.js", "member.js"))).hexdigest()[:7]
BASE = "https://garius0849.github.io/korea-stock-mcp/"
SITE = "저평가 주식찾기"
MAXCAP = 500  # 시가총액 이 값(억 원) 미만만 순위에 올린다
API_BASE = "https://korea-stock-web-api.onrender.com"  # 조건 검색 화면이 부르는 web_api.py(Render) 주소

RAW = json.load(open(os.path.join(HERE, "data", "ranking.json"), encoding="utf-8"))  # site/update_rank.py가 만든다
FIN = json.load(open(os.path.join(HERE, "data", "fin.json"), encoding="utf-8"))
VER_P = os.path.join(HERE, "data", "verify.json")
VER = json.load(open(VER_P, encoding="utf-8")) if os.path.exists(VER_P) else {}
DAY = RAW["시세일"]  # 마지막 거래일. 휴장일에 다시 만들어도 이 날짜는 그대로다
_y, _m, _d = (int(x) for x in DAY.split("-"))
ASOF = f"{_y}년 {_m}월 {_d}일"
LASTMOD = RAW["갱신시각"][:10]
FISCAL = RAW["재무기준"]  # 예: 최근 1년(2026년 9월까지)
UNIV = RAW["시장비교"]
missing = [f'{r["종목명"]}({r["코드"]})' for r in RAW["결과"] if r["코드"] not in FIN]
if missing:
    print("MISSING_FIN:", ", ".join(missing), "→ python site/update_rank.py fin"); sys.exit(2)

S = []
for r in RAW["결과"]:
    fin = FIN[r["코드"]]
    d = dict(rank=r["순위"], name=r["종목명"], code=r["코드"], mkt=r["시장"], cap=r["시가총액(억)"], op=r["영업이익(억)"], eq=r["자본총계(억)"],
             por=r["POR"], pbr=r["PBR"], roe=r["영업ROE(%)"], score=r["종합점수"], ni=r["순이익(억)"], debt=r["부채총계(억)"],
             src=r["실적"], place=r.get("지표순위"), pool=RAW.get("후보수"), warn=r.get("우려공지"), cb=r.get("CB배수"), y=fin["y"], notes=fin["n"], fs=r["실적"]["재무제표"], fs3=fin.get("fs", "연결"))
    # 신호는 조건 검색과 같은 것(fundamentals.flags)에, 3년 실적에서만 알 수 있는 현금흐름을 더한다
    d["flags"] = list(r["신호"])
    if d["y"][-1][4] is not None and d["y"][-1][4] < 0:
        d["flags"].append("작년 현금흐름 마이너스")
    S.append(d)

def calc(s):
    """최근 1년 영업이익이 나온 과정. 이번 해 분기 보고서가 없으면 사업보고서를 그대로 썼다고 적는다."""
    e = s["src"]
    if not e["분기"]:
        return f'{e["연도"]}년 사업보고서의 영업이익 {f2(s["op"])}억 원을 그대로 썼습니다. 그 뒤에 나온 분기 보고서가 없거나 이어 붙일 수 없는 종목입니다.'
    dec, m = e["기간"].startswith("1~"), e["기간"]  # 12월 결산이 아니면 연도 대신 사업연도로 적는다
    return (f'{str(e["연도"]) + "년" if dec else "지난 사업연도"} 전체 {f2(e["작년"])}억 − {str(e["연도"]) + "년" if dec else "작년"} {m} {f2(e["작년누적"])}억'
            f' + {str(e["연도"] + 1) + "년" if dec else "올해"} {m} {f2(e["올해누적"])}억 = 최근 1년 {f2(s["op"])}억 원')

def f0(n): return f"{n:,.0f}"
def f1(n): return f"{n:,.1f}"
def f2(n): return f"{n:,.2f}"
def mk(m): return "코스피" if m == "KOSPI" else "코스닥"

FONT = '<link rel="preconnect" href="https://cdn.jsdelivr.net" crossorigin><link rel="stylesheet" href="https://cdn.jsdelivr.net/gh/wanteddev/wanted-sans@v1.0.3/packages/wanted-sans/fonts/webfonts/variable/split/WantedSansVariable.min.css">'

def head(title, desc, path, depth=0):
    pre = "../" * depth
    ver = ""
    if path == "":
        if VER.get("google"): ver += f'<meta name="google-site-verification" content="{E(VER["google"])}">\n'
        if VER.get("naver"): ver += f'<meta name="naver-site-verification" content="{E(VER["naver"])}">\n'
    ld = ""
    full = f"{title} | {SITE}" if title != SITE else SITE
    return f'''<!DOCTYPE html>
<html lang="ko">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{E(full)}</title>
<meta name="description" content="{E(desc)}">
<link rel="canonical" href="{BASE}{path}">
<meta property="og:type" content="website">
<meta property="og:title" content="{E(full)}">
<meta property="og:description" content="{E(desc)}">
<meta property="og:url" content="{BASE}{path}">
<meta property="og:site_name" content="{E(SITE)}">
<meta name="theme-color" content="#0f3d2e" media="(prefers-color-scheme: light)"><meta name="theme-color" content="#0c2b20" media="(prefers-color-scheme: dark)">
<meta name="format-detection" content="telephone=no">
<link rel="manifest" href="{BASE}manifest.webmanifest">
<link rel="apple-touch-icon" href="{BASE}apple-touch-icon.png">
<meta name="apple-mobile-web-app-capable" content="yes">
<meta name="mobile-web-app-capable" content="yes">
<meta name="apple-mobile-web-app-title" content="저평가 주식찾기">
<meta name="apple-mobile-web-app-status-bar-style" content="default">
{ver}
<link rel="icon" href="data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 16 16'%3E%3Ccircle cx='8' cy='8' r='6.6' fill='%23fff' stroke='%2300805a' stroke-width='2.4'/%3E%3Ccircle cx='8' cy='8' r='2.7' fill='%2300805a'/%3E%3C/svg%3E">
{FONT}
<meta name="site-build" content="{BUILD}">
<link rel="stylesheet" href="{pre}assets/style.css?v={BUILD}">
<script>document.documentElement.classList.add('js');
// 바탕화면 아이콘으로 바로 열었으면 메뉴의 나가기를 숨긴다. 앱 홈에서 들어왔을 때(viaHome)는 그대로 둔다
(function(){{var via=false;try{{via=sessionStorage.getItem('viaHome')==='1'}}catch(e){{}}if(!via&&(navigator.standalone===true||(window.matchMedia&&matchMedia('(display-mode: standalone)').matches)))document.documentElement.classList.add('ownicon')}})();
// 예전 화면이 캐시에 남아 있으면(홈 화면 아이콘·사파리) 새 화면으로 다시 연다
(function(){{if(!/github\\.io$/.test(location.hostname)||!window.fetch)return;fetch(location.pathname+'?check='+Date.now(),{{cache:'no-store'}}).then(function(r){{return r.text()}}).then(function(t){{var m=t.match(/name="site-build" content="([^"]+)"/);if(!m||m[1]==='{BUILD}')return;var u=new URL(location.href);if(u.searchParams.get('v')===m[1])return;u.searchParams.set('v',m[1]);location.replace(u.toString())}}).catch(function(){{}})}})();</script>
<script src="{pre}assets/app.js?v={BUILD}" defer></script>
<script src="{pre}assets/member.js?v={BUILD}" data-api="{API_BASE}" defer></script>
</head>
<body>
<a class="skip" href="#main">본문으로 건너뛰기</a>
'''

MENU = [("index.html", "순위", "home"), ("finder.html", "조건 검색", "finder"), ("review.html", "종목 리뷰", "review"),
        ("member.html", "내 종목", "member"), ("market.html", "시장 비교", "market"), ("method.html", "기준·용어", "method")]

def nav(cur, depth=0):
    """맨 위 머리: 왼쪽 세 줄 버튼을 누르면 메뉴(서랍)가 왼쪽에서 나온다. 여닫기는 app.js."""
    pre = "../" * depth
    # 주소 뒤 ?v=화면버전: 메뉴로 옮겨 갈 때 휴대폰에 남은 예전 화면 대신 새 화면을 받게 한다
    links = "".join(f'<a href="{pre}{h}?v={BUILD}"{" aria-current=\"page\"" if k == cur else ""}>{t}</a>' for h, t, k in MENU)
    logo = f'<a class="logo" href="{pre}index.html?v={BUILD}"><i></i>{SITE}</a>'
    return f'''<header class="nav"><div class="wrap"><button class="menub" type="button" id="menu-open" aria-label="메뉴 열기" aria-haspopup="dialog" aria-expanded="false" aria-controls="menu"><i></i></button>{logo}</div></header>
<dialog class="drawer" id="menu" aria-label="메뉴"><div class="dr-in" tabindex="-1" autofocus>
<div class="dr-h"><button class="menub x" type="button" id="menu-close" aria-label="메뉴 닫기"><i></i></button>{logo}</div>
<nav class="menu" aria-label="주요 메뉴">{links}</nav>
<a class="exitb" href="{pre}home/">‹ 나가기<small>앱 홈으로</small></a>
</div></dialog>
'''

def foot(depth=0):
    pre = "../" * depth
    return f'''<footer class="band"><div class="wrap">
<b>{SITE}</b>
<span>시가총액은 네이버 금융 시세({ASOF} 기준), 재무 수치는 금융감독원 DART의 사업보고서와 분기보고서, 관리종목은 한국거래소에서 가져왔습니다.</span>
<span>단순 지표 순위이며 특정 종목의 매수·매도를 권유하지 않습니다. 투자 판단과 책임은 본인에게 있습니다. 운영자는 이 사이트로 어떤 대가도 받지 않습니다.</span>
<span><a href="{pre}method.html">선정 기준과 용어 설명</a> · <a href="{pre}privacy.html">회원 정보 안내</a></span>
<span class="ver">화면 버전 {BUILD}</span>
</div></footer>
</body>
</html>
'''

def bars(rows, key, fmt, href=None, mx=None, cls=""):
    mx = mx or max(r[key] for r in rows)
    out = []
    for i, r in enumerate(rows):
        w = max(2, r[key] / mx * 100)
        tag = "a" if href else "div"
        h = f' href="{href(r)}"' if href else ""
        out.append(f'<{tag} class="bar{cls}"{h} style="--i:{i}"><span class="n">{E(r["name"])}</span><span class="t"><i style="width:{w:.1f}%"></i></span><span class="v num">{fmt(r[key])}</span></{tag}>')
    return '<div class="bars">' + "".join(out) + "</div>"

YRS = max(2, math.ceil(max(s["por"] for s in S)))  # 장부 칸 수: 순위 30곳 중 가장 비싼 종목의 POR(영업이익 몇 년치)을 올림

def stamp(pairs):
    """장부 머리의 기입란(이름표 + 값)."""
    return '<dl class="stamp">' + "".join(f'<div><dt>{E(k)}</dt><dd>{v}</dd></div>' for k, v in pairs) + '</dl>'

def cells(por, i=0):
    """영업이익 1년치 = 한 칸. POR만큼 칸을 칠한다."""
    out = []
    for j in range(YRS):
        f = max(0.0, min(1.0, por - j))
        out.append(f'<i style="--f:{f:.3f};--d:{i*90+j*140}ms"></i>')
    return '<span class="yrs" aria-hidden="true">' + "".join(out) + '</span>'

def ledger(rows):
    """회수 기간 장부: 종목마다 영업이익 몇 년치에 팔리는지 칸으로."""
    head = "".join(f'<i>{j+1}년</i>' for j in range(YRS))
    out = [f'<div class="lg-h" aria-hidden="true"><span>종목</span><span class="yrs">{head}</span><span>POR</span></div>']
    for i, r in enumerate(rows):
        out.append(f'<a class="lg-r" href="stocks/{r["code"]}.html"><span class="n">{E(r["name"])}</span>{cells(r["por"], i)}<span class="v num">{f2(r["por"])}<small>배</small></span></a>')
    return '<div class="ledger">' + "".join(out) + '</div>'

# ---------- 그래픽 ----------
def nice_max(v):
    for step in (0.5, 1, 2, 5, 10, 20, 25, 50, 100):
        if v <= step * 5: return math.ceil(v / step) * step, step
    return math.ceil(v / 100) * 100, 100

def scatter(rows):
    """POR(가로) × 영업ROE 또는 PBR(세로) 산점도. 점 크기 = 시가총액, 색 = 신호 유무. 세로축은 버튼으로 전환."""
    W, H, L, R, T, B = 1000, 440, 52, 20, 26, 44
    xm, xs = nice_max(max(r["por"] for r in rows) * 1.05)
    X = lambda v: L + v / xm * (W - L - R)
    modes = {}
    for key, fmt, unit, hi_good in (("roe", f1, "%", True), ("pbr", f2, "배", False)):
        ym, ys = nice_max(max(r[key] for r in rows) * 1.08)
        Y = (lambda ym: lambda v: H - B - v / ym * (H - T - B))(ym)
        g = []
        v = 0
        while v <= ym + 1e-9:
            g.append(f'<line class="gl" x1="{L}" x2="{W-R}" y1="{Y(v):.1f}" y2="{Y(v):.1f}"/><text class="ax" x="{L-8}" y="{Y(v)+4:.1f}" text-anchor="end">{v:g}{unit}</text>')
            v += ys
        mp, mv = st.median(r["por"] for r in rows), st.median(r[key] for r in rows)
        if hi_good:
            g.append(f'<rect class="sweet" x="{L}" y="{T}" width="{X(mp)-L:.1f}" height="{Y(mv)-T:.1f}" rx="6"/><text class="sweet-t" x="{L+10}" y="{T+20}">POR은 낮고 영업ROE는 높은 쪽</text>')
        else:
            g.append(f'<rect class="sweet" x="{L}" y="{Y(mv):.1f}" width="{X(mp)-L:.1f}" height="{H-B-Y(mv):.1f}" rx="6"/><text class="sweet-t" x="{L+10}" y="{H-B-12}">POR과 PBR이 모두 낮은 쪽</text>')
        g.append(f'<line class="med" x1="{L}" x2="{W-R}" y1="{Y(mv):.1f}" y2="{Y(mv):.1f}"/><text class="medt" x="{W-R-4}" y="{Y(mv)-6:.1f}" text-anchor="end">{"영업ROE" if key == "roe" else "PBR"} 중앙값 {fmt(mv)}{unit}</text>')
        g.append(f'<text class="axt" x="{L}" y="{T-8}">{"영업ROE ↑ 위가 높음" if key == "roe" else "PBR ↑ 위가 높음"}</text>')
        modes[key] = (Y, "".join(g))
    xg = []
    v = 0
    while v <= xm + 1e-9:
        xg.append(f'<line class="gl" x1="{X(v):.1f}" x2="{X(v):.1f}" y1="{T}" y2="{H-B}"/><text class="ax" x="{X(v):.1f}" y="{H-B+18}" text-anchor="middle">{v:g}</text>')
        v += xs
    mp = st.median(r["por"] for r in rows)
    xg.append(f'<line class="med" x1="{X(mp):.1f}" x2="{X(mp):.1f}" y1="{T}" y2="{H-B}"/><text class="medt" x="{X(mp)+6:.1f}" y="{T+12}">POR 중앙값 {f2(mp)}</text>')
    xg.append(f'<text class="axt" x="{W-R}" y="{H-4}" text-anchor="end">POR(배) → 오른쪽이 높음</text>')
    # 상위 5곳은 점 안에 순위 숫자만 적고, 이름은 그래프 아래에 적는다(점이 몰리면 이름끼리 겹쳐서)
    top = {r["code"] for r in sorted(rows, key=lambda r: r["rank"])[:5]}
    mxcap = max(r["cap"] for r in rows)
    pts = []
    for i, r in enumerate(sorted(rows, key=lambda r: (r["code"] in top, -r["rank"] if r["code"] in top else -r["cap"]))):  # 숫자 적힌 점이 맨 위에
        rad = 15 if r["code"] in top else 5 + 9 * math.sqrt(r["cap"] / mxcap)
        cls = "dot fl" if r["flags"] else "dot"
        lab = ""
        if r["code"] in top:
            lab = f'<text class="labn num" text-anchor="middle" dy=".36em">{r["rank"]}</text>'
        pts.append(
            f'<g class="pt" style="--x:{X(r["por"]):.1f}px;--y1:{modes["roe"][0](r["roe"]):.1f}px;--y2:{modes["pbr"][0](r["pbr"]):.1f}px;--i:{i}"'
            f' data-code="{r["code"]}" data-m="{r["mkt"]}" data-clean="{0 if r["flags"] else 1}" data-n="{E(r["name"])}" data-rank="{r["rank"]}"'
            f' data-por="{f2(r["por"])}" data-roe="{f1(r["roe"])}" data-pbr="{f2(r["pbr"])}" data-cap="{f0(r["cap"])}" data-fl="{E(" · ".join(r["flags"]) or "특이 신호 없음")}">'
            f'<a href="stocks/{r["code"]}.html" aria-label="{E(r["name"])}"><circle class="{cls}" r="{rad:.1f}"/>{lab}</a></g>')
    return (f'<svg class="chart sc" id="sc" viewBox="0 0 {W} {H}" role="img" aria-label="POR과 영업ROE 산점도">'
            + "".join(xg) + f'<g class="ym ym-roe">{modes["roe"][1]}</g><g class="ym ym-pbr">{modes["pbr"][1]}</g>'
            + "".join(pts) + "</svg>")

def why_line(s):
    """왜 이 순위인지 한 줄."""
    return f'시가총액이 1년 영업이익의 {f2(s["por"])}배, 순자산의 {s["pbr"]*100:.0f}%'

def place(s, key):
    """그 지표만으로 줄 세웠을 때의 순위(update_rank.py가 적어 둔 것)."""
    p = (s["place"] or {}).get(key)
    return f'<small class="pl">{p}위</small>' if p else ""

def place_line(s):
    p = s["place"]
    if not p: return ""
    return (f'<p class="lead">시가총액 500억 원 미만 {s["pool"]}곳 가운데 POR은 {p["POR"]}번째, PBR은 {p["PBR"]}번째로 낮고 영업ROE는 {p["영업ROE(%)"]}번째로 높아서'
            f' 종합 {s["rank"]}위입니다.</p>')

def spark(vals):
    """3년 영업이익 미니 막대."""
    W, H, n = 66, 26, len(vals)
    mx = max(abs(v) for v in vals) or 1
    bw = (W - (n - 1) * 4) / n
    out = []
    for i, v in enumerate(vals):
        h = max(2, abs(v) / mx * (H - 2))
        cls = "sp neg" if v < 0 else ("sp last" if i == n - 1 else "sp")
        out.append(f'<rect class="{cls}" x="{i*(bw+4):.1f}" y="{H-h:.1f}" width="{bw:.1f}" height="{h:.1f}" rx="2"/>')
    return f'<svg class="spark" viewBox="0 0 {W} {H}" width="{W}" height="{H}" aria-hidden="true">' + "".join(out) + "</svg>"

def waffle(hit):
    """30칸 중 해당 종목 칸만 칠한 격자. hit = 순위 순서의 True/False 목록."""
    cells = "".join(f'<i class="{"on" if h else ""}" style="--i:{i}"></i>' for i, h in enumerate(hit))
    return f'<div class="waffle" aria-hidden="true">{cells}</div>'

def strip(label, key, me, fmt, unit, low_good=True, tag=True):
    """30개 종목 사이에서 이 종목 위치."""
    vals = [s[key] for s in S]
    lo, hi = min(vals), max(vals)
    span = (hi - lo) or 1
    P = lambda v: (v - lo) / span * 100
    dots = "".join(f'<i style="left:{P(v):.1f}%;--i:{i}"></i>' for i, v in enumerate(vals))
    better = sum(1 for v in vals if (v < me[key] if low_good else v > me[key]))
    pos = P(me[key])
    side = "r" if pos > 70 else ""
    return (f'<div class="strip"><div class="st-h"><b>{E(label)}</b><span>30곳 중 {better+1}번째로 {"낮음" if low_good else "높음"}</span></div>'
            f'<div class="st-t">{dots}<em class="{side}" style="--x:{pos:.1f}%"><span class="num">{fmt(me[key])}{unit}</span></em></div>'
            f'<div class="st-l num"><span>{fmt(lo)}{unit}</span><span>{fmt(hi)}{unit}</span></div></div>')

def grouped(y):
    """연도별 영업이익·영업현금흐름 묶음 막대(음수는 기준선 아래)."""
    W, H, T, B = 480, 270, 22, 58
    vals = [v for r in y for v in (r[2], r[4]) if v is not None]
    top = max(0, max(vals)); bot = min(0, min(vals))
    rng = (top - bot) or 1
    Y = lambda v: T + (top - v) / rng * (H - T - B)
    n = len(y); gw = W / n; bw = min(46, gw * 0.3)
    out = [f'<line class="zero" x1="0" x2="{W}" y1="{Y(0):.1f}" y2="{Y(0):.1f}"/>']
    for i, r in enumerate(y):
        cx = gw * i + gw / 2
        for j, (v, cls) in enumerate(((r[2], "op"), (r[4], "cf"))):
            if v is None: continue
            x = cx - bw - 3 + j * (bw + 6)
            y0, y1 = sorted((Y(0), Y(v)))
            h = max(2, y1 - y0)
            c = cls + (" neg" if v < 0 else "")
            ty = (y0 - 6) if v >= 0 else (y0 + h + 14)
            out.append(f'<rect class="{c} gb" style="--i:{i*2+j}" x="{x:.1f}" y="{y0:.1f}" width="{bw:.1f}" height="{h:.1f}" rx="4"/>'
                       f'<text class="bv" x="{x+bw/2:.1f}" y="{ty:.1f}" text-anchor="middle">{f0(v)}</text>')
        out.append(f'<text class="ax" x="{cx:.1f}" y="{H-8}" text-anchor="middle">{r[0] if isinstance(r[0], str) else str(r[0]) + "년"}</text>')
    return f'<svg class="chart" viewBox="0 0 {W} {H}" role="img" aria-label="연도별 영업이익과 영업현금흐름">' + "".join(out) + "</svg>"

# ---------- 홈 ----------
def home():
    avg = lambda k: sum(s[k] for s in S) / len(S)
    med_por = st.median(s["por"] for s in S)
    clean = [s for s in S if not s["flags"]]
    nflag = len(S) - len(clean)
    top = sorted(S, key=lambda s: s["por"])[:8]
    why = [("최근 분기 적자", "가장 최근 석 달은 영업적자", "1년을 합치면 흑자지만 요즘은 본업에서 손실이 난 종목입니다."),
           ("영업이익 감소", "작년보다 줄어드는 이익", "올해 누적 영업이익이 작년 같은 기간보다 적은 종목입니다."),
           ("순손실", "영업이익은 흑자, 최종은 순손실", "이자·평가손실 등으로 최종 이익이 마이너스인 종목입니다."),
           ("작년 현금흐름 마이너스", "장부상 이익, 현금은 유출", "매출채권·재고가 늘면서 작년에 실제로 들어온 현금은 마이너스입니다."),
           ("부채비율 200%+", "부채가 자본의 2배 이상", "금리와 업황 변화에 실적이 크게 흔들릴 수 있습니다."),
           (("관리종목 지정 우려", "시총 상장 기준 미달", "주가 1,000원 미만"), "상장 유지 기준에 걸릴 수 있는 종목", "거래소가 관리종목 지정 우려를 알렸거나, 시가총액이나 주가가 지금 상장 유지 기준보다 낮습니다."),
           ("CB 물량", "전환사채로 늘어날 주식", "아직 주식으로 바뀌지 않은 전환사채가 모두 바뀌면 주식 수가 10% 넘게 늘어납니다.")]
    cards = []
    for key, t, p in why:
        hit = [any(x.startswith(key) for x in s["flags"]) for s in S]
        if any(hit):
            cards.append(f'<div class="card"><p class="big num">{sum(hit)}곳</p>{waffle(hit)}<h3>{t}</h3><p>{p}</p></div>')
    rows = []
    for s in S:
        fl = "".join(f'<span class="flag">{E(x)}</span>' for x in s["flags"]) or '<span class="ok">특이 신호 없음</span>'
        rows.append(
            f'<tr data-code="{s["code"]}" data-m="{s["mkt"]}" data-score="{s["score"]}" data-por="{s["por"]}" data-pbr="{s["pbr"]}" data-roe="{s["roe"]}" data-clean="{0 if s["flags"] else 1}">'
            f'<td class="l rk num" data-l="순위">{s["rank"]}</td>'
            f'<td class="l nm"><a href="stocks/{s["code"]}.html">{E(s["name"])}</a><small class="num">{s["code"]} · {mk(s["mkt"])}</small><span class="why">{why_line(s)}</span></td>'
            f'<td class="num c-cap" data-l="시가총액">{f0(s["cap"])}<i class="u">억</i></td>'
            f'<td class="num c-op" data-l="1년 영업이익">{f0(s["op"])}<i class="u">억</i></td>'
            f'<td class="sk" data-l="3년 영업이익">{spark([r[2] for r in s["y"]])}</td>'
            f'<td class="num c-por" data-l="POR">{f2(s["por"])}{place(s, "POR")}</td>'
            f'<td class="num c-pbr" data-l="PBR">{f2(s["pbr"])}{place(s, "PBR")}</td>'
            f'<td class="num c-roe" data-l="영업ROE">{f1(s["roe"])}%{place(s, "영업ROE(%)")}</td>'
            f'<td class="num c-score" data-l="종합점수"><span class="meter"><i style="width:{s["score"]:.0f}%"></i></span>{f1(s["score"])}</td>'
            f'<td class="l fl" data-l="점검할 신호">{fl}</td></tr>')
    desc = f"저평가 주식찾기 — 코스피·코스닥 시가총액 500억 원 미만 종목 가운데 영업이익 대비 가장 싸게 거래되는 {len(S)}개 종목 순위. 최근 1년 실적으로 계산한 POR, PBR, 영업ROE와 3년 실적, 점검할 신호를 함께 보여줍니다."
    h = head(SITE, desc, "")
    h += nav("home")
    h += f'''<main id="main">
<section class="hero home"><div class="wrap">
<p class="stale" data-day="{DAY}" hidden></p>
{stamp([("시세", f"{_y}. {_m}. {_d}. 종가"), ("실적", E(FISCAL))])}
<h1>영업이익 {math.ceil(max(x["por"] for x in S))}년치도 안&nbsp;되는 값에 거래되는 시총 500억 미만 {len(S)}곳</h1>
<p class="lead">올해 분기 실적까지 넣은 <a href="method.html#ttm">최근 1년 영업이익</a>으로 줄 세웠어요.</p>
</div></section>

<section class="band alt" id="ranking"><div class="wrap">
<div class="rkh"><h2>전체 순위</h2><p class="ok" id="cnt" role="status"></p></div>
<details class="flt" id="flt"><summary>정렬하고 거르기</summary>
<div class="ctl">
<div class="grp"><span class="lbl" aria-hidden="true">시장</span><div class="seg" role="group" aria-label="시장"><button id="m-ALL" aria-pressed="true">전체</button><button id="m-KOSPI" aria-pressed="false">코스피</button><button id="m-KOSDAQ" aria-pressed="false">코스닥</button></div></div>
<div class="grp"><span class="lbl" aria-hidden="true">정렬</span><div class="seg" role="group" aria-label="정렬"><button id="s-score" aria-pressed="true">종합점수</button><button id="s-por" aria-pressed="false">POR 낮은순</button><button id="s-pbr" aria-pressed="false">PBR 낮은순</button><button id="s-roe" aria-pressed="false">영업ROE 높은순</button></div></div>
<div class="grp"><span class="lbl" aria-hidden="true">신호</span><div class="seg" role="group" aria-label="신호"><button id="c-all" aria-pressed="true">모두</button><button id="c-clean" aria-pressed="false">신호 없는 종목만</button></div></div>
</div>
</details>
<div class="tbl"><table class="stack rank">
<thead><tr><th class="l">순위</th><th class="l">종목</th><th>시가총액(억)</th><th>1년 영업이익(억)</th><th>3년 영업이익</th><th>POR</th><th>PBR</th><th>영업ROE</th><th>점수</th><th class="l">점검할 신호</th></tr></thead>
<tbody id="rows">
{"".join(rows)}
</tbody></table></div>
<p class="note">{"지표 밑의 작은 숫자는 " + str(S[0]["pool"]) + "곳을 그 지표만으로 줄 세웠을 때의 순위이고, 셋을 평균한 것이 종합점수입니다. " if S[0]["place"] else ""}점검할 신호의 <a href="method.html#flags">기준은 여기</a>에 있습니다. 관리종목과 거래정지 종목은 순위에서 뺍니다.</p>
</div></section>

<section class="band"><div class="wrap grid2">
<div>
<h2>30곳의 평균 모습</h2>
<p class="lead">일회성 이익에 흔들리지 않도록 순이익이 아니라 본업에서 번 영업이익만 봅니다.</p>
<div class="figs">
<div><b class="num">{f2(med_por)}배</b><span>POR 중앙값(시가총액 ÷ 영업이익)</span></div>
<div><b class="num">{f2(avg("pbr"))}배</b><span>평균 PBR, 장부가치의 {avg("pbr")*100:.0f}% 값</span></div>
<div><b class="num">{f1(avg("roe"))}%</b><span>평균 영업ROE</span></div>
<div><b class="num">{nflag}곳</b><span>점검할 신호가 하나 이상 있는 종목</span></div>
</div>
</div>
<div class="panel">
<h3>회수 기간이 가장 짧은 8곳</h3>
<p class="sub">한 칸이 영업이익 1년치예요. 칠한 길이만큼이 지금 시가총액입니다.</p>
{ledger(top)}
</div>
</div></section>

<section class="band"><div class="wrap">
<h2>한눈에 보는 30곳</h2>
<p class="lead">왼쪽일수록 영업이익에 비해 시가총액이 작습니다(POR이 낮음). 점이 클수록 시가총액이 크고, 빨간 점은 점검할 신호가 있는 종목입니다. 점을 누르면 종목 정보가 뜹니다.</p>
<div class="ctl">
<div class="seg" role="group" aria-label="세로축"><button id="y-roe" aria-pressed="true">세로축 영업ROE</button><button id="y-pbr" aria-pressed="false">세로축 PBR</button></div>
<div class="legend"><span><i class="lg-ok"></i>신호 없음</span><span><i class="lg-fl"></i>신호 있음</span></div>
</div>
<p class="swipe" aria-hidden="true">← 그래프를 옆으로 밀어 볼 수 있어요 →</p>
<div class="scw">{scatter(S)}<div class="tip" id="tip" hidden></div></div>
<p class="top5"><span>숫자가 적힌 점</span>{"".join(f'<a href="stocks/{x["code"]}.html"><b class="num">{x["rank"]}</b>{E(x["name"])}</a>' for x in S[:5])}</p>
<p class="ok">위 순위표에서 시장·신호 필터를 바꾸면 점도 함께 걸러집니다. 표의 종목에 손가락이나 마우스를 올리면 해당 점이 표시됩니다.</p>
</div></section>

<section class="band"><div class="wrap">
<h2>숫자만 보고 사면 안 되는 이유</h2>
<p class="lead">싸 보이는 데는 대개 이유가 있습니다. 순위표 위쪽에도 아래 같은 경우가 섞여 있어요. 칸 하나가 한 종목이며, 왼쪽 위부터 순위 순서입니다.</p>
<div class="cards">
{"".join(cards)}
<div class="card ok-card"><p class="big num">{len(clean)}곳</p>{waffle([not s["flags"] for s in S])}<h3>신호가 하나도 없는 종목</h3><p>순위표에서 "신호 없는 종목만"을 누르면 따로 볼 수 있어요.</p></div>
</div>
</div></section>
</main>
<script>
{{
const tb=document.getElementById('rows'),R=[...tb.rows];
let m='ALL',s='score',c='all';
const asc={{por:1,pbr:1}};
function go(){{
 const v=R.filter(r=>(m==='ALL'||r.dataset.m===m)&&(c==='all'||r.dataset.clean==='1'));
 v.sort((a,b)=>asc[s]?a.dataset[s]-b.dataset[s]:b.dataset[s]-a.dataset[s]);
 R.forEach(r=>r.hidden=true);
 v.forEach(r=>{{r.hidden=false;tb.appendChild(r);for(const k of ['por','pbr','roe','score'])r.querySelector('.c-'+k).classList.toggle('hi',k===s)}});
 document.getElementById('cnt').textContent=v.length+'개 종목 표시 중';
 document.querySelectorAll('#sc .pt').forEach(p=>p.classList.toggle('dim',!((m==='ALL'||p.dataset.m===m)&&(c==='all'||p.dataset.clean==='1'))));
 for(const x of ['ALL','KOSPI','KOSDAQ'])document.getElementById('m-'+x).setAttribute('aria-pressed',x===m);
 for(const x of ['score','por','pbr','roe'])document.getElementById('s-'+x).setAttribute('aria-pressed',x===s);
 for(const x of ['all','clean'])document.getElementById('c-'+x).setAttribute('aria-pressed',x===c);
}}
for(const x of ['ALL','KOSPI','KOSDAQ'])document.getElementById('m-'+x).onclick=()=>{{m=x;go()}};
for(const x of ['score','por','pbr','roe'])document.getElementById('s-'+x).onclick=()=>{{s=x;go()}};
for(const x of ['all','clean'])document.getElementById('c-'+x).onclick=()=>{{c=x;go()}};
go();
if(innerWidth>640)document.getElementById('flt').open=true;
const sc=document.getElementById('sc'),tip=document.getElementById('tip'),wrap=sc.parentNode;
let cur=null;
function show(p){{
 cur=p;const d=p.dataset;
 tip.innerHTML='<b>'+d.rank+'위 '+d.n+'</b><span>POR '+d.por+'배 · PBR '+d.pbr+'배</span><span>영업ROE '+d.roe+'% · 시총 '+d.cap+'억</span><span class="'+(d.clean==='1'?'g':'w')+'">'+d.fl+'</span><a href="stocks/'+d.code+'.html">상세 보기</a>';
 tip.hidden=false;
 const c=p.querySelector('circle').getBoundingClientRect(),w=wrap.getBoundingClientRect();
 let x=c.left-w.left+wrap.scrollLeft+c.width/2,y=c.top-w.top+c.height+8;
 tip.style.left=Math.max(4,Math.min(x-110,wrap.scrollWidth-228))+'px';tip.style.top=y+'px';
 sc.querySelectorAll('.pt.on').forEach(o=>o.classList.remove('on'));p.classList.add('on');
}}
function hide(){{tip.hidden=true;cur=null;sc.querySelectorAll('.pt.on').forEach(o=>o.classList.remove('on'))}}
sc.querySelectorAll('.pt').forEach(p=>{{
 p.addEventListener('pointerenter',e=>{{if(e.pointerType==='mouse')show(p)}});
 p.querySelector('a').addEventListener('click',e=>{{if(cur!==p){{e.preventDefault();show(p)}}}});
}});
sc.addEventListener('pointerleave',e=>{{if(e.pointerType==='mouse')hide()}});
document.addEventListener('click',e=>{{if(!e.target.closest('.pt')&&!e.target.closest('.tip'))hide()}});
for(const k of ['roe','pbr'])document.getElementById('y-'+k).onclick=()=>{{
 hide();sc.classList.toggle('m-pbr',k==='pbr');
 for(const x of ['roe','pbr'])document.getElementById('y-'+x).setAttribute('aria-pressed',x===k);
}};
R.forEach(r=>{{const p=sc.querySelector('.pt[data-code="'+r.dataset.code+'"]');if(!p)return;
 r.addEventListener('pointerenter',()=>p.classList.add('hl'));r.addEventListener('pointerleave',()=>p.classList.remove('hl'))}});
}}
</script>
'''
    h += foot()
    open(f"{OUT}/index.html", "w", encoding="utf-8").write(h)

# ---------- 종목 상세 ----------
def flag_lines(s):
    """신호를 숫자와 함께 한 문장으로."""
    e, out = s["src"], []
    for x in s["flags"]:
        if x == "최근 분기 적자":
            x = f'가장 최근 석 달은 영업적자 {f1(abs(e["석달"]))}억 원'
        elif x == "영업이익 감소" and e["분기"]:
            x = f'올해 {e["기간"]} 영업이익 {f1(e["올해누적"])}억 원으로 작년 같은 기간 {f1(e["작년누적"])}억 원보다 적음'
        elif x == "순손실":
            x = f'최근 1년 순손실 {f1(abs(s["ni"]))}억 원'
        elif x == "부채비율 200%+":
            x = f'부채비율 {f0(s["debt"] / s["eq"] * 100)}%'
        elif x == "관리종목 지정 우려" and s["warn"]:
            x = f'{int(s["warn"]["d"][5:7])}월 {int(s["warn"]["d"][8:])}일 거래소가 관리종목 지정 우려를 알림'
        elif x == "시총 상장 기준 미달":
            x = f'시가총액 {f0(s["cap"])}억 원으로 {mk(s["mkt"])} 상장 유지 기준보다 작음. 이 상태가 30거래일 이어지면 관리종목이 될 수 있음'
        elif x == "주가 1,000원 미만":
            x = "주가가 1,000원보다 낮음. 이 상태가 이어지면 관리종목이 될 수 있음"
        elif x.startswith("CB 물량"):
            x = f'남은 전환사채가 모두 주식이 되면 주식 수가 {round((s["cb"] - 1) * 100)}% 늘어남'
        out.append(x)
    return out

def stock(i, s):
    y = s["y"]; last = y[-1]
    fsn = "별도" if s["fs"] == "별도" else "연결"
    ni_lbl = "당기순이익" if s["fs3"] == "별도" else "지배주주순이익"
    def cell(v, d=0, pct=False):
        if v is None: return '<td class="num">–</td>'
        t = (f1(v) + "%") if pct else (f0(v) if d == 0 else f1(v))
        return f'<td class="num{" neg" if v < 0 else ""}">{t}</td>'
    trs = [
        ("매출액", [cell(r[1]) for r in y]),
        ("영업이익", [cell(r[2]) for r in y]),
        (ni_lbl, [cell(r[3]) for r in y]),
        ("영업현금흐름", [cell(r[4]) for r in y]),
        ("잉여현금흐름(FCF)", [cell(r[5]) for r in y]),
        ("영업이익률", [cell(r[6], pct=True) for r in y]),
        ("부채비율", [cell(r[7], pct=True) for r in y]),
    ]
    tbl = "".join(f'<tr><td class="l">{E(k)}</td>{"".join(v)}</tr>' for k, v in trs)
    ths = "".join(f"<th>{r[0]}년</th>" for r in y)
    notes = "".join(f'<li class="w">{E(x)}</li>' for x in flag_lines(s))
    notes += "".join(f"<li>{E(x)}</li>" for x in s["notes"])
    if not notes:
        notes = "<li>자동 점검에서 특별히 경고할 만한 신호는 나오지 않았습니다.</li>"
    prev = S[i - 1] if i > 0 else None
    nxt = S[i + 1] if i < len(S) - 1 else None
    pg = '<div class="pager">'
    pg += f'<a href="{prev["code"]}.html"><small>← {prev["rank"]}위</small>{E(prev["name"])}</a>' if prev else "<span></span>"
    pg += f'<a href="{nxt["code"]}.html" style="text-align:end"><small>{nxt["rank"]}위 →</small>{E(nxt["name"])}</a>' if nxt else "<span></span>"
    pg += "</div>"
    desc = f'{s["name"]}({s["code"]}) 저평가 지표: POR {f2(s["por"])}배, PBR {f2(s["pbr"])}배, 영업ROE {f1(s["roe"])}%. 소형주 저평가 순위 {s["rank"]}위. 3년 매출·영업이익·현금흐름과 점검할 신호.'
    h = head(f'{s["name"]} 저평가 분석', desc, f'stocks/{s["code"]}.html', 1)
    h += nav("home", 1)
    yr_last = last[0]
    h += f'''<main id="main">
<section class="hero"><div class="wrap">
<p class="crumb"><a href="../index.html">순위</a> / {s["rank"]}위</p>
<h1>{E(s["name"])}</h1>
<div class="tags"><span class="tag num">{s["code"]}</span><span class="tag">{mk(s["mkt"])}</span><span class="tag">{fsn}재무제표 기준</span></div>
<div class="mb-starw" data-star="{s["code"]}"></div>
<div class="payback"><p>지금 시가총액은 최근 1년 영업이익의 <b class="num">{f2(s["por"])}년치</b>입니다.</p>{cells(s["por"])}</div>
<div class="kpis">
<div><b class="num">{f0(s["cap"])}억</b><span>시가총액</span></div>
<div><b class="num">{f2(s["por"])}배</b><span>POR</span></div>
<div><b class="num">{f2(s["pbr"])}배</b><span>PBR</span></div>
<div><b class="num">{f1(s["roe"])}%</b><span>영업ROE</span></div>
<div><b class="num">{f1(s["score"])}</b><span>종합점수 · {len(S)}곳 중 {s["rank"]}위</span></div>
</div>
{place_line(s)}
<div class="ctl golive"><a class="btn" href="../review.html?v={BUILD}#{s["code"]}">지금 시세와 자세한 리뷰 보기</a></div>
</div></section>

<section class="band"><div class="wrap two">
<div>
<h2>영업이익과 현금, 3년 흐름</h2>
<p class="lead">단위 억 원. 장부상 영업이익만큼 현금이 실제로 들어왔는지 나란히 봅니다. 최근 1년의 현금흐름은 아직 더하지 않아 비어 있어요.</p>
<div class="legend"><span><i class="lg-op"></i>영업이익</span><span><i class="lg-cf"></i>영업현금흐름</span><span><i class="lg-fl"></i>마이너스</span></div>
{grouped(y + ([["최근 1년", None, s["op"], None, None]] if s["src"]["분기"] else []))}
<div class="how"><h3>순위에 쓴 숫자</h3><p>{calc(s)}</p><p>자본총계 {f1(s["eq"])}억 원은 {s["src"]["잔액일"].replace("-", ". ")} 기준, 시가총액은 {ASOF} 종가 기준입니다.</p></div>
</div>
<div>
<h2>점검할 점</h2>
<ul class="list">{notes}</ul>
</div>
</div></section>

<section class="band alt"><div class="wrap">
<h2>30곳 사이에서 어디쯤인가</h2>
<p class="lead">흐린 점이 순위에 오른 30개 종목, 초록 점이 {E(s["name"])}입니다.</p>
<div class="strips">
{strip("POR", "por", s, f2, "배")}
{strip("PBR", "pbr", s, f2, "배")}
{strip("영업ROE", "roe", s, f1, "%", low_good=False)}
{strip("시가총액", "cap", s, f0, "억", tag=False)}
</div>
</div></section>

<section class="band alt"><div class="wrap">
<h2>3년 재무 요약</h2>
<p class="lead">단위 억 원. 금융감독원 DART 사업보고서 {s["fs3"]}재무제표 기준입니다.</p>
<div class="tbl"><table>
<thead><tr><th class="l">항목</th>{ths}</tr></thead>
<tbody>{tbl}</tbody></table></div>
<div class="ctl" style="margin-top:24px">
<a class="btn" href="../review.html?v={BUILD}#{s["code"]}">지금 시세와 자세한 리뷰 보기</a>
<a class="btn ghost" href="https://finance.naver.com/item/main.naver?code={s["code"]}" rel="noopener">네이버 금융</a>
</div>
</div></section>

<section class="band"><div class="wrap"><nav aria-label="이전·다음 종목">{pg}</nav></div></section>
</main>
'''
    h += foot(1)
    open(f"{OUT}/stocks/{s['code']}.html", "w", encoding="utf-8").write(h)

# ---------- 시장 비교 ----------
def market():
    U = [dict(name=r["종목명"], mkt=r["시장"], cap=r["시가총액(억)"], por=r["POR"], pbr=r["PBR"], roe=r["영업ROE(%)"]) for r in UNIV]
    def grp(rows): return dict(n=len(rows), por=st.median(r["por"] for r in rows), pbr=st.median(r["pbr"] for r in rows), roe=st.median(r["roe"] for r in rows))
    B = [("초소형주", "500억 미만", lambda c: c < MAXCAP, " me"),
         ("소형주", "500억~2,000억", lambda c: MAXCAP <= c < 2000, ""),
         ("중형주", "2,000억~1조", lambda c: 2000 <= c < 10000, ""),
         ("대형주", "1조 이상", lambda c: c >= 10000, "")]
    bands = [(n, [u for u in U if f(u["cap"])], c) for n, _, f, c in B]
    bands = [x for x in bands if x[1]]
    rng = {n: r for n, r, _, _ in B}
    mkts = [("코스피", [u for u in U if u["mkt"] == "KOSPI"], ""), ("코스닥", [u for u in U if u["mkt"] == "KOSDAQ"], "")]
    mkts = [x for x in mkts if x[1]]
    def block(title, groups, key, fmt, unit):
        rows = [dict(name=f"{n} · {len(g)}곳", v=grp(g)[key], c=c) for n, g, c in groups]
        mx = max(r["v"] for r in rows)
        inner = "".join(f'<div class="bar{r["c"]}" style="--i:{i}"><span class="n">{E(r["name"])}</span><span class="t"><i style="width:{r["v"]/mx*100:.1f}%"></i></span><span class="v num">{fmt(r["v"])}{unit}</span></div>' for i, r in enumerate(rows))
        return f'<div><h3>{E(title)}</h3><div class="bars">{inner}</div></div>'
    nmicro = sum(1 for u in U if u["cap"] < MAXCAP)
    cheapest = min(bands, key=lambda x: grp(x[1])["por"])
    small_bands = [x for x in bands if len(x[1]) < 6]
    desc = f"영업이익 기준 저평가 상위 {len(U)}개 종목을 시가총액 크기와 시장별로 나눠 POR, PBR, 영업ROE 중앙값을 비교합니다."
    h = head("시장 비교", desc, "market.html")
    h += nav("market")
    h += f'''<main id="main">
<section class="hero"><div class="wrap">
{stamp([("시세", f"{_y}. {_m}. {_d}. 종가"), ("대상", f"저평가 점수 상위 {len(U)}곳")])}
<h1>저평가 상위 {len(U)}곳 중 {nmicro}곳이 시가총액 500억 미만입니다</h1>
<p class="lead">시가총액 제한 없이 뽑은 저평가 점수 상위 {len(U)}개 종목(최근 1년 영업흑자, 영업ROE 5% 이상)을 크기별로 나눴습니다. 영업이익에 비해 싸게 거래되는 종목이 작은 회사에 얼마나 몰려 있는지 보여줍니다.</p>
<div class="dist" role="img" aria-label="크기별 종목 수 분포">{"".join(f'<span class="d{i}" style="flex:{len(g)} 1 0;--g:{len(g)}"><b class="num">{len(g)}</b></span>' for i, (n, g, _) in enumerate(bands))}</div>
<div class="kpis">
{"".join(f'<div><b class="num"><i class="dk d{i}"></i>{len(g)}곳</b><span>{n} · {rng[n]}</span></div>' for i, (n, g, _) in enumerate(bands))}
</div>
</div></section>

<section class="band"><div class="wrap">
<h2>크기별 비교</h2>
<p class="lead">모두 중앙값입니다. 진한 막대가 이 사이트가 다루는 초소형주(500억 미만)입니다. 상위 {len(U)}곳 안에서 POR 중앙값이 가장 낮은 그룹은 {cheapest[0]}입니다.{"" if not small_bands else " " + "·".join(n for n, _, _ in small_bands) + "는 표본이 5곳 이하라 중앙값이 흔들리기 쉽습니다."}</p>
<div class="cmp">
{block("POR (시가총액 ÷ 영업이익)", bands, "por", f2, "배")}
{block("PBR (시가총액 ÷ 자본)", bands, "pbr", f2, "배")}
{block("영업ROE (영업이익 ÷ 자본)", bands, "roe", f1, "%")}
</div>
</div></section>

<section class="band alt"><div class="wrap">
<h2>코스피 vs 코스닥</h2>
<p class="lead">같은 {len(U)}개 종목을 시장별로 나눈 중앙값입니다.</p>
<div class="cmp">
{block("POR", mkts, "por", f2, "배")}
{block("PBR", mkts, "pbr", f2, "배")}
{block("영업ROE", mkts, "roe", f1, "%")}
</div>
<p class="note">이 비교는 저평가 점수가 높은 {len(U)}개 종목 안에서만 계산한 값이라 코스피·코스닥 전체 평균과는 다릅니다. 시가총액은 네이버 금융 시세, 영업이익·자본은 {FISCAL} 기준입니다.</p>
</div></section>
</main>
'''
    h += foot()
    open(f"{OUT}/market.html", "w", encoding="utf-8").write(h)

# ---------- 기준·용어 ----------
def method():
    desc = "소형주 저평가 순위의 선정 기준, 종합점수 계산 방식, POR·PBR·영업ROE·FCF 등 용어 설명과 데이터 출처."
    ex = next((s for s in S if s["src"]["분기"]), None)
    sig = [
        ("관리종목 지정 우려", "거래소가 최근 90일 안에 지정 우려를 알렸고, 그 사유(시가총액이나 주가 미달)가 아직 풀리지 않은 종목입니다."),
        ("시총 상장 기준 미달", "공지는 없지만 지금 시가총액이 상장 유지 기준(코스피 300억, 코스닥 200억 원)보다 작습니다."),
        ("주가 1,000원 미만", "주가가 1,000원보다 낮은 상태가 이어지면 관리종목이 될 수 있습니다."),
        ("최근 분기 적자", "가장 최근 석 달의 영업이익이 마이너스입니다."),
        ("순손실", "최근 1년 순이익이 마이너스입니다."),
        ("영업이익 감소", "올해 누적 영업이익이 작년 같은 기간보다 적습니다. 올해 보고서가 없으면 지난 두 해를 견줍니다."),
        ("부채비율 200%+", "가장 최근 보고서에서 부채가 자본의 2배를 넘습니다."),
        ("작년 현금흐름 마이너스", "지난 사업연도에 본업에서 현금이 빠져나갔습니다. 순위 종목에만 표시합니다."),
        ("CB 물량", "남은 전환사채가 지금 전환가로 모두 주식이 되면 주식 수가 10% 이상 늘어납니다. 시가총액 500억 원 미만 종목만 며칠 간격으로 계산합니다."),
    ]
    sg = "".join(f"<dt>{E(a)}</dt><dd>{E(b)}</dd>" for a, b in sig)
    terms = [
        ("POR", "시가총액 ÷ 영업이익. 지금 주가로 회사를 통째로 살 때 영업이익 몇 년치를 치르는지 보여줍니다.", "PER과 비슷하지만 순이익 대신 영업이익을 써서 일회성 이익·손실의 영향을 줄입니다."),
        ("PBR", "시가총액 ÷ 자본총계. 1보다 낮으면 장부상 순자산보다 싸게 거래된다는 뜻입니다.", "자산의 질(재고, 매출채권, 부동산 평가)에 따라 실제 가치는 다를 수 있습니다."),
        ("영업ROE", "영업이익 ÷ 자본총계. 주주 돈으로 본업에서 얼마나 버는지 보여줍니다.", "일반적인 ROE는 순이익을 쓰지만, 이 사이트는 영업이익을 씁니다."),
        ("종합점수", "POR·PBR은 낮을수록, 영업ROE는 높을수록 높게 매긴 100점 만점의 상대 점수입니다.", "점수는 비교용이며 적정 주가를 뜻하지 않습니다."),
        ("영업현금흐름", "본업에서 실제로 들어오고 나간 현금입니다.", "이익은 났는데 이 값이 마이너스면 매출채권·재고가 쌓이고 있다는 신호일 수 있습니다."),
        ("잉여현금흐름(FCF)", "영업현금흐름 − 설비투자(유·무형자산 취득).", "배당·빚 상환에 쓸 수 있는 여윳돈입니다. 설비투자가 많은 해에는 마이너스가 되기도 합니다."),
        ("부채비율", "부채총계 ÷ 자본총계.", "200%가 넘으면 금리와 업황 변화에 더 민감합니다. 건설·유통처럼 업종 특성상 높은 곳도 있습니다."),
        ("지배주주순이익", "연결 자회사 이익 중 이 회사 주주 몫만 뺀 순이익입니다.", "자회사 지분이 100%가 아니면 연결 영업이익보다 주주 몫이 훨씬 작을 수 있습니다."),
        ("연결·별도재무제표", "연결은 자회사까지 합친 숫자, 별도는 회사 혼자의 숫자입니다.", "이 사이트는 연결을 우선 쓰고, 연결이 없으면 별도를 씁니다."),
    ]
    dl = "".join(f"<dt>{E(a)}</dt><dd>{E(b)}<small>{E(c)}</small></dd>" for a, b, c in terms)
    h = head("선정 기준·용어", desc, "method.html")
    h += nav("method")
    h += f'''<main id="main">
<section class="hero"><div class="wrap">
<h1>순이익 대신 영업이익으로, 작은 회사만</h1>
<p class="lead">순이익은 자산 매각·평가손익 같은 일회성 항목에 크게 흔들립니다. 그래서 본업의 힘을 보여주는 영업이익만으로 비싸고 싼지를 판단했습니다.</p>
</div></section>

<section class="band"><div class="wrap">
<h2>선정 조건</h2>
<div class="cards">
<div class="card"><p class="big">500억 미만</p><h3>시가총액</h3><p>코스피·코스닥의 아주 작은 회사만 봅니다.</p></div>
<div class="card"><p class="big">5% 이상</p><h3>영업ROE</h3><p>자본 대비 본업 수익성이 너무 낮은 종목은 뺍니다.</p></div>
<div class="card"><p class="big">제외</p><h3>관리종목·거래정지</h3><p>한국거래소 관리종목 목록에 있거나 거래가 멈춘 종목은 뺍니다.</p></div>
<div class="card"><p class="big">제외</p><h3>영업적자·자본잠식</h3><p>ETF, 우선주, 스팩, 이름에 홀딩스·지주가 들어간 회사와 주요 지주회사도 뺍니다.</p></div>
<div class="card"><p class="big">점수순 30곳</p><h3>정렬</h3><p>POR·PBR이 낮고 영업ROE가 높을수록 위로 올라갑니다.</p></div>
</div>
</div></section>

<section class="band alt" id="ttm"><div class="wrap">
<h2>최근 1년 실적으로 계산하는 법</h2>
<p class="lead">작년 숫자만 쓰면 올해 이익이 꺾인 회사도 싸 보입니다. 그래서 새 분기 보고서가 나올 때마다 가장 가까운 1년을 다시 더합니다.</p>
<div class="how"><p>지난해 전체 − 지난해 같은 기간 + 올해 같은 기간 = 최근 1년</p>{f'<p>예) {E(ex["name"])}: {calc(ex)}</p>' if ex else ""}</div>
<p class="note">자본과 부채는 가장 최근 보고서의 잔액입니다. 분기 보고서의 재무제표 종류(연결·별도)가 사업보고서와 다르면 섞지 않고 사업보고서만 씁니다. 종목마다 쓴 숫자는 종목 화면에 적혀 있습니다.</p>
</div></section>

<section class="band" id="flags"><div class="wrap">
<h2>점검할 신호</h2>
<dl class="terms">{sg}</dl>
</div></section>

<section class="band alt"><div class="wrap">
<h2>용어 설명</h2>
<dl class="terms">{dl}</dl>
</div></section>

<section class="band"><div class="wrap">
<h2>데이터 출처와 한계</h2>
<div class="cards">
<div class="card"><h3>시가총액</h3><p>네이버 금융 시세, {ASOF} 종가.</p></div>
<div class="card"><h3>재무 수치</h3><p>금융감독원 DART의 사업보고서와 분기·반기보고서. 지금은 대부분 {FISCAL} 숫자입니다.</p></div>
<div class="card"><h3>관리종목</h3><p>한국거래소 KIND의 관리종목 목록과 거래소 공시.</p></div>
<div class="card"><h3>작은 회사의 위험</h3><p>시가총액이 작으면 거래량이 적어 원하는 가격에 사고팔기 어렵고, 주가가 크게 흔들립니다. 시가총액이 상장 유지 기준 근처면 관리종목 지정 위험도 있습니다.</p></div>
<div class="card"><h3>시차</h3><p>분기 보고서는 석 달이 끝나고 한 달 반쯤 뒤에 나옵니다. 그사이 실적이 바뀌었으면 순위에는 아직 보이지 않습니다.</p></div>
<div class="card"><h3>지주회사 성격</h3><p>이름으로 거르지 못한 지주회사 성격의 회사가 남아 있을 수 있습니다. 확인된 경우 상세 페이지의 점검할 점에 적었습니다.</p></div>
</div>
<p class="note">이 사이트는 단순 지표 순위이며 특정 종목의 매수·매도를 권유하지 않습니다. 투자 판단과 책임은 본인에게 있습니다. 운영자는 이 사이트로 어떤 대가도 받지 않으며 유료 회원제나 상담을 운영하지 않습니다.</p>
</div></section>
</main>
'''
    h += foot()
    open(f"{OUT}/method.html", "w", encoding="utf-8").write(h)


# ---------- 조건 검색 ----------
def industry_select():
    opts = '<option value="">전체 업종</option>'
    for sec, names in industry.options():
        opts += f'<optgroup label="{E(sec)}">' + "".join(f'<option value="{E(n)}">{E(n)}</option>' for n in names) + "</optgroup>"
    opts += f'<option value="{E(industry.UNKNOWN)}">{E(industry.UNKNOWN)}</option>'
    return f'<label class="sel"><span>업종</span><select name="ind">{opts}</select></label>'

def finder():
    desc = "업종·시가총액·POR·PBR·영업ROE 조건을 넣으면 코스피·코스닥 전 종목에서 맞는 회사를 실시간으로 찾아 줍니다."
    h = head("조건 검색", desc, "finder.html")
    h += nav("finder")
    h += f'''<main id="fd" data-api="{API_BASE}" data-review="review.html?v={BUILD}"><span id="main"></span>
<section class="hero fd-hero" id="v-search"><div class="wrap">
{stamp([("범위", "코스피·코스닥 전 종목"), ("시세", "실시간"), ("재무", "최근 1년 실적")])}
<h1>조건 검색</h1>
<p class="lead">조건을 고르고 찾기를 누르면 맞는 종목이 아래에 나옵니다. 종목을 누르면 종목 리뷰가 열려요.</p>
<form class="fd-form" id="f" autocomplete="off">
<fieldset><legend>시장</legend>
<div class="seg dark" role="group"><button type="button" data-k="market" data-v="ALL" aria-pressed="true">전체</button><button type="button" data-k="market" data-v="KOSPI" aria-pressed="false">코스피</button><button type="button" data-k="market" data-v="KOSDAQ" aria-pressed="false">코스닥</button></div>
</fieldset>
<fieldset><legend>시가총액</legend>
<div class="chips" id="capchips"><button type="button" data-min="" data-max="">전체</button><button type="button" data-min="" data-max="500">500억 미만</button><button type="button" data-min="500" data-max="2000">500억~2,000억</button><button type="button" data-min="2000" data-max="10000">2,000억~1조</button><button type="button" data-min="10000" data-max="">1조 이상</button></div>
<div class="range"><label><span>최소</span><input name="cap_min" inputmode="numeric" placeholder="0"><em>억</em></label><i>~</i><label><span>최대</span><input name="cap_max" inputmode="numeric" placeholder="제한 없음"><em>억</em></label></div>
</fieldset>
<fieldset class="grid3"><legend>지표</legend>
<label><span>POR 최대</span><input name="por_max" inputmode="decimal" placeholder="제한 없음"><em>배</em></label>
<label><span>PBR 최대</span><input name="pbr_max" inputmode="decimal" placeholder="제한 없음"><em>배</em></label>
<label><span>영업ROE 최소</span><input name="roe_min" inputmode="decimal" value="5"><em>%</em></label>
</fieldset>
<fieldset><legend>업종</legend>
{industry_select()}
<p class="fd-note">DART 표준산업분류 기준. 보안 회사는 대개 '소프트웨어 (시스템·응용·보안)'에 있어요.</p>
</fieldset>
<fieldset><legend>빼고 보기</legend>
<div class="checks">
<label><input type="checkbox" name="ex" value="admin" checked><span>관리종목·거래정지</span></label>
<label><input type="checkbox" name="ex" value="line"><span>상장 유지 기준 우려</span></label>
<label><input type="checkbox" name="ex" value="qloss"><span>최근 분기 적자</span></label>
<label><input type="checkbox" name="ex" value="loss"><span>순손실</span></label>
<label><input type="checkbox" name="ex" value="debt"><span>부채비율 200% 초과</span></label>
<label><input type="checkbox" name="ex" value="opdown"><span>영업이익 감소</span></label>
<label><input type="checkbox" name="ex" value="cb"><span>CB 물량 10% 이상</span></label>
<label><input type="checkbox" name="holding" checked><span>지주회사</span></label>
</div>
</fieldset>
<div class="fd-go">
<label class="sel"><span>정렬</span><select name="sort"><option value="score">종합점수 높은순</option><option value="por">POR 낮은순</option><option value="pbr">PBR 낮은순</option><option value="roe">영업ROE 높은순</option><option value="cap">시가총액 작은순</option><option value="cap_desc">시가총액 큰순</option></select></label>
<button class="btn big-btn" type="submit" id="go">찾기</button>
</div>
<p class="fd-note">영업적자·자본잠식·우선주·스팩·ETF는 늘 빠집니다. 신호의 뜻은 <a href="method.html#flags">선정 기준</a>에 있어요.</p>
</form>
</div></section>

<section class="band" id="v-result" hidden><div class="wrap">
<div class="fd-status" id="st" role="status"></div>
<div id="res"></div>
</div></section>

</main>
<script src="assets/finder.js?v={BUILD}" defer></script>
'''
    h += foot()
    open(f"{OUT}/finder.html", "w", encoding="utf-8").write(h)

# ---------- 종목 리뷰 ----------
def review():
    desc = "회사 이름이나 종목코드를 넣으면 주가·PER·PBR·POR, 6년 재무 추세, 전환사채·유상증자와 희석, 대주주 지분, 상장 위험·회계 이상 신호, 최근 주요 공시를 한 화면에 정리해 보여줍니다. 코스피·코스닥 상장사 전체."
    h = head("종목 리뷰", desc, "review.html")
    h += nav("review")
    h += f'''<main id="rv" data-api="{API_BASE}"><span id="main"></span>
<section class="hero fd-hero rv-hero"><div class="wrap">
{stamp([("범위", "코스피·코스닥 상장사 전체"), ("자료", "DART·네이버 금융")])}
<h1>종목 리뷰</h1>
<p class="lead">회사 이름(일부만 넣어도 돼요)이나 종목코드 6자리를 넣고 리뷰 보기를 누르세요. 주가, 실적, 전환사채·희석, 대주주, 위험 신호, 주요 공시, 동종 회사 비교를 한 화면에 정리해 드려요.</p>
<form class="fd-form rv-form" id="rf" autocomplete="off" role="search">
<label class="rv-q"><span>회사</span><input id="q" name="q" type="search" enterkeyhint="search" autocapitalize="off" spellcheck="false" placeholder="이름 또는 종목코드 (예: 삼성전자, 005930)" aria-label="회사 이름 또는 종목코드"></label>
<button class="btn big-btn" type="submit">리뷰 보기</button>
</form>
<div id="sug" class="rv-sugw" hidden aria-live="polite"></div>
</div></section>
<div id="out" hidden></div>
</main>
<script src="assets/insight.js?v={BUILD}" defer></script>
<script src="assets/detail.js?v={BUILD}" defer></script>
<script src="assets/review.js?v={BUILD}" defer></script>
'''
    h += foot()
    open(f"{OUT}/review.html", "w", encoding="utf-8").write(h)

# ---------- 내 종목 (회원) ----------
def member():
    desc = "관심 종목을 담아 두면 새 공시와 전환사채(CB) 변동을 아이폰 알림으로 알려 드립니다. 비밀번호와 이메일 없이 버튼 한 번으로 시작합니다."
    h = head("내 종목", desc, "member.html")
    h = h.replace('<meta name="description"', '<meta name="robots" content="noindex">\n<meta name="description"', 1)
    h += nav("member")
    h += f'''<main id="main">
<section class="hero"><div class="wrap mb-wrap">
<h1>내 종목</h1>
<p class="lead">관심 종목을 담아 두면 새 공시와 CB 변동을 아이폰으로 알려 드려요.</p>
<div id="mb"></div>
<p class="note">DART 공시를 자동으로 읽어 보내는 알림이라 늦거나 빠질 수 있습니다. 특정 종목의 매수·매도 권유가 아니며 투자 판단과 책임은 본인에게 있습니다. 무엇을 저장하는지는 <a href="privacy.html?v={BUILD}">회원 정보 안내</a>에 있어요.</p>
</div></section>
</main>
'''
    h += foot()
    open(f"{OUT}/member.html", "w", encoding="utf-8").write(h)

# ---------- 회원 정보 안내 ----------
# members.py가 실제로 저장하는 것과 같아야 한다. 저장 항목이나 기간을 바꾸면 여기도 고친다.
def privacy():
    desc = "회원으로 쓸 때 무엇을 저장하고, 어디에 얼마나 두며, 어떻게 지우는지 안내합니다. 이름, 이메일, 전화번호는 받지 않습니다."
    keep = [
        ("회원 코드", "알아볼 수 없게 바꾼 값(해시)만 저장합니다. 원래 코드는 운영자도 볼 수 없어서, 잃어버리면 찾아 드릴 수 없습니다.", "탈퇴할 때까지"),
        ("로그인 기록", "로그인한 기기를 알아보는 값을 알아볼 수 없게 바꿔(해시) 저장합니다.", "로그아웃하거나 마지막으로 쓰고 180일이 지날 때까지"),
        ("관심 종목과 알림 설정", "담은 종목, 어떤 공시를 알림으로 받을지.", "탈퇴할 때까지"),
        ("알림 받을 기기 주소", "알림을 켰을 때 아이폰(애플)이나 브라우저가 만들어 준 주소와 암호 열쇠. 기기 이름이나 전화번호는 들어 있지 않습니다.", "알림을 끄거나 탈퇴할 때까지"),
        ("보낸 알림 기록", "어떤 종목의 어떤 공시를 알려 드렸는지.", "180일"),
        ("가입한 날과 마지막으로 쓴 날", "가입만 하고 아무것도 담지 않은 자리는 7일 뒤에 비웁니다.", "탈퇴할 때까지"),
    ]
    dl = "".join(f"<dt>{E(a)}</dt><dd>{E(b)}<small>두는 기간: {E(c)}</small></dd>" for a, b, c in keep)
    h = head("회원 정보 안내", desc, "privacy.html")
    h += nav("member")
    h += f'''<main id="main">
<section class="hero"><div class="wrap">
<h1>회원 정보 안내</h1>
<p class="lead">이름, 이메일, 전화번호, 비밀번호는 받지 않습니다. 내 종목과 알림에 꼭 필요한 것만 저장하고, 탈퇴하면 바로 지웁니다.</p>
</div></section>

<section class="band"><div class="wrap">
<h2>저장하는 것</h2>
<dl class="terms">{dl}</dl>
</div></section>

<section class="band alt"><div class="wrap">
<h2>어디에 두고 누구에게 가나</h2>
<ul class="list">
<li>회원 자료는 해외 업체인 Neon의 데이터베이스(미국)에 두고, 서버는 해외 업체인 Render를 씁니다.</li>
<li>알림은 애플, 구글 같은 기기 회사의 알림 서비스를 거쳐 갑니다. 내용은 암호로 바꿔 보냅니다.</li>
<li>접속 주소(IP)는 장난 가입과 지나친 요청을 막으려고 서버 메모리에서 잠깐 쓰고 회원 자료에는 저장하지 않습니다. Render 같은 업체의 접속 기록에는 남을 수 있습니다.</li>
<li>회원 자료를 팔거나 광고에 쓰지 않습니다.</li>
<li>쓰는 기기에는 로그인 상태, 회원 코드, 관심 종목이 저장됩니다. 로그아웃하거나 브라우저 자료를 지우면 사라집니다.</li>
</ul>
</div></section>

<section class="band"><div class="wrap">
<h2>보고, 고치고, 지우기</h2>
<ul class="list">
<li>저장된 관심 종목과 알림 기록은 <a href="member.html?v={BUILD}">내 종목</a>에서 볼 수 있습니다.</li>
<li>관심 종목과 알림 설정은 같은 화면에서 바로 바꿉니다.</li>
<li>맨 아래의 회원 탈퇴를 누르면 위 자료가 모두 바로 지워집니다.</li>
</ul>
</div></section>
</main>
'''
    h += foot()
    open(f"{OUT}/privacy.html", "w", encoding="utf-8").write(h)

# ---------- 순위에서 빠진 종목 ----------
# 예전에는 매번 stocks 폴더를 통째로 지워서, 순위 밖으로 빠진 종목 주소가 구글에서 404가 됐다.
# 이제 지난 페이지는 남기고 "지금은 순위 밖" 안내 페이지로 바꿔 쓴다. 종목 이름은 그 파일의 <h1>에서 읽는다.
def gone_names():
    cur = {s["code"] for s in S}
    names = {}
    d = f"{OUT}/stocks"
    if not os.path.isdir(d): return names
    for fn in sorted(os.listdir(d)):
        if not fn.endswith(".html"): continue
        code = fn[:-5]
        if code in cur: continue
        m = re.search(r"<h1>([^<]+)</h1>", open(os.path.join(d, fn), encoding="utf-8").read())
        names[code] = unescape(m.group(1)) if m else code
    return names

def gone(code, name):
    desc = f"{name}({code}) 종목은 {ASOF} 기준 소형주 저평가 순위 30위 안에 없습니다. 지금 순위와 이 종목의 최신 지표는 순위 화면과 조건 검색에서 볼 수 있습니다."
    h = head(f"{name} 저평가 분석", desc, f"stocks/{code}.html", 1)
    h += nav("home", 1)
    h += f'''<main id="main">
<section class="hero"><div class="wrap">
<p class="crumb"><a href="../index.html">순위</a> / 순위 밖</p>
<h1>{E(name)}</h1>
<div class="tags"><span class="tag num">{E(code)}</span><span class="tag">지금은 순위 밖</span></div>
<p class="lead">이 종목은 예전에 순위에 올랐지만 {ASOF} 기준으로는 시가총액 {MAXCAP}억 원 미만 저평가 30위 안에 없습니다. 아래에서 지금 순위나 이 종목의 최신 지표를 볼 수 있습니다.</p>
<div class="ctl" style="margin-top:24px">
<a class="btn" href="../review.html?v={BUILD}#{E(code)}">지금 시세와 자세한 리뷰 보기</a>
<a class="btn ghost" href="../index.html">지금 순위 30곳 보기</a>
<a class="btn ghost" href="https://finance.naver.com/item/main.naver?code={E(code)}" rel="noopener">네이버 금융에서 보기</a>
</div>
</div></section>
</main>
'''
    h += foot(1)
    open(f"{OUT}/stocks/{code}.html", "w", encoding="utf-8").write(h)

def notfound():
    h = head("페이지를 찾을 수 없습니다", "찾는 페이지가 없습니다. 저평가 순위나 조건 검색으로 이동하세요.", "404.html")
    h = h.replace('href="assets/', f'href="{BASE}assets/').replace('src="assets/', f'src="{BASE}assets/')
    h = re.sub(r'<link rel="canonical"[^>]*>\n|<meta property="og:url"[^>]*>\n', '', h)
    h = h.replace('<meta name="description"', '<meta name="robots" content="noindex">\n<meta name="description"', 1)
    h += nav("", 0).replace('href="', f'href="{BASE}')
    h += f'''<main id="main">
<section class="hero"><div class="wrap">
<h1>페이지를 찾을 수 없습니다</h1>
<p class="lead">주소가 바뀌었거나 없어진 페이지입니다. 지금 순위나 조건 검색에서 다시 찾아보세요.</p>
<div class="ctl" style="margin-top:24px">
<a class="btn" href="{BASE}">지금 순위 보기</a>
<a class="btn ghost" href="{BASE}finder.html?v={BUILD}">조건 검색</a>
</div>
</div></section>
</main>
'''
    h += foot(0).replace('href="method.html"', f'href="{BASE}method.html"').replace('href="privacy.html"', f'href="{BASE}privacy.html"')
    open(f"{OUT}/404.html", "w", encoding="utf-8").write(h)

GONE = gone_names()
os.makedirs(f"{OUT}/stocks", exist_ok=True)
os.makedirs(f"{OUT}/assets", exist_ok=True)
shutil.copy(os.path.join(HERE, "style.css"), f"{OUT}/assets/style.css")
shutil.copy(os.path.join(HERE, "app.js"), f"{OUT}/assets/app.js")
# 홈 화면 아이콘: 아이폰에서 홈 화면에 추가하면 앱처럼 주소창 없이 열린다
for _ic in ("apple-touch-icon.png", "icon-192.png", "icon-512.png"):
    shutil.copy(os.path.join(HERE, "icons", _ic), f"{OUT}/{_ic}")
json.dump({"name": SITE, "short_name": "저평가 주식찾기", "lang": "ko", "start_url": "./", "scope": "./", "display": "standalone",
           "background_color": "#e6eeea", "theme_color": "#0f3d2e",
           "icons": [{"src": "icon-192.png", "sizes": "192x192", "type": "image/png"},
                     {"src": "icon-512.png", "sizes": "512x512", "type": "image/png"},
                     {"src": "apple-touch-icon.png", "sizes": "180x180", "type": "image/png"}]},
          open(f"{OUT}/manifest.webmanifest", "w", encoding="utf-8"), ensure_ascii=False, indent=2)
shutil.copy(os.path.join(HERE, "finder.js"), f"{OUT}/assets/finder.js")
shutil.copy(os.path.join(HERE, "insight.js"), f"{OUT}/assets/insight.js")
shutil.copy(os.path.join(HERE, "detail.js"), f"{OUT}/assets/detail.js")
shutil.copy(os.path.join(HERE, "review.js"), f"{OUT}/assets/review.js")
shutil.copy(os.path.join(HERE, "member.js"), f"{OUT}/assets/member.js")
shutil.copy(os.path.join(HERE, "sw.js"), f"{OUT}/sw.js")  # 알림 받기. 사이트 맨 위에 있어야 모든 화면에서 통한다
home(); market(); method(); finder(); review(); member(); privacy()
for i, s in enumerate(S): stock(i, s)
for code, name in GONE.items(): gone(code, name)
notfound()
open(f"{OUT}/.nojekyll", "w").write("")
if VER.get("google_file"):  # 구글 Search Console 소유 확인 파일 (지우면 확인이 풀림)
    open(f"{OUT}/{VER['google_file']}", "w").write(f"google-site-verification: {VER['google_file']}")
open(f"{OUT}/robots.txt", "w").write(f"User-agent: *\nAllow: /\nSitemap: {BASE}sitemap.xml\n")
urls = ["", "finder.html", "review.html", "market.html", "method.html", "privacy.html"] + [f"stocks/{s['code']}.html" for s in S]
sm = '<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n' + "".join(f"<url><loc>{BASE}{u}</loc><lastmod>{LASTMOD}</lastmod></url>\n" for u in urls) + "</urlset>\n"
open(f"{OUT}/sitemap.xml", "w").write(sm)
print("OK", ASOF, len(S), "stocks")
