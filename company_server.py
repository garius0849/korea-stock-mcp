"""개별기업분석 MCP 서버 (Render 배포용)
상장사 자금조달(CB·유상증자) 분석 도구 모음. 표준 라이브러리 + mcp만 사용.
필요 환경변수: DART_API_KEY, (선택) PORT

도구
  1. get_cb_status           미전환 전환사채 회차별 잔액·현재 전환가·전환 가능 주식 수(회사 매입·소각·재매각 반영)
  2. get_rights_issue_timeline  유상증자 정정 이력(납입일·발행가·대상자 변경)과 6개월 납입 기한
  3. calc_dilution           유증·CB 전부 반영한 주식 수와 희석률
  4. calc_cb_buy_limits      5% 대량보유·최대주주 기준 CB 매수 한도
  5. estimate_issue_price    제3자배정 발행가 추정(증권발행공시규정 제5-18조 제2항 방식)
  6. get_cb_holders          임원·주요주주/대량보유 보고서로 CB 보유자와 회차 추정
  7. get_profitability       매출총이익·판관비·영업현금흐름·FCF 등으로 수익성과 이익의 질 평가
  8. get_working_capital     매출채권·재고·선수금·매입채무 변동과 회수기간, 현금이 묶인 곳 분석
  9. get_ev_ebitda           시가총액+순차입금으로 EV/EBITDA
 10. check_financial_anomalies  5개년 회계 이상 신호·데이터 정합성 점검
 11. compare_peers           동종 업체와 지표별 중앙값·백분위 비교
 12. get_bw_status           신주인수권부사채(BW) 회차별 미행사 잔액·현재 행사가·행사 기간
"""
import io
import json
import math
import os
import re
import statistics
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
import zipfile
from datetime import date, datetime, timedelta
from fractions import Fraction

from mcp.server.fastmcp import FastMCP

import datastats as ds

PORT = int(os.environ.get("PORT", 8000))
mcp = FastMCP("company-analysis", host="0.0.0.0", port=PORT)

DART = "https://opendart.fss.or.kr/api"
UA = {"User-Agent": "Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X)"}
REPORTS = {4: ("11011", "사업보고서(연간)"), 3: ("11014", "3분기"), 2: ("11012", "반기"), 1: ("11013", "1분기")}
LEGAL = "참고용 계산이며 법률·투자 자문이 아닙니다."

# ================================================================ 공통 함수


def _http(url, params=None, timeout=20, headers=None):
    if params:
        url = f"{url}?{urllib.parse.urlencode(params)}"
    req = urllib.request.Request(url, headers=headers or UA)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


def _key():
    """DART 인증키. 복사하다 섞인 공백·따옴표·줄바꿈은 제거"""
    k = os.environ.get("DART_API_KEY", "").strip().strip("'\"").strip()
    if not k:
        raise RuntimeError("Render 환경변수 DART_API_KEY가 비어 있습니다.")
    return k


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


def _dart_error(raw):
    """DART가 zip 대신 보낸 오류 응답 → DartError"""
    txt = raw[:500].decode("utf-8", "ignore")
    code = re.search(r"<status>(\d+)</status>|\"status\"\s*:\s*\"(\d+)\"", txt)
    msg = re.search(r"<message>([^<]+)</message>|\"message\"\s*:\s*\"([^\"]+)\"", txt)
    c = next((g for g in (code.groups() if code else ()) if g), "?")
    m = next((g for g in (msg.groups() if msg else ()) if g), txt.strip()[:200])
    return DartError(c, m)


def _dart(path, **params):
    """OpenDART JSON 호출. 데이터 없으면 None, 한도 초과·인증키 문제 등은 DartError"""
    params["crtfc_key"] = _key()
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
        raw = _http(f"{DART}/corpCode.xml", {"crtfc_key": _key()}, timeout=60)
        if not raw.startswith(b"PK"):
            raise _dart_error(raw)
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


def _not_found(company):
    return {"error": f"'{company}'에 해당하는 상장사를 찾지 못했습니다. 회사명을 다시 확인해 주세요."}


def _num(v):
    """'1,234' → 1234. 숫자가 아니면 None"""
    try:
        return int(str(v).replace(",", "").strip())
    except (ValueError, TypeError):
        return None


def _date(s):
    """'2026.07.31', '2026-07-31', '2026년 07월 31일', '20260731' → date. 실패하면 None"""
    if not s:
        return None
    d = re.sub(r"\D", "", str(s))[:8]
    try:
        return datetime.strptime(d, "%Y%m%d").date()
    except ValueError:
        return None


def _add_months(d, n):
    """d에서 n개월 뒤 같은 날(그 달에 그 날이 없으면 말일)"""
    y, m = divmod(d.month - 1 + n, 12)
    y, m = d.year + y, m + 1
    for day in (d.day, 30, 29, 28):
        try:
            return date(y, m, day)
        except ValueError:
            continue


def _weekday_kr(d):
    return "월화수목금토일"[d.weekday()]


def _fmt(d):
    return f"{d.isoformat()}({_weekday_kr(d)})" if d else None


def _list_disclosures(corp, days, title_has=None, max_pages=5):
    """공시 목록(최신순). title_has가 있으면 제목에 그 글자가 든 것만"""
    end = date.today()
    start = end - timedelta(days=days)
    out = []
    for page in range(1, max_pages + 1):
        data = _dart("list.json", corp_code=corp, bgn_de=start.strftime("%Y%m%d"),
                     end_de=end.strftime("%Y%m%d"), page_no=page, page_count=100)
        if not data:
            break
        for r in data["list"]:
            title = re.sub(r"\s+", " ", r.get("report_nm", "")).strip()
            if title_has is None or any(t in title for t in ([title_has] if isinstance(title_has, str) else title_has)):
                out.append({"날짜": r.get("rcept_dt"), "제목": title, "rcept_no": r.get("rcept_no"),
                            "제출인": r.get("flr_nm")})
        if page >= int(data.get("total_page", 1)):
            break
    return out


def _doc_text(rcept_no):
    """공시 원문 전체 텍스트(표는 ' | '로 구분)"""
    rn = re.sub(r"\D", "", rcept_no)
    raw = _http(f"{DART}/document.xml", {"crtfc_key": _key(), "rcept_no": rn}, timeout=60)
    if not raw.startswith(b"PK"):
        err = _dart_error(raw)
        if err.code in ("013", "014"):  # 원문 파일이 없는 공시
            return ""
        raise err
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
            s = re.sub(r"<(TD|TH|TE|TU)[^>]*>", " | ", s, flags=re.I)
            s = re.sub(r"<(P|BR|TR|TITLE)[^>]*>", "\n", s, flags=re.I)
            s = re.sub(r"<[^>]+>", "", s)
            s = re.sub(r"&nbsp;|&#160;", " ", s)
            s = re.sub(r"&amp;", "&", s)
            s = re.sub(r"[ \t]+", " ", s)
            texts.append(s)
    return "\n".join(texts)


def _issued_shares(corp):
    """가장 최근 정기보고서의 보통주 발행주식총수와 기준보고서"""
    y = date.today().year
    for yy in (y, y - 1):
        for q in (4, 3, 2, 1):
            code, name = REPORTS[q]
            data = _dart("stockTotqySttus.json", corp_code=corp, bsns_year=str(yy), reprt_code=code)
            if not data:
                continue
            rows = data["list"]
            row = next((r for r in rows if "보통" in r.get("se", "")), None) or next(
                (r for r in rows if "합계" in r.get("se", "")), None)
            if row and _num(row.get("istc_totqy")):
                return _num(row.get("istc_totqy")), f"{yy}년 {name}"
    return None, None


def _largest_holder_group(corp):
    """최대주주+특수관계인 보통주 합계, 최대주주 이름, 기준보고서"""
    y = date.today().year
    for yy in (y, y - 1):
        for q in (4, 3, 2, 1):
            code, name = REPORTS[q]
            data = _dart("hyslrSttus.json", corp_code=corp, bsns_year=str(yy), reprt_code=code)
            if not data:
                continue
            rows = [r for r in data["list"] if r.get("nm") and r.get("nm") != "계" and "보통" in r.get("stock_knd", "보통")]
            total = sum(_num(r.get("trmend_posesn_stock_co")) or 0 for r in rows)
            head = next((r.get("nm") for r in rows if "최대주주" in (r.get("relate") or "")), rows[0].get("nm") if rows else None)
            return total, head, f"{yy}년 {name}"
    return None, None, None


# ================================================================ 순수 계산 (테스트 가능하도록 분리)


def tick_size(price):
    """국내 주식 호가단위(2023.1 개편 기준)"""
    for limit, tick in ((2000, 1), (5000, 5), (20000, 10), (50000, 50), (200000, 100), (500000, 500)):
        if price < limit:
            return tick
    return 1000


def issue_price_from_vwaps(month_vwap, week_vwap, recent_vwap, discount_pct):
    """제5-18조 제2항: min[(1개월+1주일+최근일)/3, 최근일] 에서 할인. 호가단위·원단위 절상 둘 다 반환"""
    avg = (month_vwap + week_vwap + recent_vwap) / 3
    base = min(avg, recent_vwap)
    raw = base * (1 - discount_pct / 100)
    t = tick_size(raw)
    return {
        "산술평균(D)": round(avg, 2),
        "기준주가": round(base, 2),
        "할인 후": round(raw, 2),
        "발행가(호가단위 절상)": int(math.ceil(round(raw, 6) / t) * t),
        "발행가(원단위 절상)": int(math.ceil(round(raw, 6))),
    }


def five_pct_limit(issued, my_shares=0, my_cb_shares=0, threshold_pct=5.0):
    """대량보유 비율 = (보유주식+본인 CB 전환주식) / (발행주식+본인 CB 전환주식).
    이 비율이 threshold 미만으로 유지되는 추가 CB 전환주식 최대치"""
    r = Fraction(str(threshold_pct)) / 100
    # (my + c + x) / (N + c + x) < r  →  x < (r(N+c) - my - c) / (1-r)   (분수로 계산해 경계값 오차 방지)
    bound = (r * (issued + my_cb_shares) - my_shares - my_cb_shares) / (1 - r)
    x = math.ceil(bound) - 1
    return max(0, x)


def ratio(held, denom):
    return round(held / denom * 100, 6) if denom else None


def _row_nums(tokens, start, stop_prefix):
    """tokens[start:]에서 stop_prefix로 시작하는 토큰 전까지의 숫자들"""
    out = []
    for t in tokens[start:]:
        if t.startswith(stop_prefix):
            break
        n = _num(t)
        if n is not None:
            out.append(n)
    return out


def parse_krx_adjustments(text, kind):
    """코스피 '전환가액ㆍ신주인수권행사가액ㆍ교환가액의 조정(안내공시)' 원문 → [{회차, 조정전, 조정후, 잔액, 적용일}].
    한 양식에 CB·BW·교환사채가 섞여 올라오므로 증권의 종류가 kind('전환사채' 또는 '신주인수권부사채')일 때만 읽음"""
    if "미행사증권의 권면" not in text:
        return []
    tokens = [t.strip() for t in text.split("|")]
    i = next((k for k, t in enumerate(tokens) if re.match(r"\d*\.?\s*증권의 종류", t)), None)
    name = tokens[i + 1] if i is not None and i + 1 < len(tokens) else ""
    if kind not in name:
        return []
    after = next((k for k, t in enumerate(tokens) if t.startswith("조정후 가액")), None)
    shares = next((k for k, t in enumerate(tokens) if t.startswith("조정후 전환") and "주식수" in t), None)
    if after is None or shares is None:
        return []
    a, b = _row_nums(tokens, after + 1, "4."), _row_nums(tokens, shares + 1, "5.")
    prices = [a[k:k + 3] for k in range(0, len(a) - 2, 3)]
    faces = {b[k]: b[k + 1] for k in range(0, len(b) - 3, 4)}
    named = [int(x) for x in re.findall(r"제\s*(\d+)", name)]
    m = re.search(r"조정가액\s*적용일\s*\|\s*(\d{4}-\d{2}-\d{2})", text)
    # 회차 칸에 다른 번호를 적는 회사가 있어, 한 줄뿐이면 증권 이름의 '제N회'를 믿는다
    return [{"회차": named[0] if len(named) == 1 and len(prices) == 1 else tm, "조정전": before, "조정후": now,
             "잔액": faces.get(tm), "적용일": m.group(1) if m else None}
            for tm, before, now in prices if now]


def parse_cb_adjustments(text):
    """전환가액의조정 공시 원문 → 회차별 [{회차, 조정전 전환가액, 조정후 전환가액, 미전환 권면총액, 조정후 전환가능주식수, 적용일}].
    한 공시에 여러 회차가 있어도 모두 읽음. 전환우선주 등 사채가 아닌 공시는 빈 목록"""
    if "미전환사채" not in text:
        return [{"회차": r["회차"], "조정전 전환가액": r["조정전"], "조정후 전환가액": r["조정후"], "미전환 권면총액": r["잔액"],
                 "적용일": r["적용일"]} for r in parse_krx_adjustments(text, "전환사채")]
    tokens = [t.strip() for t in text.split("|")]
    rows = {}
    i = next((k for k, t in enumerate(tokens) if t.startswith("조정후 전환가액")), None)
    if i is not None:
        nums = _row_nums(tokens, i + 1, "2.")
        for k in range(0, len(nums) - 2, 3):
            tm, before, after = nums[k:k + 3]
            rows.setdefault(tm, {"회차": tm}).update({"조정전 전환가액": before, "조정후 전환가액": after})
    j = next((k for k, t in enumerate(tokens) if t.startswith("조정후 전환가능 주식수")), None)
    if j is not None:
        nums = _row_nums(tokens, j + 1, "3.")
        for k in range(0, len(nums) - 3, 4):
            tm, face, _, after_sh = nums[k:k + 4]
            if tm in rows:
                rows[tm].update({"미전환 권면총액": face, "조정후 전환가능주식수": after_sh})
    m = re.search(r"조정가액\s*적용일\s*\|\s*(\d{4}-\d{2}-\d{2})", text)
    for r in rows.values():
        if m:
            r["적용일"] = m.group(1)
    return [r for r in rows.values() if r.get("조정후 전환가액")]


def parse_cb_adjustment(text):
    """전환가액의조정 공시 원문에서 첫 회차의 (회차, 조정전, 조정후, 미전환 권면총액, 조정후 전환가능주식수, 적용일)"""
    rows = parse_cb_adjustments(text)
    return rows[0] if rows else {}


def parse_cb_conversion(text, table="전환사채 잔액", last_col="전환가능 주식수"):
    """전환청구권행사 공시 원문 → {"잔액": [{회차, 발행 권면, 미전환 잔액, 전환가액, 전환가능 주식수}],
    "청구": [{청구일, 회차, 청구금액, 전환가액, 발행 주식수}]}. 신주인수권행사 공시는 표 이름만 달라 parse_bw_exercise가 같이 씀"""
    out = {"잔액": [], "청구": []}
    real = {}  # 회차 칸에 다른 번호를 적는 회사가 있어(예: 칸은 52, 종류는 '제13회') 종류의 '제N회'를 믿는다
    for m in re.finditer(r"(\d{4}-\d{2}-\d{2})\s*\|\s*(\d{1,4})\s*\|\s*([^|]*)\|\s*([\d,]+)\s*원?\s*\|\s*([\d,]+)\s*\|\s*([\d,]+)", text):
        tm, named = int(m.group(2)), re.search(r"제\s*(\d+)\s*회", m.group(3))
        if named:
            real.setdefault(tm, set()).add(int(named.group(1)))
        out["청구"].append({"청구일": m.group(1), "회차": int(named.group(1)) if named else tm, "청구금액": _num(m.group(4)),
                          "전환가액": _num(m.group(5)), "발행 주식수": _num(m.group(6))})
    tokens = [t.strip() for t in text.split("|")]
    k = next((n for n, t in enumerate(tokens) if table in t), None)
    if k is None:
        return out
    h = next((n for n in range(k, len(tokens)) if tokens[n].startswith(last_col)), None)
    if h is None:
        return out
    nums = []
    for t in tokens[h + 1:]:
        n = 0 if t == "-" else _num(t)  # 전부 행사돼 남은 것이 없으면 0 대신 '-'로 적는 회사가 있음
        if n is not None:
            nums.append(n)
        elif t and not re.match(r"^[A-Z]{3}\b", t):  # 통화 표시(KRW : ...)는 건너뛰고 다른 글자가 나오면 표 끝
            break
    for n in range(0, len(nums) - 4, 5):
        tm, face, left, price, sh = nums[n:n + 5]
        if len(real.get(tm, ())) == 1:
            tm = next(iter(real[tm]))
        if tm < 1000 and left <= face:
            out["잔액"].append({"회차": tm, "발행 권면": face, "미전환 잔액": left, "전환가액": price, "전환가능 주식수": sh})
    return out


def parse_bw_adjustments(text):
    """신주인수권행사가액의조정 공시 원문(코스닥·코스피 양식) → [{회차, 조정전, 조정후, 잔액, 적용일}]"""
    if "미행사신주인수권" not in text:
        return parse_krx_adjustments(text, "신주인수권부사채")
    tokens = [t.strip() for t in text.split("|")]
    i = next((k for k, t in enumerate(tokens) if t.startswith("조정후 행사가액")), None)
    j = next((k for k, t in enumerate(tokens) if t.startswith("조정후 행사가능")), None)
    if i is None or j is None:
        return []
    a, b = _row_nums(tokens, i + 1, "2."), _row_nums(tokens, j + 1, "3.")
    faces = {b[k]: b[k + 1] for k in range(0, len(b) - 3, 4)}
    m = re.search(r"조정가액\s*적용일\s*\|\s*(\d{4}-\d{2}-\d{2})", text)
    return [{"회차": a[k], "조정전": a[k + 1], "조정후": a[k + 2], "잔액": faces.get(a[k]), "적용일": m.group(1) if m else None}
            for k in range(0, len(a) - 2, 3) if a[k + 2]]


def parse_bw_exercise(text):
    """신주인수권행사 공시 원문의 잔액표 → [{회차, 잔액, 행사가}]"""
    rows = parse_cb_conversion(text, "신주인수권증권 잔액", "행사가능 주식수")["잔액"]
    return [{"회차": r["회차"], "잔액": r["미전환 잔액"], "행사가": r["전환가액"]} for r in rows]


def _first(patterns, text):
    for p in patterns:
        m = re.search(p, text)
        if m:
            return m.group(1).strip()
    return None


def parse_cb_buyback(text, title=""):
    """자기전환사채 만기전 취득결정(주요사항보고서) 또는 거래소 '전환사채 발행후 만기전 사채취득' 원문 →
    {회차, 취득 권면, 결정일, 처리계획, 소각, 취득후 잔액, 보고일 전환가액}"""
    tm = _first([r"사채의\s*종류\s*\|\s*회차\s*\|\s*(\d+)", r"\|\s*(\d+)\s*\|\s*회차\s*\|"], text) or _first([r"제\s*(\d+)\s*회"], title)
    amt = _first([r"취득\s*대상\s*사채의\s*권면[^|]*\|\s*([\d,]+)", r"취득한\s*사채의\s*권면[^|]*\|\s*([\d,]+)"], text)
    day = _first([r"취득\s*결정일\s*\|\s*([\d.\-]+)", r"취득일자\s*\|\s*([\d.\-]+)"], text)
    plan = _first([r"향후\s*처리계획\s*\|\s*([^|]+?)\s*\|", r"향후\s*처리방법\s*:\s*([^\n|]+)"], text) or ""
    after = _first([r"취득\s*후\s*사채의\s*권면[^|]*\|\s*([\d,]+|-)"], text)
    price = _first([r"보고일\s*현재\s*전환가액[^|]*\|\s*([\d,]+)", r"주당\s*신주인수권\s*행사가액[^|]*\|\s*([\d,]+)"], text)
    return {
        "회차": int(tm) if tm else None,
        "취득 권면": _num(amt),
        "결정일": str(_date(day)) if _date(day) else None,
        "처리계획": plan,
        # '소각'만 적혀 있으면 소각 예정. '소각 또는 재매각', '추후 결정'이면 회사가 들고 있다가 다시 팔 수 있음
        "소각": "소각" in plan and not re.search(r"매각|또는|미정|추후|검토", plan),
        "취득후 잔액": 0 if after == "-" else _num(after),
        "보고일 전환가액": _num(price),
    }


