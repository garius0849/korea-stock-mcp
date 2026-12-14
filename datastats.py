"""MCP 서버들이 함께 쓰는 통계 계산 함수 (표준 라이브러리만 사용)

- 평균 대신 중앙값·사분위를 기본으로 씀(주식 지표는 한쪽으로 크게 치우침)
- 이상값은 중앙값과 MAD(중앙값 절대편차) 기준의 '강건 z점수'로 찾음
- 값이 모자라거나 0으로 나누게 되면 숫자 대신 None을 돌려줌
"""
import math
import statistics as st


def clean(xs):
    """None·NaN·무한대를 뺀 숫자 목록"""
    return [float(x) for x in xs if isinstance(x, (int, float)) and math.isfinite(x)]


def rnd(v, d=2):
    return None if v is None else round(v, d)


def pctile(xs, p):
    """p(0~100) 백분위수. 엑셀 PERCENTILE.INC와 같은 선형 보간"""
    s = sorted(clean(xs))
    if not s:
        return None
    if len(s) == 1:
        return s[0]
    k = (len(s) - 1) * p / 100
    lo, hi = math.floor(k), math.ceil(k)
    return s[lo] + (s[hi] - s[lo]) * (k - lo)


def describe(xs, d=2):
    """분포 요약: 개수·평균·중앙값·표준편차·백분위"""
    s = clean(xs)
    if not s:
        return {"개수": 0}
    return {
        "개수": len(s),
        "평균": rnd(st.fmean(s), d),
        "중앙값": rnd(st.median(s), d),
        "표준편차": rnd(st.stdev(s), d) if len(s) > 1 else None,
        "최소": rnd(min(s), d),
        "하위10%": rnd(pctile(s, 10), d),
        "하위25%": rnd(pctile(s, 25), d),
        "상위25%": rnd(pctile(s, 75), d),
        "상위10%": rnd(pctile(s, 90), d),
        "최대": rnd(max(s), d),
    }


def iqr_bounds(xs, k=1.5):
    """사분위 범위(IQR) 규칙의 정상 범위 (아래, 위)"""
    q1, q3 = pctile(xs, 25), pctile(xs, 75)
    if q1 is None:
        return None, None
    return q1 - k * (q3 - q1), q3 + k * (q3 - q1)


def robust_scale(ref):
    """정규분포라면 표준편차에 해당하는 퍼짐 정도(1.4826×MAD). MAD가 0이면 표준편차로 대신"""
    s = clean(ref)
    if len(s) < 3:
        return None
    m = st.median(s)
    mad = st.median(abs(x - m) for x in s) * 1.4826
    if mad > 0:
        return mad
    # 절반 넘게 같은 값이면 MAD가 0 → 중앙값 기준 평균 절대편차로 대신(표준편차보다 튀는 값에 덜 끌려감)
    mean_ad = st.fmean(abs(x - m) for x in s) * 1.2533
    return mean_ad if mean_ad > 0 else None


def robust_z(x, ref):
    """x가 ref 분포의 중앙값에서 몇 '표준편차'만큼 떨어졌나. 3 넘으면 이상값으로 봄"""
    s = clean(ref)
    sc = robust_scale(s)
    if x is None or sc is None:
        return None
    return (x - st.median(s)) / sc


def pct_rank(x, xs):
    """x가 xs 안에서 아래에서 몇 %인지(동점은 절반만 셈). 0~100"""
    s = clean(xs)
    if x is None or not s:
        return None
    below = sum(1 for v in s if v < x)
    same = sum(1 for v in s if v == x)
    return (below + same / 2) / len(s) * 100


def cagr(first, last, periods):
    """연평균 성장률(%). 처음·끝이 모두 양수일 때만 계산"""
    if first is None or last is None or periods <= 0 or first <= 0 or last <= 0:
        return None
    return ((last / first) ** (1 / periods) - 1) * 100


def growth(cur, prev):
    """증가율(%). 직전 값이 0 이하면(적자→흑자 등) 비율이 의미 없어 None"""
    if cur is None or prev is None or prev <= 0:
        return None
    return (cur / prev - 1) * 100


def slope(ys):
    """최소제곱 직선의 기울기(한 칸당 변화량). 값이 3개 미만이면 None"""
    pts = [(i, y) for i, y in enumerate(ys) if y is not None]
    if len(pts) < 3:
        return None
    mx = st.fmean(p[0] for p in pts)
    my = st.fmean(p[1] for p in pts)
    den = sum((p[0] - mx) ** 2 for p in pts)
    return sum((p[0] - mx) * (p[1] - my) for p in pts) / den if den else None


def streak(ys):
    """마지막 값까지 연속으로 오른(+n) 또는 내린(-n) 횟수"""
    v = [y for y in ys if y is not None]
    n = 0
    for a, b in zip(reversed(v[:-1]), reversed(v[1:])):
        step = 1 if b > a else -1 if b < a else 0
        if step == 0 or (n and (step > 0) != (n > 0)):
            break
        n += step
    return n


def ratio(a, b, mul=1.0):
    return a / b * mul if a is not None and b not in (None, 0) else None
