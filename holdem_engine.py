"""홀덤 연습: 같이 하기 방에서 쓰는 규칙과 컴퓨터 상대 (표준 라이브러리만 사용)

docs/holdem/index.html 안의 규칙(HE)을 그대로 옮긴 것이다. 같은 카드와 같은 행동이면 두 쪽 결과가 똑같아야 하고,
tests/test_holdem.py가 미리 뽑아 둔 기록(tests/holdem_trace.json)으로 그것을 확인한다. 한쪽 규칙을 고치면 다른 쪽도 고칠 것.

카드: 0~51 정수. 숫자 = c >> 2 (0=2 … 12=A), 무늬 = c & 3 (0♠ 1♥ 2♦ 3♣)
"""
import random
import secrets

UNIT = 100
LEVELS = [(100, 200), (200, 300), (200, 400), (300, 500), (300, 600), (400, 800), (500, 1000), (600, 1200), (800, 1600),
          (1000, 2000), (1500, 2500), (1500, 3000), (2000, 4000), (3000, 5000), (3000, 6000), (4000, 8000), (5000, 10000),
          (6000, 12000), (10000, 15000), (10000, 20000), (15000, 30000), (20000, 40000), (30000, 60000), (50000, 100000)]
RN = ["2", "3", "4", "5", "6", "7", "8", "9", "10", "J", "Q", "K", "A"]
POS = {2: ["SB", "BB"], 3: ["BTN", "SB", "BB"], 4: ["BTN", "SB", "BB", "CO"], 5: ["BTN", "SB", "BB", "UTG", "CO"],
       6: ["BTN", "SB", "BB", "UTG", "HJ", "CO"], 7: ["BTN", "SB", "BB", "UTG", "LJ", "HJ", "CO"],
       8: ["BTN", "SB", "BB", "UTG", "UTG+1", "LJ", "HJ", "CO"], 9: ["BTN", "SB", "BB", "UTG", "UTG+1", "UTG+2", "LJ", "HJ", "CO"]}


class Rule(Exception):
    """규칙에 맞지 않는 행동."""


# ------------------------------------------------------------ 족보

def _straight(m):
    for h in range(12, 3, -1):
        if (m >> (h - 4)) & 31 == 31:
            return h
    return 3 if m & 0x100F == 0x100F else -1


def _top(m, n):
    v, r = 0, 12
    while r >= 0 and n > 0:
        if m >> r & 1:
            v = v << 4 | r
            n -= 1
        r -= 1
    return v


def score(cs):
    """5~7장 중 가장 좋은 다섯 장의 점수. 크면 이기고 같으면 비긴다."""
    cnt, sm, sc, m = [0] * 13, [0] * 4, [0] * 4, 0
    for c in cs:
        r, s = c >> 2, c & 3
        cnt[r] += 1
        sm[s] |= 1 << r
        sc[s] += 1
        m |= 1 << r
    fl = next((s for s in range(4) if sc[s] >= 5), -1)
    if fl >= 0:
        h = _straight(sm[fl])
        if h >= 0:
            return 8 << 20 | h
    q = t = p1 = p2 = -1
    for r in range(12, -1, -1):
        k = cnt[r]
        if k == 4:
            if q < 0:
                q = r
        elif k == 3 and t < 0:
            t = r
        elif k >= 2:
            if p1 < 0:
                p1 = r
            elif p2 < 0:
                p2 = r
    if q >= 0:
        return 7 << 20 | q << 4 | _top(m & ~(1 << q), 1)
    if t >= 0 and p1 >= 0:
        return 6 << 20 | t << 4 | p1
    if fl >= 0:
        return 5 << 20 | _top(sm[fl], 5)
    h = _straight(m)
    if h >= 0:
        return 4 << 20 | h
    if t >= 0:
        return 3 << 20 | t << 8 | _top(m & ~(1 << t), 2)
    if p2 >= 0:
        return 2 << 20 | p1 << 8 | p2 << 4 | _top(m & ~(1 << p1) & ~(1 << p2), 1)
    if p1 >= 0:
        return 1 << 20 | p1 << 12 | _top(m & ~(1 << p1), 3)
    return _top(m, 5)