def parse_cb_resale(text, title=""):
    """자기전환사채 매도결정 원문 → {회차, 매도 권면, 결정일, 대금 수령일, 보고일 전환가액}"""
    tm = _first([r"사채의\s*종류\s*\|\s*회차\s*\|\s*(\d+)"], text) or _first([r"제\s*(\d+)\s*회"], title)
    amt = _first([r"매도\s*대상\s*사채의\s*권면[^|]*\|\s*([\d,]+)"], text)
    day = _first([r"매도\s*결정일\s*\|\s*([\d.\-]+)"], text)
    pay = _first([r"매도대금\s*수령[^|]*\|\s*([\d.\-]+)"], text)
    price = _first([r"보고일\s*현재\s*전환가액[^|]*\|\s*([\d,]+)"], text)
    return {
        "회차": int(tm) if tm else None,
        "매도 권면": _num(amt),
        "결정일": str(_date(day)) if _date(day) else None,
        "대금 수령일": str(_date(pay)) if _date(pay) else None,
        "보고일 전환가액": _num(price),
    }


def cb_balance(issue_face, issue_price, issue_day, snapshot, trades):
    """회차 하나의 현재 잔액 계산(순수 함수).
    snapshot: 가장 최근 잔액 공시 {날짜(date), 잔액, 전환가} 또는 None(발행 공시 값 사용)
    trades: [{날짜(date), 구분('취득'|'매도'), 권면, 소각(bool), 보고일 전환가액}]
    공시의 '미전환 잔액'에는 회사가 사들여 들고 있는(소각 안 한) 사채도 들어 있다는 점을 반영:
    - 소각하려고 산 것: 잔액 공시보다 늦게(또는 30일 안쪽) 샀으면 아직 잔액에 들어 있다고 보고 뺌
    - 소각 안 하고 들고 있는 것: '회사 보유분'으로 따로 셈(다시 팔면 시장에 나옴)
    - 매도(재매각): 회사 보유분에서 빼서 외부 보유로 돌림"""
    snap_day = snapshot["날짜"] if snapshot else issue_day
    left = snapshot["잔액"] if snapshot else issue_face
    price = snapshot["전환가"] if snapshot else issue_price
    price_day = snap_day
    held, retire = 0, 0
    for t in sorted(trades, key=lambda x: x["날짜"] or date.min):
        amt = t.get("권면") or 0
        if t["구분"] == "취득":
            if t.get("소각"):
                if not snap_day or not t["날짜"] or t["날짜"] >= snap_day - timedelta(days=30):
                    retire += amt
            else:
                held += amt
        elif t["구분"] == "매도":
            held = max(0, held - amt)
        if (t.get("보고일 전환가액") and t["보고일 전환가액"] != price and t["날짜"]
                and (not price_day or t["날짜"] > price_day)):
            price, price_day = t["보고일 전환가액"], t["날짜"]
    left = max(0, (left or 0) - retire)
    held = min(held, left)
    return {"잔액": left, "회사 보유": held, "외부 보유": left - held, "전환가": price,
            "전환가 기준일": price_day, "소각 예정 차감": retire}


def parse_rights_issue(text):
    """유상증자결정 주요사항보고서(정정 포함) 원문에서 본문 값 추출. 정정표가 아니라 본문 값(마지막 일치)을 씀"""
    def last(pattern):
        ms = re.findall(pattern, text)
        return ms[-1].strip() if ms else None

    out = {
        "최초제출일": last(r"최초\s*제출일\s*:?\s*\|?\s*(\d{4}\s*[.\-년]\s*\d{1,2}\s*[.\-월]\s*\d{1,2})"),
        "신주수": _num(last(r"1\. 신주의 종류와 수\s*\|\s*보통주식\s*\(주\)\s*\|\s*([\d,]+)")),
        "발행가액": _num(last(r"6\. 신주 발행가액\s*\|\s*보통주식\s*\(원\)\s*\|\s*([\d,]+)")),
        "기준주가": _num(last(r"7\. 기준주가\s*\|\s*보통주식\s*\(원\)\s*\|\s*([\d,]+)")),
        "증자방식": last(r"5\. 증자방식\s*\|\s*([^|\n]+)"),
        "납입일": last(r"9\. 납입일\s*\|\s*(\d{4}[.\-]\d{2}[.\-]\d{2})"),
        "이사회결의일": last(r"15\. 이사회결의일\(결정일\)\s*\|\s*(\d{4}[.\-]\d{2}[.\-]\d{2})"),
        "배정대상자": last(r"배정주식수\s*\(주\)\s*\|\s*비\s*고\s*\|\s*([^|]+?)\s*\|"),
    }
    return out


_VAL = re.compile(r"^(-|[\d,]+(\.\d+)?)?$")
_ID = re.compile(r"^([\d*]{3}-[\d*]{2}-[\d*]{5}|[\d*]{6}(-[\d*]{1,7})?|\d{4}[.\-]\d{2}[.\-]\d{2}|[\d*]{8,13})$")


def parse_officer_report(text):
    """임원ㆍ주요주주 특정증권등 소유상황보고서 → {이름, 주권, 전환사채권, 합계, 기준일}"""
    name = re.search(r"보고자\s*:\s*\|?\s*([^|\n]+)", text)
    base = re.search(r"보고서작성기준일\s*:\s*\|?\s*(\d{4}\s*년\s*\d{1,2}\s*월\s*\d{1,2}\s*일|\d{4}[.\-]\d{2}[.\-]\d{2})", text)
    tokens = [t.strip() for t in text.split("|")]
    i = next((k for k, t in enumerate(tokens) if "종류별 소유내역" in t), None)
    if i is None:
        return []
    j = next((k for k in range(i, len(tokens)) if tokens[k].startswith("비율(%)")), None)
    if j is None:
        return []
    vals = []
    for t in tokens[j + 1:]:
        if not _VAL.match(t):
            break
        vals.append(t)
    if len(vals) < 9:
        return []
    return [{"이름": name.group(1).strip() if name else None, "주권": _num(vals[0]) or 0,
             "전환사채권": _num(vals[2]) or 0, "합계": _num(vals[8]) or 0,
             "기준일": str(_date(base.group(1))) if base else None}]


def parse_bulk_report(text):
    """주식등의 대량보유상황보고서 → 보고자·특별관계자별 [{이름, 주권, 전환사채권, 합계, 기준일}]"""
    base = re.findall(r"보고서작성기준일\s*:\s*\|?\s*(\d{4}\s*년\s*\d{1,2}\s*월\s*\d{1,2}\s*일|\d{4}[.\-]\d{2}[.\-]\d{2})", text)
    tokens = [t.strip() for t in text.split("|")]
    starts = [k for k, t in enumerate(tokens) if "종류별 보유내역" in t]
    if not starts:
        return []
    out, k = [], starts[-1]
    while k < len(tokens) - 12:
        if tokens[k] == "A":
            break
        nm, idt, vals = tokens[k], tokens[k + 1], tokens[k + 2:k + 13]
        if (nm and not _VAL.match(nm) and nm not in ("보고자", "특별관계자") and _ID.match(idt)
                and all(_VAL.match(v) for v in vals)):
            out.append({"이름": nm, "주권": _num(vals[0]) or 0, "전환사채권": _num(vals[4]) or 0,
                        "합계": _num(vals[9]) or 0, "기준일": str(_date(base[-1])) if base else None})
            k += 13
            continue
        k += 1
    return out


def holder_key(name):
    """'(주)디모아', '주식회사 디모아', '디모아(주)' → '디모아'"""
    return re.sub(r"\(주\)|㈜|주식회사|\s", "", name or "")


def match_series(cb_shares, rows):
    """보고서의 전환사채권 주식 수가 어느 회차·어느 전환가에서 나온 값인지 추정 → (회차, 액면, 당시 전환가) 또는 None"""
    for r in rows:
        for face in {r.get("발행액(원)"), r.get("미전환 잔액(원)")}:
            for p in r.get("전환가 이력(원)", []):
                if face and p and face // p == cb_shares:
                    return r["회차"], face, p
    return None


def payment_deadline(first_payment):
    """최초 공시 납입일 기준 '6개월 이상 연기' 판단일 계산(공휴일은 반영 안 함)"""
    six = _add_months(first_payment, 6)
    last_under = six - timedelta(days=1)
    safe = last_under
    while safe.weekday() >= 5:
        safe -= timedelta(days=1)
    ext = last_under
    if last_under.weekday() >= 5:
        while ext.weekday() >= 5:
            ext += timedelta(days=1)
    return {
        "최초 납입일": _fmt(first_payment),
        "6개월 되는 날": _fmt(six),
        "확실히 안전한 마지막 영업일": _fmt(safe),
        "주말 예외 각주를 적용하면": _fmt(ext) if ext != last_under else "해당 없음(6개월 직전일이 평일)",
    }


# ================================================================ 1. CB 현황

# 코스피는 CB·BW·교환사채가 한 제목을 씀: '전환가액ㆍ신주인수권행사가액ㆍ교환가액의조정(안내공시)', '전환청구권ㆍ신주인수권ㆍ교환청구권행사'
_CB_KEYS = ["전환가액의조정", "전환청구권행사", "교환가액의조정", "교환청구권행사", "만기전사채취득", "만기전취득", "자기전환사채", "사채원리금"]
_BW_KEYS = ["신주인수권행사", "신주인수권ㆍ", "신주인수권부사채"]


# 주식병합·분할: 주식 수와 전환가가 같은 배율로 바뀌는데, 회사가 전환가 조정 공시를 따로 내지 않는 일이 많다
_SPLIT_KEYS = ["주식병합결정", "주식분할결정", "주식의 병합", "변경상장"]


def parse_split(text):
    """주식병합·분할 결정 공시 원문 → {배율, 효력일, 전, 후}. 배율 5는 5주가 1주가 되고 1주 값이 5배가 된다는 뜻. 못 읽으면 None"""
    body = text[text.rfind("1주당 가액"):] if "1주당 가액" in text else ""  # 정정 공시는 앞에 정정전·후 표가 또 있다
    par = re.search(r"1주당 가액[^|]*\|\s*([\d,.]+)\s*\|\s*([\d,.]+)", body)
    cnt = re.search(r"보통주식[^|]*\|\s*([\d,]+)\s*\|\s*([\d,]+)", body)
    day = re.search(r"효력발생일[^|]*\|\s*([\d.\-]+)", body)
    before, after = (_num(cnt.group(1)), _num(cnt.group(2))) if cnt else (None, None)
    day = _date(day.group(1)) if day else None
    if not (par and before and after and day):
        return None
    p0, p1 = (float(x.replace(",", "")) for x in par.groups())
    if not p0 or not p1 or p0 == p1 or abs(before / after / (p1 / p0) - 1) > 0.02:
        return None
    return {"배율": p1 / p0, "효력일": day, "전": before, "후": after}


def _splits(docs, since):
    """공시 목록(최신순)에서 since 뒤에 실제로 이뤄진 주식병합·분할. (목록, 읽지 못한 공시 날짜) — 효력일 순서.
    주주총회에서 부결될 수도 있어 거래소의 거래정지·변경상장 공시가 있을 때만 이뤄진 것으로 본다."""
    today, marks = date.today(), []
    for d in docs:
        if ("병합" in d["제목"] or "변경상장" in d["제목"]) and "결정" not in d["제목"]:
            marks.append(_date(d["날짜"]))
    out, bad, off = [], None, None
    for d in docs:
        t, day = d["제목"].replace(" ", ""), _date(d["날짜"])
        if "주식병합결정" not in t and "주식분할결정" not in t:
            continue
        if "철회" in t:
            off = day
            continue
        if day < since - timedelta(days=200):
            break
        if off and (off - day).days <= 180:
            continue  # 뒤에 철회한 결정
        s = parse_split(_safe_doc(d["rcept_no"]))
        if s is None:
            if (today - day).days >= 30:
                bad = bad or d["날짜"]
            continue
        if any(abs((x["효력일"] - s["효력일"]).days) <= 120 for x in out) or s["효력일"] > today or s["효력일"] <= since:
            continue  # 같은 건의 정정 전 공시, 아직 효력이 없거나 이미 반영된 것
        if any(m and -45 <= (m - s["효력일"]).days <= 90 for m in marks):
            out.append(s)
        elif (today - s["효력일"]).days > 5:
            bad = bad or d["날짜"]
    return sorted(out, key=lambda s: s["효력일"]), bad


def _after_splits(price, day, splits, before=None):
    """day에 정해진 전환가·행사가를 그 뒤의 주식병합·분할에 맞춘 값과 설명. before는 그 공시의 조정 전 가격."""
    note = ""
    for s in splits:
        k = s["배율"]
        if not price or not day or day >= s["효력일"]:
            continue
        if before and (s["효력일"] - day).days <= 60 and abs(math.log(price / before / k)) < abs(math.log(price / before)):
            continue  # 병합에 맞춘 가격을 효력일보다 조금 먼저 공시한 것
        price = math.ceil(price * k - 1e-6)
        note += f", {s['효력일']} 주식{'병합' if k > 1 else '분할'}({max(k, 1 / k):g}{'주를 1주로' if k > 1 else '배로 나눔'})에 맞춰 계산"
    return price, note


def _shares_after_splits(shares, src, splits):
    """정기보고서의 주식 수가 주식병합·분할 전의 것이면 지금 주식 수로 바꾼다."""
    m = re.match(r"(\d{4})년 (.+)", src or "")
    q = next((k for k, v in REPORTS.items() if m and v[1] == m.group(2)), None)
    if not shares or not q:
        return shares, src
    end = _add_months(date(int(m.group(1)), 1, 1), 3 * q)
    for s in splits:
        if s["효력일"] > end - timedelta(days=120) and abs(math.log(shares / s["전"])) < abs(math.log(shares / s["후"])):
            shares, src = round(shares / s["배율"]), src + f", {s['효력일']} 주식{'병합' if s['배율'] > 1 else '분할'} 반영"
    return shares, src


PAY_DAYS = 7  # 납입예정일이 지나고 이만큼 연기(정정) 공시가 없으면 납입된 것으로 본다


def pay_wait(row, today=None):
    """돈이 아직 안 들어온 회차면 '납입예정'(예정일이 오늘이거나 아직) 또는 '납입 확인 전'(예정일이 막 지남), 아니면 None.
    전환가 조정·전환청구 같은 잔액 공시가 나왔으면 예정일 바로 뒤라도 납입된 것. 화면의 site/cbvalue.js pay와 같은 규칙이다."""
    day, today = _date(row.get("납입일")), today or date.today()
    if not day:
        return None
    if day >= today:
        return "납입예정"
    fresh = (today - day).days <= PAY_DAYS and str(row.get("잔액 기준") or "").startswith("발행 결정 공시")
    return "납입 확인 전" if fresh else None


def _cb_kind(title):
    """CB 잔액에 영향을 주는 공시 종류. 해당 없으면 None"""
    if "철회" in title:
        return None
    if re.search(r"전환가액(ㆍ.+)?의조정", title):
        return "adjust"
    if re.search(r"전환청구권(ㆍ.+)?행사", title):
        return "convert"
    if "전환사채" in title and "매도" in title and "자기" in title:
        return "sell"
    if "전환사채" in title and ("만기전사채취득" in title or "만기전취득" in title):
        return "buy"
    return None


def _bw_kind(title):
    """신주인수권 잔액·행사가에 영향을 주는 공시 종류. 해당 없으면 None"""
    if "철회" in title:
        return None
    if re.search(r"신주인수권행사가액(ㆍ.+)?의조정", title):
        return "adjust"
    if re.search(r"신주인수권(ㆍ.+)?행사(\s|\(|$)", title):
        return "exercise"
    if "신주인수권부사채" in title and ("만기전사채취득" in title or "만기전취득" in title):
        return "buy"
    return None


def _safe_doc(rcept_no):
    """공시 원문. 한 번 더 시도해도 못 읽으면 틀린 잔액을 내지 않도록 오류를 냄"""
    for attempt in (1, 2):
        try:
            return _doc_text(rcept_no)
        except DartError:
            raise
        except Exception as ex:
            if attempt == 2:
                raise RuntimeError(f"공시 원문({rcept_no})을 읽지 못해 CB 잔액을 확정할 수 없습니다. "
                                   f"잠시 뒤 다시 시도하세요. ({type(ex).__name__})") from ex


def _cb_issues(corp, path="cvbdIsDecsn.json"):
    """회차별 최신 발행 결정 공시 {회차: row}. CB는 cvbdIsDecsn, BW는 bdwtIsDecsn"""
    end = date.today()
    issues = {}
    for back in (0, 1825):  # 최근 5년 + 그 전 5년
        e = end - timedelta(days=back)
        s = e - timedelta(days=1825)
        data = _dart(path, corp_code=corp, bgn_de=s.strftime("%Y%m%d"), end_de=e.strftime("%Y%m%d"))
        for r in (data or {}).get("list", []):
            tm = _num(r.get("bd_tm"))
            if tm is None:
                continue
            if tm not in issues or r.get("rcept_no", "") > issues[tm].get("rcept_no", ""):
                issues[tm] = r
    return issues


