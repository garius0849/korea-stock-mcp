"""회원 기능(members.py) 테스트. 인터넷 없이 가짜 공시로 돈다.
저장소가 필요한 시험은 TEST_DATABASE_URL(시험용 빈 Postgres)이 있을 때만 돈다. 그 저장소의 표는 모두 지운다.
실행: TEST_DATABASE_URL=postgresql://... python -m unittest tests.test_members -v
"""
import json
import os
import sys
import unittest
from datetime import datetime, timedelta
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
TEST_DB = os.environ.get("TEST_DATABASE_URL")
import members as m  # noqa: E402

try:
    from cryptography.hazmat.primitives import serialization as ser
    from cryptography.hazmat.primitives.asymmetric import ec
    HAVE = True
except ImportError:
    HAVE = False


def cb(price=2500, left=5_000_000_000, start="2026-02-07", no=6):
    return {"회차별": [{"회차": no, "미전환 잔액(원)": left, "현재 전환가(원)": price, "전환 가능 주식 수": left // price,
                     "회사 보유분(원)": 0, "전환청구기간": f"{start} ~ 2028-01-07"}]}


class Pure(unittest.TestCase):
    def test_db_url(self):
        for v in ("psql 'postgresql://u:p@h/db?sslmode=require'", " postgresql://u:p@h/db?sslmode=require\n"):
            with mock.patch.dict(os.environ, {"DATABASE_URL": v}):
                self.assertEqual(m.db_url(), "postgresql://u:p@h/db?sslmode=require")
        with mock.patch.dict(os.environ, {"DATABASE_URL": ""}):
            self.assertIsNone(m.db_url())

    def test_push_host(self):
        self.assertTrue(m.push_ok("https://web.push.apple.com/QABC"))
        for bad in ("http://web.push.apple.com/x", "https://evil.com/web.push.apple.com", "https://web.push.apple.com.evil.com/x",
                    "https://web.push.apple.com:8443/x", "https://a@web.push.apple.com/x", "https://127.0.0.1/", "https://notweb.push.apple.com.kr/"):
            self.assertFalse(m.push_ok(bad), bad)

    def test_diff(self):
        a, b = m.snap(cb()), m.snap(cb(2379, 4_600_000_000))
        t = m.diff(a, b)
        self.assertEqual(len(t), 1)
        self.assertIn("6회차 전환가 2,500원 → 2,379원, 남은 금액 50억 → 46억", t[0])
        self.assertEqual(m.diff(a, a), [])
        self.assertIn("정리", m.diff(a, [])[0])
        self.assertIn("새 CB", m.diff([], a)[0])
        self.assertEqual(m.snap({"회사": "x", "info": "없음"}), [])
        with self.assertRaises(ValueError):
            m.snap({"error": "x"})

    def test_titles(self):
        for t in ("전환가액의조정", "전환청구권행사", "주요사항보고서(전환사채권발행결정)", "주요사항보고서(자기전환사채만기전취득결정)", "주요사항보고서(자기전환사채매도결정)"):
            self.assertTrue(m.CB_RE.search(t), t)
        for t in ("주요사항보고서(유상증자결정)", "증권발행결과(자율공시)"):
            self.assertTrue(m.MONEY_RE.search(t), t)
            self.assertFalse(m.CB_RE.search(t), t)
        for t in ("분기보고서 (2026.09)", "주식등의대량보유상황보고서(일반)", "단일판매ㆍ공급계약체결", "지주회사의자회사전환"):
            self.assertFalse(m.MONEY_RE.search(t), t)

    def walk(self, *steps, conv=1000):
        """주가(또는 (날짜, 주가, 등락률, 전환가))를 차례로 넣고 알린 차례만 돌려준다."""
        st, out = None, []
        for i, s in enumerate(steps):
            day, px, chg, cv = s if isinstance(s, tuple) else ("2026-12-28", s, 0, conv)
            st, ring = m.touch_step(st, cv, {"price": px, "day": day, "chg": chg})
            if ring:
                out.append(i)
        return out

    def test_touch_step(self):
        self.assertEqual(self.walk(1200, 1300, 1000, 1200), [])             # 처음부터 위에 있으면 안 알림
        self.assertEqual(self.walk(990, 999, 1000, 1100), [2])               # 닿는 순간 한 번(같은 값도 닿은 것)
        self.assertEqual(self.walk(990, 1001, 999, 1002, 960, 1003), [1])    # 전환가 언저리에서 오르내려도 한 번
        self.assertEqual(self.walk(990, 1001, 950, 990, 1000), [1, 4])       # 5% 내려갔다가 다시 닿으면 또 한 번
        self.assertEqual(self.walk(1200, 940, 1010), [2])                    # 위에 있던 종목도 내려갔다 오면 알림
        d = "2026-12-28"
        self.assertEqual(self.walk((d, 900, 0, 1000), (d, 900, 0, 880)), [1])                     # 전환가가 낮아져 닿음
        self.assertEqual(self.walk((d, 1200, 0, 1000), (d, 1200, 0, 900)), [])                    # 이미 위였으면 낮아져도 그대로
        self.assertEqual(self.walk((d, 1010, 0, 1000), (d, 1010, 0, 1030), (d, 1030, 0, 1030)), [2])  # 전환가가 오르면 새 값으로 기다림

    def test_touch_step_base_change(self):
        a, b = "2026-12-28", "2026-12-29"
        self.assertEqual(self.walk((a, 500, 0, 1000), (b, 2600, 4, 1000), (b, 2600, 4, 5000), (b, 5000, 9, 5000)), [3])  # 5대1 감자
        self.assertEqual(self.walk((a, 900, 0, 1000), (b, 1170, 30, 1000)), [1])   # 상한가는 진짜로 오른 것

    def test_live(self):
        from datetime import date
        ok = {"no": 6, "left": 10, "own": 3, "price": 100, "from": "2026-01-01", "to": "2027-01-01"}
        day = date(2026, 12, 28)
        self.assertTrue(m.live(ok, day))
        self.assertTrue(m.live({k: v for k, v in ok.items() if k != "to"}, day))
        for bad in ({"own": 10}, {"left": None}, {"price": None}, {"from": None}, {"from": "2026-12-29"}, {"to": "2026-12-27"}):
            self.assertFalse(m.live({**ok, **bad}, day), bad)

    def test_touch_text(self):
        from datetime import date
        r = {"no": 6, "left": 4_600_000_000, "own": 3_100_000_000, "price": 2379}
        q = {"price": 2385.0, "day": "2026-12-28", "cap": 1200.0}
        t, b = m.touch_text(r, q, 2379, date(2026, 12, 28))
        self.assertEqual(t, "주가가 6회차 CB 전환가에 닿았어요")
        self.assertEqual(b, "지금 주가 2,385원, 전환가 2,379원이에요. 이 값부터는 CB를 주식으로 바꿔 팔면 차익이 날 수 있어요. "
                            "남은 CB가 모두 바뀌면 새 주식이 약 63만 주 나와요(지금 주식 수의 1.3%).")
        b = m.touch_text(r, {"price": 2385.0, "day": "2026-12-24"}, 2500, date(2026, 12, 28))[1]
        self.assertTrue(b.startswith("12월 24일 종가 2,385원, 전환가 2,379원이에요. 전환가가 2,500원에서 낮아졌어요."), b)
        self.assertTrue(b.endswith("63만 주 나와요."), b)

    @unittest.skipUnless(HAVE, "cryptography 필요")
    def test_rfc8291(self):
        """RFC 8291 부록 A의 예제와 한 글자도 다르지 않아야 한다."""
        key = ec.derive_private_key(int.from_bytes(m.unb64("yfWPiYE-n46HLnH0KqZOF1fJJU3MYrct3AELtAQ-oRw"), "big"), ec.SECP256R1())
        out = m.encrypt(b"When I grow up, I want to be a watermelon",
                        "BCVxsr7N_eNgVRqvHtD0zTZsEc6-VV-JvLexhqUzORcxaOzi6-AYWXvTBHm4bjyPjs7Vd8pZGH6SRpkNtoIAiw4",
                        "BTBZMqHH6r4Tts7J_aSIgg", key, m.unb64("DGv6ra1nlYgDCS1FRnbzlw"))
        self.assertEqual(m.b64(out), "DGv6ra1nlYgDCS1FRnbzlwAAEABBBP4z9KsN6nGRTbVYI_c7VJSPQTBtkgcy27mlmlMoZIIg"
                                     "Dll6e3vCYLocInmYWAmS6TlzAC8wEqKK6PBru3jl7A_yl95bQpu6cVPTpK4Mqgkf1CXztLVBSt2Ks3oZwbuwXPXLWyouBWLVWGNWQexSgSxsj_Qulcy4a-fN")


