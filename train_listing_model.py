"""관리종목 지정 위험 예측 모델 학습 (GitHub Actions에서 실행)

빠르게 돌리려고 두 단계로 나눴습니다.
- collect 연도: 연도별로 동시에 자료를 모아 data/listing/연도.json에 저장 (이미 있으면 건너뜀)
- train(기본): 저장된 자료를 모두 읽어 학습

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

import listing_model as lm

DART = "https://opendart.fss.or.kr/api"
KEY = os.environ.get("DART_API_KEY", "")
START_YEAR = int(os.environ.get("START_YEAR", 2019))
CALLS = 0


def dart(path, tries=12, **params):
    """DART JSON 호출. 사용 한도 초과(020)면 잠시 쉬었다 다시 시도. 데이터 없음(013)이면 None"""
    global CALLS
    params["crtfc_key"] = KEY
    url = f"{DART}/{path}?{urllib.parse.urlencode(params)}"
    for attempt in range(tries):
        try:
            CALLS += 1
            with urllib.request.urlopen(url, timeout=30) as r:
                data = json.loads(r.read())
            time.sleep(0.05)
        except Exception as e:  # 네트워크 오류는 잠시 뒤 재시도
            print(f"  ! {path} 오류 {e}, 재시도 {attempt + 1}", flush=True)
            time.sleep(min(60, 5 * (attempt + 1)))  # DART가 잠시 응답을 안 할 때가 있어 넉넉히 기다림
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
    """관리종목지정 공시 → {corp_code: set(날짜)}. '시장조치·안내'(I003)에서 찾고, 하나도 없을 때만 거래소공시 전체로 다시 찾음"""
    for flt in ({"pblntf_ty": "I", "pblntf_detail_ty": "I003"}, {"pblntf_ty": "I"}):
        ev = defaultdict(set)
        for a, b in quarters(start, end):
            for r in list_all(a, b, **flt):
                if is_designation(r.get("report_nm")) and r.get("corp_code"):
                    ev[r["corp_code"]].add(datetime.strptime(r["rcept_dt"], "%Y%m%d").date())
            print(f"  관리종목 공시 {a}~{b}: 누적 {sum(len(v) for v in ev.values())}건 ({flt})", flush=True)
        if ev:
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


FAILS = 0  # 연달아 실패한 묶음 수 (DART가 통째로 멈췄는지 판단용)


def _fin_batch(codes, year, by, skipped):
    """묶음 조회. 같은 묶음이 계속 빈 응답이면 반으로 쪼개 다시 조회하고, 1곳만 남아도 안 되면 그 회사만 건너뜀"""
    global FAILS
    try:
        data = dart("fnlttMultiAcnt.json", tries=4, corp_code=",".join(codes), bsns_year=year, reprt_code="11011")
        FAILS = 0
    except RuntimeError:
        FAILS += 1
        if FAILS >= 15:
            raise RuntimeError("DART 재무 조회가 계속 실패합니다. DART 쪽 장애로 보여 멈춥니다.")
        if len(codes) == 1:
            print(f"  ! {codes[0]} 재무 조회 실패 — 이 회사는 건너뜀", flush=True)
            skipped.append(codes[0])
            return
        mid = len(codes) // 2
        print(f"  ! {len(codes)}곳 묶음 조회 실패 — {mid}곳·{len(codes) - mid}곳으로 나눠 다시 조회", flush=True)
        _fin_batch(codes[:mid], year, by, skipped)
        _fin_batch(codes[mid:], year, by, skipped)
        return
    for r in (data or {}).get("list", []):
        by[r["corp_code"]].append(r)


def financials(corps, year):
    """{corp_code: rows} — 100개사씩 묶어 조회 (문제 있는 묶음은 쪼개서 조회)"""
    by = defaultdict(list)
    skipped = []
    codes = list(corps)
    for i in range(0, len(codes), 100):
        _fin_batch(codes[i:i + 100], year, by, skipped)
    if skipped:
        print(f"  재무 조회를 건너뛴 회사 {len(skipped)}곳: {', '.join(skipped)}", flush=True)
    return by


CACHE_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "listing")
KEEP = ("corp_code", "fs_div", "account_nm", "thstrm_amount", "frmtrm_amount", "bfefrmtrm_amount")


def plan():
    """학습 연도(사업보고서 연도)와 수집할 연도 목록"""
    today = date.today()
    last = max(y for y in range(START_YEAR, today.year) if date(y + 2, 3, 31) < today)
    return list(range(START_YEAR, last + 1)), list(range(START_YEAR, last + 2))


def collect(Y):
    """Y년 한 해치 자료를 모아 data/listing/Y.json에 저장 (이미 있으면 건너뜀).
    - 관리종목 공시: Y년 4월 1일 ~ Y+1년 3월 31일
    - 상장사 목록·재무: Y년 사업보고서 (학습 연도일 때만)"""
    path = os.path.join(CACHE_DIR, f"{Y}.json")
    if os.path.exists(path) and not os.environ.get("FORCE"):
        print(f"{Y}년 자료가 이미 있어 건너뜁니다.", flush=True)
        return
    train_years, _ = plan()
    ev, flt = collect_events(date(Y, 4, 1), date(Y + 1, 3, 31))
    out = {"year": Y, "event_source": flt,
           "events": {c: sorted(d.isoformat() for d in ds) for c, ds in ev.items()}}
    if Y in train_years:
        corps = universe(Y)
        fin = financials(corps, Y)
        out["corps"] = corps
        out["fin"] = {c: [{k: r.get(k) for k in KEEP} for r in rows] for c, rows in fin.items()}
        print(f"{Y}년: 상장사 {len(corps)}곳, 재무 {len(fin)}곳", flush=True)
    os.makedirs(CACHE_DIR, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, separators=(",", ":"))
    print(f"{Y}년 저장 완료: 관리종목 공시 {sum(len(v) for v in out['events'].values())}건, DART 호출 {CALLS}회", flush=True)


def main():
    import numpy as np
    from sklearn.linear_model import LogisticRegression
    from sklearn.metrics import roc_auc_score

    years, all_years = plan()
    print(f"학습 연도: {years[0]}~{years[-1]} (라벨 기간이 끝난 해까지)", flush=True)

    cache = {}
    for Y in all_years:
        path = os.path.join(CACHE_DIR, f"{Y}.json")
        if not os.path.exists(path):
            sys.exit(f"{Y}년 수집 자료({path})가 없습니다. 수집 단계가 실패했는지 확인하세요.")
        with open(path, encoding="utf-8") as f:
            cache[Y] = json.load(f)

    events = defaultdict(set)
    for c in cache.values():
        for corp, ds in c["events"].items():
            events[corp].update(date.fromisoformat(d) for d in ds)
    mode = cache[all_years[0]].get("event_source")
    n_events = sum(len(v) for v in events.values())
    print(f"관리종목지정 공시 {n_events}건", flush=True)
    if n_events < 50:
        sys.exit(f"관리종목지정 공시를 {n_events}건밖에 못 찾아 학습을 멈춥니다. 공시 이름 규칙을 확인해야 합니다.")

    X, y, yr = [], [], []
    for Y in years:
        corps = cache[Y]["corps"]
        fin = cache[Y]["fin"]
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
    cmd = sys.argv[1] if len(sys.argv) > 1 else "train"
    if cmd == "plan":         # GitHub Actions에 넘길 수집 연도 목록
        print(json.dumps(plan()[1]))
    elif cmd == "collect":    # python train_listing_model.py collect 2021
        collect(int(sys.argv[2]))
    else:
        main()
