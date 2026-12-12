"""개별기업분석 MCP 서버 (Render 배포용)
상장사 자금조달(CB·유상증자) 분석 도구 모음. 표준 라이브러리 + mcp만 사용.
필요 환경변수: DART_API_KEY, (선택) PORT

도구
  1. get_cb_status           미전환 전환사채 회차별 잔액·현재 전환가·전환 가능 주식 수
  2. get_rights_issue_timeline  유상증자 정정 이력(납입일·발행가·대상자 변경)과 6개월 납입 기한
  3. calc_dilution           유증·CB 전부 반영한 주식 수와 희석률
  4. calc_cb_buy_limits      5% 대량보유·최대주주 기준 CB 매수 한도
  5. estimate_issue_price    제3자배정 발행가 추정(증권발행공시규정 제5-18조 제2항 방식)
  6. get_cb_holders          임원·주요주주/대량보유 보고서로 CB 보유자와 회차 추정
"""
import io
import json
import math
import os
import re
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
import zipfile
from datetime import date, datetime, timedelta
from fractions import Fraction

from mcp.server.fastmcp import FastMCP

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


def _dart_error(raw):
    """DART가 zip 대신 보낸 오류 응답을 읽기 쉬운 문장으로"""
    txt = raw[:500].decode("utf-8", "ignore")
    code = re.search(r"<status>(\d+)</status>|\"status\"\s*:\s*\"(\d+)\"", txt)
    msg = re.search(r"<message>([^<]+)</message>|\"message\"\s*:\s*\"([^\"]+)\"", txt)
    c = next((g for g in (code.groups() if code else ()) if g), "?")
    m = next((g for g in (msg.groups() if msg else ()) if g), txt.strip()[:200])
    hint = {"010": "등록되지 않은 인증키입니다. Render의 DART_API_KEY 값을 다시 확인하세요.",
            "011": "사용할 수 없는 인증키입니다.", "012": "접근할 수 없는 IP입니다.",
            "020": "DART 하루 요청 한도를 넘었습니다. 내일 다시 시도하세요.",
            "800": "DART 시스템 점검 중입니다.", "901": "인증키 기간이 만료됐습니다."}.get(c, "")
    return f"DART 오류 {c}: {m} {hint}".strip()


def _dart(path, **params):
    """OpenDART JSON 호출. 데이터 없으면 None"""
    params["crtfc_key"] = _key()
    data = json.loads(_http(f"{DART}/{path}", params))
    if data.get("status") != "000":
        return None
    return data


_CORPS = None


def _corps():
    """상장사 목록 [(회사명, corp_code, 종목코드)] — 첫 호출 때 한 번만 내려받음"""
    global _CORPS
    if _CORPS is None:
        raw = _http(f"{DART}/corpCode.xml", {"crtfc_key": _key()}, timeout=60)
        if not raw.startswith(b"PK"):
            raise RuntimeError(_dart_error(raw))
        with zipfile.ZipFile(io.BytesIO(raw)) as z:
            root = ET.fromstring(z.read(z.namelist()[0]))
        _CORPS = [
            (e.findtext("corp_name", "").strip(), e.findtext("corp_code", "").strip(), e.findtext("stock_code", "").strip())
            for e in root.iter("list")
            if e.findtext("stock_code", "").strip()
        ]
    return _CORPS


def _find(company):
    """회사명 또는 6자리 종목코드 → (회사명, corp_code, 종목코드). 못 찾으면 (None, None, None)"""
    c = company.strip()
    corps = _corps()
    for row in corps:
        if c == row[2] or c == row[0]:
            return row
    for row in corps:
        if c in row[0]:
            return row
    return None, None, None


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
        return ""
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


def parse_cb_adjustment(text):
    """전환가액의조정 공시 원문에서 (회차, 조정전, 조정후, 미전환 권면총액, 조정후 전환가능주식수)"""
    tokens = [t.strip() for t in text.split("|")]
    out = {}
    i = next((k for k, t in enumerate(tokens) if t.startswith("조정후 전환가액")), None)
    if i is not None:
        nums = []
        for t in tokens[i + 1:]:
            if t.startswith("2."):
                break
            n = _num(t)
            if n is not None:
                nums.append(n)
        if len(nums) >= 3:
            out.update({"회차": nums[0], "조정전 전환가액": nums[1], "조정후 전환가액": nums[2]})
    j = next((k for k, t in enumerate(tokens) if t.startswith("조정후 전환가능 주식수")), None)
    if j is not None:
        nums = []
        for t in tokens[j + 1:]:
            if t.startswith("3."):
                break
            n = _num(t)
            if n is not None:
                nums.append(n)
        if len(nums) >= 4:
            out.update({"미전환 권면총액": nums[1], "조정후 전환가능주식수": nums[3]})
    m = re.search(r"조정가액\s*적용일\s*\|\s*(\d{4}-\d{2}-\d{2})", text)
    if m:
        out["적용일"] = m.group(1)
    return out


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


