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
STATUS = {"admin": {"000030": {"d": "2026-12-03", "why": "시가총액 미달"}}, "warn": {}}
CB = {"codes": {"000020": {"x": 1.5, "h": 0.2, "n": 2, "d": "2026-12-27"}, "000040": {"x": 1.032, "n": 1, "d": "2026-12-27"},
                "000010": {"x": 1.0, "n": 0, "d": "2026-12-27"}}}
FULL = {**STATUS, "cb": CB["codes"]}
FILES = lambda fin=None, st=STATUS, cb=CB: lambda p: {fu.PATH: fin or FIN, fu.STATUS_PATH: st, fu.CB_PATH: cb}[p]
Q = [{"code": c, "name": "회사" + c, "market": "KOSDAQ", "price": 2000.0, "chg": 0.0, "cap": cap, "halt": c == "000060", "day": "2026-12-24"}
     for c, cap in (("000010", 300.0), ("000020", 250.0), ("000030", 100.0), ("000040", 400.0), ("000050", 90.0), ("000060", 80.0))]


class Same(unittest.TestCase):
    def setUp(self):
        w.CACHE.data.clear()
        for name, val in (("_naver_all", lambda: Q), ("_industry_map", lambda: {"x": "1"}),
                          ("_data_file", FILES())):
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
        site = [ur.entry(i, r, FULL) for i, r in enumerate(ur.candidates(Q, FIN["codes"], FULL, 500))]
        api = self.screen(cap_max=500, roe_min=5, exclude="admin")
        self.assertEqual([(x["코드"], x["POR"], x["PBR"], x["영업ROE(%)"], x["종합점수"], x["신호"]) for x in site],
                         [(x["code"], x["por"], x["pbr"], x["roe"], x["score"], x["flags"]) for x in api["results"]])
        self.assertEqual(api["fiscal"], "최근 1년(2026년 9월까지)")
        self.assertEqual(api["total"], 3)

    def test_edge_of_roe_is_the_same(self):
        """영업ROE 4.96%는 화면에 5.0%로 적힌다. 순위와 조건 검색이 똑같이 넣어야 점수가 같다."""
        fin = {"label": "", "codes": {**FIN["codes"], "000010": rec(992, 20000)}}
        w.CACHE.data.clear()
        with mock.patch.object(w, "_data_file", FILES(fin)):
            api = self.screen(cap_max=500, roe_min=5, exclude="admin")
        site = [ur.entry(i, r, FULL) for i, r in enumerate(ur.candidates(Q, fin["codes"], FULL, 500))]
        self.assertIn("000010", [x["코드"] for x in site])
        self.assertEqual([(x["코드"], x["종합점수"]) for x in site], [(x["code"], x["score"]) for x in api["results"]])
        self.assertEqual({x["코드"]: x["지표순위"]["영업ROE(%)"] for x in site}["000010"], 3)

    def test_excludes(self):
        codes = lambda **q: sorted(x["code"] for x in self.screen(roe_min=5, **q)["results"])
        self.assertEqual(codes(), ["000010", "000020", "000030", "000040", "000060"])
        self.assertEqual(codes(exclude="qloss,admin"), ["000010", "000040"])
        self.assertEqual(codes(exclude="cb,admin,debt"), ["000010"])
        self.assertEqual(codes(exclude="line,admin"), ["000010", "000020", "000040"])

    def test_cb_condition(self):
        """000030과 000060은 아직 확인하지 못한 회사: 뺄 때는 남기고, 고를 때는 넣지 않고, 몇 곳인지 알린다."""
        def ask(**q):
            d = self.screen(roe_min=5, **q)
            return sorted(x["code"] for x in d["results"]), d["cb_unknown"]
        self.assertEqual(ask(), (["000010", "000020", "000030", "000040", "000060"], 0))
        self.assertEqual(ask(cb="low"), (["000010", "000030", "000040", "000060"], 2))
        self.assertEqual(ask(exclude="cb"), ask(cb="low"))  # 예전 주소
        self.assertEqual(ask(cb="has"), (["000020", "000040"], 2))
        self.assertEqual(ask(cb="high"), (["000020"], 2))
        self.assertEqual(ask(cb="high", exclude="admin"), (["000020"], 0))
        self.assertEqual(ask(cb="딴것"), ask())
        cb = {x["code"]: x["cb"] for x in self.screen(roe_min=5)["results"]}
        self.assertEqual(cb["000020"], {"n": 2, "wait": 0, "up": 50.0, "held": 20.0, "d": "2026-12-27"})
        self.assertEqual((cb["000040"]["up"], cb["000010"]["n"], cb["000030"]), (3.2, 0, None))

    def test_no_condition_same_as_before(self):
        """CB 조건을 건드리지 않으면 회사와 순서, 점수가 CB 자료가 있든 없든 같다."""
        a = self.screen(roe_min=5, exclude="admin")
        w.CACHE.data.clear()
        with mock.patch.object(w, "_data_file", FILES(cb={})):
            b = self.screen(roe_min=5, exclude="admin")
        self.assertEqual([(x["code"], x["score"]) for x in a["results"]], [(x["code"], x["score"]) for x in b["results"]])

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
        with mock.patch.object(w, "_naver_all", lambda: q), mock.patch.object(w, "_data_file", FILES(fin, st, fu.load(fu.CB_PATH))):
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


