"""서버 계산·오류 처리 테스트. 인터넷과 인증키 없이 가짜 자료로 돈다.
실행: python -m unittest discover -s tests -v
"""
import datetime as D
import json
import os
import sys
import types
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("DART_API_KEY", "test")
try:
    import mcp.server.fastmcp  # noqa: F401
except ImportError:  # mcp가 없는 곳에서도 돌도록 껍데기로 대신함
    class FastMCP:
        def __init__(self, *a, **k):
            pass

        def tool(self, *a, **k):
            return lambda f: f
    for n in ("mcp", "mcp.server", "mcp.server.fastmcp"):
        sys.modules[n] = types.ModuleType(n)
    sys.modules["mcp.server.fastmcp"].FastMCP = FastMCP

import company_server as ca  # noqa: E402
import servser as ks  # noqa: E402

CORPS = [("삼성공조", "1", "006660"), ("삼성전자", "2", "005930"), ("디모아", "3", "016670"), ("한글과컴퓨터", "4", "030520")]
SERVERS = (ca, ks)


def reply(status, **k):
    return lambda *a, **kw: json.dumps({"status": status, "message": "m", **k}).encode()


class Base(unittest.TestCase):
    def setUp(self):
        for m in SERVERS:
            p = mock.patch.object(m, "_CORPS", CORPS)
            p.start()
            self.addCleanup(p.stop)

    def http(self, fn):
        for m in SERVERS:
            p = mock.patch.object(m, "_http", fn)
            p.start()
            self.addCleanup(p.stop)


class DartErrors(Base):
    def test_limit_is_error_not_empty(self):
        self.http(reply("020"))
        for call in (lambda: ca.get_cb_status("디모아"), lambda: ca.get_rights_issue_timeline("디모아"),
                     lambda: ca.calc_dilution("디모아"), lambda: ks.get_disclosures("디모아"),
                     lambda: ks.get_financials("디모아")):
            with self.assertRaisesRegex(RuntimeError, "한도"):
                call()

    def test_no_data_is_still_empty(self):
        self.http(reply("013"))
        self.assertIn("info", ca.get_cb_status("디모아"))
        self.assertIn("info", ks.get_disclosures("디모아")[0])
        with mock.patch.object(ks.time, "sleep"):
            self.assertIn("info", ks.get_capital_events("디모아"))

    def test_capital_events_reports_failure(self):
        self.http(reply("020"))
        out = ks.get_capital_events("디모아")
        self.assertNotIn("info", out)
        self.assertEqual(len(out["조회에 실패한 항목(없다는 뜻이 아님)"]), len(ks._EVENTS))

    def test_document_errors(self):
        self.http(lambda *a, **k: b"<result><status>014</status><message>x</message></result>")
        self.assertEqual(ca._doc_text("1"), "")
        self.http(lambda *a, **k: b"<result><status>020</status><message>x</message></result>")
        with self.assertRaises(ca.DartError):
            ca._safe_doc("1")

        def boom(*a, **k):
            raise TimeoutError()
        self.http(boom)
        with self.assertRaisesRegex(RuntimeError, "확정할 수 없"):
            ca._safe_doc("1")


class FindCompany(Base):
    def test_find(self):
        for m in SERVERS:
            self.assertEqual(m._find("삼성전자")[2], "005930")
            self.assertEqual(m._find("005930")[0], "삼성전자")
            self.assertEqual(m._find("(주) 디모아")[0], "디모아")
            self.assertEqual(m._find("한글과")[0], "한글과컴퓨터")
            self.assertEqual(m._find(""), (None, None, None))
            self.assertEqual(m._find("없는회사"), (None, None, None))
            with self.assertRaisesRegex(ValueError, "삼성전자.*005930"):
                m._find("삼성")


def bs(name, amount, aid="x"):
    return {"sj_div": "BS", "account_nm": name, "account_id": aid, "thstrm_amount": str(amount)}


class NetDebt(unittest.TestCase):
    def total(self, rows):
        return sum(v for _, v in ca.pick_net_debt(rows)[0])

    def test_same_name_in_both_sections(self):
        rows = [bs("유동부채", 170), bs("단기차입금", 100), bs("리스부채", 20), bs("전환사채", 50),
                bs("비유동부채", 230), bs("리스부채", 80), bs("전환사채", 150), bs("부채총계", 400)]
        debt = dict(ca.pick_net_debt(rows)[0])
        self.assertEqual(sum(debt.values()), 400)
        self.assertEqual((debt["리스부채(유동)"], debt["리스부채(비유동)"]), (20, 80))

    def test_duplicates_and_subtotals_not_double_counted(self):
        self.assertEqual(self.total([bs("유동부채", 1), bs("단기차입금", 100), bs("단기차입금", 100)]), 100)
        self.assertEqual(self.total([bs("유동부채", 1), bs("차입금및사채", 100), bs("단기차입금", 60), bs("사채", 40)]), 100)
        self.assertEqual(self.total([bs("리스부채", 20), bs("리스부채", 80)]), 100)  # 구역 제목이 없는 표


