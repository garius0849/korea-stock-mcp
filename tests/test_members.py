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
        for t in ("주요사항보고서(유상증자결정)", "증권발행결과(자율공시)", "분기보고서 (2026.09)", "단일판매ㆍ공급계약체결", "지주회사의자회사전환"):
            self.assertFalse(m.CB_RE.search(t), t)

    def test_live(self):
        from datetime import date
        ok = {"no": 6, "left": 10, "own": 3, "price": 100, "from": "2026-01-01", "to": "2027-01-01"}
        day = date(2026, 12, 28)
        self.assertTrue(m.live(ok, day))
        self.assertTrue(m.live({k: v for k, v in ok.items() if k != "to"}, day))
        for bad in ({"own": 10}, {"left": None}, {"price": None}, {"from": None}, {"from": "2026-12-29"}, {"to": "2026-12-27"}):
            self.assertFalse(m.live({**ok, **bad}, day), bad)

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
        self.busy = False
        app = Starlette(routes=m.routes(lambda r, c=1: self.busy, lambda c: CORPS.get(c, (None,) * 3), self.status, self.dart,
                                        lambda codes: []))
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
        for p in ("watch", "push", "test", "delete"):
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
        self.assertEqual(self.call("/api/member/me", token=t)["watch"][0]["cb"][0]["price"], 2500)
        self.call("/api/member/push", {"sub": self.sub("one")}, t)
        self.call("/api/member/push", {"sub": self.sub("two")}, t2)
        self.file("9", "다른 회사 공시", "1")
        self.file("3", "단일판매ㆍ공급계약체결", "2")
        self.file("3", "전환가액의조정", "3")
        self.cb["016670"] = cb(2379, 4_600_000_000)
        r = self.call("/api/alerts/run", {})
        self.assertEqual((r["filings"], r["alerts"], r["pushed"]), (2, 4, 4))
        a, a2 = (self.call("/api/member/me", token=x) for x in (t, t2))
        self.assertEqual([x["title"] for x in a["alerts"]], ["전환가액의조정", "단일판매ㆍ공급계약체결"])
        self.assertIn("2,500원 → 2,379원", a["alerts"][0]["body"])
        self.assertEqual(a["alerts"][1]["body"], "")
        self.assertEqual(len(a2["alerts"]), 2)  # 담은 사람은 누구나 모든 공시를 받는다
        self.assertEqual(a["watch"][0]["cb"][0]["price"], 2379)
        self.assertTrue(a["checked"])
        # 바로 또 부르면 안 돌고, 나중에 돌아도 같은 공시는 다시 보내지 않는다
        self.assertIn("skipped", self.call("/api/alerts/run", {}))
        self.assertEqual(self.run_now()["alerts"], 0)
        self.assertEqual(len(self.posts), 4)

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
        self.assertEqual((r["alerts"], r["pushed"]), (4, 1))  # 여러 건이면 알림은 하나로 묶는다
        self.assertNotIn("전환 기간", str(self.call("/api/member/me", token=t)["alerts"]))  # 공시가 아닌 소식은 따로 보내지 않는다
        self.assertEqual(self.run_now()["alerts"], 0)

    def test_upgrade(self):
        """예전 서버가 만든 표에서 이어 쓴다: 'CB·증자만'을 골라 둔 회원도 모든 공시를 받고, 예전 설정과 표는 그대로 남는다."""
        with m.connect() as con:
            con.execute("alter table member add column touch boolean not null default true")
            con.execute("create table cb_touch(code text not null, no text not null, conv double precision not null, up boolean not null,"
                        "px double precision not null, day text not null, primary key(code, no))")
            con.execute("insert into cb_touch values('016670','6',2500,false,2400,'2026-12-28')")
        m._schema_done = False
        _, t = self.join()
        self.sql("update member set want='cb'")
        self.sql("insert into watch(member_id,code,corp,name) select id,'016670','3','디모아' from member")
        old = [{k: v for k, v in m.snap(cb(2600))[0].items() if k != "to"}]
        self.sql("insert into cb_snap(code,rows) values('016670',%s)", json.dumps(old))
        self.file("3", "단일판매ㆍ공급계약체결", "1")
        self.file("3", "분기보고서 (2026.09)", "2")
        self.assertEqual(self.run_now()["alerts"], 2)
        row = self.sql("select rows from cb_snap")[0][0][0]
        self.assertEqual((row["to"], row["price"]), ("2028-01-07", 2600))  # 기간의 끝만 채운다
        self.assertEqual(self.sql("select want,touch from member"), [("cb", True)])
        self.assertEqual(self.sql("select count(*) from cb_touch")[0][0], 1)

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