def _cb_report(corp, with_history=False):
    """만기 남은 CB 회차별 현황. 발행 공시에서 시작해 전환가액 조정·전환청구(잔액 공시),
    자기전환사채 취득(매입)·매도(재매각)를 반영. with_history=True면 최근 400일 전환가 이력(원)도 담음"""
    today = date.today()
    issues = {tm: r for tm, r in _cb_issues(corp).items()
              if not (_date(r.get("bd_mtd")) and _date(r.get("bd_mtd")) < today)}
    if not issues:
        return {"rows": [], "retired": [], "events": [], "splits": []}
    first = min((_date(r.get("rcept_no", "")[:8]) or today) for r in issues.values())
    days = min(max(365, (today - first).days + 31), 3650)
    docs = _list_disclosures(corp, days, _CB_KEYS + _SPLIT_KEYS, max_pages=10)  # 최신순
    splits, split_bad = _splits(docs, first)

    # 1) 잔액 공시(전환가액 조정·전환청구): 최신부터 읽어 회차별 가장 최근 값을 잡음
    snaps, hist, opened = {}, {tm: set() for tm in issues}, 0
    hist_from = today - timedelta(days=400)
    for d in docs:
        kind = _cb_kind(d["제목"])
        if kind not in ("adjust", "convert"):
            continue
        day = _date(d["날짜"])
        need_snap = any(tm not in snaps for tm in issues)
        in_hist = bool(with_history and day and day >= hist_from)
        if (not need_snap and not in_hist) or opened >= 40:
            break  # 최신순이라 여기서 멈춰도 됨
        if kind == "convert" and not need_snap:
            continue
        need_hist = in_hist and kind == "adjust"
        m = re.search(r"제\s*(\d+)\s*회", d["제목"])
        if m and int(m.group(1)) not in issues:
            continue  # 제목에 회차가 있고 그 회차가 이미 만기 지났으면 건너뜀
        if m and int(m.group(1)) in snaps and not need_hist:
            continue
        text = _safe_doc(d["rcept_no"])
        opened += 1
        if kind == "adjust":
            for a in parse_cb_adjustments(text):
                tm = a["회차"]
                if tm not in issues:
                    continue
                if day and day >= hist_from:
                    hist[tm].update({a.get("조정전 전환가액"), a.get("조정후 전환가액")})
                if tm not in snaps and a.get("미전환 권면총액") is not None:
                    snaps[tm] = {"날짜": day, "잔액": a["미전환 권면총액"], "전환가": a["조정후 전환가액"], "전": a.get("조정전 전환가액"),
                                 "기준": f"{d['날짜']} 전환가액 조정 공시", "적용일": a.get("적용일"), "rcept_no": d["rcept_no"]}
        else:
            c = parse_cb_conversion(text)
            for b in c["잔액"]:
                tm = b["회차"]
                if tm in issues and tm not in snaps:
                    snaps[tm] = {"날짜": day, "잔액": b["미전환 잔액"], "전환가": b["전환가액"],
                                 "기준": f"{d['날짜']} 전환청구권행사 공시의 잔액표", "적용일": None, "rcept_no": d["rcept_no"]}

    # 2) 회사의 CB 매입(취득)·재매각(매도): 전부 읽음. 같은 건의 정정·거래소 공시는 하나로
    trades = {tm: [] for tm in issues}
    seen = []
    for d in docs:
        kind = _cb_kind(d["제목"])
        if kind not in ("buy", "sell"):
            continue
        m = re.search(r"제\s*(\d+)\s*회", d["제목"])
        if m and int(m.group(1)) not in issues:
            continue
        text = _safe_doc(d["rcept_no"])
        p = parse_cb_buyback(text, d["제목"]) if kind == "buy" else parse_cb_resale(text, d["제목"])
        tm, amt = p.get("회차"), p.get("취득 권면") if kind == "buy" else p.get("매도 권면")
        if tm not in issues or not amt:
            continue
        day = _date(d["날짜"])
        dup = next((s for s in seen if s[0] == kind and s[1] == tm and s[2] == amt
                    and day and s[3] and abs((s[3] - day).days) <= 31), None)
        if dup:  # 최신순이라 먼저 본 것(정정본·주요사항보고서 쪽)이 남음. 소각 여부는 아는 쪽을 씀
            if kind == "buy" and p.get("소각") and not dup[4].get("소각"):
                dup[4].update({"소각": True, "처리계획": p["처리계획"]})
            continue
        ev = {"날짜": day, "구분": "취득" if kind == "buy" else "매도", "권면": amt,
              "소각": bool(p.get("소각")), "보고일 전환가액": p.get("보고일 전환가액"),
              "처리계획": p.get("처리계획"), "대금 수령일": p.get("대금 수령일"),
              "결정일": p.get("결정일"), "rcept_no": d["rcept_no"]}
        seen.append((kind, tm, amt, day, ev))
        trades[tm].append(ev)

    rows, retired = [], []
    for tm in sorted(issues):
        r = issues[tm]
        maturity = _date(r.get("bd_mtd"))
        face0, price0 = _num(r.get("bd_fta")), _num(r.get("cv_prc"))
        snap = snaps.get(tm)
        bal = cb_balance(face0, price0, _date(r.get("rcept_no", "")[:8]), snap, trades[tm])
        log = [{"날짜": str(t["날짜"]), "구분": "회사 매입" if t["구분"] == "취득" else "회사 재매각(매도)",
                "권면(원)": t["권면"],
                "처리": ("소각 예정" if t["소각"] else (t["처리계획"] or "회사 보유")) if t["구분"] == "취득"
                else ("재매각 결정" + (f", 대금 수령 예정 {t['대금 수령일']}" if t["대금 수령일"] else "")),
                "rcept_no": t["rcept_no"]}
               for t in sorted(trades[tm], key=lambda x: x["날짜"] or date.min)]
        if not bal["잔액"]:
            retired.append({"회차": tm, "발행액(원)": face0, "사유": "회사가 전액 사들여 소각(예정)했거나 전부 전환됨",
                            "잔액 기준": snap["기준"] if snap else "발행 결정 공시", "매입·매도 이력": log})
            continue
        price = bal["전환가"]
        if snap and bal["전환가 기준일"] == snap["날짜"]:
            price_src, price_day = snap["기준"], snap.get("적용일") or str(snap["날짜"])
        elif snap or bal["전환가 기준일"] != _date(r.get("rcept_no", "")[:8]):
            price_src, price_day = "회사 CB 매입·매도 공시의 '보고일 현재 전환가액'", str(bal["전환가 기준일"])
        else:
            price_src, price_day = "발행 결정 공시(이후 조정 공시를 찾지 못함)", None
        said = price  # 공시에 적힌 전환가
        by_snap = bool(snap) and bal["전환가 기준일"] == snap["날짜"]
        set_day = (_date(snap.get("적용일")) if by_snap else None) or bal["전환가 기준일"]
        price, note = _after_splits(price, set_day, splits, snap.get("전") if by_snap else None)
        floor, _ = _after_splits(_num(r.get("act_mktprcfl_cvprc_lwtrsprc")), _date(r.get("rcept_no", "")[:8]), splits)
        b, e2 = _date(r.get("cvrqpd_bgd")), _date(r.get("cvrqpd_edd"))
        row = {
            "회차": tm,
            "미전환 잔액(원)": bal["잔액"],
            "현재 전환가(원)": price,
            "전환 가능 주식 수": bal["잔액"] // price if price else None,
            "회사 보유분(원)": bal["회사 보유"],
            "외부 보유 잔액(원)": bal["외부 보유"],
            "외부 보유분 전환 가능 주식 수": bal["외부 보유"] // price if price else None,
            "발행액(원)": face0,
            "전환청구기간": f"{b} ~ {e2}" if b and e2 else None,
            "지금 전환 가능": bool(b and e2 and b <= today <= e2),
            "만기": str(maturity) if maturity else r.get("bd_mtd"),
            "납입일": str(_date(r.get("pymd"))) if _date(r.get("pymd")) else None,
            "표면/만기 이자율(%)": f"{r.get('bd_intr_ex')} / {r.get('bd_intr_sf')}",
            "리픽싱 하한(원)": floor,
            "잔액 기준": (snap["기준"] if snap else "발행 결정 공시(이후 잔액 공시를 찾지 못함)")
                       + (f", 소각 예정 매입분 {bal['소각 예정 차감']:,}원 뺌" if bal["소각 예정 차감"] else ""),
            "전환가 기준": price_src + note,
            "전환가 적용일": price_day,
        }
        if split_bad:
            row["주의"] = f"{split_bad} 주식병합·분할 공시가 반영됐는지 확인하지 못해 전환가가 실제와 다를 수 있습니다."
        if log:
            row["매입·매도 이력"] = log
        if with_history:
            h = hist[tm] | {price, said, price0}
            row["전환가 이력(원)"] = sorted(x for x in h if x)
        rows.append(row)

    cut = (today - timedelta(days=365)).strftime("%Y%m%d")
    events = [{k: d[k] for k in ("날짜", "제목", "rcept_no", "제출인")} for d in docs
              if d["날짜"] >= cut and (_cb_kind(d["제목"]) in ("convert", "buy", "sell") or "사채원리금" in d["제목"])]
    return {"rows": rows, "retired": retired, "events": events, "splits": splits}


def _cb_status(corp, with_history=False):
    """(회차별 현황 rows, 최근 1년 관련 공시 events) — 다른 도구들이 쓰는 형태"""
    rep = _cb_report(corp, with_history)
    return rep["rows"], rep["events"]


@mcp.tool()
def get_cb_status(company: str) -> dict:
    """만기가 남은 전환사채(CB)를 회차별로 정리합니다: 미전환 잔액, 현재 전환가, 전환 가능 주식 수,
    회사가 사들여 들고 있는 분(재매각 가능)과 외부 보유 잔액, 전환청구기간과 지금 전환 가능 여부, 만기, 이자율, 리픽싱 하한.
    전환가액 조정·전환청구·회사의 CB 매입(소각)·재매각 공시를 반영합니다. 최근 1년 관련 공시도 함께 보여줍니다."""
    name, corp, _ = _find(company)
    if not corp:
        return _not_found(company)
    rep = _cb_report(corp)
    rows = rep["rows"]
    if not rows:
        out = {"회사": name, "info": "남은 잔액이 있는 만기 전 전환사채를 찾지 못했습니다(최근 10년 발행 공시 기준)."}
        if rep["retired"]:
            out["잔액이 남지 않은 회차"] = rep["retired"]
        return out
    out = {
        "회사": name,
        "회차별": rows,
        "합계": {
            "미전환 잔액(원)": sum(r["미전환 잔액(원)"] or 0 for r in rows),
            "전환 가능 주식 수": sum(r["전환 가능 주식 수"] or 0 for r in rows),
            "회사 보유분(원)": sum(r["회사 보유분(원)"] or 0 for r in rows),
            "외부 보유 잔액(원)": sum(r["외부 보유 잔액(원)"] or 0 for r in rows),
            "외부 보유분 전환 가능 주식 수": sum(r["외부 보유분 전환 가능 주식 수"] or 0 for r in rows),
        },
    }
    if rep["retired"]:
        out["잔액이 남지 않은 회차"] = rep["retired"]
    out["최근 1년 전환청구·매입·매도 관련 공시"] = rep["events"][:15]
    out["참고"] = (
        "잔액은 가장 최근 잔액 공시(전환청구권행사의 잔액표 또는 전환가액 조정 공시의 미전환 권면총액)에서 시작해, "
        "그 뒤 회사가 소각하려고 사들인 분을 뺀 값입니다. 회사가 사들였지만 소각하지 않고 들고 있는 분은 '회사 보유분'으로 따로 보여주며 "
        "미전환 잔액에 포함됩니다(나중에 재매각되면 시장에 나옵니다). 소각 예정 매입분이 실제로 소각됐는지는 공시로 확인되지 않아 "
        "결정 공시 기준으로 셉니다. 전환 가능 주식 수 = 잔액 ÷ 현재 전환가(소수점 버림)이라 공시 숫자와 1주 차이 날 수 있습니다.")
    return out


def _bw_report(corp):
    """행사 기간이 남은 신주인수권부사채(BW)의 회차별 현황. 발행 공시에서 시작해 가장 최근 잔액 공시(행사가 조정·신주인수권 행사·
    만기 전 취득)의 값으로 바꿈. 읽지 못한 공시가 있으면 옛 값을 쓰지 않고 행사가를 비워 둠"""
    today = date.today()
    issues = {tm: r for tm, r in _cb_issues(corp, "bdwtIsDecsn.json").items()
              if (_date(r.get("expd_edd")) or _date(r.get("bd_mtd")) or today) >= today}
    if not issues:
        return []
    first = min((_date(r.get("rcept_no", "")[:8]) or today) for r in issues.values())
    docs = _list_disclosures(corp, min(max(365, (today - first).days + 31), 3650), _BW_KEYS + _SPLIT_KEYS, max_pages=10)
    splits, split_bad = _splits(docs, first)
    snaps, broken = {}, {}
    for n, d in enumerate(x for x in docs if _bw_kind(x["제목"])):  # 최신순
        if n >= 40 or all(tm in snaps or tm in broken for tm in issues):
            break
        kind, day = _bw_kind(d["제목"]), _date(d["날짜"])
        text = _safe_doc(d["rcept_no"])
        if "신주인수권부사채" not in text and "신주인수권증권" not in text:
            continue
        if kind == "adjust":
            rows = [{"회차": r["회차"], "잔액": r["잔액"], "행사가": r["조정후"], "적용일": r["적용일"], "전": r["조정전"]} for r in parse_bw_adjustments(text)]
            other = "미행사증권의 권면" in text and not re.search(r"증권의 종류\s*\|[^|]*신주인수권부사채", text)
        elif kind == "exercise":
            rows = parse_bw_exercise(text)
            other = "전환사채 잔액" in text or "교환사채 잔액" in text
        else:
            p = parse_cb_buyback(text, d["제목"])
            div = str((issues.get(p["회차"]) or {}).get("bdwt_div_atn") or "")
            if p["회차"] not in issues or div.strip() == "분리":
                continue  # 분리형은 사채만 갚고 신주인수권은 그대로 남음
            rows = [{"회차": p["회차"], "잔액": p["취득후 잔액"], "행사가": p["보고일 전환가액"]}]
            other = False
        if not rows and not other:  # 신주인수권 공시가 맞는데 표를 못 읽음
            for tm in issues:
                if tm not in snaps:
                    broken.setdefault(tm, d)
        what = {"adjust": "행사가액 조정 공시", "exercise": "신주인수권행사 공시의 잔액표", "buy": "만기 전 사채취득 공시"}[kind]
        for r in rows:
            tm = r["회차"]
            if tm in issues and tm not in snaps and tm not in broken:
                if r["잔액"] is None or not r["행사가"]:
                    broken[tm] = d
                else:
                    snaps[tm] = {**r, "기준": f"{d['날짜']} {what}", "날짜": day, "rcept_no": d["rcept_no"]}
    out = []
    for tm in sorted(issues):
        r, s, bad = issues[tm], snaps.get(tm), broken.get(tm)
        left = None if bad else s["잔액"] if s else _num(r.get("bd_fta"))
        price = None if bad else s["행사가"] if s else _num(r.get("ex_prc"))
        if left == 0:
            continue
        src = (f"{bad['날짜']} 공시를 읽지 못해 지금 값을 알 수 없음" if bad else s["기준"] if s
               else "발행 결정 공시(이후 조정·행사 공시를 찾지 못함)")
        issued = _date(r.get("rcept_no", "")[:8])
        price, note = _after_splits(price, _date((s or {}).get("적용일")) or (s or {}).get("날짜") or issued, splits, (s or {}).get("전"))
        floor, _ = _after_splits(_num(r.get("act_mktprcfl_cvprc_lwtrsprc")), issued, splits)
        if split_bad:
            note += f". {split_bad} 주식병합·분할 공시가 반영됐는지 확인하지 못해 행사가가 실제와 다를 수 있음"
        b, e = _date(r.get("expd_bgd")), _date(r.get("expd_edd"))
        out.append({
            "회차": tm,
            "종류": re.sub(r"\s+", " ", r.get("bd_knd") or "").strip() or None,
            "분리 여부": r.get("bdwt_div_atn"),
            "미행사 잔액(원)": left,
            "현재 행사가(원)": price,
            "행사 가능 주식 수": left // price if left and price else None,
            "발행액(원)": _num(r.get("bd_fta")),
            "행사 기간": f"{b} ~ {e}" if b and e else None,
            "지금 행사 가능": bool(b and e and b <= today <= e),
            "만기": str(_date(r.get("bd_mtd"))) if _date(r.get("bd_mtd")) else r.get("bd_mtd"),
            "납입일": str(_date(r.get("pymd"))) if _date(r.get("pymd")) else None,
            "표면/만기 이자율(%)": f"{r.get('bd_intr_ex')} / {r.get('bd_intr_sf')}",
            "리픽싱 하한(원)": floor,
            "기준": src + note,
            "행사가 적용일": (s or {}).get("적용일"),
            "rcept_no": (bad or s or {}).get("rcept_no") or r.get("rcept_no"),
        })
    return out


@mcp.tool()
def get_bw_status(company: str) -> dict:
    """행사 기간이 남은 신주인수권부사채(BW)의 신주인수권을 회차별로 정리합니다: 미행사 잔액, 현재 행사가, 행사 가능 주식 수,
    행사 기간, 분리형 여부, 리픽싱 하한. 행사가액 조정·신주인수권 행사·만기 전 취득 공시를 반영합니다.
    유상증자 때 주주에게 주는 신주인수권증서는 다루지 않습니다."""
    name, corp, _ = _find(company)
    if not corp:
        return _not_found(company)
    rows = _bw_report(corp)
    if not rows:
        return {"회사": name, "info": "행사 기간이 남은 신주인수권부사채(BW)를 찾지 못했습니다(최근 10년 발행 공시 기준)."}
    return {
        "회사": name,
        "회차별": rows,
        "참고": ("잔액과 행사가는 가장 최근의 행사가액 조정·신주인수권 행사·만기 전 취득 공시 값입니다. "
               "비분리형은 사채를 갚으면 신주인수권도 없어지고, 분리형은 사채를 갚아도 신주인수권이 남습니다."),
    }


# ================================================================ 2. 유상증자 이력과 납입 기한


@mcp.tool()
def get_rights_issue_timeline(company: str, days: int = 400) -> dict:
    """최근 N일(기본 400일) 유상증자 결정 공시와 정정 공시를 모두 읽어 건별로 이력을 정리합니다:
    납입일·발행가·이사회결의일·배정대상자가 언제 어떻게 바뀌었는지, 최초 납입일 기준 6개월(공시변경 벌점 기준) 마감일."""
    name, corp, _ = _find(company)
    if not corp:
        return _not_found(company)
    docs = _list_disclosures(corp, max(30, min(days, 1500)), "유상증자결정")
    docs = [d for d in docs if "철회" not in d["제목"]][:15]
    if not docs:
        return {"회사": name, "info": f"최근 {days}일 동안 유상증자 결정 공시가 없습니다."}
    groups = {}
    for d in reversed(docs):  # 오래된 것부터
        try:
            p = parse_rights_issue(_doc_text(d["rcept_no"]))
        except DartError:
            raise
        except Exception as ex:
            p = {"오류": str(ex)}
        first = _date(p.get("최초제출일"))
        if not first:  # 최초제출일을 못 읽으면 결의일·대상자가 같은 기존 건에 합침
            first = next((k for k, its in groups.items()
                          if p.get("이사회결의일") and its[-1].get("이사회결의일") == p.get("이사회결의일")
                          and its[-1].get("배정대상자") == p.get("배정대상자")), None) or _date(d["날짜"])
        groups.setdefault(first, []).append({"제출일": d["날짜"], "제목": d["제목"], "rcept_no": d["rcept_no"], **p})

    result = []
    for first, items in sorted(groups.items(), key=lambda kv: kv[0] or date.min, reverse=True):
        def changes(key):
            vals = []
            for it in items:
                v = it.get(key)
                if v and (not vals or vals[-1] != v):
                    vals.append(v)
            return vals
        pay = changes("납입일")
        entry = {
            "최초 공시일": str(first),
            "공시 수": len(items),
            "현재": {k: items[-1].get(k) for k in ("증자방식", "신주수", "발행가액", "기준주가", "납입일", "이사회결의일", "배정대상자")},
            "변경 이력": {
                "납입일": pay,
                "발행가액": changes("발행가액"),
                "이사회결의일": changes("이사회결의일"),
                "배정대상자": changes("배정대상자"),
            },
            "공시 목록": [{k: it[k] for k in ("제출일", "제목", "rcept_no", "오류") if k in it} for it in items],
        }
        if pay and _date(pay[0]):
            entry["납입 기한(공시변경 6개월 기준)"] = payment_deadline(_date(pay[0]))
            cur = _date(pay[-1])
            six = _add_months(_date(pay[0]), 6)
            if cur:
                entry["납입 기한(공시변경 6개월 기준)"]["현재 납입일 판정"] = (
                    "납입일 지남 — 납입 완료 여부는 '증권발행결과' 공시로 확인" if cur < date.today() else
                    "6개월 이상 연기 상태(공시변경 대상 가능)" if cur >= six else
                    f"6개월 미만 (마감까지 {(six - cur).days - 1}일 더 미룰 수 있음)")
        result.append(entry)
    return {
        "회사": name,
        "건별 이력": result,
        "참고": ("코스닥 공시규정상 유상증자 납입기일을 6개월 이상 연기하면 '공시변경'으로 불성실공시 대상이 될 수 있습니다. "
               "기산점은 실무상 최초 공시 납입일로 계산했고, 공휴일은 반영하지 않았습니다. 정확한 판단은 거래소에 확인하세요. "
               "최초 공시가 조회 기간보다 오래됐으면 days를 늘려 다시 조회하세요. " + LEGAL),
    }


# ================================================================ 3. 희석 계산


@mcp.tool()
def calc_dilution(company: str, pending_new_shares: int = 0, issued_shares: int = 0) -> dict:
    """유상증자 예정 신주(pending_new_shares)와 미전환 CB가 전부 주식이 됐을 때 총주식 수, 희석률, 5% 기준 주식 수를 계산합니다.
    아직 돈이 들어오지 않은(납입 전) CB는 빼고 계산하고 따로 적어 줍니다.
    issued_shares를 비우면 최근 정기보고서의 발행주식총수를 씁니다."""
    name, corp, _ = _find(company)
    if not corp:
        return _not_found(company)
    base_src = "직접 입력"
    rep = _cb_report(corp)
    wait = [r for r in rep["rows"] if pay_wait(r)]
    rows = [r for r in rep["rows"] if r not in wait]
    if not issued_shares:
        issued_shares, base_src = _shares_after_splits(*_issued_shares(corp), rep["splits"])
        if not issued_shares:
            return {"error": "발행주식총수를 찾지 못했습니다. issued_shares로 직접 넣어 주세요."}
    cb = sum(r["전환 가능 주식 수"] or 0 for r in rows)
    total = issued_shares + pending_new_shares + cb
    return {
        "회사": name,
        "현재 발행주식": issued_shares,
        "발행주식 기준": base_src,
        "유증 예정 신주": pending_new_shares,
        "CB 전환 주식(회차별)": {f"{r['회차']}회차": r["전환 가능 주식 수"] for r in rows},
        **({"납입 전이라 뺀 CB": {f"{r['회차']}회차": {"전환 가능 주식 수": r["전환 가능 주식 수"], "납입예정일": r["납입일"], "상태": pay_wait(r)} for r in wait}} if wait else {}),
        "합계(완전 희석)": total,
        "현재 대비 배수": round(total / issued_shares, 2),
        "새로 생기는 주식 비중(%)": round((total - issued_shares) / total * 100, 1),
        "완전 희석 기준 5%": math.ceil(total * 0.05),
        "참고": ("CB 전환 주식은 현재 전환가 기준이라 전환가가 내려가면 늘어납니다. "
               "대량보유(5%룰) 보고 비율은 계산 방식이 다르니 calc_cb_buy_limits를 쓰세요."),
    }


# ================================================================ 4. CB 매수 한도


