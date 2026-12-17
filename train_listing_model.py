"""관리종목 지정 위험 예측 모델 학습 (GitHub Actions에서 실행)

1) DART 공시 목록에서 과거 '관리종목지정' 공시를 모아 정답(라벨)을 만들고
2) 그해 사업보고서를 낸 코스피·코스닥 상장사의 주요 재무(fnlttMultiAcnt, 100개사씩 한 번에)를 모은 뒤
3) 로지스틱 회귀로 학습해 model/listing_risk_model.json에 저장합니다.

필요 환경변수: DART_API_KEY
필요 패키지: numpy, scikit-learn (학습할 때만. 서버에는 필요 없음)
"""
import json
import os
import sys
import time
import urllib.parse
import urllib.request
from collections import defaultdict
from datetime import date, datetime, timedelta

import numpy as np
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import roc_auc_score

import listing_model as lm

DART = "https://opendart.fss.or.kr/api"
KEY = os.environ["DART_API_KEY"]
START_YEAR = int(os.environ.get("START_YEAR", 2019))
CALLS = 0


def dart(path, **params):
    """DART JSON 호출. 사용 한도 초과(020)면 잠시 쉬었다 다시 시도. 데이터 없음(013)이면 None"""
    global CALLS
    params["crtfc_key"] = KEY
    url = f"{DART}/{path}?{urllib.parse.urlencode(params)}"
    for attempt in range(5):
        try:
            CALLS += 1
            with urllib.request.urlopen(url, timeout=60) as r:
                data = json.loads(r.read())
            time.sleep(0.05)
        except Exception as e:  # 네트워크 오류는 잠시 뒤 재시도
            print(f"  ! {path} 오류 {e}, 재시도 {attempt + 1}", flush=True)
            time.sleep(5 * (attempt + 1))
            continue
        st = data.get("status")
        if st == "000":
            return data
        if st == "013":
            return None
        if st == "020":
            print("  ! 사용 한도 초과 — 60초 대기", flush=True)
            time.sleep(60)
            continue
        raise RuntimeError(f"DART 오류 {st}: {data.get('message')} ({path})")
    raise RuntimeError(f"DART 호출 실패: {path}")


