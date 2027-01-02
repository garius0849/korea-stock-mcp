"""바둑이 같이 하기 방: 카드 가리기, 카드 바꾸기, 시간 초과, 자리 비움, 나가기, 늦게 들어오기, 채팅, 다시 하기, 횟수 제한"""
import asyncio
import json
import os
import random
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import baduki_rooms as br  # noqa: E402
import holdem_rooms as hr  # noqa: E402

br.SPEED, br.WAIT = 0.004, 1


async def bad(coro, status):
    try:
        await coro
    except br.Bad as ex:
        assert ex.status == status, (ex.status, str(ex))
        return
    raise AssertionError("막혀야 하는 요청이 통과함")


async def see(code, t, v=-1, **k):
    return await br.wait({"code": code, "token": t, "v": v, "hand": -1, "ln": -1, **k}, "ip")


async def act(c, t, d, **a):
    T = d["T"]
    return await br.do({"code": c, "token": t, "do": "act", "hand": T["handNo"], "ln": d["lf"] + len(T["log"]), **a}, "ip")


async def until(c, t, ok, n=4000):
    v = -1
    for _ in range(n):
        d = await see(c, t, v)
        v = d["v"]
        if ok(d):
            return d
    raise AssertionError("기다리던 상태가 오지 않음")


def hidden(d, r):
    """받은 것 안에 남의 카드, 남이 버린 카드, 남은 카드 더미가 없는지"""
    T, g = d["T"], r.g
    up = T["phase"] == "end" and not T["result"]["byFold"]
    for p in T["players"]:
        if p["seat"] != T["seat"] or d["late"]:
            assert p["cards"] is None or (up and not p["folded"]), "남의 카드가 감"
            assert "gone" not in p and "news" not in p
    assert not {"deck", "muck"} & set(json.dumps(T).replace('"', " ").split()) and "token" not in json.dumps(d)
    assert all(set(e) <= {"seat", "street", "type", "pot", "toCall", "amt", "k", "isBet", "by", "to", "cur", "allin"} for e in T["log"])
    if d["late"]:
        assert T["gone"] == [] and T["news"] == [] and T["legal"] is None
    return g