@mcp.tool()
def calc_cb_buy_limits(company: str, my_shares: int = 0, my_cb_shares: int = 0,
                       issued_shares: int = 0, largest_holder_shares: int = 0,
                       incoming_holder_shares: int = 0, exclude_series: str = "") -> dict:
    """미전환 CB를 살 때 두 가지 한도를 계산합니다.
    ① 5% 대량보유 보고 의무가 생기지 않는 최대 CB(전환주식·액면) — 회차별 단독 매수와 회차별 같은 비율 매수
    ② 전부 전환해도 최대주주(특수관계인 합산)가 되지 않는 최대 CB
    my_shares: 이미 가진 주식(특수관계인 포함), my_cb_shares: 이미 가진 CB의 전환주식,
    issued_shares: 비우면 최근 정기보고서 값, largest_holder_shares: 비우면 최대주주+특수관계인 합계,
    incoming_holder_shares: 납입 예정 유증 대상자의 신주(넣으면 '유증 납입 후' 기준도 계산),
    exclude_series: 살 수 없는 회차를 빼고 계산(예: "21" 또는 "21,23"). 누가 가진 회차인지는 get_cb_holders로 확인."""
    name, corp, _ = _find(company)
    if not corp:
        return _not_found(company)
    src = "직접 입력"
    rep = _cb_report(corp)
    if not issued_shares:
        raw, raw_src = _issued_shares(corp)
        issued_shares, src = _shares_after_splits(raw, raw_src, rep["splits"])
        if not issued_shares:
            return {"error": "발행주식총수를 찾지 못했습니다. issued_shares로 직접 넣어 주세요."}
    holder_src, holder_name = "직접 입력", None
    if not largest_holder_shares:
        largest_holder_shares, holder_name, holder_src = _largest_holder_group(corp)
        if largest_holder_shares and src != "직접 입력" and raw != issued_shares and holder_src == raw_src:
            largest_holder_shares, holder_src = round(largest_holder_shares * issued_shares / raw), src  # 병합·분할 전 보고서
    rows = rep["rows"]
    excluded = {int(x) for x in re.findall(r"\d+", exclude_series or "")}
    rows = [r for r in rows if r["전환 가능 주식 수"] and r["회차"] not in excluded]
    if not rows:
        return {"error": "계산할 회차가 없습니다. exclude_series를 확인하세요."}
    total_cb_sh = sum(r["전환 가능 주식 수"] for r in rows)
    total_cb_face = sum(r["미전환 잔액(원)"] for r in rows)

    def by_series(x):
        single = {f"{r['회차']}회차(전환가 {r['현재 전환가(원)']:,}원)": f"{x * r['현재 전환가(원)']:,}원" for r in rows}
        f = min(1.0, x / total_cb_sh) if total_cb_sh else 0
        mix = {f"{r['회차']}회차": f"{int(r['미전환 잔액(원)'] * f):,}원" for r in rows}
        return {"한 회차만 살 때 액면": single,
                "회차별 같은 비율로 살 때": {"잔액 대비 비율(%)": round(f * 100, 2), **mix,
                                       "합계": f"{int(total_cb_face * f):,}원"}}

    def block(n_issued, label):
        x5 = five_pct_limit(n_issued, my_shares, my_cb_shares)
        out = {"기준": label, "발행주식총수": n_issued,
               "① 5% 미만 최대 추가 전환주식": x5,
               "①검산 비율(%)": ratio(my_shares + my_cb_shares + x5, n_issued + my_cb_shares + x5),
               "① 액면 환산": by_series(x5)}
        leader = max(largest_holder_shares or 0, incoming_holder_shares if "후" in label else 0)
        if leader:
            xl = max(0, leader - my_shares - my_cb_shares - 1)
            out["② 최대주주 비교 대상 주식 수"] = leader
            out["② 최대주주가 안 되는 최대 추가 전환주식"] = xl
            out["② 액면 환산"] = by_series(xl) if xl < total_cb_sh else "미전환 CB를 전부 사서 전환해도 최대주주가 되지 않습니다."
        return out

    result = {
        "회사": name,
        "발행주식 기준": src,
        "최대주주 기준": f"{holder_name or ''} 특수관계인 합산 ({holder_src})",
        "미전환 CB": {"계산에 쓴 회차": [r["회차"] for r in rows], "제외한 회차": sorted(excluded) or None,
                    "전환 가능 주식 합계": total_cb_sh, "잔액 합계(원)": total_cb_face},
        "지금 기준": block(issued_shares, "지금(유증 납입 전)"),
    }
    if incoming_holder_shares:
        result["유증 납입 후 기준"] = block(issued_shares + incoming_holder_shares, "유증 납입 후")
    result["주의"] = [
        "5%룰 비율 = (본인 주식 + 본인 CB 전환주식) ÷ (발행주식총수 + 본인 CB 전환주식). 남이 가진 CB와 미납입 유증 신주는 분모에 넣지 않습니다.",
        "전환가가 하향 조정되면 같은 액면이라도 전환주식이 늘어 비율이 올라갑니다. 한도까지 꽉 채우지 말고 여유를 두세요.",
        "특수관계인(가족·지배 법인 등) 보유분은 my_shares·my_cb_shares에 합쳐 넣어야 합니다.",
        "차명·분산 매수로 보고를 피하는 것은 자본시장법 위반입니다.",
        "최대주주 판단은 실제 보유 주식 기준이라 전환하지 않은 CB만으로는 최대주주가 되지 않습니다(②는 전부 전환 가정).",
        "최대주주 지분은 정기보고서 기준이라 이후 변동을 대량보유 공시로 확인하세요. " + LEGAL,
    ]
    return result


# ================================================================ 6. CB 보유자


