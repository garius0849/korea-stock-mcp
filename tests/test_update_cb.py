"""남은 CB 모으기(site/update_cb.py): 모르는 회사를 '없음'으로 적지 않는지, 한도 안에서 이어 읽는지.
python -m unittest tests.test_update_cb -v"""
import os
import sys
import tempfile
import unittest
from datetime import date
from unittest import mock

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
sys.path[:0] = [ROOT, os.path.join(ROOT, "site")]
import update_cb as uc

ca, fu = uc.ur.company_server(), uc.fu
NOW = date(2026, 12, 28)


def row(shares, outside=None):
    return {"회차": 1, "전환 가능 주식 수": shares, "외부 보유분 전환 가능 주식 수": shares if outside is None else outside}


class One(unittest.TestCase):
    def run_one(self, rows, base=1000):
        with mock.patch.object(ca, "_find", lambda c: ("회사", "corp", c)), mock.patch.object(ca, "_cb_report", lambda c: {"rows": rows, "splits": []}), \
                mock.patch.object(ca, "_issued_shares", lambda c: (base, "3분기")):
            return uc.one(ca, "000010", NOW)

    def test_values(self):
        self.assertEqual(self.run_one([]), {"x": 1.0, "n": 0, "d": "2026-12-28"})
        self.assertEqual(self.run_one([row(190, 62), row(10)]), {"x": 1.2, "n": 2, "u": 0, "h": 0.128, "d": "2026-12-28"})

    def test_not_paid_yet(self):
        """아이오케이이엔엠(078860)의 2026-12-29 실제 숫자: 23회차는 2027-01-14 납입예정이라 세지 않는다"""
        base, first = 6177188, "발행 결정 공시(이후 잔액 공시를 찾지 못함)"
        rows = [{**row(3361064), "납입일": "2025-02-07"}, {**row(1830831), "납입일": "2024-07-10", "잔액 기준": first},
                {**row(5235602), "회차": 23, "납입일": "2027-01-14", "잔액 기준": first}]
        self.assertEqual(self.run_one(rows, base), {"x": 1.8405, "n": 2, "u": 1, "p": "2027-01-22", "d": "2026-12-28"})
        self.assertEqual(self.run_one(rows[2:], base), {"x": 1.0, "n": 0, "u": 1, "p": "2027-01-22", "d": "2026-12-28"})

    def test_when_it_counts(self):
        first = "발행 결정 공시(이후 잔액 공시를 찾지 못함)"
        r = lambda src=first: {"납입일": "2027-01-14", "잔액 기준": src}
        for day, src, want in ((date(2026, 12, 29), first, "납입예정"), (date(2027, 1, 14), first, "납입예정"), (date(2027, 1, 15), first, "납입 확인 전"),
                               (date(2027, 1, 21), first, "납입 확인 전"), (date(2027, 1, 22), first, None), (date(2027, 1, 16), "20270115 전환가액 조정 공시", None)):
            self.assertEqual(ca.pay_wait(r(src), day), want, day)
        self.assertIsNone(ca.pay_wait({"납입일": None}, NOW))

    def test_same_as_review(self):
        """종목 리뷰가 쓰는 calc_dilution과 같은 배수"""
        rows = [row(190, 62), row(10), {**row(500), "회차": 2, "납입일": "2099-01-01"}]
        with mock.patch.object(ca, "_find", lambda c: ("회사", "corp", c)), mock.patch.object(ca, "_cb_report", lambda c: {"rows": rows, "splits": []}), \
                mock.patch.object(ca, "_issued_shares", lambda c: (1000, "3분기")):
            self.assertEqual(ca.calc_dilution("000010")["현재 대비 배수"], round(uc.one(ca, "000010", NOW)["x"], 2))

    def test_unknown_is_not_zero(self):
        self.assertRaises(uc.Unknown, self.run_one, [row(None)])
        self.assertRaises(uc.Unknown, self.run_one, [row(10)], None)
        self.assertRaises(uc.Unknown, self.run_one, [{**row(10), "주의": "병합 공시를 못 읽음"}])


