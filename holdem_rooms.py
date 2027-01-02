"""홀덤 연습: 친구와 같이 하는 방

web_api.py가 불러서 주소를 붙인다. 방은 이 서버의 메모리에만 있고 저장소에는 아무것도 남기지 않는다.
그래서 서버를 새로 배포하면 하던 방은 사라진다. 받는 것은 별명, 고른 그림 얼굴 번호, 채팅 글뿐이고 가짜 칩만 쓴다.
채팅은 그 방 사람에게만, 들어온 뒤의 것만 보낸다. 방마다 마지막 몇십 개만 메모리에 두고 방과 같이 사라지며, 기록(로그)에도 남기지 않는다.

- 카드 섞기, 나누기, 판정은 모두 여기서 한다. 한 사람에게는 자기 카드와 공개된 카드만 보낸다(Game.view).
- 공개된 방 목록은 없다. 방 코드(6자리)나 초대 링크를 아는 사람만 들어온다.
- 빈자리는 컴퓨터가 채운다. 나간 사람 자리는 컴퓨터가 이어받고, 늦게 온 사람은 컴퓨터 자리를 이어받는다.
- 한 사람이 컴퓨터하고만 치던 방에 친구가 오면 모두 같은 칩으로 새로 시작한다. 둘 이상이 친 대회는 지우지 않는다.
- 시간 안에 고르지 않으면 체크하거나 폴드한다. 두 번 이어지면 '자리 비움'이 되고, 돌아오면 풀린다.
- 보고 있는 사람이 없으면 멈추고, 오래 비면 방을 지운다.

주소 (모두 POST, 본문은 JSON 글. 사전 요청(CORS preflight)이 생기지 않게 text/plain으로 받는다)
  /api/holdem/create  {nick, face, n, stack, up, skill, pace} → {code, token}
  /api/holdem/join    {code, nick, face}               → {code, token}
  /api/holdem/wait    {code, token, v, hand, ln, c}    → 바뀐 것이 생기면 바로, 없으면 20초 뒤 지금 상태
  /api/holdem/do      {code, token, do, ...}           do = start | act | next | back | leave | again | chat {text}
"""
import asyncio
import gzip
import json
import random
import secrets
import time
from collections import deque

import holdem_engine as he

ALPHA = "23456789ABCDEFGHJKMNPQRSTUVWXYZ"
BOTS = ["여우", "곰", "부엉이", "토끼", "호랑이", "판다", "개구리", "사자"]
ROOM_MAX = 30          # 한꺼번에 열 수 있는 방
WAIT = 20              # 초. 바뀐 것이 없을 때 대답을 미루는 시간
TURN = 30              # 초. 한 번 고르는 시간
REST = 35              # 초. 판 사이에 쉬는 가장 긴 시간(모두 누르면 바로 시작)
GONE = 45              # 초. 이만큼 소식이 없으면 보고 있지 않은 것으로 본다
CLOSE = 20 * 60        # 초. 이만큼 아무도 없으면 방을 지운다
FACES = 8              # 고를 수 있는 그림 얼굴 수 (그림은 화면 쪽에 있음)
CHAT, CHAT_LEN = 40, 60  # 방마다 남겨 두는 채팅 수, 한 번에 쓸 수 있는 글자 수
SPEED = 1.0            # 시험할 때만 줄인다
PACE = (1.6, 1.0, 0.5)  # 느리게, 보통, 빠르게 (방을 만든 사람이 고름)

ROOMS = {}
_hits = {}


class Bad(Exception):
    def __init__(self, msg, status=400):
        super().__init__(msg)
        self.status = status


def _over(key, limit, span):
    """key가 span초 안에 limit번을 넘게 왔는지."""
    now = time.monotonic()
    if len(_hits) > 4000:
        for k in [k for k, q in _hits.items() if not q or now - q[-1] > 3600]:
            del _hits[k]
    q = [t for t in _hits.get(key, []) if now - t < span]
    if len(q) >= limit:
        _hits[key] = q
        return True
    _hits[key] = q + [now]
    return False


def _nick(x):
    x = " ".join("".join(c for c in str(x or "") if c.isprintable()).split())[:8].strip()
    return x or "손님"


