"""최근 1년 실적 계산과 신호 시험: python -m unittest tests.test_fundamentals -v"""
import os
import sys
import unittest
from datetime import date

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import fundamentals as fu


def row(acc, fs="CFS", now=None, add=None, prev=None, padd=None, dt="2026.01.01 ~ 2026.09.30"):
    s = lambda v: None if v is None else f"{v:,}"
    return {"corp_code": "1", "account_nm": acc, "fs_div": fs, "thstrm_dt": dt, "thstrm_amount": s(now),
            "thstrm_add_amount": s(add), "frmtrm_amount": s(prev), "frmtrm_add_amount": s(padd)}


E8 = 100_000_000
# 영업이익과 자본은 우원개발의 실제 공시(연간은 억 원 단위로 반올림), 나머지는 시험용 숫자
ANN = [row("영업이익", now=67_190_000_000, prev=20_000_000_000, dt="2025.01.01 ~ 2025.12.31"),
       row("자본총계", now=156_744_707_848, dt="2025.12.31 현재"), row("부채총계", now=90 * E8, dt="2025.12.31 현재"),
       row("당기순이익", now=100 * E8, prev=50 * E8), row("매출액", now=3500 * E8, prev=3000 * E8)]
Q3 = [row("영업이익", now=-431_882_830, add=5_169_055_998, prev=26_630_975_663, padd=39_763_289_185),
      row("자본총계", now=158_792_754_254, dt="2026.09.30 현재"), row("부채총계", now=80 * E8, dt="2026.09.30 현재"),
      row("당기순이익(손실)", now=-1 * E8, add=30 * E8, prev=9 * E8, padd=80 * E8),
      row("매출액", now=659 * E8, add=1941 * E8, prev=938 * E8, padd=2833 * E8)]


def at(rows, dt):
    return [dict(r, thstrm_dt=dt) for r in rows]


def one(rows, q):
    return fu.parse(rows, q)["1"]


class Combine(unittest.TestCase):
    def test_ttm(self):
        r = fu.combine({(2025, 4): one(ANN, 4), (2026, 3): one(Q3, 3), (2026, 1): one(at(Q3, "2026.03.31 현재"), 1)})
        self.assertEqual((r["y"], r["q"], r["fs"], r["end"]), (2025, 3, "연결", "2026-09-30"))
        self.assertEqual(r["op"], round((67_190_000_000 - 39_763_289_185 + 5_169_055_998) / 1e6))
        self.assertEqual(round(r["op"] / 100, 1), 326.0)  # 671.9 - 397.6 + 51.7억
        self.assertEqual(r["ni"], 5000)      # 100 - 80 + 30억
        self.assertEqual(r["eq"], 158_793)
        self.assertEqual(r["lq"]["op"], -432)
        self.assertEqual(fu.label(r), "최근 1년(2026년 9월까지)")
        self.assertEqual(fu.flags(r), ["최근 분기 적자", "영업이익 감소"])

    def test_no_quarter_uses_annual(self):
        r = fu.combine({(2025, 4): one(ANN, 4)})
        self.assertEqual((r["q"], r["op"], r["eq"]), (0, 67_190, 156_745))
        self.assertEqual(fu.label(r), "2025년 사업보고서")
        self.assertEqual(fu.flags(r), [])

    def test_new_annual_replaces_quarter(self):
        """새 사업보고서가 나오면 분기를 더하지 않고, 마지막 석 달은 1년 - 9개월로 구한다."""
        r = fu.combine({(2026, 4): one(at(ANN, "2026.12.31 현재"), 4), (2025, 4): one(ANN, 4), (2026, 3): one(Q3, 3)})
        self.assertEqual((r["y"], r["q"]), (2026, 0))
        self.assertEqual(r["lq"]["op"], round((67_190_000_000 - 5_169_055_998) / 1e6))

    def test_missing_cumulative_falls_back(self):
        bad = [row("영업이익", now=1 * E8), row("자본총계", now=9 * E8)]
        self.assertEqual(fu.combine({(2025, 4): one(ANN, 4), (2026, 3): one(bad, 3)})["q"], 0)

    def test_first_quarter_without_cumulative_column(self):
        q1 = [row("영업이익", now=2 * E8, prev=1 * E8), row("자본총계", now=1500 * E8)]
        r = fu.combine({(2025, 4): one(ANN, 4), (2026, 1): one(at(q1, "2026.03.31 현재"), 1)})
        self.assertEqual((r["q"], r["op"]), (1, 67_290))

    def test_never_mixes_consolidated_and_separate(self):
        sep = [dict(x, fs_div="OFS") for x in Q3]
        self.assertEqual(fu.combine({(2025, 4): one(ANN, 4), (2026, 3): one(sep, 3)})["q"], 0)
        both = ANN + [dict(x, fs_div="OFS") for x in ANN]
        r = fu.combine({(2025, 4): one(both, 4), (2026, 3): one(sep, 3)})
        self.assertEqual((r["fs"], r["q"]), ("별도", 3))

    def test_march_year_end(self):
        """3월 결산: 2026년 사업보고서(2026년 3월 마감)에 같은 번호의 2026년 반기(9월 마감)를 잇는다."""
        old, new = one(at(ANN, "2025.03.31 현재"), 4), one(at(ANN, "2026.03.31 현재"), 4)
        half25, half26 = one(at(Q3, "2025.09.30 현재"), 2), one(at(Q3, "2026.09.30 현재"), 2)
        r = fu.combine({(2025, 4): old, (2026, 4): new, (2025, 2): half25, (2026, 2): half26})
        self.assertEqual((r["y"], r["q"], fu.span(r), fu.label(r)), (2026, 2, "4~9월", "최근 1년(2026년 9월까지)"))
        # 사업보고서보다 한 해 넘게 뒤의 분기는 잇지 않는다
        self.assertEqual(fu.combine({(2025, 4): old, (2026, 2): half26})["q"], 0)

    def test_shown_parts_add_up(self):
        r = fu.combine({(2025, 4): one(ANN, 4), (2026, 3): one(Q3, 3)})
        for k in fu.FLOWS:
            self.assertEqual(r[k], r["a"][k] - r["p"][k] + r["c"][k])

    def test_no_annual(self):
        self.assertIsNone(fu.combine({(2026, 3): one(Q3, 3)}))