def _cb_status(corp, with_history=False):
    """만기 남은 CB 회차별 현황. with_history=True면 최근 400일 전환가 조정 이력(원)도 담음(보유자 회차 추정용)"""
    end = date.today()
    issues = {}
    for back in (0, 1825):  # 최근 5년 + 그 전 5년
        e = end - timedelta(days=back)
        s = e - timedelta(days=1825)
        data = _dart("cvbdIsDecsn.json", corp_code=corp, bgn_de=s.strftime("%Y%m%d"), end_de=e.strftime("%Y%m%d"))
        for r in (data or {}).get("list", []):
            tm = _num(r.get("bd_tm"))
            if tm is None:
                continue
            if tm not in issues or r.get("rcept_no", "") > issues[tm].get("rcept_no", ""):
                issues[tm] = r

    adjust = _list_disclosures(corp, 400, "전환가액의조정")
    latest_adj, all_adj = {}, {}
    for d in adjust:  # 최신순
        m = re.search(r"제\s*(\d+)\s*회", d["제목"])
        if m:
            all_adj.setdefault(int(m.group(1)), []).append(d)
            latest_adj.setdefault(int(m.group(1)), d)

    rows = []
    today = date.today()
    for tm in sorted(issues):
        r = issues[tm]
        maturity = _date(r.get("bd_mtd"))
        if maturity and maturity < today:
            continue
        face = _num(r.get("bd_fta"))
        price = _num(r.get("cv_prc"))
        src = "발행 결정 공시(이후 전환·상환·조정 미반영)"
        adj_date = None
        if tm in latest_adj:
            try:
                p = parse_cb_adjustment(_doc_text(latest_adj[tm]["rcept_no"]))
            except Exception:
                p = {}
            if p.get("조정후 전환가액"):
                price = p["조정후 전환가액"]
                face = p.get("미전환 권면총액") or face
                src = "최근 전환가액 조정 공시"
                adj_date = p.get("적용일") or latest_adj[tm]["날짜"]
        b, e2 = _date(r.get("cvrqpd_bgd")), _date(r.get("cvrqpd_edd"))
        rows.append({
            "회차": tm,
            "미전환 잔액(원)": face,
            "현재 전환가(원)": price,
            "전환 가능 주식 수": face // price if face and price else None,
            "전환청구기간": f"{b} ~ {e2}" if b and e2 else None,
            "지금 전환 가능": bool(b and e2 and b <= today <= e2),
            "만기": str(maturity) if maturity else r.get("bd_mtd"),
            "표면/만기 이자율(%)": f"{r.get('bd_intr_ex')} / {r.get('bd_intr_sf')}",
            "리픽싱 하한(원)": _num(r.get("act_mktprcfl_cvprc_lwtrsprc")),
            "전환가 기준": src,
            "전환가 적용일": adj_date,
        })
        if with_history:
            hist = {price, _num(r.get("cv_prc"))}
            for d in all_adj.get(tm, [])[:8]:
                try:
                    q = parse_cb_adjustment(_doc_text(d["rcept_no"]))
                except Exception:
                    q = {}
                hist.update({q.get("조정전 전환가액"), q.get("조정후 전환가액")})
            rows[-1]["전환가 이력(원)"] = sorted(h for h in hist if h)
            rows[-1]["발행액(원)"] = _num(r.get("bd_fta"))
    events = _list_disclosures(corp, 365, ["전환청구권행사", "만기전사채취득", "사채원리금"], max_pages=3)
    return rows, events


@mcp.tool()
def get_cb_status(company: str) -> dict:
    """만기가 남은 전환사채(CB)를 회차별로 정리합니다: 미전환 잔액, 현재 전환가, 전환 가능 주식 수,
    전환청구기간과 지금 전환 가능 여부, 만기, 이자율, 리픽싱 하한. 최근 1년 전환청구·조기상환 공시도 함께 보여줍니다."""
    name, corp, _ = _find(company)
    if not corp:
        return _not_found(company)
    rows, events = _cb_status(corp)
    if not rows:
        return {"회사": name, "info": "만기가 남은 전환사채 발행 공시를 찾지 못했습니다(최근 10년)."}
    return {
        "회사": name,
        "회차별": rows,
        "합계": {
            "미전환 잔액(원)": sum(r["미전환 잔액(원)"] or 0 for r in rows),
            "전환 가능 주식 수": sum(r["전환 가능 주식 수"] or 0 for r in rows),
        },
        "최근 1년 전환청구·상환 관련 공시": events[:15],
        "참고": ("잔액은 가장 최근 전환가액 조정 공시 기준입니다. 그 뒤 전환청구·조기상환이 있었으면 실제 잔액은 더 적습니다. "
               "위 '전환청구·상환 관련 공시'를 꼭 확인하세요. 전환 가능 주식 수 = 잔액 ÷ 현재 전환가(소수점 버림)."),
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
            "공시 목록": [{k: it.get(k) for k in ("제출일", "제목", "rcept_no")} for it in items],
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
    issued_shares를 비우면 최근 정기보고서의 발행주식총수를 씁니다."""
    name, corp, _ = _find(company)
    if not corp:
        return _not_found(company)
    base_src = "직접 입력"
    if not issued_shares:
        issued_shares, base_src = _issued_shares(corp)
        if not issued_shares:
            return {"error": "발행주식총수를 찾지 못했습니다. issued_shares로 직접 넣어 주세요."}
    rows, _ = _cb_status(corp)
    cb = sum(r["전환 가능 주식 수"] or 0 for r in rows)
    total = issued_shares + pending_new_shares + cb
    return {
        "회사": name,
        "현재 발행주식": issued_shares,
        "발행주식 기준": base_src,
        "유증 예정 신주": pending_new_shares,
        "CB 전환 주식(회차별)": {f"{r['회차']}회차": r["전환 가능 주식 수"] for r in rows},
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
    if not issued_shares:
        issued_shares, src = _issued_shares(corp)
        if not issued_shares:
            return {"error": "발행주식총수를 찾지 못했습니다. issued_shares로 직접 넣어 주세요."}
    holder_src, holder_name = "직접 입력", None
    if not largest_holder_shares:
        largest_holder_shares, holder_name, holder_src = _largest_holder_group(corp)
    rows, _ = _cb_status(corp)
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


# ================================================================ 실행

if __name__ == "__main__":
    mcp.run(transport="streamable-http")