def _text(x):
    """채팅 글: 보이는 글자만 한 줄로. 화면에서는 글자로만 그린다."""
    return " ".join("".join(c if c.isprintable() else " " for c in str(x or "")[:400]).split())[:CHAT_LEN].strip()


class Seat:
    def __init__(self, nick, token=None, face=None):
        self.nick, self.token, self.seen, self.born = nick, token, time.monotonic(), time.monotonic_ns()
        self.face, self.c0 = face, 0  # c0: 들어오기 전 마지막 채팅 번호
        self.miss, self.away, self.ready, self.since = 0, False, False, 0  # since: 이 판까지는 카드를 보지 않음(늦게 온 사람)

    @property
    def bot(self):
        return self.token is None

    def here(self):
        return not self.bot and time.monotonic() - self.seen < GONE


class Room:
    def __init__(self, code, opt):
        self.code, self.opt, self.state = code, opt, "lobby"
        self.seats, self.host, self.g, self.v, self.note = [], None, None, 1, ""
        self.changed, self.poke = asyncio.Event(), asyncio.Event()
        self.until, self.task, self.last, self.auto = 0.0, None, time.monotonic(), False
        self.chat, self.cn = deque(maxlen=CHAT), 0
        self.many, self.renew = False, 0  # many: 이 대회를 둘 이상이 친 적이 있는지, renew: 친구가 와서 새로 시작한 판 번호

    # ---- 알림
    def bump(self):
        self.v += 1
        ev, self.changed = self.changed, asyncio.Event()
        ev.set()

    def people(self):
        return [s for s in self.seats if not s.bot]

    def find(self, token):
        s = next((s for s in self.seats if s.token and secrets.compare_digest(s.token, str(token))), None)
        if not s:
            raise Bad("이 방에 자리가 없어요. 다시 들어와 주세요.", 403)
        return s

    def add(self, nick, face=None):
        nick, base, k = _nick(nick), _nick(nick), 2
        while any(s.nick == nick for s in self.seats):
            nick, k = f"{base[:7]}{k}", k + 1
        token = secrets.token_urlsafe(18)
        if self.state == "lobby":
            if len(self.seats) >= self.opt["n"]:
                raise Bad("방이 꽉 찼어요.", 409)
            s = Seat(nick, token, face)
            self.seats.append(s)
        elif self.g and not self.many and any(x.bot for x in self.seats):  # 혼자 컴퓨터와 치던(또는 끝낸) 방: 같은 칩으로 새로
            s = Seat(nick, token, face)
            self.seats[next(i for i, x in enumerate(self.seats) if x.bot)] = s
            self.restart()
        elif self.state == "play":
            free = [i for i, s in enumerate(self.seats) if s.bot and self.g.ps[i].stack + self.g.ps[i].total > 0]
            if not free:
                raise Bad("방이 꽉 찼어요.", 409)
            i = max(free, key=lambda i: self.g.ps[i].stack + self.g.ps[i].total)
            s = self.seats[i] = Seat(nick, token, face)
            s.since = self.g.hand_no
        else:
            raise Bad("이 방의 대회는 끝났어요.", 409)
        s.c0 = self.cn
        if self.host not in self.seats or self.host.bot:
            self.host = s
        self.last = time.monotonic()
        self.bump()
        return token

    def drop(self, s):
        """스스로 나감."""
        if self.state != "lobby":  # 판이 있을 때는 자리를 지우면 번호가 밀리므로 컴퓨터로 바꾼다 (끝난 뒤에도)
            s.token, s.away, s.face, s.nick = None, False, None, f"{s.nick[:6]}봇"
        else:
            self.seats.remove(s)
        ppl = self.people()
        if self.host is s:
            self.host = min(ppl, key=lambda x: (not x.here(), x.born)) if ppl else None  # 가장 먼저 온 사람에게
        if not ppl:
            return self.close()
        self.poke.set()
        self.bump()

    def close(self):
        ROOMS.pop(self.code, None)
        self.state = "gone"
        if self.task:
            self.task.cancel()
        self.bump()

    # ---- 진행
    def start(self):
        if self.state != "lobby":
            raise Bad("이미 시작했어요.", 409)
        self.seats = [s for s in self.seats if s.here()]  # 기다리다 나간 사람은 빼고
        names = [b for b in BOTS if all(s.nick != b for s in self.seats)]
        random.shuffle(names)
        while len(self.seats) < self.opt["n"]:
            self.seats.append(Seat(names.pop() if names else f"컴퓨터{len(self.seats)}"))
        secrets.SystemRandom().shuffle(self.seats)
        for s in self.seats:
            s.miss, s.away, s.since, s.ready = 0, False, 0, False
        self.g = he.Game(len(self.seats), self.opt["stack"], self.opt["up"])
        self.state, self.note, self.many, self.renew = "play", "", len(self.people()) > 1, 0
        self.g.start()
        self.task = asyncio.create_task(self.run())
        self.bump()

    def restart(self):
        """늦게 온 친구와 처음부터: 자리는 그대로, 칩과 블라인드는 처음으로. 판 번호는 이어서 세어 화면이 새 판인 것을 안다."""
        old, over = self.g, self.state == "over"
        g = self.g = he.Game(len(self.seats), self.opt["stack"], self.opt["up"])
        g.hand_no = g.base = old.hand_no
        for s in self.seats:
            s.miss, s.away, s.since, s.ready = 0, False, 0, False
        self.state, self.note, self.many, self.until = "play", "", True, 0
        g.start()
        self.renew = g.hand_no
        if over:
            self.task = asyncio.create_task(self.run())
        self.poke.set()

    def playing(self):
        """아직 칩이 있는 사람 자리."""
        return [i for i, s in enumerate(self.seats) if not s.bot and not self.g.ps[i].out and not (self.g.phase == "end" and self.g.ps[i].stack == 0)]

    async def nap(self, sec):
        """sec초 쉬되, 누가 무엇을 하면 바로 깬다."""
        self.poke.clear()
        try:
            await asyncio.wait_for(self.poke.wait(), max(0.0, sec))
            return True
        except asyncio.TimeoutError:
            return False

    async def run(self):
        try:
            while self.state == "play":
                if not any(s.here() for s in self.seats):  # 아무도 안 보면 멈춤
                    if time.monotonic() - self.last > CLOSE:
                        return self.close()
                    self.until = 0
                    await self.nap(15)
                    continue
                self.last = time.monotonic()
                await self.tick()
        except asyncio.CancelledError:
            raise
        except Exception as ex:  # 한 방의 잘못이 다른 방이나 서버로 번지지 않게
            print("holdem room error:", type(ex).__name__, ex)
            self.state, self.note = "over", "문제가 생겨서 대회를 멈췄어요."
            self.bump()

    async def tick(self):
        g = self.g
        if g.phase == "act":
            i = g.to_act
            s, mark = self.seats[i], (g.hand_no, len(g.log))
            if s.bot or g.hand_no <= s.since:
                watch = any(not self.seats[p.seat].bot and not p.folded for p in g.ps)
                await asyncio.sleep((random.uniform(1.1, 1.9) if watch else .6) * SPEED * PACE[self.opt["pace"]])
                if self.g is g and (g.hand_no, len(g.log)) == mark and g.phase == "act":
                    kind, to = he.bot(g.view(i), self.opt["skill"])
                    g.act(kind, to)
                    self.bump()
                return
            if s.away:
                await self.nap(1.0 * SPEED)
            else:
                if not self.until:
                    self.until = time.monotonic() + TURN * SPEED
                    self.bump()
                await self.nap(self.until - time.monotonic() + 1.5 * SPEED)
            if self.g is not g or (g.hand_no, len(g.log)) != mark or self.seats[i] is not s or s.bot:  # 그사이 골랐거나 나갔거나 새로 시작함
                self.until = 0
                return
            if not s.away and time.monotonic() < self.until:
                return
            self.until = 0
            s.miss += 1
            s.away = s.away or s.miss >= 2
            g.act("check" if g.legal()["canCheck"] else "fold")
            self.bump()
        elif g.phase in ("deal", "show"):
            await asyncio.sleep((1.9 if g.open else 1.4) * SPEED * PACE[self.opt["pace"]])
            if self.g is g:
                g.step()
                self.bump()
        elif g.phase == "end":
            ppl = self.playing()
            if not ppl or sum(p.stack > 0 for p in g.ps) < 2:
                self.state, self.until = "over", 0
                self.bump()
                return
            if not self.until:
                for s in self.seats:
                    s.ready = False
                self.until = time.monotonic() + REST * SPEED
                self.bump()
            wait = [i for i in ppl if not self.seats[i].ready and not self.seats[i].away and self.seats[i].here()]
            if wait and time.monotonic() < self.until:
                await self.nap(min(5.0, self.until - time.monotonic()))
                return
            self.until = 0
            g.start()
            self.bump()

    # ---- 요청
    def do(self, s, b):
        kind = b.get("do")
        if kind == "leave":
            return self.drop(s)
        if kind == "chat":  # 판의 진행에는 아무 영향이 없다
            if _over(("chat", s.token), 5, 10) or _over(("chat1", s.token), 20, 60):
                raise Bad("조금 천천히 보내 주세요.", 429)
            if text := _text(b.get("text")):
                self.cn += 1
                self.chat.append((self.cn, s, s.nick, s.face, text))
                self.bump()
            return
        if kind == "start":
            if s is not self.host:
                raise Bad("방장만 시작할 수 있어요.", 403)
            return self.start()
        if kind == "again":
            if self.state != "over":
                raise Bad("아직 대회가 끝나지 않았어요.", 409)
            if s is not self.host and self.host and self.host.here():
                raise Bad("방장이 다시 시작할 수 있어요.", 403)
            self.host = s
            self.seats = [x for x in self.seats if x.here()]
            self.g, self.state, self.note = None, "lobby", ""
            return self.bump()
        if self.state != "play":
            raise Bad("지금은 할 수 없어요.", 409)
        i, g = self.seats.index(s), self.g
        if s.away or s.miss:
            s.away, s.miss = False, 0
            self.bump()
        if kind == "act":
            if g.phase != "act" or g.to_act != i or g.hand_no <= s.since or b.get("hand") != g.hand_no or b.get("ln") != len(g.log):
                raise Bad("차례가 지나갔어요.", 409)
            try:
                g.act(str(b.get("type")), b.get("to"))
            except he.Rule as ex:
                raise Bad(str(ex)) from None
            self.until = 0
        elif kind == "next":
            s.ready = g.phase == "end"
        elif kind != "back":
            raise Bad("모르는 요청이에요.")
        self.poke.set()
        self.bump()

    def show(self, s, hand, ln, c=None):
        """s에게 보낼 상태. 남의 카드는 공개할 때가 아니면 들어 있지 않다."""
        out = {"v": self.v, "st": self.state, "code": self.code, "set": self.opt, "note": self.note, "host": s is self.host}
        if c is not None:
            at = {id(x): i for i, x in enumerate(self.seats)}
            out["chat"] = [{"k": k, "i": at.get(id(w), -1), "me": w is s, "n": n, "f": f, "t": t} for k, w, n, f, t in self.chat if k > max(c, s.c0)]
        if self.state in ("lobby", "gone"):
            out["people"] = [{"nick": x.nick, "face": x.face, "me": x is s, "host": x is self.host, "on": x.here()} for x in self.seats]
            return out
        i, g = self.seats.index(s), self.g
        late = g.hand_no <= s.since
        lf = ln if hand == g.hand_no and 0 <= ln <= len(g.log) else 0
        t = g.view(-1 if late else i, lf)
        t["seat"] = i
        out.update(T=t, lf=lf, re=self.renew, names=[x.nick for x in self.seats], face=[x.face for x in self.seats], late=late,
                   kind=["b" if x.bot else "a" if x.away else "p" for x in self.seats],
                   dl=round(max(0.0, self.until - time.monotonic()), 1) if self.until else None,
                   ready=s.ready, away=s.away, waitn=sum(1 for k in self.playing() if not self.seats[k].ready and self.seats[k].here()) if g.phase == "end" else 0)
        return out