def quarters(start, end):
    """[start, end] 구간을 3개월 이하 조각으로 (corp_code 없이 목록을 조회할 때 DART 기간 제한)"""
    d = start
    while d <= end:
        nxt = date(d.year + (d.month + 2) // 12, (d.month + 2) % 12 + 1, 1) - timedelta(days=1)
        yield d, min(nxt, end)
        d = min(nxt, end) + timedelta(days=1)


def list_all(bgn, end, **flt):
    rows, page = [], 1
    while True:
        data = dart("list.json", bgn_de=bgn.strftime("%Y%m%d"), end_de=end.strftime("%Y%m%d"),
                    page_no=page, page_count=100, **flt)
        if not data:
            break
        rows += data.get("list", [])
        if page >= int(data.get("total_page", 1)):
            break
        page += 1
    return rows


def is_designation(name):
    n = (name or "").replace(" ", "")
    return "관리종목지정" in n and "해제" not in n


def collect_events(start, end):
    """관리종목지정 공시 → {corp_code: [날짜...]}. 먼저 '시장조치·안내'(I003)만 보고, 너무 적으면 거래소공시 전체로 다시 찾음"""
    for flt in ({"pblntf_ty": "I", "pblntf_detail_ty": "I003"}, {"pblntf_ty": "I"}):
        ev = defaultdict(set)
        for a, b in quarters(start, end):
            for r in list_all(a, b, **flt):
                if is_designation(r.get("report_nm")) and r.get("corp_code"):
                    ev[r["corp_code"]].add(datetime.strptime(r["rcept_dt"], "%Y%m%d").date())
            print(f"  관리종목 공시 {a}~{b}: 누적 {sum(len(v) for v in ev.values())}건 ({flt})", flush=True)
        if sum(len(v) for v in ev.values()) >= 50:
            return ev, flt
    return ev, flt


def universe(year):
    """year년 사업보고서를 이듬해 1~6월에 낸 코스피·코스닥 상장사 → {corp_code: corp_cls}"""
    out = {}
    for a, b in ((date(year + 1, 1, 1), date(year + 1, 3, 31)), (date(year + 1, 4, 1), date(year + 1, 6, 30))):
        for r in list_all(a, b, pblntf_ty="A", pblntf_detail_ty="A001"):
            if r.get("stock_code") and r.get("corp_cls") in ("Y", "K") and "사업보고서" in r.get("report_nm", ""):
                out[r["corp_code"]] = r["corp_cls"]
    return out


def financials(corps, year):
    """{corp_code: rows} — 100개사씩 묶어 조회"""
    by = defaultdict(list)
    codes = list(corps)
    for i in range(0, len(codes), 100):
        data = dart("fnlttMultiAcnt.json", corp_code=",".join(codes[i:i + 100]), bsns_year=year, reprt_code="11011")
        for r in (data or {}).get("list", []):
            by[r["corp_code"]].append(r)
    return by


def main():
    today = date.today()
    last = max(y for y in range(START_YEAR, today.year) if date(y + 2, 3, 31) < today)
    years = list(range(START_YEAR, last + 1))
    print(f"학습 연도: {years[0]}~{years[-1]} (라벨 기간이 끝난 해까지)", flush=True)

    events, mode = collect_events(date(START_YEAR, 4, 1), date(last + 2, 3, 31))
    n_events = sum(len(v) for v in events.values())
    if n_events < 50:
        sys.exit(f"관리종목지정 공시를 {n_events}건밖에 못 찾아 학습을 멈춥니다. 공시 이름 규칙을 확인해야 합니다.")

    X, y, yr = [], [], []
    for Y in years:
        corps = universe(Y)
        fin = financials(corps, Y)
        before = (date(Y, 4, 1), date(Y + 1, 3, 31))      # 이미 지정됐거나 Y년 실적으로 바로 지정 → 제외
        after = (date(Y + 1, 4, 1), date(Y + 2, 3, 31))    # 예측 대상 기간
        kept = pos = skipped = 0
        for corp, cls in corps.items():
            ds = events.get(corp, ())
            if any(before[0] <= d <= before[1] for d in ds):
                skipped += 1
                continue
            f = lm.features(lm.amounts_from_rows(fin.get(corp)), cls)
            if f is None:
                continue
            lab = 1 if any(after[0] <= d <= after[1] for d in ds) else 0
            X.append([f[n] for n in lm.FEATURE_NAMES])
            y.append(lab)
            yr.append(Y)
            kept += 1
            pos += lab
        print(f"{Y}년: 상장사 {len(corps)}곳, 학습 {kept}곳(이 중 지정 {pos}곳), 이미 지정돼 제외 {skipped}곳, 누적 호출 {CALLS}", flush=True)

    X, y, yr = np.array(X, float), np.array(y), np.array(yr)

    def fit(mask):
        mean, std = X[mask].mean(0), X[mask].std(0)
        std[std < 1e-6] = 1.0
        clf = LogisticRegression(C=0.5, max_iter=5000).fit((X[mask] - mean) / std, y[mask])
        return clf, mean, std

    # 검증: 마지막 2개 연도를 빼고 학습한 뒤 그 2개 연도로 성적 확인
    test = yr >= years[-2]
    clf, mean, std = fit(~test)
    p = clf.predict_proba((X[test] - mean) / std)[:, 1]
    auc = float(roc_auc_score(y[test], p)) if 0 < y[test].sum() < test.sum() else None
    top = np.argsort(-p)[: max(1, int(len(p) * 0.1))]
    captured = float(y[test][top].sum() / max(1, y[test].sum()))
    print(f"검증 AUC {auc}, 상위 10%가 실제 지정의 {captured:.0%} 포착", flush=True)

    clf, mean, std = fit(np.ones(len(y), bool))
    model = {
        "name": "관리종목 지정 위험 예측 (로지스틱 회귀)",
        "trained_at": datetime.now().strftime("%Y-%m-%d"),
        "target": "사업보고서 재무로 그다음 해 4월~그다음다음 해 3월 사이 관리종목 지정 여부",
        "years": [years[0], years[-1]],
        "samples": int(len(y)),
        "positives": int(y.sum()),
        "base_rate": float(y.mean()),
        "event_source": mode,
        "validation": {"test_years": years[-2:], "auc": auc, "top10pct_capture": captured},
        "features": lm.FEATURE_NAMES,
        "mean": dict(zip(lm.FEATURE_NAMES, map(float, mean))),
        "std": dict(zip(lm.FEATURE_NAMES, map(float, std))),
        "coef": dict(zip(lm.FEATURE_NAMES, map(float, clf.coef_[0]))),
        "intercept": float(clf.intercept_[0]),
        "dart_calls": CALLS,
    }
    os.makedirs(os.path.dirname(lm.MODEL_PATH), exist_ok=True)
    with open(lm.MODEL_PATH, "w", encoding="utf-8") as f:
        json.dump(model, f, ensure_ascii=False, indent=2)
    print(json.dumps({k: model[k] for k in ("samples", "positives", "base_rate", "validation", "coef")}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
