"""관리종목 지정 위험 예측 모델 — 학습 스크립트와 서버가 함께 쓰는 공통 코드 (표준 라이브러리만 사용)

모델은 train_listing_model.py가 GitHub Actions에서 학습해 model/listing_risk_model.json에 저장합니다.
서버는 그 파일의 계수로 확률만 계산하므로 Render 무료 서버에서도 가볍게 돌아갑니다.

예측 대상: 사업보고서(Y년) 재무만 보고, 그다음 해 4월 1일 ~ 그다음다음 해 3월 31일 사이에
관리종목으로 지정될 확률. (Y년 실적 때문에 Y+1년 3월에 바로 지정되는 경우는 이미 결과가 정해진 것이라 예측에서 뺌)
"""
import json
import math
import os

MODEL_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "model", "listing_risk_model.json")

# fnlttMultiAcnt(다중회사 주요계정) 계정명 → 내부 이름
ACCOUNTS = {
    "매출액": "rev",
    "영업이익": "op",
    "법인세차감전 순이익": "pbt",
    "법인세차감전순이익": "pbt",
    "당기순이익": "ni",
    "자산총계": "assets",
    "부채총계": "liab",
    "자본총계": "equity",
    "자본금": "capital",
}
COLS = (("thstrm_amount", 0), ("frmtrm_amount", 1), ("bfefrmtrm_amount", 2))

# 특성 이름 → 사람이 읽는 설명 (높을수록 위험해지는 방향일 때 쓰는 문장)
FEATURES = [
    ("log_rev", "매출 규모"),
    ("rev_small", "매출 30억 원 미만"),
    ("rev_growth", "매출 증가율"),
    ("op_margin", "영업이익률"),
    ("op_loss_years", "최근 3년 영업손실 횟수"),
    ("pbt_loss_ratio", "세전손실 / 자기자본"),
    ("big_pbt_loss_years", "최근 3년 중 세전손실이 자기자본 50% 넘은 횟수"),
    ("impairment", "자본잠식률"),
    ("equity_negative", "완전 자본잠식(자본총계 음수)"),
    ("debt_ratio", "부채 / 자산"),
    ("is_kosdaq", "코스닥 상장"),
]
FEATURE_NAMES = [f for f, _ in FEATURES]
LABELS = dict(FEATURES)


def _num(v):
    try:
        s = str(v).replace(",", "").strip()
        return None if s in ("", "-") else int(float(s))
    except (ValueError, TypeError):
        return None


def amounts_from_rows(rows):
    """한 회사의 fnlttMultiAcnt 행들 → {0: {...}, 1: {...}, 2: {...}} (0=당기, 1=전기, 2=전전기, 단위 억 원).
    연결(CFS)이 있으면 연결, 없으면 별도(OFS)."""
    if not rows:
        return {}
    basis = "CFS" if any(r.get("fs_div") == "CFS" for r in rows) else "OFS"
    pick = [r for r in rows if r.get("fs_div") == basis] or rows
    out = {}
    for r in pick:
        key = ACCOUNTS.get((r.get("account_nm") or "").strip())
        if not key:
            continue
        for col, back in COLS:
            n = _num(r.get(col))
            if n is not None:
                out.setdefault(back, {}).setdefault(key, n / 1e8)
    return out


def _clip(x, lo, hi):
    return max(lo, min(hi, x))


def features(amts, corp_cls):
    """연도별 금액 → 특성 dict. 당기 매출·영업이익·자본총계·자산총계가 없으면 None"""
    cur = amts.get(0, {})
    if any(cur.get(k) is None for k in ("rev", "op", "equity", "assets")):
        return None
    prev = amts.get(1, {})
    rev, op, eq, assets = cur["rev"], cur["op"], cur["equity"], cur["assets"]
    pbt = cur.get("pbt", cur.get("ni", op))
    cap = cur.get("capital")
    liab = cur.get("liab", assets - eq)

    op_loss = sum(1 for b in (0, 1, 2) if amts.get(b, {}).get("op") is not None and amts[b]["op"] < 0)
    big_loss = 0
    for b in (0, 1, 2):
        y = amts.get(b, {})
        p = y.get("pbt", y.get("ni"))
        e = y.get("equity")
        if p is not None and e is not None and p < 0 and (e <= 0 or -p > 0.5 * e):
            big_loss += 1
    rev1 = prev.get("rev")
    growth = 0.0 if rev1 is None else _clip((rev - rev1) / max(abs(rev1), 1.0), -1, 3)
    return {
        "log_rev": math.log10(max(rev, 0) + 1),
        "rev_small": 1.0 if rev < 30 else 0.0,
        "rev_growth": growth,
        "op_margin": _clip(op / max(rev, 1.0), -5, 1),
        "op_loss_years": float(op_loss),
        "pbt_loss_ratio": _clip(-pbt / eq, -1, 3) if eq > 0 else 3.0,
        "big_pbt_loss_years": float(big_loss),
        "impairment": _clip(1 - eq / cap, -5, 1) if cap and cap > 0 else (1.0 if eq <= 0 else 0.0),
        "equity_negative": 1.0 if eq <= 0 else 0.0,
        "debt_ratio": _clip(liab / assets, 0, 3) if assets > 0 else 3.0,
        "is_kosdaq": 1.0 if corp_cls == "K" else 0.0,
    }


_MODEL = None


def load_model():
    global _MODEL
    if _MODEL is None and os.path.exists(MODEL_PATH):
        with open(MODEL_PATH, encoding="utf-8") as f:
            _MODEL = json.load(f)
    return _MODEL


def predict(feat, model):
    """→ (확률, [(특성, 기여도)] 기여도 큰 순)"""
    z = model["intercept"]
    contrib = []
    for name in model["features"]:
        sd = model["std"][name] if model["std"][name] > 1e-6 else 1.0
        zs = _clip((feat[name] - model["mean"][name]) / sd, -6, 6)  # 학습 때 못 본 극단값은 잘라서 씀
        c = model["coef"][name] * zs
        z += c
        contrib.append((name, c))
    p = 1 / (1 + math.exp(-_clip(z, -30, 30)))
    contrib.sort(key=lambda t: -t[1])
    return p, contrib


BINARY = {"rev_small", "equity_negative", "is_kosdaq"}


def describe(name, feat, model):
    """요인 이름 + 방향: 예) '자본잠식률 높음', '매출 30억 원 미만 해당'"""
    if name in BINARY:
        return f"{LABELS[name]} {'해당' if feat[name] >= 0.5 else '아님'}"
    return f"{LABELS[name]} {'높음' if feat[name] > model['mean'][name] else '낮음'}"


def grade(p, base):
    ratio = p / base if base else 0
    if ratio >= 10:
        return "매우 높음"
    if ratio >= 3:
        return "높음"
    if ratio >= 1:
        return "보통"
    return "낮음"