# ------------------------------------------------------------ 주소

def _pick(x, allowed, default):
    return x if isinstance(x, int) and not isinstance(x, bool) and x in allowed else default


def _sweep():
    now = time.monotonic()
    for r in list(ROOMS.values()):
        if any(s.here() for s in r.seats):
            r.last = now
        elif now - r.last > CLOSE:
            r.close()


def _room(b):
    r = ROOMS.get(str(b.get("code", "")).strip().upper())
    if not r:
        raise Bad("그런 방이 없어요. 코드를 다시 확인해 주세요.", 404)
    return r


async def create(b, ip):
    _sweep()
    if _over(("new", ip), 12, 3600):
        raise Bad("방을 너무 많이 만들었어요. 조금 뒤 다시 해 주세요.", 429)
    if len(ROOMS) >= ROOM_MAX:
        raise Bad("지금은 열린 방이 많아요. 조금 뒤 다시 해 주세요.", 503)
    opt = {"n": _pick(b.get("n"), range(2, 10), 9), "stack": _pick(b.get("stack"), (10000, 20000, 30000, 50000), 30000),
           "up": _pick(b.get("up"), (6, 10, 15), 10), "skill": _pick(b.get("skill"), (0, 1, 2), 1), "pace": _pick(b.get("pace"), (0, 1, 2), 1)}
    while (code := "".join(secrets.choice(ALPHA) for _ in range(6))) in ROOMS:
        pass
    r = ROOMS[code] = Room(code, opt)
    return {"code": code, "token": r.add(b.get("nick"), _pick(b.get("face"), range(FACES), None))}


