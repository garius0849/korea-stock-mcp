"""조건 검색 서버가 순위와 같은 숫자·신호를 쓰는지 시험. 웹 서버 패키지 없이 계산 함수만 본다.
python -m unittest tests.test_web_rank -v"""
import asyncio
import os
import sys
import types
import unittest
from unittest import mock

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
sys.path[:0] = [ROOT, os.path.join(ROOT, "site")]
import update_rank as ur

ur.company_server()  # mcp 껍데기
for name in ("httpx", "uvicorn", "starlette", "starlette.applications", "starlette.concurrency", "starlette.middleware",
             "starlette.middleware.cors", "starlette.requests", "starlette.responses", "starlette.routing"):
    try:
        __import__(name)
    except ImportError:
        sys.modules[name] = mock.MagicMock()
import fundamentals as fu
import web_api as w


def rec(op, eq, ni=100, debt=1000, lq=10, q=3):
    f = {"fs": "연결", "y": 2025, "q": q, "end": "2026-09-30", "sales": 9000, "op": op, "ni": ni, "eq": eq, "debt": debt,
         "a": {"op": op, "sales": 1, "ni": 1}, "b": {"op": 1}, "lq": {"op": lq, "ni": 1}}
    if q:
        f.update(c={"op": 50}, p={"op": 40})
    return f


FIN = {"label": "최근 1년(2026년 9월까지)", "codes": {
    "000010": rec(5000, 20000), "000020": rec(3000, 10000, lq=-5), "000030": rec(9000, 9000),
    "000040": rec(4000, 30000, debt=70000), "000050": rec(-100, 5000), "000060": rec(8000, 10000)}}
STATUS = {"admin": {"000030": {"d": "2026-12-03", "why": "시가총액 미달"}}, "warn": {}, "cb": {"000020": {"x": 1.5, "d": "2026-12-27"}}}
Q = [{"code": c, "name": "회사" + c, "market": "KOSDAQ", "price": 2000.0, "chg": 0.0, "cap": cap, "halt": c == "000060", "day": "2026-12-24"}
     for c, cap in (("000010", 300.0), ("000020", 250.0), ("000030", 100.0), ("000040", 400.0), ("000050", 90.0), ("000060", 80.0))]


