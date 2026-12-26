"""회원 기능(members.py) 테스트. 인터넷 없이 가짜 공시와 가짜 Face ID로 돈다.
저장소가 필요한 시험은 TEST_DATABASE_URL(시험용 빈 Postgres)이 있을 때만 돈다. 그 저장소의 표는 모두 지운다.
실행: TEST_DATABASE_URL=postgresql://... python -m unittest tests.test_members -v
"""
import hashlib
import json
import os
import struct
import sys
import unittest
from datetime import datetime, timedelta
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
TEST_DB = os.environ.get("TEST_DATABASE_URL")
import members as m  # noqa: E402

try:
    from cryptography.hazmat.primitives import hashes, serialization as ser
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

    @unittest.skipUnless(HAVE, "cryptography 필요")
    def test_rfc8291(self):
        """RFC 8291 부록 A의 예제와 한 글자도 다르지 않아야 한다."""
        key = ec.derive_private_key(int.from_bytes(m.unb64("yfWPiYE-n46HLnH0KqZOF1fJJU3MYrct3AELtAQ-oRw"), "big"), ec.SECP256R1())
        out = m.encrypt(b"When I grow up, I want to be a watermelon",
                        "BCVxsr7N_eNgVRqvHtD0zTZsEc6-VV-JvLexhqUzORcxaOzi6-AYWXvTBHm4bjyPjs7Vd8pZGH6SRpkNtoIAiw4",
                        "BTBZMqHH6r4Tts7J_aSIgg", key, m.unb64("DGv6ra1nlYgDCS1FRnbzlw"))
        self.assertEqual(m.b64(out), "DGv6ra1nlYgDCS1FRnbzlwAAEABBBP4z9KsN6nGRTbVYI_c7VJSPQTBtkgcy27mlmlMoZIIg"
                                     "Dll6e3vCYLocInmYWAmS6TlzAC8wEqKK6PBru3jl7A_yl95bQpu6cVPTpK4Mqgkf1CXztLVBSt2Ks3oZwbuwXPXLWyouBWLVWGNWQexSgSxsj_Qulcy4a-fN")


class Phone:
    """가짜 아이폰: 패스키를 만들고 서명한다."""

    def __init__(self):
        self.key = ec.generate_private_key(ec.SECP256R1())
        self.id = os.urandom(20)

    def client(self, typ, challenge, origin):
        return json.dumps({"type": typ, "challenge": challenge, "origin": origin, "crossOrigin": False}).encode()

    def auth(self, flags, extra=b"", rp="garius0849.github.io"):
        return hashlib.sha256(rp.encode()).digest() + struct.pack("!BI", flags, 0) + extra

    def create(self, opt, origin=m.ORIGIN, flags=0x5D):
        import cbor2
        n = self.key.public_key().public_numbers()
        cose = cbor2.dumps({1: 2, 3: -7, -1: 1, -2: n.x.to_bytes(32, "big"), -3: n.y.to_bytes(32, "big")})
        data = self.auth(flags, bytes(16) + struct.pack("!H", len(self.id)) + self.id + cose)
        obj = cbor2.dumps({"fmt": "none", "attStmt": {}, "authData": data})
        i = m.b64(self.id)
        return {"id": i, "rawId": i, "type": "public-key", "clientExtensionResults": {}, "response": {
            "clientDataJSON": m.b64(self.client("webauthn.create", opt["challenge"], origin)), "attestationObject": m.b64(obj), "transports": ["internal"]}}

    def get(self, opt, origin=m.ORIGIN, key=None):
        c, a = self.client("webauthn.get", opt["challenge"], origin), self.auth(0x1D)
        sig = (key or self.key).sign(a + hashlib.sha256(c).digest(), ec.ECDSA(hashes.SHA256()))
        i = m.b64(self.id)
        return {"id": i, "rawId": i, "type": "public-key", "clientExtensionResults": {}, "response": {
            "clientDataJSON": m.b64(c), "authenticatorData": m.b64(a), "signature": m.b64(sig)}}


CORPS = {"016670": ("디모아", "3", "016670"), "078860": ("아이오케이이엔엠", "4", "078860")}