class Ltm(unittest.TestCase):
    def run_at(self, day, have):
        class FakeDate(D.date):
            @classmethod
            def today(cls):
                return cls(*day)

        def prof(name, corp, y, q, order):
            if (y, q) not in have:
                return {"error": "x"}
            v = have[(y, q)]
            return {"기준": "연결", "기간별": [{"금액(억원)": {"EBITDA": x, "영업이익": x, "감가상각비": 0}} for x in v]}
        with mock.patch.object(ca, "date", FakeDate), mock.patch.object(ca, "_profitability", prof):
            return ca._ltm_ebitda("n", "c", None)

    HAVE = {(2026, 3): (90, 60), (2025, 4): (100, 80), (2024, 4): (80, 70)}

    def test_january_uses_last_year_q3(self):
        for day in ((2026, 12, 23), (2027, 1, 5)):
            r = self.run_at(day, self.HAVE)
            self.assertEqual((r["EBITDA"], r["bs"]), (130, (2026, 3)))

    def test_annual_preferred_once_filed(self):
        r = self.run_at((2027, 4, 5), {**self.HAVE, (2026, 4): (140, 100)})
        self.assertEqual((r["EBITDA"], r["bs"]), (140, (2026, 4)))


class ListingRule(Base):
    def test_lines_by_date(self):
        self.assertEqual(ks.cap_line("코스닥", D.date(2027, 12, 31)), 200)
        self.assertEqual(ks.cap_line("코스피", D.date(2028, 1, 1)), 500)
        self.assertIsNone(ks.cap_line("코넥스", D.date(2027, 1, 1)))

    def test_profit(self):
        self.assertTrue(ks.profit_test("코스피", 30, 1))
        self.assertFalse(ks.profit_test("코스피", 29.9, 99))
        self.assertTrue(ks.profit_test("코스닥", None, 10))
        self.assertIsNone(ks.profit_test("코스닥", 12, 5))
        self.assertIsNone(ks.profit_test("코스닥", None, None))

    def run_tool(self, day, cap, profit):
        def dart(path, **k):
            if path == "company.json":
                return {"corp_cls": "K"}
            return {"list": [{"fs_div": "OFS", "account_nm": "법인세차감전 순이익", "thstrm_amount": str(int(profit * 1e8))}]}
        with mock.patch.object(ks, "_dart", dart), mock.patch.object(ks, "_market_cap", lambda s: (1500, cap)), \
                mock.patch.object(ks, "_today_kst", lambda: day):
            return ks.check_listing_risk("디모아")["판정"]

    def test_tool(self):
        new, old = D.date(2027, 1, 4), D.date(2026, 12, 23)
        self.assertIn("제외 대상", self.run_tool(new, 150, 12))
        self.assertIn("모두 미달", self.run_tool(new, 150, -5))
        self.assertTrue(self.run_tool(old, 150, 12).startswith("기준 미달"))
        self.assertEqual(self.run_tool(new, 500, -5), "기준 충족")


class Anomalies(Base):
    """이익 조작 가능성 모형(M-score)은 뺐다. 결과와 도구 설명 어디에도 나오지 않고, 나머지 점검 12개는 그대로다."""
    def test_model_left_out(self):
        base = {"매출액": 100e8, "매출원가": 60e8, "매출총이익": 40e8, "판관비": 10e8, "영업이익": 30e8, "당기순이익": 20e8, "영업현금흐름": 1e8, "매출채권": 10e8,
                "재고자산": 5e8, "자산총계": 100e8, "부채총계": 40e8, "자본총계": 60e8, "자본금": 10e8, "_현금": 1e8, "_차입금": 1e8}
        years = {2024: base, 2025: {**base, "매출채권": 60e8}}
        with mock.patch.object(ca, "_full_fs", lambda *a: ([1], "연결")), mock.patch.object(ca, "annual_values", lambda r: {}), \
                mock.patch.object(ca, "merge_years", lambda r: (years, [])):
            out = ca.check_financial_anomalies("디모아")
        self.assertEqual(len(out["점검 결과"]), 12)
        self.assertIn("매출채권 증가 vs 매출 증가", out["한줄 요약"])
        self.assertNotRegex(json.dumps(out, ensure_ascii=False) + ca.check_financial_anomalies.__doc__ + ca.__doc__, "(?i)m-score|M점수|beneish|이익 조작")

    def test_annual_values(self):
        row = lambda acc, name, v: {"sj_div": "BS", "account_id": acc, "account_nm": name, "thstrm_amount": str(v), "frmtrm_amount": str(v), "bfefrmtrm_amount": str(v)}
        out = ca.annual_values([row("ifrs-full_Inventories", "재고자산", 500), row("ifrs-full_IssuedCapital", "자본금", 100)])
        self.assertEqual([(v["재고자산"], v["자본금"]) for v in out], [(500, 100)] * 3)


if __name__ == "__main__":
    unittest.main()