class Gather(unittest.TestCase):
    """꼭 필요한 보고서만 읽는지."""

    def run_on(self, day, have, year_end="12-31"):
        calls = []

        def fetch(ids, y, q):
            calls.append((y, q, sorted(ids)))
            return {c: {"연결": {"end": f"{y}-{year_end}"}} for c in ids if (y, q) in have[c]}
        return {c: sorted(v) for c, v in fu.gather(sorted(have), day, fetch).items()}, calls

    def test_december(self):
        by, calls = self.run_on(date(2026, 12, 27), {
            "a": {(2025, 4), (2026, 3), (2026, 2), (2025, 3)}, "b": {(2025, 4), (2026, 1)}, "c": {(2025, 4), (2025, 3)}, "d": set()})
        self.assertEqual(by, {"a": [(2025, 4), (2026, 3)], "b": [(2025, 4), (2026, 1)], "c": [(2025, 3), (2025, 4)]})
        self.assertEqual(calls, [(2025, 4, ["a", "b", "c", "d"]), (2026, 4, ["d"]), (2024, 4, ["d"]),
                                 (2026, 3, ["a", "b", "c"]), (2026, 2, ["b", "c"]), (2026, 1, ["b", "c"]), (2025, 3, ["c"])])

    def test_march(self):
        """3월: 새 사업보고서를 낸 회사와 아직 안 낸 회사가 섞여 있다."""
        by, _ = self.run_on(date(2027, 3, 20), {
            "new": {(2026, 4), (2026, 3), (2025, 4)}, "old": {(2025, 4), (2026, 3)}})
        self.assertEqual(by, {"new": [(2026, 3), (2026, 4)], "old": [(2025, 4), (2026, 3)]})

    def test_other_year_end(self):
        by, _ = self.run_on(date(2026, 12, 27), {"m": {(2026, 4), (2025, 4), (2026, 2), (2025, 3)}}, "03-31")
        self.assertEqual(by, {"m": [(2025, 3), (2025, 4), (2026, 2), (2026, 4)]})


class Collect(unittest.TestCase):
    """평소에는 보고서를 낸 회사만 다시 읽고 나머지는 그대로 둔다."""

    def test_only_filers(self):
        import tempfile
        from unittest import mock
        import industry
        r = fu.combine({(2025, 4): one(ANN, 4)})
        corps = {f"{i:06d}": str(i) for i in range(1600)}
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "fin.json")
            codes = {c: r for c in corps}
            codes["000007"] = dict(r, end="2020-12-31")
            fu.save(path, {"checked": fu.datetime.now(fu.KST).date().isoformat(), "codes": codes})
            seen = []

            def gather(ids, today, fetch):
                seen.append(ids)
                return {"5": {(2025, 4): one(ANN, 4), (2026, 3): one(Q3, 3)}}
            with mock.patch.object(fu, "PATH", path), mock.patch.object(industry, "_corps", lambda k: corps), \
                    mock.patch.object(fu, "filers", lambda a, b: {"5", "99999"}), mock.patch.object(fu, "gather", gather), \
                    mock.patch.dict(os.environ, {"DART_API_KEY": "x"}), mock.patch("builtins.print"):
                fu.collect()
            out = fu.load(path)
        self.assertEqual(seen, [["5"]])
        self.assertEqual(out["codes"]["000005"]["q"], 3)
        self.assertEqual(out["codes"]["000006"], r)
        self.assertNotIn("000007", out["codes"])  # 오래된 보고서뿐인 회사


