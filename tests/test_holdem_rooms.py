"""홀덤 같이 하기 방: 입장, 카드 가리기, 시간 초과, 자리 비움, 나가기, 늦게 들어오기, 다시 하기, 횟수 제한"""
import asyncio
import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import holdem_rooms as hr  # noqa: E402

hr.SPEED, hr.WAIT = 0.004, 1


async def bad(coro, status):
    try:
        await coro
    except hr.Bad as ex:
        assert ex.status == status, (ex.status, str(ex))
        return
    raise AssertionError("막혀야 하는 요청이 통과함")


async def see(c, t, v=-1):
    return await hr.wait({"code": c, "token": t, "v": v, "hand": -1, "ln": -1}, "ip")


async def act(c, t, d, **a):
    T = d["T"]
    return await hr.do({"code": c, "token": t, "do": "act", "hand": T["handNo"], "ln": d["lf"] + len(T["log"]), **a}, "ip")


async def until(c, t, ok, n=3000):
    v = -1
    for _ in range(n):
        hr._hits.pop(("wait", t), None)  # 시험은 진짜보다 훨씬 빨라서 횟수 제한에 걸리지 않게
        d = await see(c, t, v)
        v = d["v"]
        if ok(d):
            return d
    raise AssertionError("기다리던 상태가 오지 않음")