class Same(unittest.TestCase):
    def setUp(self):
        w.CACHE.data.clear()
        for name, val in (("_naver_all", lambda: Q), ("_industry_map", lambda: {"x": "1"}),
                          ("_data_file", lambda p: FIN if p == fu.PATH else STATUS)):
            p = mock.patch.object(w, name, val)
            p.start()
            self.addCleanup(p.stop)

    def screen(self, **q):
        got = {}

        async def run(request, fn, cost=1):
            got.update(fn())
            return got, None
        with mock.patch.object(w, "_run", run), mock.patch.object(w, "_ok", lambda d, a=0: d):
            asyncio.run(w.screen(types.SimpleNamespace(query_params={k: str(v) for k, v in q.items()})))
        return got

    def test_score_and_flags_equal_ranking(self):
        site = [ur.entry(i, r, STATUS) for i, r in enumerate(ur.candidates(Q, FIN["codes"], STATUS, 500))]
        api = self.screen(cap_max=500, roe_min=5, exclude="admin")
        self.assertEqual([(x["코드"], x["POR"], x["PBR"], x["영업ROE(%)"], x["종합점수"], x["신호"]) for x in site],
                         [(x["code"], x["por"], x["pbr"], x["roe"], x["score"], x["flags"]) for x in api["results"]])
        self.assertEqual(api["fiscal"], "최근 1년(2026년 9월까지)")
        self.assertEqual(api["total"], 3)

    def test_edge_of_roe_is_the_same(self):
        """영업ROE 4.96%는 화면에 5.0%로 적힌다. 순위와 조건 검색이 똑같이 넣어야 점수가 같다."""
        fin = {"label": "", "codes": {**FIN["codes"], "000010": rec(992, 20000)}}
        w.CACHE.data.clear()
        with mock.patch.object(w, "_data_file", lambda p: fin if p == fu.PATH else STATUS):
            api = self.screen(cap_max=500, roe_min=5, exclude="admin")
        site = [ur.entry(i, r, STATUS) for i, r in enumerate(ur.candidates(Q, fin["codes"], STATUS, 500))]
        self.assertIn("000010", [x["코드"] for x in site])
        self.assertEqual([(x["코드"], x["종합점수"]) for x in site], [(x["code"], x["score"]) for x in api["results"]])
        self.assertEqual({x["코드"]: x["지표순위"]["영업ROE(%)"] for x in site}["000010"], 3)

    def test_excludes(self):
        codes = lambda **q: sorted(x["code"] for x in self.screen(roe_min=5, **q)["results"])
        self.assertEqual(codes(), ["000010", "000020", "000030", "000040", "000060"])
        self.assertEqual(codes(exclude="qloss,admin"), ["000010", "000040"])
        self.assertEqual(codes(exclude="cb,admin,debt"), ["000010"])
        self.assertEqual(codes(exclude="line,admin"), ["000010", "000020", "000040"])

    def test_flags(self):
        f = {r["code"]: r["flags"] for r in w.universe()[0]}
        self.assertEqual(f["000020"], ["최근 분기 적자", "CB 물량 50%"])
        self.assertEqual(f["000030"], ["관리종목"])
        self.assertEqual(f["000060"], ["거래정지", "시총 상장 기준 미달"])

    def test_calc_adds_up(self):
        r = w.universe()[0][0]
        self.assertEqual(r["calc"], {"year": 2025, "q": 3, "span": "1~9월", "a": 50.0, "p": 0.4, "c": 0.5, "t": 50.0})

    def test_real_data(self):
        """저장소의 실제 실적 자료 전체로 돌려 본다. 영업이익이 빈 회사(082660 등)가 섞여 있어도 멈추지 않아야 한다."""
        fin, st = fu.load(fu.PATH), fu.load(fu.STATUS_PATH)
        q = [{"code": c, "name": "회사" + c, "market": "KOSDAQ", "price": 2000.0, "chg": 0.0, "cap": 300.0, "halt": False, "day": ""}
             for c in fin["codes"]]
        w.CACHE.data.clear()
        with mock.patch.object(w, "_naver_all", lambda: q), mock.patch.object(w, "_data_file", lambda p: fin if p == fu.PATH else st):
            self.assertEqual(len(w.universe()[0]), len(q))
            self.assertGreater(self.screen(roe_min=5)["total"], 100)
            for code in [c for c, f in fin["codes"].items() if f["op"] is None][:5] + ["005930"]:
                try:
                    w._position(code)
                except w.NoData:
                    pass

    def test_position(self):
        d = w._position("000010")
        self.assertEqual((d["재무기준"], d["영업이익(억)"]), ("최근 1년(2026년 9월까지)", 50))

    def test_limit_cannot_be_dodged(self):
        """x-forwarded-for를 매번 바꿔 적어도 같은 사람으로 세어야 한다."""
        req = lambda i: types.SimpleNamespace(headers={"cf-connecting-ip": "1.1.1.1", "x-forwarded-for": f"9.9.9.{i}"}, client=None)
        w._hits.clear()
        self.addCleanup(w._hits.clear)
        self.assertEqual([w._limited(req(i), 1, 3) for i in range(5)], [False, False, False, True, True])

    def test_missing_data_is_not_cached(self):
        w.CACHE.data.clear()
        with mock.patch.object(w, "_data_file", lambda p: {}):
            self.assertRaises(RuntimeError, w.universe)
        self.assertEqual(len(w.universe()[0]), 6)


if __name__ == "__main__":
    unittest.main()