class Order(unittest.TestCase):
    def test_order(self):
        codes = {"A": {"x": 1.0, "n": 0, "d": "2026-12-01"}, "B": {"x": 1.2, "n": 1, "d": "2026-12-01"}, "C": {"x": 1.2, "n": 1, "d": "2026-12-20"},
                 "D": {"x": 1.0, "d": "2026-12-27"}, "E": {"x": 1.0, "n": 0, "d": "2026-12-27", "s": "2026-12-28"}, "G": {"x": 1.0, "n": 0, "d": "2026-10-01"},
                 "H": {"x": 1.0, "n": 0, "u": 1, "p": "2026-12-28", "d": "2026-12-27"}, "I": {"x": 1.0, "n": 0, "u": 1, "p": "2026-12-29", "d": "2026-12-27"},
                 "J": {"x": 1.2, "n": 1, "d": "2026-12-27"}}  # H는 다시 볼 날이 됐고, J는 납입 여부를 모르는 예전 기록
        for c in "BC":
            codes[c]["u"] = 0
        self.assertEqual(uc.order(list("ABCDEFGHIJ"), codes, NOW), ["E", "H", "D", "J", "F", "G", "B"])

    def test_eligible(self):
        f = lambda op, eq: {"op": op, "eq": eq}
        self.assertEqual(uc.eligible({"000010": f(1, 100), "000020": f(9, 100), "000030": f(-1, 100), "000045": f(9, 100), "000050": f(9, -5), "000060": f(None, 5)}),
                         ["000020", "000010"])

    def test_titles(self):
        for t in ("주요사항보고서(전환사채권발행결정)", "[기재정정]주요사항보고서(전환사채권발행결정)", "전환가액의조정 (제6회차)", "전환청구권행사 (제3회차)",
                  "전환가액ㆍ신주인수권행사가액ㆍ교환가액의조정(안내공시)", "주요사항보고서(자기전환사채매도결정)", "전환사채(해외전환사채포함)발행후만기전사채취득"):
            self.assertTrue(uc.about_cb(ca, t), t)
        for t in ("단일판매ㆍ공급계약체결", "주요사항보고서(신주인수권부사채권발행결정)", "전환청구권행사 철회"):
            self.assertFalse(uc.about_cb(ca, t), t)


class Collect(unittest.TestCase):
    """회사 5곳: 1은 새 공시, 2는 그대로, 3은 처음, 4는 조회 실패, 5는 적자"""

    def go(self, limit=100, fail=None):
        calls = []

        def status(corp):
            calls.append(corp)
            ca._http("https://opendart.fss.or.kr/api/x")
            if corp == "000040":
                raise fail or OSError("키가 든 주소")
            return {"rows": [row(300)] if corp in ("000010", "000030") else [], "splits": []}
        fin = {f"0000{i}0": {"op": 10 if i < 5 else -1, "eq": 100} for i in range(1, 6)}
        old = {"asof": "2026-12-27", "seen": "2026-12-27", "codes": {"000010": {"x": 1.0, "n": 0, "d": "2026-12-27"}, "000020": {"x": 1.0, "n": 0, "d": "2026-12-27"},
                                                                    "000050": {"x": 1.0, "n": 0, "d": "2026-12-27"}}}
        news = [{"stock_code": "000010", "rcept_dt": "20261228", "report_nm": "주요사항보고서(전환사채권발행결정)"},
                {"stock_code": "000020", "rcept_dt": "20261228", "report_nm": "기업설명회(IR)개최"}]
        with tempfile.TemporaryDirectory() as d:
            p, q = os.path.join(d, "cb.json"), os.path.join(d, "fin.json")
            fu.save(p, old), fu.save(q, {"codes": fin})
            with mock.patch.object(fu, "CB_PATH", p), mock.patch.object(fu, "PATH", q), mock.patch.object(ca, "_corps", lambda: []), \
                    mock.patch.object(uc.ur, "today", lambda: NOW), mock.patch.object(uc.ur, "pages", lambda s, **k: news if k["pblntf_ty"] == "B" else []), \
                    mock.patch.object(ca, "_find", lambda c: ("회사", c, c)), mock.patch.object(ca, "_cb_report", status), mock.patch.object(ca, "_http", lambda u: b""), \
                    mock.patch.object(ca, "_issued_shares", lambda c: (1000, "")), mock.patch.object(uc.time, "sleep"), mock.patch("builtins.print") as pr:
                uc.collect(limit)
            return fu.load(p), calls, " ".join(str(c.args) for c in pr.call_args_list)

    def test_run(self):
        d, calls, said = self.go()
        self.assertEqual(d["codes"], {"000010": {"x": 1.3, "n": 1, "u": 0, "d": "2026-12-28"}, "000020": {"x": 1.0, "n": 0, "d": "2026-12-27"},
                                      "000030": {"x": 1.3, "n": 1, "u": 0, "d": "2026-12-28"}})  # 000040은 기록 없음 = 확인 안 됨
        self.assertEqual((d["seen"], calls.count("000040")), ("2026-12-28", 2))  # 잠깐 끊긴 것일 수 있어 한 번 더
        self.assertNotIn("키가", said)

    def test_limit_keeps_the_mark(self):
        d, calls, _ = self.go(limit=0)
        self.assertEqual(calls, [])
        self.assertEqual(d["codes"]["000010"]["s"], "2026-12-28")  # 다음번에 이어서

    def test_quota_stops(self):
        _, calls, said = self.go(fail=ca.DartError("020"))
        self.assertEqual(calls.count("000040"), 1)
        self.assertIn("020", said)


if __name__ == "__main__":
    unittest.main()
