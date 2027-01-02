"""청담동 바둑이 같이 하기: 규칙과 컴퓨터 상대가 화면 쪽(docs/baduki)과 똑같은지, 끝까지 규칙대로 치는지"""
import hashlib
import json
import os
import random
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import baduki_engine as be  # noqa: E402

DATA = json.load(open(os.path.join(os.path.dirname(__file__), "baduki_trace.json"), encoding="utf-8"))


def canon(x):
    return json.dumps(x, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def jsonish(v):
    return json.loads(json.dumps(v))  # 숫자 키를 글자로 (화면으로 보낼 때와 같게)


def rng(s):
    """화면 쪽 시험과 같은 난수 (mulberry32)"""
    st = [s & 0xFFFFFFFF]

    def f():
        st[0] = a = (st[0] + 0x6D2B79F5) & 0xFFFFFFFF
        t = (a ^ a >> 15) * (1 | a) & 0xFFFFFFFF
        t = (t + ((t ^ t >> 7) * (61 | t) & 0xFFFFFFFF) & 0xFFFFFFFF) ^ t
        return ((t ^ t >> 14) & 0xFFFFFFFF) / 4294967296
    return f


def test_same_rules():
    n = 0
    for t in DATA["games"]:
        r, a, h = iter(t["r"]), iter(t["a"]), iter(t["h"])
        g = be.Game(t["n"], t["stack"], t["up"], rand=lambda k: next(r))

        def snap():
            s = "".join(canon(jsonish(g.view(i))) for i in range(g.n))
            assert hashlib.sha1(s.encode()).hexdigest()[:10] == next(h), (n, g.hand_no, g.street, g.phase)
        while h.__length_hint__():
            g.start()
            snap()
            n += 1
            while g.phase != "end":
                if g.phase == "act":
                    g.act(*next(a))
                elif g.phase == "draw":
                    g.draw(next(a)[1])
                else:
                    g.step()
                snap()
                n += 1
    assert n > 1000


def test_same_bots():
    for i, lv, sty, v, seat, kind, what in DATA["bots"]:
        assert be.decide(v, seat, lv, sty, rng(i)) == (kind, what), i


def test_play():
    rnd, hands, k, t, worst = random.Random(3), 0, 0, 0.0, 0.0
    for i in range(16):
        g = be.Game(2 + i % 4, 10000, 4, rand=rnd.randrange)
        for _ in range(300):
            g.start()
            hands += 1
            while g.phase != "end":
                held = [c for p in g.live() for c in p.cards] + g.deck + g.muck
                assert len(held) == len(set(held))
                if g.phase in ("act", "draw"):
                    v = g.view(g.to_act)
                    assert all(p["cards"] is None for p in v["players"] if p["seat"] != g.to_act) and "deck" not in v
                    s = time.perf_counter()
                    kind, what = be.decide(v, g.to_act, i % 3, rnd.choice(list(be.BOTS.values())), rnd.random)
                    s = time.perf_counter() - s
                    t, worst, k = t + s, max(worst, s), k + 1
                    g.draw(what) if kind == "draw" else g.act(kind, what)
                else:
                    g.step()
                assert sum(p.stack + p.total for p in g.ps) == g.total
            if sum(p.stack > 0 for p in g.ps) == 1:
                break
    print(f"{hands}판, 컴퓨터가 한 번 고르는 데 평균 {t / k * 1000:.2f}ms, 가장 길 때 {worst * 1000:.1f}ms")


def test_bad_moves():
    g = be.Game(3, 10000, 0)
    g.start()
    for f in (lambda: g.draw([]), lambda: g.act("raise", 7), lambda: g.act("raise", True), lambda: g.act("fold"), lambda: g.act("x"), g.step):
        try:
            f()
        except be.Rule:
            continue
        raise AssertionError("막혀야 하는 행동이 통과함")
    while g.phase == "act":
        g.act("check")
    g.step()
    me = g.ps[g.to_act]
    other = next(p for p in g.ps if p is not me).cards[0]
    for out in ([other], [me.cards[0]] * 2, "x", [True], [None], None, me.cards + [other]):
        try:
            g.draw(out)
        except be.Rule:
            continue
        raise AssertionError("남의 카드나 잘못된 카드가 통과함")


if __name__ == "__main__":
    for f in (test_same_rules, test_same_bots, test_play, test_bad_moves):
        f()
    print("모두 통과")