def hand_name(v):
    c, a, b = v >> 20, v >> 4 & 15, v & 15
    if c == 8:
        return "로열 플러시" if b == 12 else "스트레이트 플러시"
    if c == 7:
        return RN[a] + " 포카드"
    if c == 6:
        return f"풀하우스 ({RN[a]}·{RN[b]})"
    if c == 5:
        return RN[v >> 16 & 15] + " 플러시"
    if c == 4:
        return RN[b] + " 스트레이트"
    if c == 3:
        return RN[v >> 8 & 15] + " 트리플"
    if c == 2:
        return f"{RN[v >> 8 & 15]}·{RN[a]} 투 페어"
    if c == 1:
        return RN[v >> 12 & 15] + " 원 페어"
    return RN[v >> 16 & 15] + " 하이카드"


def best5(cs):
    from itertools import combinations
    t = score(cs)
    for h in combinations(cs, 5):
        if score(h) == t:
            return list(h)
    return list(cs)[:5]


# ------------------------------------------------------------ 게임

class P:
    __slots__ = ("seat", "stack", "out", "place", "cards", "bet", "total", "folded", "allin", "level", "start")

    def __init__(self, seat, stack):
        self.seat, self.stack, self.start = seat, stack, stack
        self.out, self.place, self.cards, self.bet, self.total = False, 0, [], 0, 0
        self.folded, self.allin, self.level = True, False, None


