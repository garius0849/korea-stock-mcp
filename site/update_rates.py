"""CB·신주인수권 이론가에 쓰는 금리 두 개를 한국은행 경제통계시스템(ECOS)에서 받아 site/data/rates.json에 둔다.

  python site/update_rates.py     (GitHub Actions '순위 갱신'이 평일마다 부른다. 환경변수 ECOS_API_KEY 필요)

- 통계표 817Y002 시장금리(일별): 국고채(3년)은 무위험 금리, 회사채(3년, BBB-)는 채권 할인율로 쓴다. 두 금리가 함께 나온 가장 최근 날을 고른다.
- 못 받았거나 값이 이상하면 파일을 건드리지 않는다. 화면은 지난 금리를 그 날짜와 함께 쓰고, 오래되면 스스로 알린다(cbvalue.js의 rateNote).
- 이용 조건(ECOS 통계정보이용지침): 한국은행이 작성한 통계는 출처를 밝히면 쓰고 다시 올릴 수 있다. 인증키는 한 번에 2년 동안 쓸 수 있고 그 전에 연장한다.
"""
import json
import os
import sys
import urllib.request
from datetime import datetime, timedelta, timezone

PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "rates.json")
URL = "https://ecos.bok.or.kr/api/StatisticSearch/{key}/json/kr/1/100/817Y002/D/{a}/{b}/{item}"
ITEMS = {"rf": ("010200000", "국고채(3년)"), "credit": ("010320000", "회사채(3년, BBB-)")}
JUMP = 3.0  # 지난번 값에서 이만큼(%p) 넘게 뛰면 잘못 온 값으로 보고 쓰지 않는다


class RateError(Exception):
    pass


def get(url):
    with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"}), timeout=30) as r:
        return json.loads(r.read())


def rows(data, name):
    """응답 → {'YYYY-MM-DD': 금리}. 항목 이름과 단위가 기대한 것과 다르면 멈춘다(코드가 바뀐 것을 모르고 쓰지 않게)."""
    body = data.get("StatisticSearch")
    if not body:
        r = data.get("RESULT") or {}
        raise RateError(f"ECOS 응답 {r.get('CODE', '?')}: {r.get('MESSAGE', '알 수 없는 모양')}")
    out = {}
    for r in body.get("row") or []:
        if (r.get("ITEM_NAME1") or "").replace(" ", "") != name.replace(" ", "") or r.get("UNIT_NAME") != "연%":
            raise RateError(f"{name} 자리에 다른 항목이 왔습니다: {r.get('ITEM_NAME1')} ({r.get('UNIT_NAME')})")
        t = r.get("TIME") or ""
        try:
            out[datetime.strptime(t, "%Y%m%d").strftime("%Y-%m-%d")] = float(r.get("DATA_VALUE"))
        except (TypeError, ValueError):
            continue  # 값이 비어 있는 날
    return out


def pick(rf, credit, old, today):
    """두 금리가 함께 있는 가장 최근 날. 이상하면 RateError."""
    days = sorted(d for d in set(rf) & set(credit) if d <= today)
    if not days:
        raise RateError("두 금리가 함께 나온 날이 없습니다.")
    new = {"day": days[-1], "rf": rf[days[-1]], "credit": credit[days[-1]]}
    if old and new["day"] < old["day"]:
        raise RateError(f"가진 값({old['day']})보다 오래된 {new['day']} 값이 왔습니다.")
    if not (0 < new["rf"] < 20 and new["rf"] < new["credit"] < 40):
        raise RateError(f"금리가 이상합니다: {new}")
    if old and (datetime.fromisoformat(new["day"]) - datetime.fromisoformat(old["day"])).days <= 30:
        for k in ITEMS:
            if abs(new[k] - old[k]) > JUMP:
                raise RateError(f"{ITEMS[k][1]} 금리가 {old[k]}에서 {new[k]}로 너무 크게 바뀌어 쓰지 않습니다.")
    return new


def main(key, path=PATH, now=None, fetch=get):
    now = now or datetime.now(timezone(timedelta(hours=9)))
    try:
        old = json.load(open(path, encoding="utf-8"))
        old = {"day": datetime.fromisoformat(old["day"]).strftime("%Y-%m-%d"), "rf": float(old["rf"]), "credit": float(old["credit"])}
    except (OSError, ValueError, KeyError, TypeError):
        old = None  # 없거나 깨졌으면 새로 만든다
    a, b = (now - timedelta(days=30)).strftime("%Y%m%d"), now.strftime("%Y%m%d")
    got = {k: rows(fetch(URL.format(key=key, a=a, b=b, item=code)), name) for k, (code, name) in ITEMS.items()}
    new = pick(got["rf"], got["credit"], old, now.strftime("%Y-%m-%d"))
    if new != old:
        with open(path, "w", encoding="utf-8") as f:
            f.write(json.dumps(new, indent=1) + "\n")
    print("금리", new["day"], "국고채 3년", new["rf"], "회사채 BBB- 3년", new["credit"], "(그대로)" if new == old else "(새 값)")
    return new


if __name__ == "__main__":
    k = os.environ.get("ECOS_API_KEY", "").strip()
    if not k:
        print("::notice::ECOS_API_KEY가 없어 금리는 지난 값을 그대로 씁니다")
        sys.exit(0)
    try:
        main(k)
    except Exception as ex:  # 주소에 인증키가 들어 있으니 오류 글을 그대로 찍지 않는다
        print("금리를 받지 못했습니다:", ex if isinstance(ex, RateError) else f"{type(ex).__name__} {getattr(ex, 'code', '')}")
        sys.exit(1)