async def join(b, ip):
    if _over(("join", ip), 20, 60):  # 코드를 마구 넣어 보는 것 막기
        raise Bad("너무 자주 시도했어요. 1분 뒤 다시 해 주세요.", 429)
    r = _room(b)
    return {"code": r.code, "token": r.add(b.get("nick"), _pick(b.get("face"), range(FACES), None))}


async def wait(b, ip):
    r = _room(b)
    s = r.find(b.get("token"))
    if _over(("wait", s.token), 240, 60):
        raise Bad("요청이 너무 많아요.", 429)
    back = not s.here()
    s.seen = time.monotonic()
    if back:
        r.poke.set()
    if b.get("v") == r.v:
        ev = r.changed
        try:
            await asyncio.wait_for(ev.wait(), WAIT)
        except asyncio.TimeoutError:
            pass
        s.seen = time.monotonic()
        if s.bot or (s not in r.seats and r.state != "gone"):
            raise Bad("이 방에 자리가 없어요. 다시 들어와 주세요.", 403)
    num = lambda x: x if isinstance(x, int) else -1  # noqa: E731
    return r.show(s, num(b.get("hand")), num(b.get("ln")), b["c"] if isinstance(b.get("c"), int) else None)


async def do(b, ip):
    r = _room(b)
    s = r.find(b.get("token"))
    if _over(("do", s.token), 90, 60):
        raise Bad("요청이 너무 많아요.", 429)
    s.seen = time.monotonic()
    r.do(s, b)
    return {"ok": True}


