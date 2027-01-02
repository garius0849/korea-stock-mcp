"""청담동 바둑이: 같이 하기 방에서 쓰는 규칙과 컴퓨터 상대 (표준 라이브러리만 사용)

docs/baduki/index.html 안의 규칙(BE)과 컴퓨터 상대(AI)를 그대로 옮긴 것이다. 같은 카드와 같은 행동이면 두 쪽 결과가 똑같아야 하고,
tests/test_baduki.py가 미리 뽑아 둔 기록(tests/baduki_trace.json)으로 그것을 확인한다. 한쪽을 고치면 다른 쪽도 고칠 것.

카드: 0~51 정수. 숫자 = c >> 2 (0=A, 1=2 … 12=K, A가 가장 낮음), 무늬 = c & 3 (0♠ 1♥ 2♦ 3♣)
"""
import json
import math
import os
import random
import secrets
from array import array

UNIT = 10
MAXR = 4  # 한 차례 베팅에서 거는 횟수: 처음 거는 것 한 번과 올리기 세 번
LEVELS = [100, 200, 300, 400, 600, 800, 1000, 1500, 2000, 3000, 4000, 6000, 8000, 10000, 15000, 20000, 30000, 40000, 60000, 80000]
RN = ["A", "2", "3", "4", "5", "6", "7", "8", "9", "10", "J", "Q", "K"]


class Rule(Exception):
    """규칙에 맞지 않는 행동."""


# ------------------------------------------------------------ 족보: 무늬도 숫자도 겹치지 않는 카드만 셈

def _subsets():  # 화면 쪽과 같은 순서 (많은 쪽부터, 같으면 번호 순서)
    return sorted((tuple(j for j in range(4) if (i + 1) >> j & 1) for i in range(15)), key=lambda s: -len(s))


SUB = _subsets()


def best(cs):
    """가장 좋은 카드 묶음 (점수, 카드들). 점수가 크면 이기고 같으면 비긴다."""
    bv, use = -1, ()
    for s in SUB:
        if use and len(s) < len(use):
            break
        if len({cs[j] >> 2 for j in s}) < len(s) or len({cs[j] & 3 for j in s}) < len(s):
            continue
        a = sorted((cs[j] >> 2 for j in s), reverse=True)
        v = len(a)
        for i in range(4):
            v = v << 4 | (13 - a[i] if i < len(a) else 0)
        if v > bv:
            bv, use = v, s
    return bv, [cs[j] for j in use]


def hand_name(v):
    n, r = v >> 16, [13 - x for x in (v >> 12 & 15, v >> 8 & 15, v >> 4 & 15, v & 15) if x]
    t = "-".join(RN[x] for x in reversed(r))
    if n == 4:
        return {(3, 2, 1, 0): "골프", (4, 2, 1, 0): "세컨드", (4, 3, 1, 0): "써드"}.get(tuple(r)) or RN[r[0]] + "탑 메이드"
    return t + {3: " 베이스", 2: " 투베이스", 1: " 노베이스"}[n]


# ------------------------------------------------------------ 게임

class P:
    __slots__ = ("seat", "stack", "out", "place", "cards", "gone", "news", "draws", "rs", "bet", "total", "folded", "allin", "level", "start")

    def __init__(self, seat, stack):
        self.seat, self.stack, self.start = seat, stack, stack
        self.out, self.place, self.cards, self.gone, self.news, self.draws, self.rs = False, 0, [], [], [], [], [0, 0, 0, 0]
        self.bet, self.total, self.folded, self.allin, self.level = 0, 0, True, False, None


def _fl(x):
    return x // UNIT * UNIT