class Peers(unittest.TestCase):
    """동종 비교: 첫 화면 지표와 같은 숫자(최근 1년 실적 ÷ 지금 시가총액)를 쓰고, 업종이 다른 회사와 견주지 않는다."""
    CAPS = dict(zip("ABCDEFGHIJKL", (281, 300, 250, 900, 5000, 270, 280, 290, 39833, 7864, 6810, 260)))
    KSIC = dict(zip("ABCDEFGHIJKL", ("467", "467", "46712", "467", "467", "467", "467", "469", "58221", "58221", "582", "467")))

    def setUp(self):
        w.CACHE.data.clear()
        code = lambda k: "0000%s0" % k
        fin = {}
        for i, k in enumerate(self.CAPS):
            f = rec(1000 + i, 10000, ni=500)
            f["c"], f["p"] = {"op": 5, "sales": 120}, {"op": 4, "sales": 100}
            fin[code(k)] = f
        fin["0000A0"].update(op=8394, ni=15889, eq=95306)
        del fin["0000G0"]  # 실적 자료가 없는 회사
        quotes = [{"code": code(k), "name": "회사" + k if k != "L" else "엘홀딩스", "market": "KOSDAQ", "price": 2000.0, "chg": 0.0, "cap": float(c),
                   "halt": k == "F", "day": "2026-12-24"} for k, c in self.CAPS.items()]
        self.naver = [("0000I0", "회사I"), ("0000J0", "회사J"), ("0000K0", "회사K")]
        for obj, name, val in ((w, "_naver_all", lambda: quotes), (w, "_industry_map", lambda: {code(k): v for k, v in self.KSIC.items()}),
                               (w, "_data_file", lambda p: {"codes": fin}), (w.ca, "_find", lambda c: ("회사", "corp" + c, c)),
                               (w.ca, "_naver_peers", lambda s: self.naver)):
            p = mock.patch.object(obj, name, val)
            p.start()
            self.addCleanup(p.stop)

    def test_other_industry_replaced_by_same_industry_near_cap(self):
        out = w._peers("0000A0")
        self.assertTrue(out["pick"]["size"])
        self.assertEqual([r["name"] for r in out["pick"]["kept"]], ["회사B", "회사C", "회사D", "회사E"])  # 거래정지·지주사·실적 없음·다른 세분류 제외
        self.assertEqual([r["name"] for r in out["pick"]["dropped"]], ["회사I", "회사J", "회사K"])
        self.assertIsNone(out["result"]["눈여겨볼 점"])

    def test_same_numbers_as_summary(self):
        r = w._peers("0000A0")["result"]
        got = {k: v["이 회사"] for k, v in r["지표별 비교"].items()}
        self.assertEqual((got["PER(배)"], got["POR(배)"], got["PBR(배)"]), (1.77, 3.35, 0.29))
        self.assertEqual(got["매출 증가율(%)"], 20.0)
        self.assertEqual(got["ROE(%)"], 16.67)
        self.assertIn("최근 1년(2026년 9월까지)", r["기준"])
        self.assertIn("1~9월", r["계산식"]["매출 증가율(%)"])

    def test_naver_list_kept_when_industry_matches(self):
        self.naver = [("0000B0", "회사B"), ("0000D0", "회사D"), ("0000E0", "회사E"), ("0000I0", "회사I")]
        out = w._peers("0000A0")
        self.assertFalse(out["pick"]["size"])
        self.assertEqual([r["code"] for r in out["pick"]["kept"]], ["0000B0", "0000D0", "0000E0"])

    def test_falls_back_to_reports_without_ttm(self):
        w._naver_all()  # 준비
        self.naver = [("0000B0", "회사B"), ("0000C0", "회사C"), ("0000D0", "회사D")]
        with mock.patch.object(w.ca, "compare_peers", lambda c, p: {"기준": "2025년 사업보고서", "peers": p}):
            self.assertEqual(w._peers("0000G0")["result"]["기준"], "2025년 사업보고서")


class Quote(unittest.TestCase):
    """CB 이론가가 따라가는 지금 주가"""

    def ask(self, **naver):
        with mock.patch.object(w.ks, "get_price", lambda code: naver, create=True):
            return w._quote("016670")

    def test_open(self):
        self.assertEqual(self.ask(closePrice="2,760", fluctuationsRatio="0.18", marketStatus="OPEN", localTradedAt="2026-12-28T14:32:05+09:00"),
                         {"price": 2760.0, "chg": 0.18, "traded_at": "2026-12-28T14:32:05+09:00", "open": True})

    def test_closed(self):
        self.assertFalse(self.ask(closePrice="2,755", fluctuationsRatio="0.00", marketStatus="CLOSE", localTradedAt="2026-12-24T20:20:25+09:00")["open"])

    def test_no_price(self):
        for bad in ({"error": "없음"}, {"closePrice": None}, {"closePrice": "0"}):
            with self.assertRaises(w.NoData):
                self.ask(**bad)


if __name__ == "__main__":
    unittest.main()