class Flags(unittest.TestCase):
    def setUp(self):
        self.r = fu.combine({(2025, 4): one(ANN, 4)})
        self.st = {"warn": {"111110": {"d": "2026-12-21", "why": "cap"}, "222220": {"d": "2026-12-21", "why": "price"}},
                   "admin": {"333330": {}}, "cb": {"111110": {"x": 1.21, "d": ""}, "222220": {"x": 1.03, "d": ""}}}

    def test_cap_notice_hidden_when_recovered(self):
        self.assertEqual(fu.flags(self.r, 190, "KOSDAQ", self.st, "111110"), ["관리종목 지정 우려", "CB 물량 21%"])
        self.assertEqual(fu.flags(self.r, 230, "KOSDAQ", self.st, "111110"), ["CB 물량 21%"])
        self.assertEqual(fu.flags(self.r, 900, "KOSDAQ", self.st, "222220"), ["관리종목 지정 우려"])

    def test_cb_line(self):
        cb = lambda **r: {"cb": {"1": {"d": "", **r}}}
        self.assertEqual([fu.cb_much(cb(x=x), "1") for x in (1.094, 1.0994, 1.1, 1.5)], [False, False, True, True])
        self.assertEqual(fu.cb_info(cb(x=1.1897, n=1, h=0.1278), "1"), {"n": 1, "wait": 0, "up": 19.0, "held": 12.8, "d": ""})
        self.assertIsNone(fu.cb_info(cb(x=1.0), "2"))
        self.assertIsNone(fu.cb_info(None, "2"))

    def test_below_line_without_notice(self):
        self.assertEqual(fu.flags(self.r, 299, "KOSPI", self.st, "444440"), ["시총 상장 기준 미달"])
        self.assertEqual(fu.flags(self.r, 300, "KOSPI", self.st, "444440"), [])
        self.assertEqual(fu.flags(self.r, 300, "KOSPI", self.st, "444440", 999), ["주가 1,000원 미만"])

    def test_price_notice_hidden_when_recovered(self):
        self.assertEqual(fu.flags(self.r, 900, "KOSDAQ", self.st, "222220", 1200), [])

    def test_admin(self):
        self.assertEqual(fu.flags(self.r, 900, "KOSDAQ", self.st, "333330"), ["관리종목"])


class Lines(unittest.TestCase):
    def test_same_as_server(self):
        try:
            import servser as ks
        except ImportError:
            self.skipTest("mcp 패키지 없음")
        for d in ("2026-12-28", "2027-06-01", "2028-01-01"):
            for a, b in (("KOSPI", "코스피"), ("KOSDAQ", "코스닥")):
                self.assertEqual(fu.cap_line(a, d), ks.cap_line(b, date.fromisoformat(d)))

    def test_end_day(self):
        self.assertEqual(fu.end_day("2026.01.01 ~ 2026.09.30"), "2026-09-30")
        self.assertEqual(fu.end_day("2026.09.30 현재"), "2026-09-30")
        self.assertIsNone(fu.end_day(None))


class Exchange(unittest.TestCase):
    def setUp(self):
        sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "site"))
        import update_rank
        self.u = update_rank

    def test_notice_titles(self):
        k = self.u.warn_kind
        self.assertEqual(k("기타시장안내(관리종목지정우려종목) (시가총액 200억원 미달)"), "cap")
        self.assertEqual(k("기타시장안내(관리종목지정우려종목) (주가 1,000원 미달)"), "price")
        self.assertEqual(k("투자유의안내              (관리종목지정 우려 예고)"), "other")
        self.assertIsNone(k("투자유의안내 (일양약품1우선주 관리종목지정 우려 예고)"))
        self.assertIsNone(k("기타시장안내 (관리종목 지정사유 추가우려)(시가총액 200억원 미달)"))
        self.assertIsNone(k("기업설명회(IR)개최(안내공시)"))

    def test_admin_table(self):
        t = "<tr><th>종목명</th><th>종목코드</th></tr><tr><td class='a'>라메디텍</td><td style='x'>462510</td><td>2026-12-24</td><td>시가총액\n 미달</td></tr>"
        self.assertEqual(self.u.parse_admin(t), {"462510": {"d": "2026-12-24", "why": "시가총액 미달"}})

    def test_candidates(self):
        f = {"op": 5000, "eq": 20000, "ni": 1, "debt": 1}
        base = {"name": "가", "market": "KOSDAQ", "price": 1, "cap": 100, "halt": False, "day": "2026-12-24"}
        rows = [{**base, "code": "000010"}, {**base, "code": "000020", "halt": True}, {**base, "code": "000030"},
                {**base, "code": "000045"}, {**base, "code": "000050", "cap": 600}, {**base, "code": "000060", "name": "나지주"},
                {**base, "code": "000070", "cap": 300}]
        c = self.u.candidates(rows, {r["code"]: f for r in rows}, {"admin": {"000030": {}}}, 500)
        self.assertEqual([r["code"] for r in c], ["000010", "000070"])
        self.assertAlmostEqual(c[0]["por"], 2.0)
        self.assertEqual(c[0]["roe"], 25)


if __name__ == "__main__":
    unittest.main()