class Game:
    def __init__(self, n, stack, up=10, rand=secrets.randbelow):
        self.n, self.up, self.rand = n, up, rand
        self.hand_no, self.button, self.total = 0, -1, n * stack
        self.ps = [P(i, stack) for i in range(n)]
        self.phase, self.log, self.result = "", [], None
        self.to_act, self.street, self.open = -1, 0, False

    # ---- 도우미
    def level_no(self):
        return min(len(LEVELS) - 1, (max(1, self.hand_no) - 1) // self.up if self.up else 0)

    def _after(self, i, ok):
        for k in range(1, self.n + 1):
            p = self.ps[(i + k) % self.n]
            if ok(p):
                return p.seat
        return -1

    def _mix(self, d):
        for i in range(len(d) - 1, 0, -1):
            j = self.rand(i + 1)
            d[i], d[j] = d[j], d[i]
        return d

    def live(self):
        return [p for p in self.ps if not p.folded]

    def pot(self):
        return sum(p.total for p in self.ps)

    # ---- 한 판
    def start(self):
        ps, inn = self.ps, lambda p: not p.out
        for p in ps:
            if p.stack <= 0:
                p.out = True
        alive = [p for p in ps if not p.out]
        if len(alive) < 2:
            raise Rule("두 명이 있어야 해요")
        self.button = alive[self.rand(len(alive))].seat if self.hand_no == 0 else self._after(self.button, inn)
        self.hand_no += 1
        self.lv = self.level_no()
        self.ante = LEVELS[self.lv]
        self.deck, self.muck = self._mix(list(range(52))), []
        self.street, self.cur, self.min_raise, self.nr, self.to_act = 0, 0, self.ante, 0, -1
        self.phase, self.log, self.open, self.result = "act", [], False, None
        for p in ps:
            p.cards, p.gone, p.news, p.draws, p.rs = [], [], [], [], [0, 0, 0, 0]
            p.bet, p.total, p.folded, p.allin, p.level, p.start = 0, 0, p.out, False, None, p.stack
        for p in alive:
            a = min(self.ante, p.stack)
            p.stack -= a
            p.total = a
            p.allin = p.stack == 0
        for _ in range(4):
            j = self.button
            for _ in alive:
                j = self._after(j, inn)
                ps[j].cards.append(self.deck.pop())
        self._settle(self.button)

    @staticmethod
    def _pay(p, amt):
        a = min(amt, p.stack)
        p.stack -= a
        p.bet += a
        p.total += a
        if p.stack == 0:
            p.allin = True
        return a

    def _target(self, p):
        others = [q for q in self.ps if not q.folded and q is not p]
        lone = all(q.allin for q in others)
        return lone, (max([0] + [q.bet for q in others]) if lone else self.cur)

    def _needs(self, p):
        if p.folded or p.allin:
            return False
        lone, to = self._target(p)
        return p.bet < to if lone else (p.level is None or p.bet < to)

    def legal(self):
        if self.phase != "act":
            return None
        p = self.ps[self.to_act]
        lone, to = self._target(p)
        mx = p.bet + p.stack
        call = max(0, min(p.stack, to - p.bet))
        opts = []
        if not lone and mx > self.cur and self.nr < MAXR and (p.level is None or self.cur - p.level >= self.min_raise):
            pot = self.pot() + max(0, self.cur - p.bet)
            low = max(self.cur * 2, self.cur + self.min_raise) if self.cur else self.ante
            for k, t in (("dbl", low) if self.cur else ("min", self.ante), ("q", self.cur + _fl(pot // 4)), ("h", self.cur + _fl(pot // 2))):
                if t >= mx:
                    if all(o["k"] != "all" for o in opts):
                        opts.append({"k": "all", "to": mx})
                elif t >= low and all(o["to"] != t for o in opts):
                    opts.append({"k": k, "to": t})
        return {"seat": p.seat, "toCall": call, "canCheck": call == 0, "callAllin": call > 0 and call == p.stack, "opts": opts, "isBet": self.cur == 0}

    def act(self, kind, to=None):
        L = self.legal()
        if not L:
            raise Rule("지금은 베팅할 때가 아니에요")
        p = self.ps[self.to_act]
        e = {"seat": p.seat, "street": self.street, "type": kind, "pot": self.pot(), "toCall": L["toCall"]}
        if kind == "fold":
            if L["canCheck"]:
                raise Rule("체크할 수 있으면 다이하지 않아요")
            p.folded = True
        elif kind == "check":
            if not L["canCheck"]:
                raise Rule("체크할 수 없어요")
        elif kind == "call":
            if L["canCheck"]:
                raise Rule("콜할 금액이 없어요")
            e["amt"] = self._pay(p, L["toCall"])
        elif kind == "raise":
            o = next((o for o in L["opts"] if type(to) is int and o["to"] == to), None)
            if not o:
                raise Rule("걸 수 있는 금액이 아니에요")
            e.update(k=o["k"], isBet=L["isBet"], by=to - self.cur, to=to, cur=self.cur)
            self._pay(p, to - p.bet)
            if e["by"] >= self.min_raise or e["isBet"]:  # 모자란 올인은 올리는 폭을 바꾸지 않는다
                self.min_raise = max(e["by"], self.ante)
            self.cur = to
            self.nr += 1
            p.rs[self.street] += 1
        else:
            raise Rule("모르는 행동이에요")
        e["allin"] = p.allin
        p.level = self.cur
        self.log.append(e)
        self._settle(p.seat)

    def _settle(self, frm):
        live = self.live()
        if len(live) == 1:
            self._uncalled()
            self._award(True)
            return
        nx = self._after(frm, self._needs)
        if nx >= 0:
            self.to_act, self.phase = nx, "act"
            return
        self._uncalled()
        self.to_act = -1
        if sum(not p.allin for p in live) <= 1:
            self.open = True  # 더 걸 사람이 없음. 카드는 끝까지 바꾸고 마지막에 폄
        self.phase = "show" if self.street == 3 else "next"

    def _uncalled(self):
        s = sorted(self.ps, key=lambda p: -p.bet)
        x = s[0].bet - s[1].bet
        if x > 0:
            p = s[0]
            p.bet -= x
            p.total -= x
            p.stack += x
            p.allin = False
            self.log.append({"seat": p.seat, "street": self.street, "type": "back", "amt": x})

    def step(self):
        """사람이 고를 것이 없는 다음 일: 바꾸기 시작하기 또는 카드 펴기."""
        if self.phase == "show":
            return self._award(False)
        if self.phase != "next":
            raise Rule("카드를 바꿀 때가 아니에요")
        for p in self.ps:
            p.bet, p.level = 0, None
        self.street += 1
        self.cur, self.min_raise, self.nr, self.phase = 0, self.ante, 0, "draw"
        self.to_act = self._after(self.button, lambda p: not p.folded)
        self.log.append({"type": "street", "street": self.street})

    def draw(self, out):
        """버릴 카드들을 받아 그만큼 새로 준다. 빈 목록이면 그대로(패스)."""
        if self.phase != "draw":
            raise Rule("카드를 바꿀 때가 아니에요")
        p = self.ps[self.to_act]
        if not isinstance(out, list) or len(out) > 4 or any(type(c) is not int or c not in p.cards for c in out) or len(set(out)) != len(out):
            raise Rule("내 카드만 바꿀 수 있어요")
        p.news = []
        for c in out:
            if not self.deck:  # 남은 카드가 떨어지면 먼저 버린 카드를 섞어 다시 쓴다. 지금 버린 카드는 넣지 않는다
                self.deck, self.muck = self._mix(self.muck), []
                for q in self.ps:
                    q.gone = []
                self.log.append({"type": "mix", "street": self.street})
            x = self.deck.pop()
            p.cards[p.cards.index(c)] = x
            p.news.append(x)
        self.muck += out
        p.gone += out
        p.draws.append(len(out))
        self.log.append({"seat": p.seat, "street": self.street, "type": "draw", "k": len(out)})
        nx = self._after(p.seat, lambda q: not q.folded and len(q.draws) < self.street)
        if nx >= 0:
            self.to_act = nx
        else:
            self._settle(self.button)

    def _award(self, by_fold):
        ps, res = self.ps, {"byFold": by_fold, "pots": [], "won": {}, "hands": {}}
        live = self.live()
        if by_fold:
            pots = [{"amount": self.pot(), "who": [live[0].seat], "own": False}]
        else:
            pots, prev, lv = [], 0, sorted({p.total for p in live})
            for i, x in enumerate(lv):
                cap = float("inf") if i == len(lv) - 1 else x
                part = [min(p.total, cap) - min(p.total, prev) for p in ps]
                who = [p.seat for p in live if p.total >= x]
                if sum(part) > 0:
                    if pots and len(pots[-1]["who"]) == len(who):
                        pots[-1]["amount"] += sum(part)
                    else:
                        pots.append({"amount": sum(part), "who": who, "own": sum(y > 0 for y in part) == 1})
                prev = x
            for p in live:
                v, use = best(p.cards)
                res["hands"][p.seat] = {"v": v, "name": hand_name(v), "best": use}
        for q in pots:
            if q["own"]:  # 혼자 낸 몫은 돌려준다
                ps[q["who"][0]].stack += q["amount"]
                self.log.append({"seat": q["who"][0], "street": self.street, "type": "back", "amt": q["amount"]})
                continue
            w = q["who"]
            if not by_fold:
                m = max(res["hands"][s]["v"] for s in w)
                w = [s for s in w if res["hands"][s]["v"] == m]
            w = sorted(w, key=lambda s: (s - self.button - 1) % self.n)  # 딱 나눠지지 않는 칩은 선부터 하나씩
            each = _fl(q["amount"] // len(w))
            rest, got = q["amount"] - each * len(w), {}
            for s in w:
                x = min(rest, UNIT)
                rest -= x
                got[s] = each + x
            got[w[0]] += rest
            for s in w:
                res["won"][s] = res["won"].get(s, 0) + got[s]
                ps[s].stack += got[s]
            res["pots"].append({"amount": q["amount"], "who": q["who"], "winners": w, "got": got})
        for p in ps:
            p.bet, p.total, p.allin = 0, 0, False
        self.phase, self.to_act, self.result = "end", -1, res
        left = sum(not p.out and p.stack > 0 for p in ps)
        for i, p in enumerate(sorted((p for p in ps if not p.out and p.stack == 0), key=lambda p: -p.start)):
            p.place = left + 1 + i
        if left == 1:
            next(p for p in ps if p.stack > 0).place = 1

    # ---- 보여 줄 것
    def view(self, seat, since=0):
        """한 자리에서 볼 수 있는 것만. 남의 카드는 마지막에 펼 때까지 None이고, 남이 버린 카드와 남은 카드 더미는 아예 넣지 않는다. seat=-1이면 구경."""
        L, up, lv = self.legal(), self.phase == "end" and not self.result["byFold"], self.lv
        me = self.ps[seat] if seat >= 0 else None
        return {
            "seat": seat, "n": self.n, "handNo": self.hand_no, "lv": lv + 1, "ante": self.ante,
            "next": {"ante": LEVELS[lv + 1], "left": (lv + 1) * self.up - self.hand_no + 1} if self.up and lv + 1 < len(LEVELS) else None,
            "button": self.button, "first": self._after(self.button, lambda p: not p.out), "street": self.street, "pot": self.pot(), "phase": self.phase,
            "toAct": self.to_act, "cur": self.cur, "minRaise": self.min_raise, "nr": self.nr, "open": self.open, "result": self.result,
            "legal": L if L and L["seat"] == seat else None, "log": self.log[since:],
            "gone": list(me.gone) if me else [], "news": list(me.news) if me and me.draws else [],
            "players": [{"seat": p.seat, "stack": p.stack, "bet": p.bet, "total": p.total, "folded": p.folded, "allin": p.allin, "out": p.out,
                         "acted": p.level is not None, "draws": list(p.draws), "rs": list(p.rs), "place": p.place, "has": bool(p.cards) and not p.folded,
                         "cards": list(p.cards) if p.seat == seat or (up and not p.folded) else None} for p in self.ps]}


# ------------------------------------------------------------ 컴퓨터 상대. view()가 준 것만 본다

def _load():
    t = json.load(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "baduki_table.json"), encoding="utf-8"))
    s, masks = "".join(t["s"]), [m for m in range(8192) if bin(m).count("1") <= 4]
    n = len(masks)
    ix = array("h", [-1]) * 8192
    for i, m in enumerate(masks):
        ix[m] = i
    return {k: array("f", (((92 if c == "!" else ord(c)) - 35) / 90 for c in s[j * n:(j + 1) * n])) for j, k in enumerate(t["keys"])}, ix


TB, IX = _load()
PC = [bin(m).count("1") for m in range(16)]
MS = sorted(range(1, 16), key=lambda m: -PC[m])
MJ = [[j for j in range(4) if m >> j & 1] for m in range(16)]
CFG = {"a": .55, "b": .25, "tb": .227, "tr": 1.594, "w": .16, "bl": .059, "sn": .02, "r": (.86, .9, .95, 1), "wf": .017, "c": .12}
SK = ({"nz": .85, "lo": .1, "sl": .3}, {"nz": .3, "lo": .03, "sl": .05}, {"nz": .05, "lo": 0, "sl": 0})  # 쉬움, 보통, 어려움
# 이름: 얼마나 자주 따라오는지, 얼마나 세게 치는지 (화면 쪽 BOTS와 같음)
BOTS = {"유리": (1.03, 1.25), "태산": (.9, .8), "민재": (.93, 1.05), "하나": (1.12, .8), "강사장": (1.05, 1.4), "준호": (1.1, .7), "윤여사": (1.15, 1.1), "소라": (.95, 1.2)}


def _clip(x, a, b):
    return a if x < a else b if x > b else x


def _lg(p):
    return math.log(p / (1 - p))


def _sg(x):
    return 0.0 if x < -700 else 1 / (1 + math.exp(-x))


def _tabs(d, opps):
    out = []
    for p in opps:
        j = len(p["draws"])
        out.append(TB[f"{d}:{1 + (j - 1) * 3 + min(2, p['draws'][-1]) if j else 0}"])
    return out


def _strong(cs, tb):
    """남길 묶음 고르기: 상대 모두를 이길 확률이 가장 큰 것 → (확률, 남길 자리 비트, 묶음 번호)"""
    b, bm, bi = -1.0, 0, 0
    for m in MS:
        r = u = 0
        for j in MJ[m]:
            x, y = 1 << (cs[j] >> 2), 1 << (cs[j] & 3)
            if r & x or u & y:
                break
            r |= x
            u |= y
        else:
            i, v = IX[r], 1.0
            for t in tb:
                v *= t[i]
            if v > b + 1e-6:
                b, bm, bi = v, m, i
    return b, bm, bi


def decide(v, seat, lv=1, style=(1, 1), rnd=random.random):
    """v = Game.view(seat). 돌려주는 것: ("draw", 버릴 카드들) 또는 (행동, 금액)"""
    p, sk, ps, st = CFG, SK[lv], v["players"], v["street"]
    loose, aggr = style
    me = ps[seat]
    cs, opps = me["cards"], [q for q in ps if q["seat"] != seat and not q["folded"] and not q["out"]]
    if v["phase"] == "draw":
        d = 4 - st
        m = _strong(cs, _tabs(d, opps))[1]
        if d <= 2 and PC[m] == 3 and len(opps) <= 2 and rnd() < p["sn"] * aggr and all(o["draws"][-1] > 0 for o in opps):
            m = 15  # 가끔은 안 바꾸고 센 척
        if sk["sl"] and rnd() < sk["sl"]:
            use = best(cs)[1]
            m = sum(1 << j for j, c in enumerate(cs) if c in use)
        return "draw", [c for j, c in enumerate(cs) if not m >> j & 1]
    L = v["legal"]
    tb = _tabs(3 - st, opps)
    i, s = _strong(cs, tb)[2], 1.0
    for t, o in zip(tb, opps):
        e, adj = _clip(t[i], .004, .996), p["a"] * o["rs"][st] + p["b"] * (o["rs"][st - 1] if st else 0)
        s *= _sg(_lg(e) - adj) if adj else e
    if sk["nz"]:
        g = 0.0
        for _ in range(6):
            g += rnd()
        s = _sg(_lg(_clip(s, .004, .996)) + (g - 3) / .7071 * sk["nz"])
    call, opts, n = L["toCall"], L["opts"], len(opps)
    rep = st > 0 and not call and me["draws"][st - 1] == 0 and all(o["draws"][st - 1] > 0 for o in opps) and n < 3
    need, x = call / (v["pot"] + call), min(.99, s * loose + sk["lo"])
    z, up, fold = _lg(_clip(x, .002, .998)) - _lg(1 / (n + 1)), 0.0, 0.0
    if opts:
        up = _sg((z - (p["tr"] if need > 0 else p["tb"])) / p["w"]) * .92
        if z < 0:
            up = max(up, p["bl"] * .35 if need > 0 else .5 if rep else p["bl"] * (1.6 if st == 3 else 1) * (.4 if n > 2 else 1))
    if need > 0:
        fold = _sg((need - x * p["r"][st] - p["c"] * (need if st < 3 else 0)) / p["wf"])
    f0, f1 = fold * (1 - up), (1 - fold) * (1 - up)
    u, go = rnd(), up * (1 if z > 0 else aggr)
    if opts and go > 0:
        go = min(.95, go * (1 + (aggr - 1) * .5 if aggr > 1 else .5 + aggr * .5))
    if u < go:
        r = rnd()
        return "raise", opts[len(opts) - 1 if r < (.78 if z > 1.1 or z < 0 else .42) else int(rnd() * len(opts))]["to"]
    if L["canCheck"]:
        return "check", None
    return ("fold" if rnd() < f0 / max(1e-9, f0 + f1) else "call"), None