@mcp.tool()
def get_cb_holders(company: str, days: int = 1095) -> dict:
    """임원·주요주주 소유상황보고서와 5% 대량보유상황보고서 원문을 읽어 CB(전환사채권) 보유자를 찾고,
    보유 수량이 어느 회차에서 나온 것인지 추정합니다. 5% 미만·비임원 보유자는 보고 의무가 없어 나오지 않습니다."""
    name, corp, _ = _find(company)
    if not corp:
        return _not_found(company)
    rows, _ = _cb_status(corp, with_history=True)
    docs = _list_disclosures(corp, max(90, min(days, 1825)), ["소유상황보고서", "대량보유상황보고서"])
    latest = {}
    for d in docs:  # 최신순 → 제출인·보고서 종류별 최신 1건
        kind = "대량보유" if "대량보유" in d["제목"] else "임원·주요주주"
        latest.setdefault((d.get("제출인"), kind), d)
    holders, checked = [], []
    for (filer, kind), d in list(latest.items())[:20]:
        try:
            text = _doc_text(d["rcept_no"])
            parsed = parse_bulk_report(text) if kind == "대량보유" else parse_officer_report(text)
        except DartError:
            raise
        except Exception as ex:
            parsed = []
            checked.append({"제출인": filer, "보고서": kind, "제출일": d["날짜"], "오류": str(ex)})
            continue
        checked.append({"제출인": filer, "보고서": kind, "제출일": d["날짜"]})
        for h in parsed:
            if not h["전환사채권"]:
                continue
            m = match_series(h["전환사채권"], rows)
            item = {"보유자": h["이름"], "보고서": kind, "제출일": d["날짜"], "보고서 기준일": h["기준일"],
                    "보통주": h["주권"], "CB 전환주식(보고서 기준)": h["전환사채권"],
                    "링크": f"https://dart.fss.or.kr/dsaf001/main.do?rcpNo={d['rcept_no']}"}
            if m:
                cur = next(r for r in rows if r["회차"] == m[0])
                item.update({"추정 회차": m[0], "추정 액면(원)": m[1], "보고서 당시 전환가(원)": m[2],
                             "현재 전환가 기준 전환주식": m[1] // cur["현재 전환가(원)"] if cur["현재 전환가(원)"] else None})
            else:
                item["추정 회차"] = "미확인(전환가 이력과 일치하는 회차 없음)"
            holders.append(item)
    # 같은 보유자가 여러 보고서에 나오면 가장 최근 것만 집계, 나머지는 '이전 보고' 목록으로
    holders.sort(key=lambda h: h["제출일"] or "", reverse=True)
    latest_by, older = {}, []
    for h in holders:
        k = holder_key(h["보유자"])
        if k in latest_by:
            older.append({k2: h[k2] for k2 in ("보유자", "보고서", "제출일", "CB 전환주식(보고서 기준)", "링크")})
        else:
            latest_by[k] = h
    holders = list(latest_by.values())
    cutoff = (date.today() - timedelta(days=365)).strftime("%Y%m%d")
    for h in holders:
        if (h["제출일"] or "") < cutoff:
            h["주의"] = "1년 넘은 보고서입니다. 이후 감자·전환·매도로 바뀌었을 수 있습니다."
    per_series = []
    for r in rows:
        held = sum(h.get("추정 액면(원)", 0) for h in holders if h.get("추정 회차") == r["회차"])
        per_series.append({"회차": r["회차"], "미전환 잔액(원)": r["미전환 잔액(원)"],
                           "공시로 확인된 보유 액면(원)": held,
                           "보유자 미확인 잔액(원)": max(0, (r["미전환 잔액(원)"] or 0) - held)})
    return {
        "회사": name,
        "CB 보유자(공시 기준)": holders or "보고서에서 CB 보유를 찾지 못했습니다.",
        "회차별 정리": per_series,
        "같은 보유자의 이전 보고(집계 제외)": older or None,
        "읽은 보고서": checked,
        "참고": ("보고서 기준일 이후 매매·전환은 반영되지 않습니다. 5% 미만이면서 임원·10% 주주가 아닌 보유자는 보고 의무가 없어 "
               "'보유자 미확인 잔액'에 남습니다. 회차는 보유 수량을 '액면 ÷ 당시 전환가'와 맞춰 추정한 것이라 "
               "일부만 보유하면 미확인으로 나옵니다. " + LEGAL),
    }


# ================================================================ 5. 발행가 추정


def _daum_days(stock, count=60):
    """다음 금융 일별 시세(거래대금 포함). [(date, 거래량, 거래대금, 고, 저, 종)] 오래된 순"""
    hdr = {**UA, "Referer": f"https://finance.daum.net/quotes/A{stock}"}
    raw = _http(f"https://finance.daum.net/api/quote/A{stock}/days",
                {"symbolCode": f"A{stock}", "page": 1, "perPage": count, "pagination": "true"}, headers=hdr)
    rows = []
    for r in json.loads(raw).get("data", []):
        d = _date(r.get("date"))
        vol, val = r.get("accTradeVolume"), r.get("accTradePrice")
        if d and vol and val:
            rows.append((d, float(vol), float(val), r.get("highPrice"), r.get("lowPrice"), r.get("tradePrice")))
    return sorted(rows)


def _naver_days(stock, count=60):
    """네이버 일별 시세(거래대금 없음 → (고+저+종)/3 × 거래량으로 근사)"""
    raw = _http("https://fchart.stock.naver.com/sise.nhn",
                {"symbol": stock, "timeframe": "day", "count": count, "requestType": 0}).decode("euc-kr", "ignore")
    rows = []
    for m in re.finditer(r'data="([^"]+)"', raw):
        p = m.group(1).split("|")
        if len(p) >= 6 and _num(p[5]):
            hi, lo, cl, vol = _num(p[2]), _num(p[3]), _num(p[4]), _num(p[5])
            rows.append((_date(p[0]), float(vol), (hi + lo + cl) / 3 * vol, hi, lo, cl))
    return sorted(rows)


def vwap_windows(rows, base_day):
    """기산일 기준 1개월·1주일·최근일 가중평균. rows = [(date, 거래량, 거래대금, ...)]"""
    rows = [r for r in rows if r[0] <= base_day]
    if not rows:
        return None
    recent_day = rows[-1][0]
    m_start = _add_months(base_day, -1) + timedelta(days=1)
    w_start = base_day - timedelta(days=6)

    def vw(rs):
        v = sum(r[1] for r in rs)
        return sum(r[2] for r in rs) / v if v else None

    month = [r for r in rows if r[0] >= m_start]
    week = [r for r in rows if r[0] >= w_start]
    return {
        "1개월": (vw(month), f"{month[0][0]} ~ {recent_day}", len(month)),
        "1주일": (vw(week), f"{week[0][0]} ~ {recent_day}", len(week)),
        "최근일": (vw([rows[-1]]), str(recent_day), 1),
    }


@mcp.tool()
def estimate_issue_price(company: str, board_date: str = "", discount_pct: float = 10.0, amount_won: int = 0) -> dict:
    """제3자배정 유상증자 발행가를 증권발행공시규정 제5-18조 제2항 방식으로 추정합니다.
    기준주가 = min[(1개월·1주일·최근일 가중평균의 산술평균), 최근일 가중평균], 기산일 = 이사회결의일 전일.
    board_date: 이사회 예정일(YYYY-MM-DD, 비우면 다음 영업일), discount_pct: 할인율(최대 10),
    amount_won: 조달 금액을 넣으면 발행 주식 수도 계산. 과거 결의일을 넣어 실제 공시 발행가와 맞는지 검증할 수 있습니다."""
    name, _, stock = _find(company)
    if not stock:
        return _not_found(company)
    bd = _date(board_date)
    if not bd:
        bd = date.today() + timedelta(days=1)
        while bd.weekday() >= 5:
            bd += timedelta(days=1)
    base_day = bd - timedelta(days=1)
    span = max(60, (date.today() - base_day).days + 60)
    method = "다음 금융 일별 거래대금 ÷ 거래량 (공시와 같은 방식)"
    try:
        rows = _daum_days(stock, min(span, 300))
        if not rows:
            raise ValueError("empty")
    except Exception:
        rows = _naver_days(stock, min(span, 1000))
        method = "근사치: 네이버 (고가+저가+종가)/3 × 거래량 (거래대금 데이터를 못 받음)"
    w = vwap_windows(rows, base_day)
    if not w or not all(v[0] for v in w.values()):
        return {"error": "기산일 이전 시세를 찾지 못했습니다. board_date를 확인하세요."}
    disc = max(0.0, min(discount_pct, 10.0))
    calc = issue_price_from_vwaps(w["1개월"][0], w["1주일"][0], w["최근일"][0], disc)
    out = {
        "회사": name,
        "이사회 예정일": _fmt(bd),
        "기산일(결의일 전일)": _fmt(base_day),
        "시세 계산 방식": method,
        "가중평균": {k: {"값": round(v[0], 2), "기간": v[1], "거래일 수": v[2]} for k, v in w.items()},
        **calc,
        "할인율(%)": disc,
    }
    if amount_won:
        p = calc["발행가(호가단위 절상)"]
        out["조달금액 기준 발행 주식 수"] = amount_won // p
        out["실제 조달액(원)"] = (amount_won // p) * p
    out["참고"] = ("회사마다 호가단위 절상 또는 원단위 절상을 씁니다. 거래대금 기준이 아니면 수십 원 차이가 날 수 있습니다. "
                 "이사회결의일 전일이 휴장일이면 직전 거래일을 최근일로 썼습니다. " + LEGAL)
    return out


# ================================================================ 7. 수익성 평가

# 계정 찾기 규칙: (재무제표 종류, 표준 계정ID 목록, 계정명 목록). ID로 먼저 찾고 없으면 이름으로
ACCOUNTS = {
    "매출액": (("IS", "CIS"), ["ifrs-full_Revenue"], ["매출액", "매출", "수익(매출액)", "영업수익", "매출액(영업수익)"]),
    "매출원가": (("IS", "CIS"), ["ifrs-full_CostOfSales"], ["매출원가", "영업비용"]),
    "매출총이익": (("IS", "CIS"), ["ifrs-full_GrossProfit"], ["매출총이익"]),
    "판관비": (("IS", "CIS"), ["dart_TotalSellingGeneralAdministrativeExpenses",
                               "ifrs-full_SellingGeneralAndAdministrativeExpense"], ["판매비와관리비", "판매비및관리비"]),
    "영업이익": (("IS", "CIS"), ["dart_OperatingIncomeLoss", "ifrs-full_ProfitLossFromOperatingActivities"], ["영업이익"]),
    "금융비용": (("IS", "CIS"), ["ifrs-full_FinanceCosts"], ["금융비용", "금융원가"]),
    "세전이익": (("IS", "CIS"), ["ifrs-full_ProfitLossBeforeTax"], ["법인세비용차감전순이익", "법인세차감전순이익"]),
    "당기순이익": (("IS", "CIS"), ["ifrs-full_ProfitLoss"], ["당기순이익", "분기순이익", "반기순이익"]),
    "지배주주순이익": (("IS", "CIS"), ["ifrs-full_ProfitLossAttributableToOwnersOfParent"], ["지배기업의소유주에게귀속되는당기순이익", "지배기업소유주지분"]),
    "영업현금흐름": (("CF",), ["ifrs-full_CashFlowsFromUsedInOperatingActivities"], ["영업활동현금흐름", "영업활동으로인한현금흐름"]),
    "투자현금흐름": (("CF",), ["ifrs-full_CashFlowsFromUsedInInvestingActivities"], ["투자활동현금흐름", "투자활동으로인한현금흐름"]),
    "재무현금흐름": (("CF",), ["ifrs-full_CashFlowsFromUsedInFinancingActivities"], ["재무활동현금흐름", "재무활동으로인한현금흐름"]),
    "유형자산취득": (("CF",), ["ifrs-full_PurchaseOfPropertyPlantAndEquipment"], ["유형자산의취득", "유형자산취득"]),
    "무형자산취득": (("CF",), ["ifrs-full_PurchaseOfIntangibleAssets"], ["무형자산의취득", "무형자산취득"]),
    "이자비용": (("CF", "IS", "CIS"), ["ifrs-full_AdjustmentsForFinanceCosts", "ifrs-full_InterestExpense"], ["이자비용"]),
    "이자지급": (("CF",), ["ifrs-full_InterestPaidClassifiedAsOperatingActivities",
                         "ifrs-full_InterestPaidClassifiedAsFinancingActivities"], ["이자의지급", "이자지급", "이자의지급액"]),
    "자산총계": (("BS",), ["ifrs-full_Assets"], ["자산총계"]),
    "부채총계": (("BS",), ["ifrs-full_Liabilities"], ["부채총계"]),
    "자본총계": (("BS",), ["ifrs-full_Equity"], ["자본총계"]),
    "지배주주자본": (("BS",), ["ifrs-full_EquityAttributableToOwnersOfParent"], ["지배기업의소유주에게귀속되는자본", "지배기업소유주지분"]),
}


def _norm_acc(name):
    """'Ⅰ. 매출액', '영업이익(손실)', '당기순이익 (손실)' → '매출액', '영업이익', '당기순이익'"""
    s = re.sub(r"\s", "", name or "")
    s = re.sub(r"^[ⅠⅡⅢⅣⅤⅥⅦⅧⅨⅩIVX\d]+[.)]", "", s)
    s = re.sub(r"\((손실|이익)\)|\(손익\)", "", s)
    return s


def _amount(v):
    """DART 금액 문자열('-1,234', '(1,234)', '') → int 또는 None"""
    if v is None:
        return None
    s = str(v).replace(",", "").strip()
    if not s or s == "-":
        return None
    neg = s.startswith("(") and s.endswith(")")
    try:
        n = int(float(s.strip("()")))
    except ValueError:
        return None
    return -n if neg else n


def pick_accounts(rows, columns, accounts=None):
    """전체 재무제표 rows에서 ACCOUNTS 항목을 찾아 {항목: [기간별 금액]}. columns = 기간별로 읽을 필드명 목록"""
    out = {}
    for key, (sjs, ids, names) in (accounts or ACCOUNTS).items():
        cand = [r for r in rows if r.get("sj_div") in sjs]
        row = next((r for i in ids for r in cand if r.get("account_id") == i), None)
        if row is None:
            nn = {_norm_acc(n) for n in names}
            row = next((r for r in cand if _norm_acc(r.get("account_nm")) in nn), None)
        if row is not None:
            out[key] = [_amount(row.get(c)) for c in columns]
    return out


DA_IDS = {"ifrs-full_AdjustmentsForDepreciationExpense", "ifrs-full_AdjustmentsForAmortisationExpense",
          "ifrs-full_AdjustmentsForDepreciationAndAmortisationExpense",
          "ifrs-full_AdjustmentsForDepreciationOfRightofuseAssets"}
DA_EXCLUDE = ("누계", "손상", "환입", "대손", "처분", "사채", "할인", "할증", "이연", "현재가치", "충당")


def is_da_name(name):
    """감가상각·상각비 계정명인지(대손상각비·사채할인발행차금상각 등은 제외)"""
    n = _norm_acc(name)
    return ("상각비" in n or n.endswith("감가상각")) and not any(x in n for x in DA_EXCLUDE) and len(n) <= 20


def da_from_statements(rows, columns):
    """현금흐름표 조정 항목에서 감가상각비 합계(기간별). 못 찾으면 None 목록과 빈 항목명"""
    picked = {}
    for r in rows:
        if r.get("sj_div") != "CF":
            continue
        if r.get("account_id") in DA_IDS or is_da_name(r.get("account_nm")):
            picked.setdefault(_norm_acc(r.get("account_nm")), r)
    if not picked:
        return [None] * len(columns), []
    out = []
    for c in columns:
        vals = [_amount(r.get(c)) for r in picked.values()]
        vals = [abs(v) for v in vals if v is not None]
        out.append(sum(vals) if vals else None)
    return out, list(picked)


_UNIT = re.compile(r"단위\s*[:：]?\s*(백만원|천원|원)")
_UNIT_MUL = {"원": 1, "천원": 1000, "백만원": 1000000}


DA_DIAG = {}


def da_from_notes(text, label):
    """보고서 원문 주석에서 감가상각비(당기, 전기) 찾기. label: '연결'/'별도'.
    현금흐름 주석의 '조정' 목록을 먼저, 없으면 '비용의 성격별 분류'를 씀. 반환 dict 또는 None"""
    con = [m.start() for m in re.finditer(r"\d\s*\.\s*연결\s*재무제표\s*주석", text)]
    sep = [m.start() for m in re.finditer(r"\d\s*\.\s*(?:별도\s*)?재무제표\s*주석", text)]
    sep = [i for i in sep if "연결" not in text[max(0, i - 4):i + 6]]
    DA_DIAG.clear()
    DA_DIAG.update({"본문 길이": len(text), "연결 주석 제목": len(con), "별도 주석 제목": len(sep),
                    "상각비 언급": len(re.findall(r"상각비", text))})
    heads = sorted([(i, "연결") for i in con] + [(i, "별도") for i in sep])
    segs = []
    for k, (i, h) in enumerate(heads):
        if h == label:
            segs.append((i, heads[k + 1][0] if k + 1 < len(heads) else len(text)))
    if not segs and label == "별도" and not con:  # 자회사 없는 회사: 주석이 하나뿐
        m = list(re.finditer(r"재무제표\s*주석", text))
        segs = [(m[-1].start(), len(text))] if m else []
    # 상각비 언급이 가장 많은 구간부터 시도
    segs.sort(key=lambda r: -len(re.findall(r"상각비", text[r[0]:r[1]])))
    DA_DIAG["구간별 상각비 언급"] = [len(re.findall(r"상각비", text[a:b])) for a, b in segs[:6]]
    for start, end in segs[:4]:
        res = _da_in_section(text[start:end])
        if res:
            return res
    return None


def _da_in_section(sec):
    """주석 한 구간에서 감가상각비 후보를 찾아 합계"""
    cands = []
    for m in re.finditer(r"(?:^|[|\n])\s*([^|\n]{2,30}?)\s*\|\s*(?:\|\s*)?([\-\(\)\d,]+)(?=\s*(?:\|\s*([\-\(\)\d,]*))?)", sec):
        name = m.group(1)
        if not is_da_name(name):
            continue
        cur, prev = _amount(m.group(2)), _amount(m.group(3))
        if cur is None:
            continue
        back = sec[max(0, m.start() - 5000):m.start()]
        adj, nat = back.rfind("조정"), back.rfind("성격별")
        is_cf = adj >= 0 and "현금" in back[max(0, adj - 3000):]
        pri = 2 if nat > adj else (1 if is_cf else 9)
        unit = _UNIT.findall(sec[max(0, m.start() - 8000):m.start()])
        mul = _UNIT_MUL[unit[-1]] if unit else None
        cands.append({"pos": m.start(), "name": _norm_acc(name), "cur": cur, "prev": prev, "pri": pri, "mul": mul,
                      "snip": " | ".join(x for x in (_norm_acc(name), m.group(2), m.group(3)) if x)})
    DA_DIAG.update({"구간 길이": len(sec), "후보 행": len(cands),
                    "구간 안 상각비 주변": [re.sub(r"\s+", " ", sec[max(0, m.start() - 40):m.start() + 60])
                                       for m in list(re.finditer(r"상각비", sec))[:5]],
                    "후보 예시": [(c["snip"][:60], c["pri"], bool(c["mul"])) for c in cands[:4]]})
    cands = [c for c in cands if c["pri"] < 9 and c["mul"]]
    if not cands:
        return None
    best = min(c["pri"] for c in cands)
    first = min(c["pos"] for c in cands if c["pri"] == best)
    group, seen = [], set()
    for c in sorted(cands, key=lambda c: c["pos"]):
        if c["pri"] == best and first <= c["pos"] <= first + 3000 and c["name"] not in seen:
            seen.add(c["name"])
            group.append(c)
    cur = sum(abs(c["cur"]) * c["mul"] for c in group)
    prev_vals = [abs(c["prev"]) * c["mul"] for c in group if c["prev"] is not None]
    return {"당기": cur, "전기": sum(prev_vals) if len(prev_vals) == len(group) else None,
            "항목": [c["name"] for c in group],
            "출처": ("현금흐름 주석(조정)" if best == 1 else "비용의 성격별 분류 주석"),
            "근거": [c["snip"] for c in group][:4]}


def _report_doc(corp, year, q):
    """해당 기간 정기보고서 원문 텍스트(정정본이 있으면 최신). (텍스트, 보고서 제목)"""
    mm = {4: "12", 3: "09", 2: "06", 1: "03"}[q]
    start = date(year, int(mm), 1)
    end = min(date.today(), _add_months(start, 6))
    for page in range(1, 4):
        data = _dart("list.json", corp_code=corp, bgn_de=start.strftime("%Y%m%d"), end_de=end.strftime("%Y%m%d"),
                     pblntf_ty="A", page_no=page, page_count=100)
        if not data:
            break
        for r in data["list"]:  # 최신순 → 정정본 우선
            if f"({year}.{mm})" in r.get("report_nm", ""):
                return _doc_text(r["rcept_no"]), re.sub(r"\s+", " ", r["report_nm"]).strip()
        if page >= int(data.get("total_page", 1)):
            break
    return "", None


def _pct(a, b):
    return round(a / b * 100, 1) if a is not None and b not in (None, 0) else None


def _x(a, b):
    return round(a / b, 2) if a is not None and b not in (None, 0) else None


def profitability_metrics(v, annualize=1.0, prev_equity=None, prev_assets=None):
    """한 기간 금액(dict, 원)으로 수익성 지표 계산. annualize: 분기 누적을 연환산할 배수.
    prev_*가 있으면 ROE·ROA에 기초·기말 평균을 씀"""
    g = lambda k: v.get(k)
    rev = g("매출액")
    gross = g("매출총이익")
    if gross is None and rev is not None and g("매출원가") is not None:
        gross = rev - abs(g("매출원가"))
    ni = g("지배주주순이익") if g("지배주주순이익") is not None else g("당기순이익")
    eq = g("지배주주자본") if g("지배주주자본") is not None else g("자본총계")
    eq_avg = (eq + prev_equity) / 2 if eq is not None and prev_equity else eq
    as_avg = (g("자산총계") + prev_assets) / 2 if g("자산총계") is not None and prev_assets else g("자산총계")
    capex = sum(abs(g(k)) for k in ("유형자산취득", "무형자산취득") if g(k) is not None) if (
        g("유형자산취득") is not None or g("무형자산취득") is not None) else None
    ocf = g("영업현금흐름")
    fcf = ocf - capex if ocf is not None and capex is not None else None
    da = g("_DA")
    ebitda = g("영업이익") + da if g("영업이익") is not None and da is not None else None
    interest = abs(g("이자비용")) if g("이자비용") else (abs(g("이자지급")) if g("이자지급") else None)
    return {
        "매출총이익률(%)": _pct(gross, rev),
        "판관비율(%)": _pct(abs(g("판관비")) if g("판관비") is not None else None, rev),
        "영업이익률(%)": _pct(g("영업이익"), rev),
        "순이익률(%)": _pct(g("당기순이익"), rev),
        "EBITDA 마진(%)": _pct(ebitda, rev),
        "ROE(%)": _pct(ni * annualize if ni is not None else None, eq_avg),
        "ROA(%)": _pct(g("당기순이익") * annualize if g("당기순이익") is not None else None, as_avg),
        "부채비율(%)": _pct(g("부채총계"), g("자본총계")),
        "이자보상배율(배)": _x(g("영업이익"), interest),
        "현금전환율(영업현금흐름÷순이익, 배)": _x(ocf, g("당기순이익")) if (g("당기순이익") or 0) > 0 else None,
        "FCF 마진(%)": _pct(fcf, rev),
        "_매출총이익": gross, "_EBITDA": ebitda, "_CAPEX": capex, "_FCF": fcf, "_이자": interest,
    }


def profitability_flags(periods):
    """기간별 결과(최신이 앞) → 눈여겨볼 점 문장 목록"""
    flags = []
    cur = periods[0]
    m, a = cur["지표"], cur["금액(억원)"]
    if (a.get("영업이익") or 0) < 0:
        flags.append("영업적자입니다.")
    if m["현금전환율(영업현금흐름÷순이익, 배)"] is not None and m["현금전환율(영업현금흐름÷순이익, 배)"] < 0.5:
        flags.append("순이익에 비해 영업현금흐름이 크게 적습니다(이익의 질 점검: 매출채권·재고 증가, 일회성 이익 여부).")
    if (a.get("당기순이익") or 0) > 0 and (a.get("영업현금흐름") or 0) < 0:
        flags.append("장부상 흑자지만 영업현금흐름은 마이너스입니다.")
    if (a.get("영업이익") or 0) > 0 and (a.get("당기순이익") or 0) > (a.get("영업이익") or 0) * 1.5:
        flags.append("순이익이 영업이익보다 훨씬 큽니다. 영업 외 일회성 이익(자산 매각·평가이익 등)이 있었는지 확인하세요.")
    if m["이자보상배율(배)"] is not None and m["이자보상배율(배)"] < 1:
        flags.append("이자보상배율이 1배 미만입니다(영업이익으로 이자를 감당하지 못함).")
    if (a.get("FCF") or 0) < 0 and a.get("FCF") is not None:
        flags.append("잉여현금흐름(FCF)이 마이너스입니다(투자 부담 또는 현금 창출력 부족).")
    if m["부채비율(%)"] is not None and m["부채비율(%)"] > 200:
        flags.append("부채비율이 200%를 넘습니다.")
    if len(periods) > 1:
        old = periods[-1]["지표"]
        for k in ("매출총이익률(%)", "영업이익률(%)"):
            if m[k] is not None and old[k] is not None and abs(m[k] - old[k]) >= 3:
                flags.append(f"{k[:-3]}이 {periods[-1]['기간']} {old[k]}% → {cur['기간']} {m[k]}%로 "
                             f"{'개선' if m[k] > old[k] else '악화'}됐습니다.")
    return flags or ["특별히 경고할 만한 신호는 없습니다."]


FS_OPTIONS = {"자동": (("CFS", "연결"), ("OFS", "별도")), "연결": (("CFS", "연결"),), "별도": (("OFS", "별도"),)}


def _full_fs(corp, year, q, order=FS_OPTIONS["자동"]):
    """전체 재무제표(order 순서로 시도, 기본 연결 우선). (rows, '연결'/'별도') 또는 (None, None)"""
    code = REPORTS[q][0]
    for fs, label in order:
        data = _dart("fnlttSinglAcntAll.json", corp_code=corp, bsns_year=str(year), reprt_code=code, fs_div=fs)
        if data and data.get("list"):
            return data["list"], label
    return None, None


@mcp.tool()
def get_profitability(company: str, year: int = 0, quarter: int = 4, fs: str = "자동") -> dict:
    """기업 수익성과 이익의 질을 평가합니다(DART 전체 재무제표).
    매출총이익률·판관비율·영업이익률·순이익률·EBITDA 마진·ROE·ROA·부채비율·이자보상배율,
    영업현금흐름·CAPEX·잉여현금흐름(FCF)·현금전환율(영업현금흐름÷순이익)과 눈여겨볼 점을 보여줍니다.
    quarter: 4=연간(기본, 3개년 비교), 3=3분기 누적, 2=반기 누적, 1=1분기(전년 같은 기간과 비교, ROE·ROA는 연환산).
    fs: 자동(기본, 연결 우선·없으면 별도) | 연결 | 별도 | 둘다(연결과 별도를 나란히, 자회사 기여도 비교).
    year를 비우면 가장 최근 보고서를 찾습니다. 금액 단위 억 원."""
    name, corp, _ = _find(company)
    if not corp:
        return _not_found(company)
    f = (fs or "자동").strip()
    f = {"cfs": "연결", "ofs": "별도", "both": "둘다", "auto": "자동", "개별": "별도", "모두": "둘다"}.get(f.lower(), f)
    if f != "둘다":
        return _profitability(name, corp, year, quarter, FS_OPTIONS.get(f, FS_OPTIONS["자동"]))
    con = _profitability(name, corp, year, quarter, FS_OPTIONS["연결"])
    sep = _profitability(name, corp, year, quarter, FS_OPTIONS["별도"])
    out = {"회사": name, "연결": con, "별도": sep}
    if "error" in con:
        out["참고"] = "연결재무제표가 없습니다(종속회사가 없거나 해당 기간 연결 대상이 아님). 별도 기준만 보세요."
    elif "error" not in sep:
        out["연결-별도 비교"] = compare_fs(con, sep)
    return out


def compare_fs(con, sep):
    """두 결과에서 같은 기간끼리 주요 금액 차이(연결-별도 = 종속회사·연결조정 몫)"""
    rows = []
    sp = {p["기간"]: p for p in sep["기간별"]}
    for p in con["기간별"]:
        s = sp.get(p["기간"])
        if not s:
            continue
        row = {"기간": p["기간"]}
        for k in ("매출액", "영업이익", "당기순이익", "영업현금흐름", "부채총계", "자본총계"):
            a, b = p["금액(억원)"].get(k), s["금액(억원)"].get(k)
            if a is not None and b is not None:
                row[k] = {"연결": a, "별도": b, "차이(종속회사 몫)": round(a - b, 1)}
        for k in ("영업이익률(%)", "ROE(%)", "현금전환율(영업현금흐름÷순이익, 배)"):
            row[k] = {"연결": p["지표"].get(k), "별도": s["지표"].get(k)}
        rows.append(row)
    if not rows:
        return "두 기준의 기간이 달라 나란히 비교할 수 없습니다(한쪽만 최근 보고서가 있음)."
    return {"기간별": rows,
            "읽는 법": ("차이는 종속회사 실적과 내부거래 제거 효과입니다. 영업이익 차이가 마이너스면 자회사가 적자이거나 "
                     "모회사→자회사 내부 이익이 제거된 것이고, 부채 차이가 크면 자회사에 빚이 몰려 있다는 뜻입니다.")}


def _profitability(name, corp, year, quarter, order):
    q = quarter if quarter in REPORTS else 4
    rows, label, yy = None, None, None
    years = [year] if year else [date.today().year, date.today().year - 1, date.today().year - 2]
    for y in years:
        qs = [q] if (year or quarter != 4) else [4]
        for qq in qs:
            rows, label = _full_fs(corp, y, qq, order)
            if rows:
                yy = y
                break
        if rows:
            break
    if not rows:
        kind = "/".join(l for _, l in order)
        return {"회사": name, "error": f"{'/'.join(map(str, years))}년 {REPORTS[q][1]} {kind} 전체 재무제표를 찾지 못했습니다. "
                                      "year·quarter를 바꿔 보세요(금융업·최근 상장사는 없을 수 있습니다)."}

    if q == 4:
        cols = [("thstrm_amount", "thstrm_amount", f"{yy}년"), ("frmtrm_amount", "frmtrm_amount", f"{yy - 1}년"),
                ("bfefrmtrm_amount", "bfefrmtrm_amount", f"{yy - 2}년")]
        annualize = 1.0
    else:
        # 손익: 누적(thstrm_add_amount, 1분기는 thstrm_amount) / 현금흐름: thstrm_amount가 누적
        cur_is = "thstrm_amount" if q == 1 else "thstrm_add_amount"
        prev_is = "frmtrm_q_amount" if q == 1 else "frmtrm_add_amount"
        cols = [(cur_is, "thstrm_amount", f"{yy}년 {REPORTS[q][1]} 누적"),
                (prev_is, "frmtrm_amount", f"{yy - 1}년 {REPORTS[q][1]} 누적")]
        annualize = 4 / q

    # 손익·현금흐름은 기간 필드, 재무상태표는 기말 필드(분기 비교 시 전년 동기 BS는 없어 기말 자본만 씀)
    flow = pick_accounts(rows, [c[0] for c in cols])
    cf = pick_accounts(rows, [c[1] for c in cols])
    bs_cols = ["thstrm_amount", "frmtrm_amount", "bfefrmtrm_amount"] if q == 4 else ["thstrm_amount", "frmtrm_amount"]
    bs = pick_accounts(rows, bs_cols)
    vals = []
    for i in range(len(cols)):
        v = {}
        for k, (sjs, _, _) in ACCOUNTS.items():
            if "BS" in sjs:
                if k in bs and i < len(bs[k]):
                    v[k] = bs[k][i]
            elif k in flow:  # 손익 필드에 값이 없으면(현금흐름표 행) 현금흐름 필드로
                v[k] = flow[k][i] if flow[k][i] is not None else cf[k][i]
        if q != 4 and i > 0:  # 분기 비교: 전년 동기 재무상태표가 없으므로 BS 지표 생략
            for k in ("자산총계", "부채총계", "자본총계", "지배주주자본"):
                v.pop(k, None)
        vals.append(v)

    da_note = None
    da_vals, da_names = da_from_statements(rows, [c[1] for c in cols])
    if any(x is not None for x in da_vals):
        for i, x in enumerate(da_vals):
            vals[i]["_DA"] = x
        da_note = {"출처": "현금흐름표 조정 항목", "항목": da_names}
    else:
        found, rep = None, None
        try:
            text, rep = _report_doc(corp, yy, q)
            found = da_from_notes(text, label) if text else None
            if not found:
                da_note = {"출처": "현금흐름표와 주석에서 찾지 못함", "읽은 보고서": rep or "보고서를 찾지 못함",
                           "진단": dict(DA_DIAG)}
        except Exception as ex:
            da_note = {"출처": f"원문을 읽지 못함({type(ex).__name__}: {ex})", "읽은 보고서": rep}
        if found:
            vals[0]["_DA"] = found["당기"]
            if len(vals) > 1 and found["전기"] is not None:
                vals[1]["_DA"] = found["전기"]
            da_note = {k: found[k] for k in ("출처", "항목", "근거")}
            da_note["읽은 보고서"] = rep
            da_note["참고"] = "보고서 원문 주석에서 자동으로 읽은 값이라 근거를 확인하세요."

    periods = []
    for i, v in enumerate(vals):
        if not any(x is not None for x in v.values()):
            continue
        prev = vals[i + 1] if q == 4 and i + 1 < len(vals) else {}
        pe = prev.get("지배주주자본") if prev.get("지배주주자본") is not None else prev.get("자본총계")
        mtr = profitability_metrics(v, annualize, pe, prev.get("자산총계"))
        eok = lambda n: round(n / 1e8, 1) if n is not None else None
        money = {k: eok(v.get(k)) for k in ("매출액", "매출원가", "판관비", "영업이익", "당기순이익", "지배주주순이익",
                                            "영업현금흐름", "투자현금흐름", "재무현금흐름", "자산총계", "부채총계", "자본총계")}
        money.update({"감가상각비": eok(v.get("_DA")), "매출총이익": eok(mtr.pop("_매출총이익")), "EBITDA": eok(mtr.pop("_EBITDA")),
                      "CAPEX(유·무형자산 취득)": eok(mtr.pop("_CAPEX")), "FCF": eok(mtr.pop("_FCF")),
                      "이자비용(또는 이자지급)": eok(mtr.pop("_이자"))})
        periods.append({"기간": cols[i][2], "금액(억원)": {k: x for k, x in money.items() if x is not None},
                        "지표": mtr})
    if not periods:
        return {"회사": name, "error": "재무제표에서 필요한 계정을 찾지 못했습니다."}
    money0 = periods[0]["금액(억원)"]
    flags = profitability_flags(periods)
    missing = [k for k in ("매출액", "매출총이익", "영업현금흐름", "CAPEX(유·무형자산 취득)", "EBITDA") if k not in money0]
    currency = next((r.get("currency") for r in rows if r.get("currency")), "KRW")
    return {
        "회사": name,
        "기준": f"{yy}년 {REPORTS[q][1]} ({label}재무제표)",
        "통화": currency,
        "기간별": periods,
        "눈여겨볼 점": flags,
        "못 찾은 항목": missing or None,
        "감가상각비 출처": da_note or "현금흐름표와 주석에서 찾지 못함",
        "참고": ("ROE는 지배주주 순이익 ÷ 지배주주 자본(기초·기말 평균, 없으면 기말)입니다. "
               + ("분기 ROE·ROA는 누적 순이익을 연환산했습니다. " if q != 4 else "")
               + "EBITDA = 영업이익 + 감가상각비(유형·무형·사용권자산). 감가상각비는 현금흐름표에서, 없으면 보고서 주석에서 찾습니다. "
               "이자보상배율은 이자비용, 없으면 현금흐름표의 이자지급액을 썼습니다. "
               "금융업(은행·증권·보험)은 매출 구조가 달라 일부 지표가 맞지 않습니다. " + LEGAL),
    }


# ================================================================ 8. 운전자본 분석

# (항목, 영업자산=+1 / 영업부채=-1, 표준ID, 계정명). 위에서부터 찾고, '및기타'가 붙은 합산 계정을 찾으면 같은 그룹의 개별 기타 항목은 건너뜀
WC_ITEMS = [
    ("매출채권", 1, ["ifrs-full_TradeAndOtherCurrentReceivables", "ifrs-full_CurrentTradeReceivables",
                    "dart_ShortTermTradeReceivable"],
     ["매출채권및기타채권", "매출채권및기타유동채권", "매출채권", "단기매출채권", "매출채권및기타수취채권"]),
    ("미수금·기타채권", 1, [], ["미수금", "기타채권", "기타유동채권", "단기미수금", "기타수취채권"]),
    ("계약자산", 1, ["ifrs-full_CurrentContractAssets"], ["계약자산", "유동계약자산"]),
    ("재고자산", 1, ["ifrs-full_Inventories"], ["재고자산"]),
    ("선급금·선급비용", 1, [], ["선급금", "선급비용"]),
    ("매입채무", -1, ["ifrs-full_TradeAndOtherCurrentPayables", "ifrs-full_TradeAndOtherCurrentPayablesToTradeSuppliers"],
     ["매입채무및기타채무", "매입채무및기타유동채무", "매입채무", "단기매입채무", "매입채무및기타지급채무"]),
    ("미지급금·기타채무", -1, [], ["미지급금", "기타채무", "기타유동채무", "미지급비용", "단기미지급금"]),
    ("선수금·계약부채", -1, ["ifrs-full_CurrentContractLiabilities"], ["계약부채", "유동계약부채", "선수금", "선수수익"]),
]
PERIOD_DAYS = {1: 90, 2: 181, 3: 273, 4: 365}


def pick_wc(rows, columns):
    """재무상태표에서 운전자본 항목 금액 {항목: ([기간별 금액], 계정명)}"""
    bs = [r for r in rows if r.get("sj_div") == "BS"]
    out, combined = {}, set()
    for key, sign, ids, names in WC_ITEMS:
        if key == "미수금·기타채권" and "receivable_other" in combined:
            continue
        if key == "미지급금·기타채무" and "payable_other" in combined:
            continue
        found = []
        row = next((r for i in ids for r in bs if r.get("account_id") == i), None)
        if row is not None:
            found = [row]
        else:
            nn = [_norm_acc(n) for n in names]
            # 선급금·선수금처럼 여러 계정을 합치는 항목은 이름이 맞는 행을 모두 더함
            multi = key in ("선급금·선급비용", "선수금·계약부채", "미수금·기타채권", "미지급금·기타채무")
            seen = set()
            for n in nn:
                for r in bs:
                    rn = _norm_acc(r.get("account_nm"))
                    if rn == n and rn not in seen:
                        found.append(r)
                        seen.add(rn)
                        break
                if found and not multi:
                    break
        if not found:
            continue
        label_names = [_norm_acc(r.get("account_nm")) for r in found]
        if key == "매출채권" and any("기타" in n for n in label_names):
            combined.add("receivable_other")
        if key == "매입채무" and any("기타" in n for n in label_names):
            combined.add("payable_other")
        vals = []
        for c in columns:
            xs = [_amount(r.get(c)) for r in found]
            xs = [x for x in xs if x is not None]
            vals.append(sum(xs) if xs else None)
        out[key] = (vals, sign, "+".join(label_names))
    return out


def wc_metrics(bal, sales, cogs, days):
    """한 시점 잔액(원)과 기간 매출·매출원가로 회수·회전 일수와 순운전자본"""
    g = lambda k: bal.get(k)
    rec = sum(v for k, v in bal.items() if k in ("매출채권", "계약자산") and v is not None) or None
    inv = g("재고자산")
    pay = g("매입채무")
    adv = g("선수금·계약부채")
    base_cost = cogs if cogs and cogs > sales * 0.05 else None  # 원가가 거의 없는 회사는 매입·재고 일수 의미 없음
    dso = round(rec / sales * days, 1) if rec is not None and sales else None
    dio = round(inv / base_cost * days, 1) if inv is not None and base_cost else None
    dpo = round(pay / base_cost * days, 1) if pay is not None and base_cost else None
    ccc = round((dso or 0) + (dio or 0) - (dpo or 0), 1) if dso is not None and (dio is not None or dpo is not None) else None
    nwc = sum(v * dict((k, s) for k, s in bal.get("_sign", {}).items()).get(k, 0)
              for k, v in bal.items() if k != "_sign" and v is not None)
    return {"매출채권 회수일수(일)": dso, "재고 보유일수(일)": dio, "매입채무 지급일수(일)": dpo,
            "현금전환주기(일)": ccc,
            "선수금÷매출(%)": round(adv / sales * 100, 1) if adv is not None and sales else None,
            "_순운전자본": nwc}


@mcp.tool()
def get_working_capital(company: str, year: int = 0, quarter: int = 4, fs: str = "자동") -> dict:
    """운전자본 분석: 매출채권·미수금·계약자산·재고·선급금(영업자산)과 매입채무·미지급금·선수금·계약부채(영업부채)의
    기간별 잔액과 변동, 매출채권 회수일수·재고일수·매입채무 지급일수·현금전환주기, 순운전자본 증감을 계산하고,
    'EBITDA − 영업현금흐름' 차이 중 얼마가 운전자본에 묶였는지 보여줍니다.
    quarter: 4=연간(3개년), 3·2·1=해당 분기 말 vs 직전 연도 말. fs: 자동 | 연결 | 별도. 금액 단위 억 원."""
    name, corp, _ = _find(company)
    if not corp:
        return _not_found(company)
    f = {"cfs": "연결", "ofs": "별도", "auto": "자동", "개별": "별도"}.get((fs or "자동").strip().lower(), (fs or "자동").strip())
    order = FS_OPTIONS.get(f, FS_OPTIONS["자동"])
    q = quarter if quarter in REPORTS else 4
    rows, label, yy = None, None, None
    for y in ([year] if year else [date.today().year, date.today().year - 1, date.today().year - 2]):
        rows, label = _full_fs(corp, y, q, order)
        if rows:
            yy = y
            break
    if not rows:
        return {"회사": name, "error": f"{REPORTS[q][1]} 전체 재무제표를 찾지 못했습니다. year·quarter·fs를 바꿔 보세요."}

    if q == 4:
        bs_cols = ["thstrm_amount", "frmtrm_amount", "bfefrmtrm_amount"]
        names = [f"{yy}년 말", f"{yy - 1}년 말", f"{yy - 2}년 말"]
        flow_cols = ["thstrm_amount", "frmtrm_amount", "bfefrmtrm_amount"]
    else:
        bs_cols = ["thstrm_amount", "frmtrm_amount"]
        names = [f"{yy}년 {REPORTS[q][1]} 말", f"{yy - 1}년 말"]
        flow_cols = ["thstrm_amount" if q == 1 else "thstrm_add_amount"]
    wc = pick_wc(rows, bs_cols)
    if not wc:
        return {"회사": name, "error": "재무상태표에서 운전자본 항목을 찾지 못했습니다."}
    fl = pick_accounts(rows, flow_cols)
    cfv = pick_accounts(rows, ["thstrm_amount", "frmtrm_amount", "bfefrmtrm_amount"][:len(flow_cols)])
    val = lambda k, i: (fl.get(k, [None] * 3)[i] if fl.get(k, [None] * 3)[i] is not None
                        else cfv.get(k, [None] * 3)[i]) if i < len(flow_cols) else None
    days = PERIOD_DAYS[q]
    eok = lambda n: round(n / 1e8, 1) if n is not None else None

    snaps = []
    for i, nm in enumerate(names):
        bal = {k: v[0][i] for k, v in wc.items() if i < len(v[0])}
        if not any(x is not None for x in bal.values()):
            continue
        bal["_sign"] = {k: v[1] for k, v in wc.items()}
        sales, cogs = val("매출액", i), val("매출원가", i)
        m = wc_metrics(bal, sales, abs(cogs) if cogs else None, days) if sales else {"_순운전자본": wc_metrics(bal, 1, None, days)["_순운전자본"]}
        snaps.append({"시점": nm, "잔액(억원)": {k: eok(x) for k, x in bal.items() if k != "_sign" and x is not None},
                      "순운전자본(억원)": eok(m.pop("_순운전자본")),
                      **({"지표(해당 기간 매출 기준)": m} if sales else {})})

    # 기간 중 변동 = 최신 시점 - 직전 시점 (영업자산 증가·영업부채 감소 = 현금 묶임)
    changes, bridge = [], None
    if len(snaps) >= 2:
        a, b = snaps[0]["잔액(억원)"], snaps[1]["잔액(억원)"]
        for k in a:
            if k in b and a[k] is not None and b[k] is not None:
                d = round(a[k] - b[k], 1)
                sign = wc[k][1]
                if d:
                    changes.append({"항목": k, "변동(억원)": d,
                                    "현금 영향(억원)": round(-d * sign, 1),
                                    "해석": ("현금 묶임" if -d * sign < 0 else "현금 유입")})
        changes.sort(key=lambda c: c["현금 영향(억원)"])
        d_nwc = (snaps[0]["순운전자본(억원)"] or 0) - (snaps[1]["순운전자본(억원)"] or 0)
        op, ocf = val("영업이익", 0), val("영업현금흐름", 0)
        bridge = {"기간": f"{snaps[1]['시점']} → {snaps[0]['시점']}",
                  "순운전자본 증가(억원)": round(d_nwc, 1),
                  "운전자본이 영업현금흐름에 준 영향(억원)": round(-d_nwc, 1),
                  "영업이익(억원)": eok(op), "영업현금흐름(억원)": eok(ocf)}
        if op is not None and ocf is not None:
            gap = eok(op) - eok(ocf)
            bridge["영업이익 − 영업현금흐름(억원)"] = round(gap, 1)
            if gap > 0:
                bridge["차이 중 운전자본으로 설명되는 비율(%)"] = round(min(max(d_nwc, 0) / gap * 100, 100), 0)

    flags = []
    if bridge and bridge["순운전자본 증가(억원)"] > 0 and (bridge.get("차이 중 운전자본으로 설명되는 비율(%)") or 0) >= 50:
        pct = bridge["차이 중 운전자본으로 설명되는 비율(%)"]
        flags.append("영업이익보다 현금이 적게 들어온 차이는 운전자본 증가만으로 모두 설명됩니다." if pct >= 100 else
                     f"영업이익보다 현금이 적게 들어온 차이의 {pct:.0f}%가 운전자본 증가 때문입니다.")
    for c in changes[:3]:
        if c["현금 영향(억원)"] < 0:
            flags.append(f"{c['항목']} {'증가' if c['변동(억원)'] > 0 else '감소'}로 현금 {abs(c['현금 영향(억원)'])}억 원이 묶였습니다.")
    if len(snaps) >= 2 and "지표(해당 기간 매출 기준)" in snaps[0] and "지표(해당 기간 매출 기준)" in snaps[1] and q == 4:
        d0 = snaps[0]["지표(해당 기간 매출 기준)"]["매출채권 회수일수(일)"]
        d1 = snaps[1]["지표(해당 기간 매출 기준)"]["매출채권 회수일수(일)"]
        if d0 and d1 and d0 > d1 * 1.3:
            flags.append(f"매출채권 회수일수가 {d1}일 → {d0}일로 길어졌습니다(외상 회수가 느려짐).")
    return {
        "회사": name,
        "기준": f"{yy}년 {REPORTS[q][1]} ({label}재무제표)",
        "시점별": snaps,
        "변동 내역(현금이 묶인 순)": changes or None,
        "영업현금흐름 연결": bridge,
        "눈여겨볼 점": flags or ["운전자본에서 특별한 신호는 없습니다."],
        "찾은 계정": {k: v[2] for k, v in wc.items()},
        "참고": ("순운전자본 = 영업자산(매출채권·미수금·계약자산·재고·선급금) − 영업부채(매입채무·미지급금·선수금·계약부채). "
               "순운전자본이 늘면 그만큼 현금이 영업에 묶입니다. 일수는 기말 잔액 ÷ 해당 기간 매출(또는 원가) × 기간 일수"
               + ("(분기는 누적 기간 일수)" if q != 4 else "") + "로 계산했고, 원가가 매출의 5% 미만이면 재고·매입 일수는 생략합니다. "
               "재무상태표 계정 기준이라 '기타채권' 등에 비영업 항목이 섞일 수 있고, 인수·매각한 자회사 잔액도 변동에 포함됩니다. " + LEGAL),
    }


# ================================================================ 9. EV/EBITDA (기업가치 대비 현금 창출력)

# 이자부부채: 이름에 이 말이 들어가면 차입성 부채로 봄
DEBT_WORDS = ("차입금", "차입부채", "사채", "리스부채", "유동성장기부채")
# 이런 말이 들어가면 제외(미지급이자·사채할인발행차금·전환권조정·파생상품 등)
DEBT_EXCLUDE = ("이자", "미지급", "파생", "할인", "할증", "조정", "충당", "손실", "상환권", "전환권", "보증",
                "대여", "선급", "미수", "수익", "자산")
# 다른 차입금 계정의 합계일 수 있는 이름(아래 세부 계정 합과 같으면 중복이라 뺌)
DEBT_GENERIC = {"차입금", "유동차입금", "비유동차입금", "차입금및사채", "사채및차입금", "단기차입금및사채",
                "장기차입금및사채", "단기차입금및유동성장기부채", "유동성장기부채및사채"}
CASH_IDS = {"ifrs-full_CashAndCashEquivalents"}
CASH_NAMES = {"현금및현금성자산", "단기금융상품", "단기예금", "정기예금", "단기투자자산", "단기금융자산", "단기예치금"}
NCI_IDS = {"ifrs-full_NoncontrollingInterests"}
NCI_NAMES = {"비지배지분", "비지배주주지분"}


def _bs_sections(bs):
    """재무상태표 행 순서대로 각 행이 유동부채·비유동부채 중 어디 밑에 있는지 ['유동'|'비유동'|None]"""
    out, section = [], None
    for r in bs:
        n, aid = _norm_acc(r.get("account_nm")), r.get("account_id") or ""
        if n == "유동부채" or aid.endswith("_CurrentLiabilities"):
            section = "유동"
        elif n == "비유동부채" or aid.endswith("_NoncurrentLiabilities"):
            section = "비유동"
        elif n.startswith("부채총계") or n.startswith("자본"):
            section = None
        out.append(section)
    return out


def pick_net_debt(rows, column="thstrm_amount", include_lease=True):
    """재무상태표 rows에서 이자부부채·현금성자산·비지배지분(원). 계정별 내역도 함께 돌려줌.
    유동·비유동에 같은 이름의 계정(예: 리스부채)이 있으면 둘 다 세고 이름 뒤에 (유동)/(비유동)을 붙임"""
    bs = [r for r in rows if r.get("sj_div") == "BS"]
    items, seen = [], set()
    for r, sec in zip(bs, _bs_sections(bs)):
        n = _norm_acc(r.get("account_nm"))
        if not any(w in n for w in DEBT_WORDS) or any(x in n for x in DEBT_EXCLUDE):
            continue
        if not include_lease and "리스" in n:
            continue
        v = _amount(r.get(column))
        # 같은 구역의 같은 이름은 중복으로 봄. 구역을 모르면 금액까지 같을 때만 중복
        key = (sec, n) if sec else (None, n, v)
        if v and key not in seen:
            seen.add(key)
            items.append((n, abs(v), sec))
    # 합계 계정이 세부 계정과 함께 잡혔으면(세부 합 ≥ 합계의 95%) 합계 계정을 뺌
    for g in [d for d in items if d[0] in DEBT_GENERIC]:
        rest = sum(v for n, v, sec in items if n not in DEBT_GENERIC and (not g[2] or sec in (g[2], None)))
        if rest >= g[1] * 0.95:
            items.remove(g)
    debt, names = [], [n for n, _, _ in items]
    for k, (n, v, sec) in enumerate(items):
        if names.count(n) > 1:
            n = f"{n}({sec})" if sec else f"{n}#{names[:k + 1].count(n)}"
        debt.append((n, v))
    cash, cseen = [], set()
    for r in bs:
        n = _norm_acc(r.get("account_nm"))
        if n in cseen or not (r.get("account_id") in CASH_IDS or n in CASH_NAMES):
            continue
        v = _amount(r.get(column))
        if v:
            cseen.add(n)
            cash.append((n, v))
    nci = next((_amount(r.get(column)) for r in bs
                if r.get("account_id") in NCI_IDS or _norm_acc(r.get("account_nm")) in NCI_NAMES), None)
    return debt, cash, nci


def liability_accounts(rows, column="thstrm_amount"):
    """점검용: 재무상태표에서 부채 관련 계정명과 금액(원). 이자부부채를 못 찾았을 때 보여줌"""
    out, seen = [], set()
    for r in rows:
        if r.get("sj_div") != "BS":
            continue
        n = _norm_acc(r.get("account_nm"))
        if n in seen or n in ("부채총계", "유동부채", "비유동부채", "부채와자본총계", "자본과부채총계"):
            continue
        if any(w in n for w in ("부채", "차입", "사채", "채무")) or "Liabilit" in (r.get("account_id") or ""):
            v = _amount(r.get(column))
            if v:
                seen.add(n)
                out.append((n, r.get("account_id"), v))
    return out


def _naver_market_cap(stock):
    """네이버 종목 정보에서 (현재가, 시가총액 억 원). 못 읽으면 None"""
    price, cap = None, None
    try:
        price = _num(json.loads(_http(f"https://m.stock.naver.com/api/stock/{stock}/basic")).get("closePrice"))
    except Exception:
        pass
    try:
        integ = json.loads(_http(f"https://m.stock.naver.com/api/stock/{stock}/integration"))
        for info in integ.get("totalInfos", []):
            if info.get("code") == "marketValue":
                txt = info.get("value", "").replace(",", "")
                jo, eok = re.search(r"(\d+)조", txt), re.search(r"(\d+)억", txt)
                if jo or eok:
                    cap = (int(jo.group(1)) * 10000 if jo else 0) + (int(eok.group(1)) if eok else 0)
                break
    except Exception:
        pass
    return price, cap


def ev_metrics(cap, debt, cash, nci, ebitda, op):
    """억 원 단위 숫자로 EV와 배수 계산"""
    net_debt = round(debt - cash, 1)
    ev = round(cap + net_debt + (nci or 0), 1)
    return {
        "순차입금(억원)": net_debt,
        "EV(억원)": ev,
        "EV/EBITDA(배)": round(ev / ebitda, 2) if ebitda and ebitda > 0 else None,
        "EV/영업이익(배)": round(ev / op, 2) if op and op > 0 else None,
        "순차입금/EBITDA(배)": round(net_debt / ebitda, 2) if ebitda and ebitda > 0 else None,
        "시가총액/EBITDA(배)": round(cap / ebitda, 2) if ebitda and ebitda > 0 else None,
    }


def _ltm_ebitda(name, corp, order):
    """최근 4개 분기(LTM) EBITDA·영업이익(억 원). 분기 보고서가 없으면 최근 연간.
    반환: dict(EBITDA, 영업이익, 감가상각비, 기간, 재무기준, 감가상각비 출처, 재무상태표 연·분기) 또는 error"""
    y = date.today().year

    def annual(yy):
        ann = _profitability(name, corp, yy, 4, order)
        if "error" in ann:
            return None
        z = ann["기간별"][0]["금액(억원)"]
        label = "연결" if "연결" in ann["기준"] else "별도"
        return {"EBITDA": z.get("EBITDA"), "영업이익": z.get("영업이익"), "감가상각비": z.get("감가상각비"),
                "기간": f"{yy}년 연간", "재무기준": label, "감가상각비 출처": [ann.get("감가상각비 출처")],
                "bs": (yy, 4), "order": FS_OPTIONS[label]}

    def ltm_of(yy):
        for q in (3, 2, 1):
            cur = _profitability(name, corp, yy, q, order)
            if "error" in cur or len(cur["기간별"]) < 2:
                continue
            a, b = cur["기간별"][0]["금액(억원)"], cur["기간별"][1]["금액(억원)"]
            label = "연결" if "연결" in cur["기준"] else "별도"
            ann = _profitability(name, corp, yy - 1, 4, FS_OPTIONS[label])
            if "error" in ann:
                return None
            z = ann["기간별"][0]["금액(억원)"]
            ltm = lambda k: round(z[k] + a[k] - b[k], 1) if all(k in d for d in (z, a, b)) else None
            return {"EBITDA": ltm("EBITDA"), "영업이익": ltm("영업이익"), "감가상각비": ltm("감가상각비"),
                    "기간": f"LTM({yy - 1}년 연간 + {yy}년 {REPORTS[q][1]} 누적 − {yy - 1}년 {REPORTS[q][1]} 누적)",
                    "재무기준": label, "감가상각비 출처": [cur.get("감가상각비 출처"), ann.get("감가상각비 출처")],
                    "bs": (yy, q), "order": FS_OPTIONS[label]}
        return None

    # 최신순: 올해 분기(LTM) → 작년 연간 → 작년 분기(LTM, 사업보고서가 나오기 전인 1~3월에 필요) → 재작년 연간
    for step in (lambda: ltm_of(y), lambda: annual(y - 1), lambda: ltm_of(y - 1), lambda: annual(y - 2)):
        found = step()
        if found:
            return found
    return {"error": "최근 재무제표에서 EBITDA를 계산하지 못했습니다."}


@mcp.tool()
def get_ev_ebitda(company: str, fs: str = "자동", include_lease: bool = True) -> dict:
    """EV/EBITDA 계산: 시가총액(네이버 실시간) + 순차입금(이자부부채 − 현금성자산, 최근 분기 말) + 비지배지분 = EV를
    최근 4개 분기(LTM) EBITDA로 나눕니다. EV/영업이익, 순차입금/EBITDA(빚을 몇 년 벌어 갚는지)도 함께 보여줍니다.
    빚이 많아 시가총액만 보면 싸 보이는 회사를 거를 때 씁니다.
    fs: 자동(연결 우선) | 연결 | 별도. include_lease: 리스부채를 차입금에 넣을지(기본 넣음 — EBITDA에 사용권자산 상각이 들어가므로).
    금액 단위 억 원."""
    name, corp, stock = _find(company)
    if not corp:
        return _not_found(company)
    f = {"cfs": "연결", "ofs": "별도", "auto": "자동", "개별": "별도"}.get((fs or "자동").strip().lower(), (fs or "자동").strip())
    e = _ltm_ebitda(name, corp, FS_OPTIONS.get(f, FS_OPTIONS["자동"]))
    if "error" in e:
        return {"회사": name, **e}

    yy, q = e["bs"]
    rows, _ = _full_fs(corp, yy, q, e["order"])
    if not rows:
        return {"회사": name, "error": f"{yy}년 {REPORTS[q][1]} 재무상태표를 찾지 못했습니다."}
    debt, cash, nci = pick_net_debt(rows, "thstrm_amount", include_lease)
    eok = lambda n: round(n / 1e8, 1)
    debt_eok, cash_eok = eok(sum(v for _, v in debt)), eok(sum(v for _, v in cash))
    nci_eok = eok(nci) if nci and e["재무기준"] == "연결" else None

    price, cap = _naver_market_cap(stock)
    cap_src = "네이버 시가총액(실시간)"
    if not cap:
        shares, rep = _issued_shares(corp)
        if price and shares:
            cap, cap_src = round(price * shares / 1e8, 1), f"현재가 × 발행주식수({rep}) — 이후 증자·병합은 빠졌을 수 있음"
    if not cap:
        return {"회사": name, "error": "시가총액을 가져오지 못했습니다(네이버 응답 없음)."}

    m = ev_metrics(cap, debt_eok, cash_eok, nci_eok, e["EBITDA"], e["영업이익"])
    flags = []
    if e["EBITDA"] is None:
        flags.append("감가상각비를 찾지 못해 EBITDA를 계산하지 못했습니다. EV/영업이익만 참고하세요.")
    elif e["EBITDA"] <= 0:
        flags.append("EBITDA가 0 이하라 EV/EBITDA가 의미 없습니다.")
    if m["순차입금(억원)"] < 0:
        flags.append(f"순현금 {abs(m['순차입금(억원)'])}억 원 — 현금이 빚보다 많아 EV가 시가총액보다 작습니다.")
    elif m["순차입금(억원)"] > cap:
        flags.append(f"순차입금이 시가총액의 {m['순차입금(억원)'] / cap:.1f}배입니다. 시가총액만 보면 실제보다 훨씬 싸 보입니다.")
    nd = m["순차입금/EBITDA(배)"]
    if nd is not None and nd > 4:
        flags.append(f"순차입금/EBITDA {nd}배 — 4배를 넘으면 빚 부담이 큰 편입니다.")
    if e["EBITDA"] and e["영업이익"] and e["EBITDA"] > 0 and e["영업이익"] < e["EBITDA"] * 0.3:
        flags.append("EBITDA의 70% 이상이 감가상각비입니다. 설비 유지 투자(CAPEX)가 계속 들어가는지 함께 보세요.")
    if any(isinstance(s, dict) and "주석" in str(s.get("출처", "")) for s in e["감가상각비 출처"]):
        flags.append("감가상각비 일부를 보고서 주석에서 자동으로 읽었습니다. 근거 숫자를 확인하세요.")
    diag = None
    if not debt:
        flags.insert(0, "이자부부채 계정을 하나도 찾지 못했습니다. 차입금이 정말 없는지 '부채 계정(점검용)'을 확인하세요. "
                        "차입금이 있다면 EV가 실제보다 작게 계산된 것입니다.")
        diag = {f"{n} [{i or '-'}]": eok(v) for n, i, v in liability_accounts(rows)}

    return {
        "회사": name,
        "기준": {"EBITDA": e["기간"], "재무상태표": f"{yy}년 {REPORTS[q][1]} 말", "재무제표": e["재무기준"],
               "시가총액": cap_src},
        "금액(억원)": {"시가총액": cap, "이자부부채": debt_eok, "현금성자산": cash_eok,
                    **({"비지배지분": nci_eok} if nci_eok else {}),
                    "EBITDA": e["EBITDA"], "영업이익": e["영업이익"], "감가상각비": e["감가상각비"]},
        "지표": m,
        "눈여겨볼 점": flags or ["특별한 신호는 없습니다."],
        "찾은 계정": {"이자부부채": {n: eok(v) for n, v in debt}, "현금성자산": {n: eok(v) for n, v in cash}},
        **({"부채 계정(점검용)": diag} if diag is not None else {}),
        "참고": ("EV = 시가총액 + 이자부부채(차입금·사채·전환사채" + ("·리스부채" if include_lease else "") + ") − 현금성자산"
               "(현금및현금성자산·단기금융상품 등) + 비지배지분(연결일 때). 장기금융상품·투자주식은 현금에 넣지 않았습니다. "
               "LTM = 직전 연간 + 올해 누적 − 작년 같은 기간 누적. 우선주 시가총액은 포함하지 않습니다. " + LEGAL),
    }


# ================================================================ 10. 회계 이상 신호 점검

EXTRA_ACCOUNTS = {
    "매출채권": (("BS",), ["ifrs-full_TradeAndOtherCurrentReceivables", "ifrs-full_CurrentTradeReceivables",
                         "dart_ShortTermTradeReceivable"],
             ["매출채권및기타채권", "매출채권및기타유동채권", "매출채권", "단기매출채권", "매출채권및기타수취채권"]),
    "재고자산": (("BS",), ["ifrs-full_Inventories"], ["재고자산"]),
    "자본금": (("BS",), ["ifrs-full_IssuedCapital"], ["자본금"]),
}
_ANN_COLS = ["thstrm_amount", "frmtrm_amount", "bfefrmtrm_amount"]


def annual_values(rows):
    """연간 전체 재무제표 rows → 3개년 [{항목: 원}] (당기, 전기, 전전기 순)"""
    acc = {**ACCOUNTS, **EXTRA_ACCOUNTS}
    vals = pick_accounts(rows, _ANN_COLS, acc)
    out = [{k: v[i] for k, v in vals.items() if v[i] is not None} for i in range(3)]
    for i, col in enumerate(_ANN_COLS):
        debt, cash, _ = pick_net_debt(rows, col)
        if debt or cash:
            out[i]["_차입금"] = sum(v for _, v in debt)
            out[i]["_현금"] = sum(v for _, v in cash)
    return out


def merge_years(reports):
    """[(사업연도, 3개년 값)] 최신부터 → ({연도: 값}, 재작성 목록). 같은 해는 최신 보고서 값을 씀"""
    years, restated = {}, []
    for yy, vals in reports:
        for back, v in enumerate(vals):
            if not v:
                continue
            y = yy - back
            if y not in years:
                years[y] = dict(v)
                continue
            for k in ("매출액", "영업이익", "당기순이익", "자본총계"):
                a, b = years[y].get(k), v.get(k)
                if a is not None and b is not None and abs(a - b) > max(abs(a), 1e8) * 0.01:
                    restated.append(f"{y}년 {k}: 처음 보고 {round(b / 1e8, 1)}억 → 나중 보고 {round(a / 1e8, 1)}억")
    return years, restated


def anomaly_checks(years, restated):
    """연도별 값(원) → 점검 결과 목록 [{점검, 판정, 근거}]"""
    ys = sorted(years)
    V = [years[y] for y in ys]
    eok = lambda n: None if n is None else round(n / 1e8, 1)
    checks = []

    def add(name, ok, why):
        checks.append({"점검": name, "판정": "주의" if ok is False else "양호" if ok else "자료 부족", "근거": why})

    # 1. 데이터 정합성: 자산 = 부채 + 자본
    bad = [str(y) for y, v in zip(ys, V) if None not in (v.get("자산총계"), v.get("부채총계"), v.get("자본총계"))
           and abs(v["자산총계"] - v["부채총계"] - v["자본총계"]) > abs(v["자산총계"]) * 0.005]
    has = any(None not in (v.get("자산총계"), v.get("부채총계"), v.get("자본총계")) for v in V)
    add("데이터 정합성(자산 = 부채 + 자본)", (not bad) if has else None,
        f"맞지 않는 해: {', '.join(bad)} — DART 원자료나 계정 선택 오류 가능" if bad else "모든 해 일치")
    # 2. 매출 - 매출원가 = 매출총이익 검산
    bad = [str(y) for y, v in zip(ys, V) if None not in (v.get("매출액"), v.get("매출원가"), v.get("매출총이익"))
           and abs(v["매출액"] - abs(v["매출원가"]) - v["매출총이익"]) > abs(v["매출액"]) * 0.01]
    has = any(None not in (v.get("매출액"), v.get("매출원가"), v.get("매출총이익")) for v in V)
    add("데이터 정합성(매출 − 원가 = 매출총이익)", (not bad) if has else None,
        f"맞지 않는 해: {', '.join(bad)}" if bad else "모든 해 일치" if has else "매출원가·매출총이익 계정이 없는 회사")
    # 3. 재작성
    add("과거 숫자 재작성", not restated, "; ".join(restated[:5]) if restated else "겹치는 해의 숫자가 같음")
    # 4. 이익의 질: 누적 순이익 대비 누적 영업현금흐름, 최근 발생액 비율
    pairs = [(v.get("당기순이익"), v.get("영업현금흐름")) for v in V if None not in (v.get("당기순이익"), v.get("영업현금흐름"))]
    if pairs:
        ni, ocf = sum(p[0] for p in pairs), sum(p[1] for p in pairs)
        r = ocf / ni if ni > 0 else None
        add(f"이익의 현금화({len(pairs)}년 누적)", None if r is None else r >= 0.7,
            f"누적 순이익 {eok(ni)}억, 누적 영업현금흐름 {eok(ocf)}억" + (f" → {r:.2f}배(0.7배 미만이면 주의)" if r is not None else " (누적 적자)"))
    last, prev = V[-1], V[-2] if len(V) > 1 else {}
    ta = [x for x in (last.get("자산총계"), prev.get("자산총계")) if x]
    if None not in (last.get("당기순이익"), last.get("영업현금흐름")) and ta:
        acc = (last["당기순이익"] - last["영업현금흐름"]) / (sum(ta) / len(ta))
        add(f"{ys[-1]}년 발생액 비율((순이익−영업현금흐름)÷평균자산)", acc <= 0.1,
            f"{acc * 100:.1f}% (10% 넘으면 장부 이익이 현금보다 크게 앞섬)")
    bad = [str(y) for y, v in zip(ys, V) if (v.get("영업이익") or 0) > 0 and (v.get("영업현금흐름") or 0) < 0]
    add("흑자인데 영업현금흐름 마이너스", not bad, f"해당 연도: {', '.join(bad)}" if bad else "없음")
    # 5·6. 매출채권·재고가 매출보다 빨리 느는지
    for k, label in (("매출채권", "매출채권"), ("재고자산", "재고")):
        a1, a0, s1, s0 = last.get(k), prev.get(k), last.get("매출액"), prev.get("매출액")
        ga, gs = ds.growth(a1, a0), ds.growth(s1, s0)
        if ga is None or gs is None:
            add(f"{label} 증가 vs 매출 증가", None, f"{label} 또는 매출 자료 부족")
            continue
        days = [ds.ratio(v.get(k), v.get("매출액"), 365) for v in V]
        hist = [d for d in days[:-1] if d is not None]
        why = f"{ys[-1]}년 {label} {ga:+.0f}%, 매출 {gs:+.0f}%"
        if days[-1] is not None and hist:
            why += f" / 매출 대비 {label} 일수 {days[-1]:.0f}일(이전 중앙값 {statistics.median(hist):.0f}일)"
        add(f"{label} 증가 vs 매출 증가", ga - gs <= 20, why + " — 차이 20%p 넘으면 주의")
    # 7. 영업외 이익 의존
    bad = [str(y) for y, v in zip(ys, V) if (v.get("영업이익") or 0) > 0 and (v.get("당기순이익") or 0) > v["영업이익"] * 1.5]
    add("순이익이 영업이익보다 훨씬 큰 해", not bad,
        f"{', '.join(bad)} — 자산 매각·평가이익 등 일회성 이익 확인" if bad else "없음")
    # 8. 자본잠식
    eq, cap = last.get("자본총계"), last.get("자본금")
    if eq is not None and cap:
        rate = (cap - eq) / cap * 100
        add("자본잠식", eq >= cap, "완전 자본잠식(자본총계 0 이하)" if eq <= 0 else
            f"자본잠식률 {rate:.0f}%(50% 이상이면 관리종목 사유)" if eq < cap else f"자본총계가 자본금의 {eq / cap:.1f}배")
    # 9. 현금과 차입금이 동시에 많은지
    c, d, a = last.get("_현금"), last.get("_차입금"), last.get("자산총계")
    if c is not None and d is not None and a:
        add("현금·차입금 동시 과다", not (c / a > 0.2 and d / a > 0.2),
            f"현금성자산 {c / a * 100:.0f}%, 이자부부채 {d / a * 100:.0f}% (자산 대비, 둘 다 20% 넘으면 자금 쓰임새 확인)")
    # 10. 비율이 과거와 동떨어졌는지(강건 z점수, 최소 폭 바닥값 둠)
    series = {
        "매출총이익률(%)": ([ds.ratio(v.get("매출총이익") if v.get("매출총이익") is not None else (
            v["매출액"] - abs(v["매출원가"]) if None not in (v.get("매출액"), v.get("매출원가")) else None),
            v.get("매출액"), 100) for v in V], 1.0, 3),
        "영업이익률(%)": ([ds.ratio(v.get("영업이익"), v.get("매출액"), 100) for v in V], 1.0, 3),
        "매출채권 회수일수": ([ds.ratio(v.get("매출채권"), v.get("매출액"), 365) for v in V], 5.0, 15),
        "재고 보유일수": ([ds.ratio(v.get("재고자산"), abs(v["매출원가"]) if v.get("매출원가") else None, 365) for v in V], 5.0, 15),
    }
    odd = []
    for label, (xs, floor, min_gap) in series.items():
        hist = [x for x in xs[:-1] if x is not None]
        x = xs[-1]
        if x is None or len(hist) < 3:
            continue
        med = statistics.median(hist)
        z = (x - med) / max(ds.robust_scale(hist) or 0, floor)
        if abs(z) >= 3 and abs(x - med) >= min_gap:
            odd.append(f"{label} {x:.1f}(이전 중앙값 {med:.1f}, z {z:+.1f})")
    add("최근 비율이 과거와 동떨어짐", not odd, "; ".join(odd) if odd else "매출총이익률·영업이익률·회수일수·재고일수 모두 과거 범위 안")
    return checks


@mcp.tool()
def check_financial_anomalies(company: str, fs: str = "자동") -> dict:
    """최근 5개 사업연도 전체 재무제표로 회계 이상 신호와 데이터 오류를 점검합니다.
    데이터 정합성(자산=부채+자본, 매출총이익 검산), 과거 숫자 재작성, 이익의 현금화(누적 영업현금흐름÷순이익),
    발생액 비율, 흑자인데 현금흐름 마이너스, 매출채권·재고가 매출보다 빨리 느는지, 영업외 이익 의존,
    자본잠식, 현금·차입금 동시 과다, 과거와 동떨어진 비율(강건 z점수)을 봅니다.
    fs: 자동(연결 우선) | 연결 | 별도. 금액 단위 억 원."""
    name, corp, _ = _find(company)
    if not corp:
        return _not_found(company)
    f = {"cfs": "연결", "ofs": "별도", "auto": "자동", "개별": "별도"}.get((fs or "자동").strip().lower(), (fs or "자동").strip())
    order = FS_OPTIONS.get(f, FS_OPTIONS["자동"])
    latest, label = None, None
    for y in (date.today().year, date.today().year - 1, date.today().year - 2):
        rows, label = _full_fs(corp, y, 4, order)
        if rows:
            latest = (y, rows)
            break
    if not latest:
        return {"회사": name, "error": "최근 3년 사업보고서 전체 재무제표를 찾지 못했습니다(금융업·최근 상장사는 없을 수 있음)."}
    reports = [(latest[0], annual_values(latest[1]))]
    # 2년 전 보고서도 같은 기준(연결/별도)으로 받아 5개년을 만들고, 겹치는 해로 재작성 여부를 봄
    old, _ = _full_fs(corp, latest[0] - 2, 4, (("CFS" if label == "연결" else "OFS", label),))
    if old:
        reports.append((latest[0] - 2, annual_values(old)))
    years, restated = merge_years(reports)
    if not years:
        return {"회사": name, "error": "재무제표에서 필요한 계정을 찾지 못했습니다."}
    ys = sorted(years)
    checks = anomaly_checks(years, restated)
    eok = lambda n: None if n is None else round(n / 1e8, 1)
    table = [{"연도": y, **{k: eok(years[y].get(k)) for k in
                          ("매출액", "매출원가", "영업이익", "당기순이익", "영업현금흐름", "매출채권", "재고자산",
                           "자산총계", "부채총계", "자본총계", "자본금")}} for y in ys]
    warn = [c for c in checks if c["판정"] == "주의"]
    return {
        "회사": name,
        "기준": f"{ys[0]}~{ys[-1]}년 사업보고서({label}재무제표)",
        "한줄 요약": (f"점검 {len(checks)}개 중 주의 {len(warn)}개" + (f": {', '.join(c['점검'] for c in warn)}" if warn else "")),
        "점검 결과": checks,
        "연도별 금액(억원)": table,
        "참고": ("'주의'는 확인해 볼 신호일 뿐 분식이나 부실의 증거가 아닙니다. 업종 특성(수주산업의 매출채권, 유통업의 재고 등)과 "
               "공시·감사의견을 함께 보세요. "
               "같은 해 숫자는 최근 보고서(재작성 반영) 값을 씁니다. " + LEGAL),
    }


# ================================================================ 11. 동종 업체와 비교

PEER_METRICS = [  # (이름, 높을수록 좋음?)
    ("매출 증가율(%)", True), ("영업이익률(%)", True), ("순이익률(%)", True), ("ROE(%)", True),
    ("부채비율(%)", False), ("PER(배)", False), ("POR(배)", False), ("PBR(배)", False),
]
_MULTI_KEYS = {"매출액": ("매출액", "수익(매출액)", "영업수익"), "영업이익": ("영업이익", "영업이익(손실)"),
               "당기순이익": ("당기순이익", "당기순이익(손실)"), "부채총계": ("부채총계",), "자본총계": ("자본총계",)}


def multi_accounts(rows):
    """fnlttMultiAcnt rows → {corp_code: {항목: 당기 원, '_전기매출': 원, '_기준': 연결/별도}} (연결 우선)"""
    raw = {}
    for r in rows:
        acc = (r.get("account_nm") or "").replace(" ", "")
        key = next((k for k, names in _MULTI_KEYS.items() if acc in names), None)
        if not key:
            continue
        d = raw.setdefault(r.get("corp_code"), {}).setdefault(r.get("fs_div"), {})
        d.setdefault(key, _amount(r.get("thstrm_amount")))
        if key == "매출액":
            d.setdefault("_전기매출", _amount(r.get("frmtrm_amount")))
    out = {}
    for c, d in raw.items():
        fs = "CFS" if d.get("CFS") else "OFS"
        out[c] = {**d.get(fs, {}), "_기준": "연결" if fs == "CFS" else "별도"}
    return out


def peer_metrics(v, cap):
    """재무(원)·시가총액(억 원) → 비교 지표"""
    rev, op, ni, eq, debt = (v.get(k) for k in ("매출액", "영업이익", "당기순이익", "자본총계", "부채총계"))
    capw = cap * 1e8 if cap else None
    pos = lambda x: x if x and x > 0 else None
    return {
        "매출 증가율(%)": ds.growth(rev, v.get("_전기매출")),
        "영업이익률(%)": ds.ratio(op, rev, 100),
        "순이익률(%)": ds.ratio(ni, rev, 100),
        "ROE(%)": ds.ratio(ni, pos(eq), 100),
        "부채비율(%)": ds.ratio(debt, pos(eq), 100),
        "PER(배)": ds.ratio(capw, pos(ni)),
        "POR(배)": ds.ratio(capw, pos(op)),
        "PBR(배)": ds.ratio(capw, pos(eq)),
    }


def peer_compare(target, peers):
    """target: {지표: 값}, peers: [{지표: 값}] → 지표별 비교"""
    out = {}
    for k, higher in PEER_METRICS:
        xs = [p.get(k) for p in peers if p.get(k) is not None]
        x = target.get(k)
        row = {"이 회사": ds.rnd(x, 2), "동종 중앙값": ds.rnd(ds.pctile(xs, 50), 2), "동종 평균": ds.rnd(sum(xs) / len(xs), 2) if xs else None,
               "동종 하위25%~상위25%": [ds.rnd(ds.pctile(xs, 25), 2), ds.rnd(ds.pctile(xs, 75), 2)] if xs else None,
               "비교 회사 수": len(xs)}
        if x is None:
            row["판정"] = "계산 불가(적자·자본잠식 등)"
        elif len(xs) < 2:
            row["판정"] = "비교 회사 부족"
        else:
            pr = ds.pct_rank(x, xs)
            good = pr if higher else 100 - pr
            row["동종 내 백분위"] = round(pr)
            row["판정"] = "동종보다 좋음" if good >= 75 else "동종보다 나쁨" if good <= 25 else "동종과 비슷"
            z = ds.robust_z(x, xs)
            if z is not None and abs(z) >= 3:
                row["판정"] += f" (동떨어진 값, 강건 z {z:+.1f})"
        out[k] = row
    return out


def peer_outliers(names, mets):
    """{지표: [사분위 범위를 크게 벗어난 회사]}. 회사가 4곳 미만이면 보지 않는다."""
    out = {}
    for k, _ in PEER_METRICS:
        xs = [(n, m.get(k)) for n, m in zip(names, mets) if m.get(k) is not None]
        lo, hi = ds.iqr_bounds([x for _, x in xs])
        o = [n for n, x in xs if x < lo or x > hi] if lo is not None and len(xs) >= 4 else []
        if o:
            out[k] = o
    return out or None


def _naver_peers(stock):
    """네이버 종목 정보의 동일업종 비교 목록(있을 때만). [(종목코드, 이름)]"""
    try:
        integ = json.loads(_http(f"https://m.stock.naver.com/api/stock/{stock}/integration"))
    except Exception:
        return []
    for k, v in integ.items():
        if "industry" in k.lower() and isinstance(v, list):
            return [(i.get("itemCode"), i.get("stockName")) for i in v
                    if isinstance(i, dict) and i.get("itemCode") and i.get("itemCode") != stock][:10]
    return []


@mcp.tool()
def compare_peers(company: str, peers: str = "", year: int = 0) -> dict:
    """회사를 동종 업체들과 통계로 비교합니다(최근 사업보고서 + 네이버 실시간 시가총액).
    매출 증가율·영업이익률·순이익률·ROE·부채비율·PER·POR(시총÷영업이익)·PBR을 동종 중앙값·평균·사분위와 견주고
    동종 내 백분위와 '좋음/비슷/나쁨'을 판정합니다. 업종에서 동떨어진 회사(이상값)도 표시합니다.
    peers: 비교할 회사 이름이나 종목코드를 쉼표로(예: '에코프로비엠, 엘앤에프, 포스코퓨처엠'), 최대 15곳.
    비우면 네이버의 동일업종 목록을 시도합니다. year: 사업연도(0이면 최근)."""
    name, corp, stock = _find(company)
    if not corp:
        return _not_found(company)
    found, missing, src = [], [], "직접 입력"
    if peers.strip():
        for p in [x.strip() for x in re.split(r"[,;\n/]+", peers) if x.strip()][:15]:
            try:
                row = _find(p)
            except AmbiguousCompany as ex:
                missing.append(str(ex))
                continue
            (found if row[1] and row[1] != corp else missing).append(row if row[1] else p)
    else:
        src = "네이버 동일업종 목록"
        for code, _ in _naver_peers(stock):
            row = _find(code)
            if row[1] and row[1] != corp:
                found.append(row)
    found = list(dict.fromkeys(found))
    if len(found) < 2:
        return {"회사": name, "error": "비교할 회사가 2곳 이상 필요합니다. peers에 동종 회사 이름을 쉼표로 넣어 주세요"
                                      "(예: peers='에코프로비엠, 엘앤에프, 포스코퓨처엠').",
                "못 찾은 이름": [m for m in missing if isinstance(m, str)] or None}
    corps = [(name, corp, stock)] + found
    codes = ",".join(c[1] for c in corps)
    data, yy = None, None
    for y in ([year] if year else [date.today().year - 1, date.today().year - 2]):
        data = _dart("fnlttMultiAcnt.json", corp_code=codes, bsns_year=str(y), reprt_code="11011")
        fin = multi_accounts(data["list"]) if data else {}
        if fin.get(corp):
            yy = y
            break
    if not yy:
        return {"회사": name, "error": "사업보고서 주요 계정을 찾지 못했습니다. year를 지정해 보세요."}
    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(8) as ex:
        caps = list(ex.map(lambda c: _naver_market_cap(c[2])[1], corps))
        infos = list(ex.map(lambda c: _dart("company.json", corp_code=c[1]) or {}, corps))
    table, mets = [], []
    for (n, c, s), cap, info in zip(corps, caps, infos):
        v = fin.get(c)
        m = peer_metrics(v, cap) if v else {}
        mets.append(m)
        table.append({"회사": n, "종목코드": s, "업종코드": info.get("induty_code"), "기준": v.get("_기준") if v else None,
                      "시가총액(억)": cap, "매출액(억)": round(v["매출액"] / 1e8, 1) if v and v.get("매출액") else None,
                      **{k: ds.rnd(x, 1) for k, x in m.items()}})
    flags = []
    no_fin = [t["회사"] for t in table[1:] if t["기준"] is None]
    if no_fin:
        flags.append(f"{yy}년 사업보고서가 없어 빠진 회사: {', '.join(no_fin)}")
    ind = (table[0].get("업종코드") or "")[:3]
    other = [t["회사"] for t in table[1:] if ind and (t.get("업종코드") or "")[:3] != ind]
    if other:
        flags.append(f"업종코드(앞 3자리)가 이 회사({ind})와 다른 곳: {', '.join(other)} — 정말 같은 업종인지 확인하세요.")
    if len({t["기준"] for t in table if t["기준"]}) > 1:
        flags.append("연결·별도 재무제표가 섞여 있습니다(지주사·자회사 많은 회사는 차이가 큼).")
    return {
        "회사": name,
        "기준": f"{yy}년 사업보고서, 시가총액은 네이버 실시간",
        "비교 대상": f"{src} {len(found)}곳",
        "지표별 비교": peer_compare(mets[0], mets[1:]),
        "회사별 표": table,
        "동종 안의 이상값(사분위 범위 밖)": peer_outliers([t["회사"] for t in table[1:]], mets[1:]),
        "눈여겨볼 점": flags or None,
        "못 찾은 이름": [m for m in missing if isinstance(m, str)] or None,
        "참고": ("중앙값을 주로 보세요(소수 회사의 극단값에 평균이 쉽게 끌려감). PER·POR·PBR은 적자·자본잠식이면 비웁니다. "
               "동종 내 백분위는 비교 회사 중 이 회사보다 값이 작은 곳의 비율입니다(PER·부채비율처럼 낮을수록 좋은 지표는 백분위가 낮을수록 좋음). "
               "'좋음/나쁨'은 동종 내 상위·하위 25% 기준이며, 비교 회사가 적으면 통계가 흔들립니다. 업종코드는 DART 표준산업분류입니다. "
               + LEGAL),
    }


# ================================================================ 빚 한눈에 보기

# OpenDART 정기보고서 주요정보: 채무증권 잔액 (경로, 이름)
DEBT_SEC_APIS = [
    ("cprndNrdmpBlce.json", "회사채 미상환 잔액"),
    ("entrprsBilScritsNrdmpBlce.json", "기업어음(CP) 미상환 잔액"),
    ("srtpdPsndbtNrdmpBlce.json", "단기사채 미상환 잔액"),
    ("newCaplScritsNrdmpBlce.json", "신종자본증권 미상환 잔액"),
    ("cndlCaplScritsNrdmpBlce.json", "조건부자본증권 미상환 잔액"),
]
_SEC_LABEL = {
    "remndr_exprtn1": "구분", "remndr_exprtn2": "구분2", "de10_below": "10일 이하",
    "de10_excess_de30_below": "10~30일", "de30_excess_de90_below": "30~90일",
    "de90_excess_de180_below": "90~180일", "de180_excess_yy1_below": "180일~1년",
    "yy1_below": "1년 이하", "yy1_excess_yy2_below": "1~2년", "yy2_excess_yy3_below": "2~3년",
    "yy3_excess_yy4_below": "3~4년", "yy4_excess_yy5_below": "4~5년", "yy5_excess_yy10_below": "5~10년",
    "yy10_excess": "10년 초과", "yy3_excess": "3년 초과", "yy5_excess": "5년 초과", "yy5_excess_yy10_below_": "5~10년",
    "yy10_excess_yy20_below": "10~20년", "yy20_excess_yy30_below": "20~30년", "yy30_excess": "30년 초과",
    "sm": "합계",
}
_SEC_SKIP = {"rcept_no", "corp_cls", "corp_code", "corp_name", "stlm_dt"}

# 보고서 이후 수시공시 중 빚과 관련된 제목
DEBT_TITLES = ("단기차입금증가", "장기차입금", "채무보증", "타인에대한채무보증", "담보제공", "사채권발행", "사채발행",
               "전환사채", "신주인수권부사채", "교환사채", "기한의이익상실", "부도", "연체", "회생", "어음", "채무인수",
               "사채원리금", "만기전사채취득", "자기전환사채")
LENDER_RE = re.compile(r"[가-힣A-Za-z&()]{2,25}?(?:저축은행|은행|파이낸스대부|캐피탈대부|대부|캐피탈|파이낸스|증권|자산운용|금고|신협|농협|수협|"
                       r"보험|공사|공단|투자조합|조합|인베스트먼트|파트너스)")
NONBANK_WORDS = ("대부", "저축은행", "캐피탈", "파이낸스", "조합", "파트너스", "인베스트먼트")


def _note_snippets(full, keywords, window=900, max_hits=12):
    """보고서 원문에서 키워드 주변 글(겹치면 합침)"""
    spans = []
    for kw in keywords:
        for m in re.finditer(re.escape(kw), full):
            spans.append((max(0, m.start() - 150), min(len(full), m.end() + window), kw))
    spans.sort()
    merged = []
    for a, b, kw in spans:
        if merged and a <= merged[-1][1]:
            merged[-1][1] = max(merged[-1][1], b)
            merged[-1][2].add(kw)
        else:
            merged.append([a, b, {kw}])
    return [{"키워드": sorted(k), "내용": re.sub(r"\n\s*\|\s*", " | ", full[a:b])} for a, b, k in merged[:max_hits]]


def debt_flags(st_debt, cash, total_debt, lenders, overdue_lines, events):
    """상환 압박·위험 신호 문장 목록 (억 원 단위 입력)"""
    out = []
    if st_debt and cash is not None:
        if cash <= 0:
            out.append(f"1년 안에 갚을 이자부부채 {st_debt}억 원인데 현금성자산이 사실상 없습니다.")
        elif st_debt / cash >= 2:
            out.append(f"1년 안에 갚을 이자부부채 {st_debt}억 원이 현금성자산 {cash}억 원의 {st_debt / cash:.1f}배입니다. "
                       "차환(만기 연장·새 대출)이 안 되면 자금이 막힙니다.")
        elif st_debt / cash >= 1:
            out.append(f"1년 안에 갚을 이자부부채({st_debt}억 원)가 현금성자산({cash}억 원)보다 많습니다.")
    if total_debt and st_debt and st_debt / total_debt >= 0.8:
        out.append(f"이자부부채의 {st_debt / total_debt * 100:.0f}%가 1년 안에 만기입니다(단기 의존).")
    nb = [l for l in lenders if any(w in l for w in NONBANK_WORDS)]
    if nb:
        out.append("비은행·대부·조합 차입처가 보입니다: " + ", ".join(nb[:8]) + " — 은행 대출이 막혔을 수 있다는 신호입니다.")
    if overdue_lines:
        out.append("연체·만기 미상환 관련 문장이 있습니다. 아래 '연체 관련 문장'을 확인하세요.")
    bad = [e for e in events if any(w in e["제목"] for w in ("기한의이익상실", "부도", "연체", "회생"))]
    if bad:
        out.append("보고서 이후 위험 공시: " + ", ".join(f"{e['날짜']} {e['제목']}" for e in bad[:5]))
    return out


@mcp.tool()
def get_debt_overview(company: str, fs: str = "자동") -> dict:
    """빚 한눈에 보기: 은행 차입금·CB·BW·회사채·CP·단기사채·리스를 한 번에 정리합니다.
    1) 최근 분기 재무상태표의 이자부부채(계정별, 1년 안 만기 구분)와 현금성자산
    2) 정기보고서의 회사채·CP·단기사채·신종자본증권 미상환 잔액(만기 구간별)
    3) 보고서 주석에서 차입처(은행·대부업 등)·이자율·담보·채무보증·연체 문장
    4) 보고서 이후 나온 차입·사채·담보·보증·기한이익상실 공시
    5) 상환 압박 신호(단기 부채 ÷ 현금, 비은행 차입, 연체 등)
    fs: 자동(연결 우선) | 연결 | 별도. 금액 단위 억 원."""
    name, corp, stock = _find(company)
    if not corp:
        return _not_found(company)
    order = FS_OPTIONS.get(fs, FS_OPTIONS["자동"])
    y = date.today().year
    rows = label = period = None
    for yy, q in ((y, 3), (y, 2), (y, 1), (y - 1, 4), (y - 1, 3)):
        rows, label = _full_fs(corp, yy, q, order)
        if rows:
            period = (yy, q)
            break
    if not rows:
        return {"회사": name, "error": "최근 재무제표를 찾지 못했습니다."}
    yy, q = period
    eok = lambda n: round(n / 1e8, 1)

    # 1) 이자부부채
    debt, cash, _ = pick_net_debt(rows, "thstrm_amount", True)
    # 재무상태표 순서대로 읽어 각 계정이 유동부채·비유동부채 중 어디 밑에 있는지 기록
    bs, where = [r for r in rows if r.get("sj_div") == "BS"], {}
    for r, section in zip(bs, _bs_sections(bs)):
        if section:
            where.setdefault(_norm_acc(r.get("account_nm")), section)
    debt_rows, st, lt = [], 0, 0
    for n, v in debt:
        if n in where:
            short = where[n] == "유동"
        else:
            short = any(w in n for w in ("단기", "유동")) and "비유동" not in n
        debt_rows.append({"계정": n, "금액(억원)": eok(v), "만기": "1년 안" if short else "1년 넘게"})
        if short:
            st += v
        else:
            lt += v
    cash_eok = eok(sum(v for _, v in cash))
    total = eok(st + lt)

    # 2) 채무증권 잔액
    sec, sec_failed = {}, []
    code = REPORTS[q][0]
    for path, title in DEBT_SEC_APIS:
        data, failed = None, False
        for yr, cd in ((yy, code), (yy - 1, "11011")):
            try:
                data = _dart(path, corp_code=corp, bsns_year=str(yr), reprt_code=cd)
            except Exception:
                data, failed = None, True
            if data and data.get("list"):
                break
        if failed and not (data and data.get("list")):
            sec_failed.append(title)
        if not data or not data.get("list"):
            continue
        items = []
        for r in data["list"]:
            row = {}
            for k, v in r.items():
                if k in _SEC_SKIP or v in (None, "", "-"):
                    continue
                n = _amount(v) if k not in ("remndr_exprtn1", "remndr_exprtn2") else None
                row[_SEC_LABEL.get(k, k)] = round(n / 1e8, 1) if n is not None and abs(n) >= 1e6 else (n if n is not None else v)
            if any(isinstance(x, (int, float)) and x for x in row.values()):
                items.append(row)
        if items:
            sec[title] = items

    # 3) 주석
    text, rep_title = _report_doc(corp, yy, q)
    notes, lenders, overdue = [], [], []
    if text:
        notes = _note_snippets(text, ["차입처", "담보로 제공", "담보제공자산", "지급보증", "채무보증", "기한의 이익"])
        seen = set()
        for sn in notes:
            for m in LENDER_RE.finditer(sn["내용"]):
                l = m.group(0).strip("() ")
                if len(l) >= 3 and l not in seen and not l.startswith(("기타", "합계", "당사", "회사")):
                    seen.add(l)
                    lenders.append(l)
        for m in re.finditer(r"[^.\n]{0,160}(만기가 도래하였으나|상환되지 않|연체이자율이 적용|연체되|연체 중|기한의 ?이익을 상실하였|기한의 ?이익이 상실되었|기한이익이 상실되었)[^.\n]{0,160}", text):
            s = m.group(0).strip()
            if s not in overdue:
                overdue.append(s)

    # 4) 보고서 이후 공시
    mm = {4: 12, 3: 9, 2: 6, 1: 3}[q]
    since = date(yy, mm, 28)
    days = max(30, (date.today() - since).days + 5)
    events = [e for e in _list_disclosures(corp, days, [t for t in DEBT_TITLES])
              if (_date(e["날짜"]) or date.today()) > since]

    flags = debt_flags(eok(st), cash_eok, total, lenders, overdue, events)
    return {
        "회사": name, "기준": f"{yy}년 {REPORTS[q][1]} · {label}", "보고서": rep_title,
        "요약(억원)": {"이자부부채 합계": total, "1년 안 만기": eok(st), "1년 넘게": eok(lt),
                    "현금성자산": cash_eok, "순차입금": round(total - cash_eok, 1)},
        "이자부부채(계정별)": debt_rows or None,
        "채무증권 미상환 잔액(억원)": sec or ("조회 실패로 확인 못 함" if sec_failed else "정기보고서에 회사채·CP·단기사채 잔액 없음"),
        **({"조회에 실패한 항목(없다는 뜻이 아님)": sec_failed} if sec_failed else {}),
        "차입처": lenders or None,
        "연체 관련 문장": overdue[:8] or None,
        "주석 발췌(차입처·담보·보증)": notes or None,
        "보고서 이후 빚 관련 공시": events[:30] or None,
        "눈여겨볼 점": flags or None,
        "참고": ("이자부부채는 재무상태표 계정명으로 고른 것이라 회사마다 이름이 달라 빠지거나 겹칠 수 있습니다. "
               "CB·BW 회차별 잔액·전환가는 get_cb_status를, 주석 전체는 공시 서버의 get_property_notes·get_disclosure_text(keyword)를 쓰세요. "
               "보고서 사이에 생긴 소액 대출은 공시 의무가 없어 다음 보고서에서야 보입니다. " + LEGAL),
    }


# ================================================================ 실행

if __name__ == "__main__":
    mcp.run(transport="streamable-http")