async def main():
    hr._hits.clear()
    a = await hr.create({"nick": "  갑철\n님<b> ", "n": 4, "stack": 10000, "up": 6, "skill": 1}, "1")
    c, A = a["code"], a["token"]
    B = (await hr.join({"code": c.lower(), "nick": "갑철님<b>"}, "2"))["token"]
    d = await see(c, A)
    assert [p["nick"] for p in d["people"]] == ["갑철님<b>", "갑철님<b>2"] and d["host"] and not (await see(c, B))["host"]
    await bad(hr.join({"code": "ZZZZZZ"}, "2"), 404)
    await bad(see(c, "x"), 403)
    await bad(hr.do({"code": c, "token": B, "do": "start"}, "2"), 403)
    await hr.do({"code": c, "token": A, "do": "start"}, "1")
    d = await see(c, A)
    assert d["st"] == "play" and len(d["names"]) == 4 and d["kind"].count("b") == 2
    T = d["T"]
    assert [p["seat"] for p in T["players"] if p["cards"]] == [T["seat"]] and "token" not in json.dumps(d)

    # 차례가 아닌 사람, 규칙에 어긋난 금액, 지나간 차례
    d = await until(c, A, lambda d: d["T"]["legal"])
    db = await see(c, B)
    await bad(act(c, B, db, type="check"), 409)
    await bad(act(c, A, d, type="raise", to=150), 400)
    await bad(act(c, A, d, type="raise", to="10000"), 400)
    await act(c, A, d, type="check" if d["T"]["legal"]["canCheck"] else "call")
    await bad(act(c, A, d, type="call"), 409)

    # 가만히 있으면 알아서 넘어가고, 두 번이면 자리 비움. 돌아오면 풀림
    d = await until(c, A, lambda d: d["away"])
    await hr.do({"code": c, "token": A, "do": "back"}, "1")
    assert not (await see(c, A))["away"]

    # 늦게 온 사람: 이번 판 카드는 보지 못하고 다음 판부터
    r = hr.ROOMS[c]
    C = (await hr.join({"code": c, "nick": "지각"}, "3"))["token"]
    d = await see(c, C)
    if d["late"]:
        assert all(p["cards"] is None for p in d["T"]["players"]) or d["T"]["open"] or d["T"]["phase"] == "end"
        assert d["T"]["legal"] is None
    d = await until(c, C, lambda d: not d["late"] and d["T"]["phase"] == "act")
    assert d["T"]["players"][d["T"]["seat"]]["cards"]

    # 방장이 나가면 다음 사람이 방장, 자리는 컴퓨터가 이어받음. 나간 사람은 더 못 봄
    await hr.do({"code": c, "token": A, "do": "leave"}, "1")
    await bad(see(c, A), 403)
    d = await see(c, B)
    assert d["host"] and any(n.endswith("봇") for n in d["names"])

    # 끝까지: 모두 탈락하거나 한 명이 남으면 끝, 방장이 다시 대기실로
    d = await until(c, B, lambda d: d["st"] == "over", 60000)
    g = r.g
    assert sum(p.stack for p in g.ps) == 40000
    await hr.do({"code": c, "token": B, "do": "again"}, "2")
    d = await see(c, B)
    assert d["st"] == "lobby" and {p["nick"] for p in d["people"]} == {"갑철님<b>2", "지각"}
    await hr.do({"code": c, "token": B, "do": "leave"}, "2")
    await hr.do({"code": c, "token": C, "do": "leave"}, "3")
    assert c not in hr.ROOMS

    # 아무도 안 보면 멈춤
    a = await hr.create({"n": 3}, "5")
    await hr.do({"code": a["code"], "token": a["token"], "do": "start"}, "5")
    r = hr.ROOMS[a["code"]]
    r.seats[[s.bot for s in r.seats].index(False)].seen -= 1000
    await asyncio.sleep(.05)
    v = r.v
    await asyncio.sleep(.2)
    assert r.v == v
    await see(a["code"], a["token"])
    await asyncio.sleep(.1)
    assert r.v > v or r.g.phase == "act"
    r.close()

    # 혼자 컴퓨터와 치던 방에 친구가 오면 같은 칩으로 새로 시작. 진행은 이어지고, 옛 판의 선택은 받지 않음
    for n in (2, 6):
        a = await hr.create({"nick": "방장", "n": n, "stack": 50000, "up": 6}, f"6{n}")
        c, A = a["code"], a["token"]
        r = hr.ROOMS[c]
        await hr.do({"code": c, "token": A, "do": "start"}, "6")
        while r.g.hand_no < 8 and r.state == "play":  # 블라인드가 한 번 오를 때까지 혼자 침
            hr._hits.clear()
            await asyncio.sleep(0)
            d = await see(c, A)
            if d["T"]["legal"]:
                await act(c, A, d, type="check" if d["T"]["legal"]["canCheck"] else "fold")
            elif d["T"]["phase"] == "end":
                await hr.do({"code": c, "token": A, "do": "next"}, "6")
        d = await until(c, A, lambda d: d["T"]["legal"])
        no = r.g.hand_no
        assert d["T"]["lv"] == 2 and d["re"] == 0 and len({p["stack"] + p["bet"] for p in d["T"]["players"]}) > 1
        B = (await hr.join({"code": c, "nick": "친구"}, "6"))["token"]
        x, y = await see(c, A), await see(c, B)
        assert x["T"]["handNo"] == y["T"]["handNo"] == x["re"] == no + 1 and not y["late"] and x["kind"].count("p") == 2
        assert x["T"]["lv"] == 1 and x["T"]["next"]["left"] == 6 and not any(p["out"] for p in x["T"]["players"])
        assert all(p.start + (200 if p.seat == r.g.bb else 0) == 50000 for p in r.g.ps)  # 빅 블라인드는 앤티를 먼저 냄
        assert len(y["T"]["players"][y["T"]["seat"]]["cards"]) == 2
        await bad(act(c, A, d, type="fold"), 409)
        # 둘이 치기 시작한 대회는 누가 나갔다 오거나 더 들어와도 지우지 않음
        g = r.g
        await until(c, B, lambda d: d["T"]["legal"] or d["T"]["handNo"] > no + 1)
        await hr.do({"code": c, "token": B, "do": "leave"}, "6")
        await hr.join({"code": c, "nick": "친구"}, "6")
        assert r.g is g and r.renew == no + 1
        r.close()

    # 친구가 오기 전에 혼자 끝낸 방도 친구가 오면 새로 시작
    a = await hr.create({"n": 2}, "7")
    c, A = a["code"], a["token"]
    r = hr.ROOMS[c]
    await hr.do({"code": c, "token": A, "do": "start"}, "7")
    p = r.g.ps
    while r.state == "play":
        hr._hits.clear()
        await asyncio.sleep(0)
        d = await see(c, A)
        if L := d["T"]["legal"]:
            await act(c, A, d, **({"type": "raise", "to": L["maxTo"]} if L["canRaise"] else {"type": "check" if L["canCheck"] else "call"}))
        elif d["T"]["phase"] == "end" and d["st"] == "play":
            await hr.do({"code": c, "token": A, "do": "next"}, "7")
    B = (await hr.join({"code": c, "nick": "친구"}, "7"))["token"]
    assert r.state == "play" and r.g.ps is not p and sum(q.stack + q.total for q in r.g.ps) + r.g.dead == 60000
    d = await until(c, B, lambda d: d["T"]["legal"])
    await act(c, B, d, type="check" if d["T"]["legal"]["canCheck"] else "call")
    r.close()

    # 코드 마구 넣기와 방 마구 만들기 막기
    for _ in range(20):
        await bad(hr.join({"code": "AAAAAA"}, "9"), 404)
    await bad(hr.join({"code": "AAAAAA"}, "9"), 429)
    for _ in range(12):
        await hr.create({}, "8")
    await bad(hr.create({}, "8"), 429)
    for r in list(hr.ROOMS.values()):
        r.close()
    print("같이 하기 방 시험 ok")


def test_rooms():
    asyncio.run(main())


if __name__ == "__main__":
    test_rooms()