async def main():
    br._hits.clear()
    a = await br.create({"nick": "  갑철\n님<b> ", "n": 4, "stack": 10000, "up": 6, "skill": 1, "face": 3}, "1")
    c, A = a["code"], a["token"]
    B = (await br.join({"code": c.lower(), "nick": "갑철님<b>", "face": 99}, "2"))["token"]
    d = await see(c, A)
    assert [p["nick"] for p in d["people"]] == ["갑철님<b>", "갑철님<b>2"] and [p["face"] for p in d["people"]] == [3, None]
    assert d["host"] and not (await see(c, B))["host"]
    assert c not in hr.ROOMS  # 홀덤 방과 섞이지 않음
    await bad(br.join({"code": "ZZZZZZ"}, "2"), 404)
    await bad(see(c, "x"), 403)
    await bad(br.do({"code": c, "token": B, "do": "start"}, "2"), 403)
    await br.do({"code": c, "token": A, "do": "start"}, "1")
    r = br.ROOMS[c]
    d = await see(c, A)
    assert d["st"] == "play" and len(d["names"]) == 4 and d["kind"].count("b") == 2
    assert [p["seat"] for p in d["T"]["players"] if p["cards"]] == [d["T"]["seat"]]
    hidden(d, r)

    # 차례가 아닌 사람, 규칙에 어긋난 선택, 지나간 차례
    d = await until(c, A, lambda d: d["T"]["legal"])
    db = await see(c, B)
    await bad(act(c, B, db, type="check"), 409)
    await bad(act(c, A, d, type="raise", to=15), 400)
    await bad(act(c, A, d, type="raise", to="100"), 400)
    await bad(act(c, A, d, type="draw", out=[]), 400)
    await act(c, A, d, type="check" if d["T"]["legal"]["canCheck"] else "call")
    await bad(act(c, A, d, type="call"), 409)

    # 카드 바꾸기: 내 카드만, 내 차례에만, 겹치지 않게
    def mine(d):
        T = d["T"]
        return T["phase"] == "draw" and T["toAct"] == T["seat"] and not d["late"]

    for _ in range(60):  # 콜하며 바꿀 차례까지
        d = await until(c, A, lambda d: mine(d) or d["T"]["legal"] or d["T"]["phase"] == "end")
        if mine(d):
            break
        if d["T"]["phase"] == "end":
            await br.do({"code": c, "token": A, "do": "next"}, "1")
            await br.do({"code": c, "token": B, "do": "next"}, "1")
            await asyncio.sleep(.02)
        else:
            await act(c, A, d, type="check" if d["T"]["legal"]["canCheck"] else "call")
    me = d["T"]["players"][d["T"]["seat"]]
    cards = me["cards"]
    other = next(x for x in range(52) if x not in cards)
    for out in ([other], [cards[0], cards[0]], "1", None, [str(cards[0])], cards + [other], [True]):
        await bad(act(c, A, d, type="draw", out=out), 400)
    await bad(act(c, A, d, type="check"), 400)
    await act(c, A, d, type="draw", out=cards[:2])
    d2 = await see(c, A)
    p2 = d2["T"]["players"][d2["T"]["seat"]]
    if d2["T"]["handNo"] == d["T"]["handNo"] and len(p2["draws"]) == d["T"]["street"]:
        assert p2["draws"][-1] == 2 and p2["cards"][2:] == cards[2:] and not set(cards[:2]) & set(p2["cards"]) and len(d2["T"]["news"]) == 2
        q = next(p for p in (await see(c, B))["T"]["players"] if p["seat"] == d["T"]["seat"])
        assert q["draws"][-1] == 2 and "news" not in q  # 남에게는 몇 장 바꿨는지만

    # 가만히 있으면 알아서 넘어가고, 두 번이면 자리 비움. 돌아오면 풀림
    d = await until(c, A, lambda d: d["away"])
    await br.do({"code": c, "token": A, "do": "back"}, "1")
    assert not (await see(c, A))["away"]

    # 늦게 온 사람: 이번 판 카드는 보지 못하고 다음 판부터. 들어오기 전 채팅도 안 보임
    await br.do({"code": c, "token": A, "do": "chat", "text": "비밀\u202e\n" + "가" * 300}, "1")
    m = (await see(c, B, c=-1))["chat"]
    assert len(m) == 1 and len(m[0]["t"]) == 60 and m[0]["f"] == 3 and not m[0]["me"] and "\u202e" not in m[0]["t"]
    C = (await br.join({"code": c, "nick": "지각"}, "3"))["token"]
    d = await see(c, C, c=-1)
    assert d["chat"] == []
    hidden(d, r)
    d = await until(c, C, lambda d: not d["late"] and d["T"]["phase"] == "act")
    assert d["T"]["players"][d["T"]["seat"]]["cards"]

    # 방장이 나가면 다음 사람이 방장, 자리는 컴퓨터가 이어받음. 나간 사람은 더 못 봄
    await br.do({"code": c, "token": A, "do": "leave"}, "1")
    await bad(see(c, A), 403)
    d = await see(c, B)
    assert d["host"] and any(n.endswith("봇") for n in d["names"])

    # 끝까지: 한 명이 남으면 끝, 방장이 다시 대기실로
    async def player(tok, rnd):  # 아무렇게나 치면서 받은 것을 모두 살펴봄
        v = -1
        for _ in range(200000):
            br._hits.clear()  # 사람보다 훨씬 빠르게 치므로
            d = await see(c, tok, v)
            v = d["v"]
            if d["st"] != "play":
                return
            g, T = hidden(d, r), d["T"]
            assert sum(p["stack"] + p["total"] for p in T["players"]) == 40000 or T["phase"] == "end"
            if d["away"]:
                await br.do({"code": c, "token": tok, "do": "back"}, "x")
            try:
                if T["phase"] == "end":
                    if not d["ready"]:
                        await br.do({"code": c, "token": tok, "do": "next"}, "x")
                elif mine(d):
                    cs = T["players"][T["seat"]]["cards"]
                    await act(c, tok, d, type="draw", out=[x for x in cs if rnd.random() < .3])
                elif L := T["legal"]:
                    if L["opts"] and rnd.random() < .35:
                        await act(c, tok, d, type="raise", to=rnd.choice(L["opts"])["to"])
                    else:
                        await act(c, tok, d, type="check" if L["canCheck"] else rnd.choice(["call", "call", "fold"]))
            except br.Bad as ex:
                assert ex.status == 409, ex
        raise AssertionError("끝나지 않음")

    await asyncio.wait_for(asyncio.gather(player(B, random.Random(1)), player(C, random.Random(2))), 60)
    d = await until(c, B, lambda d: d["st"] == "over", 60000)
    assert sum(p.stack for p in r.g.ps) == 40000
    await br.do({"code": c, "token": B, "do": "again"}, "2")
    d = await see(c, B)
    assert d["st"] == "lobby" and {p["nick"] for p in d["people"]} == {"갑철님<b>2", "지각"}
    await br.do({"code": c, "token": B, "do": "leave"}, "2")
    await br.do({"code": c, "token": C, "do": "leave"}, "3")
    assert c not in br.ROOMS

    # 혼자 치던 방에 친구가 처음 오면 칩을 똑같이 놓고 새로 시작. 그다음에 온 사람은 하던 게임에 이어서 들어옴
    a = await br.create({"n": 4, "nick": "가", "stack": 10000}, "6")
    c = a["code"]
    await br.do({"code": c, "token": a["token"], "do": "start"}, "6")
    r = br.ROOMS[c]
    d = await until(c, a["token"], lambda d: d["T"]["handNo"] > 1 or br._hits.clear())
    g0, t0 = r.g, r.task
    b = await br.join({"code": c, "nick": "나"}, "7")
    d1 = await see(c, a["token"], g=1)
    assert r.g is not g0 and d1["g"] == 2 and d1["T"]["handNo"] == 1 and not d1["late"] and d1["lf"] == 0
    assert all(p["stack"] + p["total"] == 10000 for p in d1["T"]["players"]) and d1["kind"].count("p") == 2
    d2 = await see(c, b["token"])
    assert not d2["late"] and d2["T"]["players"][d2["T"]["seat"]]["cards"]
    hidden(d2, r)
    await bad(br.do({"code": c, "token": a["token"], "do": "act", "g": 1, "hand": 1, "ln": len(r.g.log), "type": "call"}, "6"), 409)
    await asyncio.sleep(.02)
    assert t0.cancelled() and r.state == "play"
    g1 = r.g
    e = await br.join({"code": c, "nick": "다"}, "7")
    assert r.g is g1 and (await see(c, e["token"]))["late"]
    r.close()
    a = await br.create({"n": 2, "nick": "가", "stack": 10000}, "6")  # 혼자 치다 끝난 방에도 들어올 수 있음
    await br.do({"code": a["code"], "token": a["token"], "do": "start"}, "6")
    r = br.ROOMS[a["code"]]
    r.task.cancel()
    r.state = "over"
    await br.join({"code": a["code"], "nick": "나"}, "7")
    d = await see(a["code"], a["token"])
    assert d["st"] == "lobby" and len(d["people"]) == 2 and d["host"]
    r.close()

    # 둘이서만(헤즈업): 컴퓨터 없이 시작
    a = await br.create({"n": 2, "nick": "가"}, "6")
    b = await br.join({"code": a["code"], "nick": "나"}, "7")
    await bad(br.join({"code": a["code"], "nick": "다"}, "7"), 409)
    await br.do({"code": a["code"], "token": a["token"], "do": "start"}, "6")
    d = await see(a["code"], b["token"])
    assert d["kind"] == ["p", "p"] and len(d["T"]["players"]) == 2
    await bad(br.join({"code": a["code"], "nick": "다"}, "7"), 409)
    br.ROOMS[a["code"]].close()

    # 아무도 안 보면 멈춤
    a = await br.create({"n": 4}, "5")
    await br.do({"code": a["code"], "token": a["token"], "do": "start"}, "5")
    r = br.ROOMS[a["code"]]
    r.seats[[s.bot for s in r.seats].index(False)].seen -= 1000
    await asyncio.sleep(.05)
    v = r.v
    await asyncio.sleep(.2)
    assert r.v == v
    await see(a["code"], a["token"])
    await asyncio.sleep(.1)
    assert r.v > v or r.g.phase in ("act", "draw")
    r.close()

    # 코드 마구 넣기와 방 마구 만들기 막기
    for _ in range(20):
        await bad(br.join({"code": "AAAAAA"}, "9"), 404)
    await bad(br.join({"code": "AAAAAA"}, "9"), 429)
    for _ in range(12):
        await br.create({}, "8")
    await bad(br.create({}, "8"), 429)
    for r in list(br.ROOMS.values()):
        r.close()
    print("바둑이 방 시험 ok")


def test_rooms():
    asyncio.run(main())


if __name__ == "__main__":
    test_rooms()