def routes(client_ip):
    from starlette.responses import JSONResponse
    from starlette.routing import Route

    def handler(fn):
        async def h(request):
            status = 200
            try:
                raw = b""
                async for chunk in request.stream():
                    raw += chunk
                    if len(raw) > 2000:
                        raise Bad("요청이 너무 커요.", 413)
                try:
                    b = json.loads(raw or b"{}")
                except ValueError:
                    b = None
                if not isinstance(b, dict):
                    raise Bad("잘못된 요청이에요.")
                out = await fn(b, client_ip(request))
            except Bad as ex:
                out, status = {"error": str(ex)}, ex.status
            except Exception as ex:
                print("holdem error:", request.url.path, type(ex).__name__, ex)
                out, status = {"error": "잠시 문제가 생겼어요."}, 500
            res = JSONResponse(out, status_code=status, headers={"Cache-Control": "no-store", "Vary": "Accept-Encoding"})
            if len(res.body) > 600 and "gzip" in request.headers.get("accept-encoding", ""):  # 보내는 양을 줄임
                res.body = gzip.compress(res.body, 5)
                res.headers["content-encoding"], res.headers["content-length"] = "gzip", str(len(res.body))
            return res
        return h
    return [Route(f"/api/holdem/{k}", handler(f), methods=["POST"]) for k, f in (("create", create), ("join", join), ("wait", wait), ("do", do))]