@unittest.skipUnless(TEST_DB and HAVE, "TEST_DATABASE_URL 필요")
class WithDB(unittest.TestCase):
    def setUp(self):
        from starlette.applications import Starlette
        from starlette.testclient import TestClient
        self.env = mock.patch.dict(os.environ, {"DATABASE_URL": TEST_DB})
        self.env.start()
        m._schema_done = False
        import psycopg
        with psycopg.connect(TEST_DB) as con:
            con.execute("drop table if exists member,credential,session,watch,push,alert,filing_seen,cb_snap,meta cascade")
        self.filings, self.cb, self.posts, self.codes, self.pages = [], {"016670": cb(), "078860": {"info": "없음"}}, [], {}, []
        self.post = mock.patch.object(m, "_post", side_effect=self.fake_post)
        self.post.start()
        # 담자마자 따로 도는 CB 읽기는 시험에서는 바로 돌린다
        self.th = mock.patch.object(m, "later", side_effect=lambda fn, *a: fn(*a))
        self.th.start()
        self.busy = False
        app = Starlette(routes=m.routes(lambda r, c=1: self.busy, lambda c: CORPS.get(c, (None,) * 3), self.status, self.dart,
                                        lambda cs: [{"code": c} for c in cs]))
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

    def join(self, phone=None):
        phone = phone or Phone()
        b = self.call("/api/member/begin", {"mode": "signup"})
        return phone, self.call("/api/member/finish", {"cid": b["cid"], "credential": phone.create(b["options"])})["token"]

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
        phone, t = self.join()
        self.assertEqual(self.call("/api/member/me", token=t)["watch"], [])
        b = self.call("/api/member/begin", {"mode": "login"})
        t2 = self.call("/api/member/finish", {"cid": b["cid"], "credential": phone.get(b["options"])})["token"]
        self.call("/api/member/watch", {"code": "016670", "on": True}, t2)
        self.assertEqual(len(self.call("/api/member/me", token=t)["watch"]), 1)  # 같은 회원
        self.call("/api/member/logout", {}, t)
        self.call("/api/member/me", token=t, status=401)
        self.call("/api/member/delete", {}, t2)
        self.call("/api/member/me", token=t2, status=401)
        for tb in ("member", "credential", "session", "watch", "push", "alert"):
            self.assertEqual(self.sql(f"select count(*) from {tb}")[0][0], 0, tb)

    def test_rejects(self):
        phone, _ = self.join()
        # 남의 열쇠로 서명
        b = self.call("/api/member/begin", {"mode": "login"})
        self.call("/api/member/finish", {"cid": b["cid"], "credential": phone.get(b["options"], key=Phone().key)}, status=401)
        # 같은 요청을 두 번 쓰기
        b = self.call("/api/member/begin", {"mode": "login"})
        c = phone.get(b["options"])
        self.call("/api/member/finish", {"cid": b["cid"], "credential": c})
        self.call("/api/member/finish", {"cid": b["cid"], "credential": c}, status=400)
        # 다른 사이트에서 만든 서명
        b = self.call("/api/member/begin", {"mode": "login"})
        self.call("/api/member/finish", {"cid": b["cid"], "credential": phone.get(b["options"], origin="https://evil.com")}, status=401)
        b = self.call("/api/member/begin", {"mode": "signup"})
        self.call("/api/member/finish", {"cid": b["cid"], "credential": Phone().create(b["options"], origin="https://evil.com")}, status=401)
        # Face ID 확인 없이 만든 패스키
        b = self.call("/api/member/begin", {"mode": "signup"})
        self.call("/api/member/finish", {"cid": b["cid"], "credential": Phone().create(b["options"], flags=0x59)}, status=401)
        # 가입용 요청으로 로그인
        b = self.call("/api/member/begin", {"mode": "signup"})
        self.call("/api/member/finish", {"cid": b["cid"], "credential": phone.get(b["options"])}, status=401)
        # 모르는 패스키, 깨진 값
        b = self.call("/api/member/begin", {"mode": "login"})
        self.call("/api/member/finish", {"cid": b["cid"], "credential": Phone().get(b["options"])}, status=404)
        for junk in ({}, {"id": "x"}, "x", {"id": 3, "response": None}):
            b = self.call("/api/member/begin", {"mode": "login"})
            r = self.http.post("/api/member/finish", json={"cid": b["cid"], "credential": junk})
            self.assertIn(r.status_code, (400, 401, 404))
        self.assertEqual(self.sql("select count(*) from member")[0][0], 1)
        for p in ("watch", "settings", "push", "test", "delete"):
            self.call(f"/api/member/{p}", {}, status=401)
        self.call("/api/member/me", token="nope", status=401)

    def test_limits(self):
        with mock.patch.object(m, "MEMBER_MAX", 1):
            _, t = self.join()
            self.call("/api/member/begin", {"mode": "signup"}, status=403)
        with mock.patch.object(m, "WATCH_MAX", 1):
            self.call("/api/member/watch", {"code": "016670", "on": True}, t)
            self.call("/api/member/watch", {"code": "016670", "on": True}, t)
            self.call("/api/member/watch", {"code": "078860", "on": True}, t, 400)
        self.call("/api/member/watch", {"code": "999999", "on": True}, t, 404)
        self.call("/api/member/watch", {"code": "';--", "on": True}, t, 400)
        self.assertEqual(self.http.post("/api/member/begin", content=b"x" * 30000).status_code, 413)
        self.busy = True
        self.call("/api/member/begin", {"mode": "signup"}, status=429)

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
            self.call("/api/member/begin", {"mode": "signup"}, status=503)
        with mock.patch.dict(os.environ, {"DATABASE_URL": "postgresql://u:secretpw@127.0.0.1:1/x"}):
            r = self.http.get("/api/member/config")
            self.assertEqual(r.status_code, 500)
            self.assertNotIn("secretpw", r.text)


if __name__ == "__main__":
    unittest.main()
