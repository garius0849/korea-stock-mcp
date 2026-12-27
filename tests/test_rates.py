"""금리 받기 시험. 응답 모양은 2026-12-27에 ECOS에서 실제로 받은 것이다.  python -m unittest tests.test_rates -v"""
import contextlib
import io
import json
import os
import sys
import tempfile
import unittest
from datetime import datetime

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
sys.path.insert(0, os.path.join(ROOT, "site"))
import update_rates as u

RF = {"20261221": "3.528", "20261222": "3.475", "20261223": "3.463", "20261224": "3.456"}
CR = {"20261221": "10.031", "20261222": "9.988", "20261223": "9.978", "20261224": "9.972"}
NOW = datetime(2026, 12, 27, 20, 30)


def resp(item, name, vals):
    return {"StatisticSearch": {"list_total_count": len(vals), "row": [
        {"STAT_CODE": "817Y002", "STAT_NAME": "1.3.2.1. 시장금리(일별)", "ITEM_CODE1": item, "ITEM_NAME1": name,
         "UNIT_NAME": "연%", "TIME": t, "DATA_VALUE": v} for t, v in vals.items()]}}


class Rates(unittest.TestCase):
    def setUp(self):
        self.path = os.path.join(tempfile.mkdtemp(), "rates.json")
        self.urls = []

    def run_(self, rf=RF, cr=CR, old=None, name="회사채(3년, BBB-)", now=NOW):
        if old is not None:
            open(self.path, "w").write(old if isinstance(old, str) else json.dumps(old))

        def fetch(url):
            self.urls.append(url)
            return resp("010200000", "국고채(3년)", rf) if url.endswith("010200000") else resp("010320000", name, cr)
        with contextlib.redirect_stdout(io.StringIO()):
            return u.main("KEY", self.path, now, fetch)

    def saved(self):
        return json.load(open(self.path))

    def test_latest_common_day(self):
        self.assertEqual(self.run_(), {"day": "2026-12-24", "rf": 3.456, "credit": 9.972})
        self.assertEqual(self.saved()["credit"], 9.972)
        self.assertTrue(all("/817Y002/D/20261127/20261227/" in x for x in self.urls))
        self.assertEqual(self.run_(rf={**RF, "20261228": "3.5"}, now=datetime(2026, 12, 28, 20))["day"], "2026-12-24")  # 한쪽만 먼저 나온 날은 쓰지 않는다

    def test_empty_value_skipped(self):
        self.assertEqual(self.run_(cr={**CR, "20261224": None})["day"], "2026-12-23")

    def test_bad_values_keep_file(self):
        old = {"day": "2026-12-23", "rf": 3.463, "credit": 9.978}
        for bad in ({"cr": {"20261224": "99.72"}}, {"cr": {"20261224": "3.1"}}, {"cr": {"20261224": "14.2"}}, {"rf": {"20261224": "0"}},
                    {"name": "회사채(3년, AA-)"}, {"rf": {}}, {"rf": {"20261211": "3.5"}, "cr": {"20261211": "10"}}):
            with self.subTest(bad), self.assertRaises(u.RateError):
                self.run_(old=old, **bad)
            self.assertEqual(self.saved(), old)

    def test_old_gap_and_broken_file(self):
        self.assertEqual(self.run_(old={"day": "2026-08-01", "rf": 3.4, "credit": 5.9})["credit"], 9.972)  # 오래 못 받았으면 큰 변화도 받아들인다
        for broken in ("{", "[]", '{"day": "x"}'):
            self.assertEqual(self.run_(old=broken)["rf"], 3.456)

    def test_ecos_error(self):
        with self.assertRaisesRegex(u.RateError, "INFO-100"):
            u.rows({"RESULT": {"CODE": "INFO-100", "MESSAGE": "인증키가 유효하지 않습니다."}}, "국고채(3년)")

    def test_committed_file(self):
        r = json.load(open(u.PATH, encoding="utf-8"))
        self.assertTrue(0 < r["rf"] < r["credit"] < 40 and datetime.fromisoformat(r["day"]))


if __name__ == "__main__":
    unittest.main()