class Game:
    def __init__(self, n, stack, up=10, ante=True, rand=secrets.randbelow):
        self.n, self.up, self.ante, self.rand = n, up, ante, rand
        self.hand_no, self.button, self.sb, self.bb, self.total = 0, -1, -1, -1, n * stack
        self.base = 0  # 이 대회를 시작하기 전의 판 번호 (방에서 새로 시작해도 판 번호가 겹치지 않게)
        self.ps = [P(i, stack) for i in range(n)]
        self.phase, self.log, self.board, self.result = "", [], [], None
        self.dead, self.to_act, self.street, self.open = 0, -1, 0, False

    # ---- 도우미
    def level_no(self):
        return min(len(LEVELS) - 1, (max(1, self.hand_no - self.base) - 1) // self.up if self.up else 0)

    def _after(self, i, ok):
        for k in range(1, self.n + 1):
            p = self.ps[(i + k) % self.n]
            if ok(p):
                return p.seat
        return -1

    def live(self):
        return [p for p in self.ps if not p.folded]

    def pot(self):
        return sum(p.total for p in self.ps) + (self.dead if self.phase != "end" else 0)

    def positions(self):
        seats = [s for s in ((self.button + k) % self.n for k in range(self.n))
                 if not self.ps[s].out or s in (self.button, self.sb)]
        return {s: POS[len(seats)][i] for i, s in enumerate(seats) if not self.ps[s].out}

    # ---- 한 판
    def start(self):
        ps = self.ps
        for p in ps:
            if p.stack <= 0:
                p.out = True
        alive = [p for p in ps if not p.out]
        if len(alive) < 2:
            raise Rule("두 명이 있어야 해요")
        first = self.hand_no == self.base
        self.hand_no += 1
        inn = lambda p: not p.out  # noqa: E731
        if len(alive) == 2:  # 둘이면 딜러가 스몰 블라인드
            self.bb = alive[self.rand(2)].seat if first else self._after(self.bb, inn)
            self.sb = self.button = self._after(self.bb, inn)
        elif first:
            self.button = alive[self.rand(len(alive))].seat
            self.sb = self._after(self.button, inn)
            self.bb = self._after(self.sb, inn)
        else:  # 대회 규칙(데드 버튼): 빅 블라인드가 한 명씩 옮겨 가고 나머지가 따라온다
            self.button, self.sb, self.bb = self.sb, self.bb, self._after(self.bb, inn)
        self.lv = self.level_no()
        self.sb_amt, self.bb_amt = LEVELS[self.lv]
        deck = list(range(52))
        for i in range(51, 0, -1):
            j = self.rand(i + 1)
            deck[i], deck[j] = deck[j], deck[i]
        self.deck, self.board, self.street, self.cur, self.min_raise = deck, [], 0, self.bb_amt, self.bb_amt
        self.to_act, self.phase, self.log, self.open, self.dead, self.result = -1, "act", [], False, 0, None
        for p in ps:
            p.cards, p.bet, p.total, p.folded, p.allin, p.level, p.start = [], 0, 0, p.out, False, None, p.stack
        for _ in range(2):
            j = self.button
            for _ in alive:
                j = self._after(j, inn)
                ps[j].cards.append(deck.pop())
        s, b = ps[self.sb], ps[self.bb]
        if not s.out:
            self._pay(s, self.sb_amt)
            self.log.append({"seat": s.seat, "street": 0, "type": "sb", "amt": s.bet})
        self._pay(b, self.bb_amt)
        self.log.append({"seat": b.seat, "street": 0, "type": "bb", "amt": b.bet})
        if self.ante and b.stack > 0:  # 칩이 모자라면 블라인드를 먼저 채우고 남는 만큼만 앤티
            a = min(self.bb_amt, b.stack)
            b.stack -= a
            b.start -= a
            self.dead = a
            b.allin = b.stack == 0
            self.log.append({"seat": b.seat, "street": 0, "type": "ante", "amt": a})
        self._settle(self.bb)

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
        return {"seat": p.seat, "toCall": call, "canCheck": call == 0, "callAllin": call > 0 and call == p.stack,
                "canRaise": not lone and mx > self.cur and (p.level is None or self.cur - p.level >= self.min_raise),
                "minTo": min(mx, self.cur + self.min_raise), "maxTo": mx, "isBet": self.cur == 0}

    def act(self, kind, to=None):
        L = self.legal()
        if not L:
            raise Rule("지금은 행동할 수 없어요")
        p = self.ps[self.to_act]
        e = {"seat": p.seat, "street": self.street, "type": kind, "pot": self.pot(), "toCall": L["toCall"]}
        if kind == "fold":
            if L["canCheck"]:
                raise Rule("체크할 수 있으면 폴드하지 않아요")
            p.folded = True
        elif kind == "check":
            if not L["canCheck"]:
                raise Rule("체크할 수 없어요")
        elif kind == "call":
            if L["canCheck"]:
                raise Rule("콜할 금액이 없어요")
            e["amt"] = self._pay(p, L["toCall"])
        elif kind == "raise":
            if (not L["canRaise"] or not isinstance(to, int) or isinstance(to, bool) or not L["minTo"] <= to <= L["maxTo"]
                    or (to != L["maxTo"] and to % UNIT)):
                raise Rule("레이즈 금액이 맞지 않아요")
            by = to - self.cur
            e["isBet"], e["by"] = L["isBet"], by
            self._pay(p, to - p.bet)
            e["to"] = to
            if by >= self.min_raise:  # 모자란 올인은 최소 레이즈 폭을 바꾸지 않는다
                self.min_raise = by
            self.cur = to
        else:
            raise Rule("모르는 행동이에요")
        e["allin"] = p.allin
        p.level = self.cur
        self.log.append(e)
        self._settle(p.seat)

    def _settle(self, frm):
        if len(self.live()) == 1:
            self._uncalled()
            self._award(True)
            return
        nx = self._after(frm, self._needs)
        if nx >= 0:
            self.to_act, self.phase = nx, "act"
            return
        self._uncalled()
        self.to_act = -1
        if sum(not p.allin for p in self.live()) <= 1:
            self.open = True
        self.phase = "show" if self.street == 3 else "deal"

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
        """사람이 고를 것이 없는 다음 일: 공용 카드 깔기 또는 카드 펴기."""
        if self.phase == "show":
            return self._award(False)
        if self.phase != "deal":
            raise Rule("카드를 깔 때가 아니에요")
        for p in self.ps:
            p.bet, p.level = 0, None
        self.street += 1
        self.cur, self.min_raise = 0, self.bb_amt
        self.deck.pop()
        for _ in range(3 if self.street == 1 else 1):
            self.board.append(self.deck.pop())
        self.log.append({"type": "street", "street": self.street})
        self._settle(self.button)

    def pots(self):
        lv, out, prev = sorted({p.total for p in self.live()}), [], 0
        for i, x in enumerate(lv):
            cap = float("inf") if i == len(lv) - 1 else x
            amount = sum(min(p.total, cap) - min(p.total, prev) for p in self.ps)
            who = [p.seat for p in self.live() if p.total >= x]
            if amount > 0:
                if out and len(out[-1]["who"]) == len(who):
                    out[-1]["amount"] += amount
                else:
                    out.append({"amount": amount, "who": who})
            prev = x
        if out:
            out[0]["amount"] += self.dead
        else:
            out.append({"amount": self.dead, "who": [p.seat for p in self.live()]})
        return out

    def _award(self, by_fold):
        res = {"byFold": by_fold, "pots": [], "won": {}, "hands": {}}
        if by_fold:
            lst = [{"amount": self.pot(), "who": [self.live()[0].seat]}]
        else:
            lst = self.pots()
            for p in self.live():
                cs = p.cards + self.board
                v = score(cs)
                res["hands"][p.seat] = {"v": v, "name": hand_name(v), "best": best5(cs)}
        for q in lst:
            w = q["who"]
            if not by_fold:
                m = max(res["hands"][s]["v"] for s in w)
                w = [s for s in w if res["hands"][s]["v"] == m]
            w = sorted(w, key=lambda s: (s - self.button - 1) % self.n)  # 나머지 칩은 딜러 왼쪽부터
            each = q["amount"] // len(w) // UNIT * UNIT
            rest, got = q["amount"] - each * len(w), {}
            for s in w:
                x = min(rest, UNIT)
                rest -= x
                got[s] = each + x
            got[w[0]] += rest
            for s in w:
                res["won"][s] = res["won"].get(s, 0) + got[s]
                self.ps[s].stack += got[s]
            res["pots"].append({"amount": q["amount"], "who": q["who"], "winners": w, "got": got})
        for p in self.ps:
            p.bet = p.total = 0
            p.allin = False
        self.phase, self.to_act, self.result = "end", -1, res
        left = [p for p in self.ps if not p.out and p.stack > 0]
        gone = sorted((p for p in self.ps if not p.out and p.stack == 0), key=lambda p: -p.start)
        for i, p in enumerate(gone):
            p.place = len(left) + 1 + i
        if len(left) == 1:
            left[0].place = 1

    # ---- 한 자리에 보낼 화면. 남의 카드는 공개할 때가 되기 전에는 넣지 않는다
    def view(self, seat, log_from=0):
        pos, L = self.positions(), self.legal()
        up = self.open or (self.phase == "end" and not self.result["byFold"])
        nx = LEVELS[self.lv + 1] if self.up and self.lv + 1 < len(LEVELS) else None
        return {
            "seat": seat, "n": self.n, "handNo": self.hand_no, "lv": self.lv + 1, "sb": self.sb_amt, "bb": self.bb_amt,
            "ante": self.bb_amt if self.ante else 0,
            "next": {"sb": nx[0], "bb": nx[1], "left": (self.lv + 1) * self.up - (self.hand_no - self.base) + 1} if nx else None,
            "button": self.button, "board": list(self.board), "street": self.street, "pot": self.pot(), "phase": self.phase,
            "toAct": self.to_act, "cur": self.cur, "open": self.open, "result": self.result,
            "legal": L if L and L["seat"] == seat else None, "log": self.log[log_from:],
            "players": [{"seat": p.seat, "stack": p.stack, "bet": p.bet, "folded": p.folded, "allin": p.allin, "out": p.out,
                         "place": p.place, "acted": p.level is not None, "pos": pos.get(p.seat, ""), "has": bool(p.cards) and not p.folded,
                         "cards": list(p.cards) if p.seat == seat or (up and not p.folded) else None} for p in self.ps],
        }


# ------------------------------------------------------------ 컴퓨터 상대 (자기 카드와 공개된 것만 씀)

# 시작 패 169가지의 순위(천분율, 36진수 두 글자씩)
PCT = ("enrnreqnqwr5q5otmpkghceua2ozb6qep5pnpwpeo5lmjsgxdj8nonmj8gnbohnwnnn2kpidflc780mwkvj75kmalylal1k4hlegbd73nhmgjy"
       "i43ijgiyiphygcdaak7coblgjmhsff1vglfxf9dscg9h5xm4lsjah3f3cm0ze1csbmat8951kaj4ijgreabyab0p9t987o6947i7h6g6g3d1b2"
       "8z6u0k6l5a3v2wfrf0e7cyc1a87u5r410g4m3525d4bvbsaz9n8t6r4v3e2q0b2k1iae928w7i6x635g3m2b1z1o07196f5o4s4d4g3p3b2e1r"
       "130w0t02")


def pct(cards):
    """시작 패가 상위 몇 %인지 (0~1)."""
    a, b = cards[0] >> 2, cards[1] >> 2
    hi, lo = max(a, b), min(a, b)
    t = hi * 13 + lo if cards[0] & 3 == cards[1] & 3 else lo * 13 + hi
    return int(PCT[t * 2:t * 2 + 2], 36) / 1000


# 먼저 들어갈 때의 범위: 뒤에 남은 사람 수별(1~8). 레이즈 / 10BB에서 올인
OPEN = [.60, .50, .42, .32, .25, .20, .18, .155, .13]
PUSH = [.74, .74, .44, .34, .28, .24, .20, .165, .15]


def _equity(cards, board, tops, rnd, n=70):
    """이길 확률 어림. tops = 상대마다 가질 만한 시작 패 범위."""
    rest = [c for c in range(52) if c not in cards and c not in board]
    win = 0.0
    for _ in range(n):
        d = rnd.sample(rest, 2 * len(tops) * 3 + 5)
        bd, k, his = board + d[:5 - len(board)], 5, []
        for t in tops:
            for _try in range(3):
                h = d[k:k + 2]
                k += 2
                if pct(h) <= t or _try == 2:
                    break
            his.append(h)
        me, tie = score(cards + bd), 1
        for h in his:
            v = score(h + bd)
            if v > me:
                tie = 0
                break
            tie += v == me
        if tie:
            win += 1 / tie
    return win / n


def bot(v, skill=1, rnd=random):
    """v = Game.view(컴퓨터 자리). (행동, 금액)을 돌려준다. skill 0 쉬움 1 보통 2 어려움."""
    L, me, bb = v["legal"], v["players"][v["seat"]], v["bb"]
    foes = [p for p in v["players"] if not p["folded"] and p["seat"] != v["seat"]]
    noise = (0.10, 0.045, 0.02)[skill]
    loose = (1.45, 1.08, 1.0)[skill]
    eff = min(me["bet"] + me["stack"], max(p["bet"] + p["stack"] for p in foes)) / bb
    need = L["toCall"] / (v["pot"] + L["toCall"]) if L["toCall"] else 0
    passive = ("check", None) if L["canCheck"] else ("fold", None)
    call = ("check", None) if L["canCheck"] else ("call", None)

    def raise_to(x):
        if not L["canRaise"]:
            return call
        x = int(max(L["minTo"], min(L["maxTo"], round(x / UNIT) * UNIT)))
        return "raise", L["maxTo"] if x > L["maxTo"] * 0.7 else x

    ups = [e for e in v["log"] if e["street"] == 0 and e["type"] == "raise"]
    if v["street"] == 0:
        p = pct(me["cards"]) + rnd.gauss(0, noise / 3)
        behind = sum(not q["acted"] for q in foes)
        limps = 0 if ups else sum(e["type"] == "call" for e in v["log"])
        if not ups:
            b = min(8, behind + limps)
            if L["canCheck"]:
                return raise_to((3 + limps) * bb) if p < .12 else passive
            if eff <= 12:
                return raise_to(L["maxTo"]) if p < PUSH[max(1, b)] * (1 + (10 - eff) * .05) else passive
            lim = OPEN[b if len(v["players"]) - sum(q["out"] for q in v["players"]) > 2 else 0]
            if p < lim * (0.9 + 0.1 * loose):
                return raise_to((2.2 + limps + rnd.random() * .5) * bb)
            return call if p < .5 * (loose - 1) * 2 and L["toCall"] <= bb else passive
        size = ups[-1]["to"] / bb
        if len(ups) == 1:
            if p < .05:
                return raise_to(ups[-1]["to"] * 3.2) if eff > 25 else raise_to(L["maxTo"])
            if eff <= 25 and p < .10 and not ups[-1]["allin"]:
                return raise_to(L["maxTo"])
            if L["toCall"] * 3 < me["stack"]:
                lim = (.48 if me["pos"] == "BB" else .17) * loose * min(1, 2.6 / size)
                return call if p < lim else passive
        elif p < .022:
            return raise_to(L["maxTo"])
        top = .07 if len(ups) > 1 else (.45 if size > 5 and eff < 12 else .18)
        eq = _equity(me["cards"], [], [top] + [.3] * (sum(q["acted"] for q in foes) - 1), rnd)
        return call if eq + rnd.gauss(0, noise) > need + .03 - (loose - 1) * .1 else passive

    tops = []
    for q in foes:
        t = .55
        for e in v["log"]:
            if e.get("seat") == q["seat"]:
                if e["type"] == "raise":
                    t = min(t, .2) * (.8 if e["street"] else 1)
                elif e["type"] == "call":
                    t = min(t, .35)
        tops.append(max(.08, t))
    eq = _equity(me["cards"], v["board"], tops, rnd) + rnd.gauss(0, noise)
    n = len(foes)
    strong = (.62, .50, .42)[min(n, 3) - 1]
    if L["canCheck"]:
        if eq > strong and rnd.random() < .85:
            return raise_to(v["pot"] * (.45 + rnd.random() * .3))
        if n == 1 and eq < .4 and rnd.random() < (.08, .18, .24)[skill]:
            return raise_to(v["pot"] * (.45 + rnd.random() * .2))
        return passive
    eq -= .05 if L["toCall"] > v["pot"] * .35 else .02  # 벳한 상대는 센 패일 때가 많음
    if eq > strong + .14:
        return raise_to(v["cur"] * 2.8)
    return call if eq > need + .02 - (loose - 1) * .2 else passive
