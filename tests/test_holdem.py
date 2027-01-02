"""홀덤 같이 하기: 규칙이 화면 쪽(docs/holdem)과 똑같은지, 컴퓨터 상대가 규칙대로 끝까지 치는지"""
import hashlib
import json
import os
import random
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import holdem_engine as he  # noqa: E402


def canon(x):
    return json.dumps(x, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def jsonish(v):
    return json.loads(json.dumps(v))  # 숫자 키를 글자로 (화면으로 보낼 때와 같게)


def replay(path):
    n = 0
    for t in json.load(open(path)):
        r, a, h = iter(t["r"]), iter(t["a"]), iter(t["h"])
        g = he.Game(t["n"], t["stack"], t["up"], rand=lambda k: next(r))

        def snap():
            s = "".join(canon(jsonish(g.view(i))) for i in range(g.n))
            assert hashlib.sha1(s.encode()).hexdigest()[:10] == next(h), (n, g.hand_no, g.street)
        while True:
            g.start()
            snap()
            n += 1
            while g.phase != "end":
                if g.phase == "act":
                    g.act(*next(a))
                else:
                    g.step()
                snap()
                n += 1
            if sum(p.stack > 0 for p in g.ps) == 1:
                break
            if h.__length_hint__() == 0:  # 기록이 여기까지
                break
    return n


def test_same_rules():
    assert replay(os.path.join(os.path.dirname(__file__), "holdem_trace.json")) > 500


def test_bots():
    rnd, hands, t, k, worst = random.Random(3), 0, 0.0, 0, 0.0
    for i in range(24):
        n = 2 + i % 8
        g = he.Game(n, 20000, 4, rand=lambda m: rnd.randrange(m))
        for _ in range(400):
            g.start()
            hands += 1
            while g.phase != "end":
                if g.phase == "act":
                    v = g.view(g.to_act)
                    assert all(p["cards"] is None for p in v["players"] if p["seat"] != v["seat"])
                    s = time.perf_counter()
                    a = he.bot(v, i % 3, rnd)
                    d = time.perf_counter() - s
                    t, k, worst = t + d, k + 1, max(worst, d)
                    g.act(*a)
                else:
                    g.step()
                assert sum(p.stack for p in g.ps) + g.pot() == g.total
            if sum(p.stack > 0 for p in g.ps) == 1:
                break
        assert sorted(p.place for p in g.ps) == list(range(1, n + 1))
    print(f"컴퓨터끼리 대회 24개 {hands}판, 결정 {k}번, 평균 {t / k * 1000:.2f}ms 최대 {worst * 1000:.1f}ms")


if __name__ == "__main__":
    if len(sys.argv) > 1:
        print("화면 대조", replay(sys.argv[1]), "개 모두 같음")
    else:
        test_same_rules()
        test_bots()
        print("ok")