CORPS = {"016670": ("디모아", "3", "016670"), "078860": ("아이오케이이엔엠", "4", "078860")}


@unittest.skipUnless(TEST_DB and HAVE, "TEST_DATABASE_URL 필요")
class WithDB(unittest.TestCase):
    def setUp(self):
        from starlette.applications import Starlette
        from starlette.testclient import TestClient
        self.env = mock.patch.dict(os.environ, {"DATABASE_URL": TEST_DB})
        self.env.start()
        m._schema_done = False
        m._SIGN.clear()
        import psycopg
        with psycopg.connect(TEST_DB) as con:
            con.execute("drop table if exists member,credential,session,watch,push,alert,filing_seen,cb_snap,cb_touch,meta cascade")
        self.filings, self.cb, self.posts, self.codes, self.pages = [], {"016670": cb(), "078860": {"info": "없음"}}, [], {}, []
        self.post = mock.patch.object(m, "_post", side_effect=self.fake_post)
        self.post.start()
        # 담자마자 따로 도는 CB 읽기는 시험에서는 바로 돌린다
        self.th = mock.patch.object(m, "later", side_effect=lambda fn, *a: fn(*a))
        self.th.start()
        self.busy, self.q = False, {}
        app = Starlette(routes=m.routes(lambda r, c=1: self.busy, lambda c: CORPS.get(c, (None,) * 3), self.status, self.dart,
                                        self.prices))
        self.http = TestClient(app)

    def tearDown(self):
        for p in (self.env, self.post, self.th):
            p.stop()

    def fake_post(self, url, content, headers):
        self.posts.append((url, content, headers))
        return self.codes.get(url, 201)

    def status(self, code):
        if isinstance(self.cb[code], Exception):
            raise self.cb[code]
        return self.cb[code]

    def dart(self, path, **k):
        self.pages.append(k)
        rows = [f for f in self.filings if k["bgn_de"] <= f["rcept_dt"] <= k["end_de"]]
        n = k["page_count"]
        part = rows[(k["page_no"] - 1) * n:k["page_no"] * n]
        return {"list": part, "total_page": -(-len(rows) // n)} if part else None

    def prices(self, codes):
        if isinstance(self.q, Exception):
            raise self.q
        return [{"code": c, **self.q[c]} for c in codes if c in self.q]

    def file(self, corp, title, no, day=None):
        self.filings.append({"corp_code": corp, "report_nm": title, "rcept_no": no, "rcept_dt": (day or datetime.now(m.KST)).strftime("%Y%m%d")})

    def call(self, path, body=None, token=None, status=200):
        h = {"Authorization": f"Bearer {token}"} if token else {}
        r = self.http.get(path, headers=h) if body is None else self.http.post(path, json=body, headers=h)
        self.assertEqual(r.status_code, status, r.text)
        return r.json()

    def join(self):
        d = self.call("/api/member/signup", {})
        return d["code"], d["token"]

    def sql(self, q, *a):
        with m.connect() as con:
            r = con.execute(q, a)
            return r.fetchall() if r.description else None

    def run_now(self):
        self.sql("update meta set at=now()-interval '1 hour' where k='run'")
        return self.call("/api/alerts/run", {})

    def sub(self, name="a"):
        k = ec.generate_private_key(ec.SECP256R1())
        pub = k.public_key().public_bytes(ser.Encoding.X962, ser.PublicFormat.UncompressedPoint)
        return {"endpoint": f"https://web.push.apple.com/{name}", "keys": {"p256dh": m.b64(pub), "auth": m.b64(os.urandom(16))}}

    # ---- 로그인
    def test_signup_login_logout_delete(self):
        self.assertTrue(self.call("/api/member/config")["ready"])
        code, t = self.join()
        self.assertRegex(code, r"^([2-9A-HJ-NP-Z]{4}-){3}[2-9A-HJ-NP-Z]{4}$")
        self.assertEqual(self.call("/api/member/me", token=t)["watch"], [])
        t2 = self.call("/api/member/login", {"code": " " + code.lower().replace("-", " ")})["token"]  # 소문자·띄어쓰기도 된다
        self.call("/api/member/watch", {"code": "016670", "on": True}, t2)
        self.assertEqual(len(self.call("/api/member/me", token=t)["watch"]), 1)  # 같은 회원
        self.assertNotIn(code.replace("-", "").encode(), bytes(self.sql("select uid from member")[0][0]))
        self.call("/api/member/logout", {}, t)
        self.call("/api/member/me", token=t, status=401)
        self.call("/api/member/delete", {}, t2)
        self.call("/api/member/me", token=t2, status=401)
        self.call("/api/member/login", {"code": code}, status=404)
        for tb in ("member", "session", "watch", "push", "alert"):
            self.assertEqual(self.sql(f"select count(*) from {tb}")[0][0], 0, tb)

    def test_rejects(self):
        self.join()
        self.call("/api/member/login", {"code": "ABCD-EFGH-JKMN-PQRS"}, status=404)
        for bad in (None, "", "ABCD", 3, {"a": 1}, "가나다라"):
            self.call("/api/member/login", {"code": bad}, status=400)
        for p in ("watch", "settings", "push", "test", "delete"):
            self.call(f"/api/member/{p}", {}, status=401)
        self.call("/api/member/me", token="nope", status=401)

    def test_signup_flood(self):
        for _ in range(5):
            self.join()
        self.call("/api/member/signup", {}, status=429)
        # 일주일 넘게 빈 자리만 비우고, 종목을 담은 회원은 남긴다
        self.sql("update member set seen=now()-interval '8 days'")
        self.sql("insert into watch(member_id,code,corp,name) select min(id),'016670','3','디모아' from member")
        m._SIGN.clear()
        self.join()
        self.assertEqual(self.sql("select count(*) from member")[0][0], 2)

    def test_limits(self):
        with mock.patch.object(m, "MEMBER_MAX", 1):
            _, t = self.join()
            self.call("/api/member/signup", {}, status=403)
        with mock.patch.object(m, "WATCH_MAX", 1):
            self.call("/api/member/watch", {"code": "016670", "on": True}, t)
            self.call("/api/member/watch", {"code": "016670", "on": True}, t)
            self.call("/api/member/watch", {"code": "078860", "on": True}, t, 400)
        self.call("/api/member/watch", {"code": "999999", "on": True}, t, 404)
        self.call("/api/member/watch", {"code": "';--", "on": True}, t, 400)
        self.assertEqual(self.http.post("/api/member/login", content=b"x" * 30000).status_code, 413)
        self.busy = True
        self.call("/api/member/login", {"code": "x"}, status=429)

    # ---- 알림
    def test_alerts(self):
        _, t = self.join()
        _, t2 = self.join()
        for x in (t, t2):
            self.call("/api/member/watch", {"code": "016670", "on": True}, x)
        self.call("/api/member/settings", {"want": "cb"}, t2)
        self.assertEqual(self.call("/api/member/me", token=t)["watch"][0]["cb"][0]["price"], 2500)
        self.call("/api/member/push", {"sub": self.sub("one")}, t)
        self.call("/api/member/push", {"sub": self.sub("two")}, t2)
        self.file("9", "다른 회사 공시", "1")
        self.file("3", "단일판매ㆍ공급계약체결", "2")
        self.file("3", "전환가액의조정", "3")
        self.cb["016670"] = cb(2379, 4_600_000_000)
        r = self.call("/api/alerts/run", {})
        self.assertEqual((r["filings"], r["alerts"], r["pushed"]), (2, 3, 3))
        a, a2 = (self.call("/api/member/me", token=x) for x in (t, t2))
        self.assertEqual([x["title"] for x in a["alerts"]], ["전환가액의조정", "단일판매ㆍ공급계약체결"])
        self.assertIn("2,500원 → 2,379원", a["alerts"][0]["body"])
        self.assertEqual(a["alerts"][1]["body"], "")
        self.assertEqual(len(a2["alerts"]), 1)  # CB·증자만
        self.assertEqual(a["watch"][0]["cb"][0]["price"], 2379)
        self.assertTrue(a["checked"])
        # 바로 또 부르면 안 돌고, 나중에 돌아도 같은 공시는 다시 보내지 않는다
        self.assertIn("skipped", self.call("/api/alerts/run", {}))
        self.assertEqual(self.run_now()["alerts"], 0)
        self.assertEqual(len(self.posts), 3)

    def test_failure_is_retried(self):
        """공시 조회가 실패하면 아무것도 저장하지 않고, 며칠 뒤에라도 빠진 공시를 찾아낸다."""
        _, t = self.join()
        self.call("/api/member/watch", {"code": "016670", "on": True}, t)
        now = datetime.now(m.KST)
        self.sql("update watch set added=now()-interval '10 days'")
        self.sql("insert into meta(k,v) values('day',%s)", (now - timedelta(days=3)).strftime("%Y-%m-%d"))
        self.file("3", "유상증자결정", "5", now - timedelta(days=2))
        with mock.patch.object(m, "_filings", side_effect=RuntimeError("한도")):
            self.call("/api/alerts/run", {}, status=500)
        self.assertEqual(self.call("/api/member/me", token=t)["alerts"], [])
        self.assertEqual(self.run_now()["alerts"], 1)
        # CB 현황을 못 읽어도 공시 알림은 간다
        self.cb["016670"] = RuntimeError("x")
        self.file("3", "전환청구권행사", "6")
        self.assertEqual(self.run_now()["alerts"], 1)

    def test_before_watch_and_pages(self):
        _, t = self.join()
        self.call("/api/member/watch", {"code": "016670", "on": True}, t)
        self.sql("insert into meta(k,v) values('day',%s)", (datetime.now(m.KST) - timedelta(days=2)).strftime("%Y-%m-%d"))
        self.file("3", "담기 전 공시", "1", datetime.now(m.KST) - timedelta(days=1))
        for i in range(250):
            self.file("9", "x", f"{i + 10:04}")
        self.file("3", "끝 쪽 공시", "9999")
        self.assertEqual(self.call("/api/alerts/run", {})["alerts"], 1)
        self.assertEqual(self.call("/api/member/me", token=t)["alerts"][0]["title"], "끝 쪽 공시")
        self.assertEqual(max(p["page_no"] for p in self.pages), 3)

    def test_many_and_start_day(self):
        _, t = self.join()
        self.cb["016670"] = cb(start=datetime.now(m.KST).strftime("%Y-%m-%d"))
        self.call("/api/member/watch", {"code": "016670", "on": True}, t)
        self.call("/api/member/push", {"sub": self.sub()}, t)
        for i in range(4):
            self.file("3", f"공시{i}", str(i))
        r = self.call("/api/alerts/run", {})
        self.assertEqual((r["alerts"], r["pushed"]), (5, 1))  # 여러 건이면 알림은 하나로 묶는다
        self.assertEqual(self.call("/api/member/me", token=t)["alerts"][0]["title"], "6회차 CB 전환 기간 시작")
        self.assertEqual(self.run_now()["alerts"], 0)

    # ---- 전환가 알림
    def price(self, px, chg=0, code="016670", **k):
        self.q[code] = {"price": float(px), "chg": chg, "cap": 1000.0, "halt": False, "day": datetime.now(m.KST).strftime("%Y-%m-%d"), **k}

    def test_touch(self):
        _, t = self.join()
        _, t2 = self.join()
        for x, n in ((t, "one"), (t2, "two")):
            self.call("/api/member/watch", {"code": "016670", "on": True}, x)
            self.call("/api/member/push", {"sub": self.sub(n)}, x)
        self.assertTrue(self.call("/api/member/me", token=t)["touch"])  # 처음부터 켜져 있다
        self.assertTrue(self.call("/api/member/me", token=t)["watch"][0]["cb"][0]["live"])
        self.assertEqual(self.call("/api/member/settings", {"touch": False}, t2), {"want": "all", "touch": False})
        self.price(2400)
        r = self.run_now()
        self.assertEqual((r["touched"], r["alerts"], r["pushed"]), (0, 0, 0))
        self.price(2510)
        r = self.run_now()
        self.assertEqual((r["touched"], r["alerts"], r["pushed"]), (1, 0, 1))
        a = self.call("/api/member/me", token=t)["alerts"]
        self.assertEqual([(x["title"], x["url"]) for x in a], [("주가가 6회차 CB 전환가에 닿았어요", "review.html#016670")])
        self.assertIn("지금 주가 2,510원, 전환가 2,500원", a[0]["body"])
        self.assertEqual(self.call("/api/member/me", token=t2)["alerts"], [])  # 끈 사람
        self.assertEqual(self.posts[-1][0], "https://web.push.apple.com/one")
        for px in (2490, 2510, 2300, 2510):  # 오르내려도, 같은 날 다시 닿아도 하루 한 번
            self.price(px)
            self.assertEqual(self.run_now()["touched"], 0, px)
        self.sql("update alert set key=key||'x'")  # 다른 날이 된 셈
        self.price(2300)
        self.run_now()
        self.price(2500)
        self.assertEqual(self.run_now()["touched"], 1)
        self.call("/api/member/settings", {"touch": 1}, t, 400)
        self.assertEqual(self.call("/api/member/settings", {"want": "cb"}, t), {"want": "cb", "touch": True})

    def test_touch_already_over_and_rewatch(self):
        _, t = self.join()
        self.call("/api/member/watch", {"code": "016670", "on": True}, t)
        self.price(2755)
        for _ in range(3):
            self.assertEqual(self.run_now()["touched"], 0)
        self.price(2300)
        self.run_now()
        # 뺐다가 다시 담으면 처음부터: 그새 올라간 것은 알리지 않는다
        self.call("/api/member/watch", {"code": "016670", "on": False}, t)
        self.run_now()
        self.call("/api/member/watch", {"code": "078860", "on": True}, t)
        self.run_now()
        self.assertEqual(self.sql("select count(*) from cb_touch")[0][0], 0)
        self.call("/api/member/watch", {"code": "016670", "on": True}, t)
        self.price(2755)
        self.assertEqual(self.run_now()["touched"], 0)

    def test_touch_skips(self):
        _, t = self.join()
        self.call("/api/member/watch", {"code": "016670", "on": True}, t)
        self.price(2400)
        self.run_now()
        self.price(2600, halt=True)
        self.assertEqual(self.run_now()["touched"], 0)
        self.q = {}
        self.assertEqual(self.run_now()["touched"], 0)
        # 시세가 안 와도 공시 알림은 간다
        self.q = RuntimeError("x")
        self.file("3", "단일판매ㆍ공급계약체결", "1")
        r = self.run_now()
        self.assertEqual((r["alerts"], r["touched"]), (1, None))
        self.q = {}
        self.price(2600)
        self.assertEqual(self.run_now()["touched"], 1)

    def test_touch_reads_new_price_first(self):
        """전환가 조정 공시가 뜬 바로 그 확인에서 새 전환가로 본다. 못 읽으면 옛 전환가로 알리지 않는다."""
        _, t = self.join()
        self.call("/api/member/watch", {"code": "016670", "on": True}, t)
        self.price(2400)
        self.run_now()
        self.cb["016670"] = cb(2379, 4_600_000_000)
        self.file("3", "전환가액의조정", "1")
        r = self.run_now()
        self.assertEqual((r["alerts"], r["touched"]), (1, 1))
        self.assertIn("전환가가 2,500원에서 낮아졌어요", self.call("/api/member/me", token=t)["alerts"][0]["body"])
        self.price(2200)
        self.run_now()
        self.cb["016670"] = RuntimeError("x")
        self.file("3", "전환가액의조정", "2")
        self.price(2390)
        self.assertEqual(self.run_now()["touched"], 0)
        self.cb["016670"] = cb(3000)
        self.assertEqual(self.run_now()["touched"], 0)  # 이번에 다시 읽어 채운다
        self.assertEqual(self.run_now()["touched"], 0)
        self.assertEqual(self.call("/api/member/me", token=t)["watch"][0]["cb"][0]["price"], 3000)

    def test_upgrade(self):
        """예전 서버가 만든 표와 현황에서 이어 쓴다: 회원은 켜진 채로 시작하고, 기간의 끝만 채운다."""
        with m.connect() as con:
            con.execute("alter table member drop column touch")
            con.execute("drop table cb_touch")
        m._schema_done = False
        _, t = self.join()
        self.sql("insert into watch(member_id,code,corp,name) select id,'016670','3','디모아' from member")
        old = [{k: v for k, v in m.snap(cb(2600))[0].items() if k != "to"}]
        self.sql("insert into cb_snap(code,rows) values('016670',%s)", json.dumps(old))
        self.price(2755)
        self.assertEqual(self.run_now()["touched"], 0)
        row = self.sql("select rows from cb_snap")[0][0][0]
        self.assertEqual((row["to"], row["price"]), ("2028-01-07", 2600))
        self.assertTrue(self.call("/api/member/me", token=t)["touch"])

    def test_push(self):
        _, t = self.join()
        s = self.sub("gone")
        self.call("/api/member/push", {"sub": {**s, "endpoint": "https://evil.com/x"}}, t, 400)
        self.call("/api/member/push", {"sub": {"endpoint": s["endpoint"]}}, t, 400)
        self.call("/api/member/push", {"sub": s}, t)
        self.call("/api/member/test", {}, t)
        url, body, h = self.posts[-1]
        self.assertNotIn("저평가".encode(), body)
        self.assertRegex(h["Authorization"], r"^vapid t=[\w-]+\.[\w-]+\.[\w-]+, k=[\w-]{87}$")
        self.assertEqual(json.loads(m.unb64(h["Authorization"].split(".")[1]))["aud"], "https://web.push.apple.com")
        self.codes[s["endpoint"]] = 410
        self.call("/api/member/test", {}, t, 409)
        self.assertEqual(self.call("/api/member/me", token=t)["push"], 0)
        for i in range(7):
            self.call("/api/member/push", {"sub": self.sub(str(i))}, t)
        self.assertEqual(self.call("/api/member/me", token=t)["push"], 5)
        # 남의 기기 알림은 못 끈다
        _, t2 = self.join()
        self.call("/api/member/push", {"off": "https://web.push.apple.com/6"}, t2)
        self.assertEqual(self.call("/api/member/me", token=t)["push"], 5)

    def test_no_db(self):
        with mock.patch.dict(os.environ, {"DATABASE_URL": ""}):
            self.assertEqual(self.call("/api/member/config"), {"ready": False})
            self.assertIn("skipped", self.call("/api/alerts/run", {}))
            self.call("/api/member/signup", {}, status=503)
        with mock.patch.dict(os.environ, {"DATABASE_URL": "postgresql://u:secretpw@127.0.0.1:1/x"}):
            r = self.http.get("/api/member/config")
            self.assertEqual(r.status_code, 500)
            self.assertNotIn("secretpw", r.text)


if __name__ == "__main__":
    unittest.main()
