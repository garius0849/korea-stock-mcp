"""CB·BW 공시 읽기 테스트. 실제 DART 공시에서 필요한 표만 옮겨 온 글로 돈다(인터넷·인증키 없음).
실행: python -m unittest discover -s tests -v
"""
import os
import sys
import unittest
from datetime import date
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import test_servers  # noqa: E402,F401  (mcp가 없는 곳에서도 돌게 껍데기를 넣어 준다)
import company_server as ca  # noqa: E402


def krx_adjust(kind, name, tm, before, after, face, day="2026-11-16"):
    return (f"X/전환가액ㆍ신주인수권행사가액ㆍ교환가액의 조정(안내공시) \n | 1. 구분 \n | {kind} \n | 2. 증권의 종류 \n | {name} \n | \n"
            f" - 신주인수권증권의 상장여부 \n | 아니오 \n | 3. 조정에 관한 사항 \n | 회차 \n | 조정전 가액(원) \n | 조정후 가액(원) \n"
            f" | {tm} \n | {before} \n | {after} \n | 4. 전환ㆍ행사ㆍ교환가능 주식수 변동 \n | 회차 \n | 미행사증권의 권면(전자등록)총액(원) \n"
            f" | 조정전 전환ㆍ행사ㆍ교환 가능주식수 (주) \n | 조정후 전환ㆍ행사ㆍ교환 가능주식수 (주) \n | {tm} \n | {face} \n | 369,565 \n | 527,950 \n"
            f" | 5. 조정사유 \n | 시가하락 \n | 7. 조정가액 적용일 \n | {day} \n")


UNICHEM40 = krx_adjust("전환가액의 조정", "제40회 기명식 무이권부 무보증 사모 전환사채", 40, "16,560", "11,592", "6,120,000,000")
# '구분'에는 전환가액이라고 적었지만 실제로는 신주인수권부사채인 공시(유니켐 2026-05-08)
UNICHEM41 = krx_adjust("전환가액의 조정", "제41 무기명식 이권부 무보증 신주인수권부사채", 41, "914", "9,140", "29,088,962,000", "2026-06-16")
KUMHO13_ADJ = krx_adjust("전환가액의 조정", "제13회 무기명식 무보증 사모 전환사채", 13, "5,986", "5,032", "3,000,000,000", "2026-09-21")
# 회차 칸에 52라고 적었지만 제13회인 공시(금호전기 2026-10-15)
KUMHO13_CONV = """금호전기/전환청구권·신주인수권·교환청구권 행사 | 1. 구분
 | 전환사채권의 전환청구권 행사 | 일별 전환청구내역 | (단위 : 원, 주) | 청구일자 | 사채의 명칭 | 청구금액 | 전환가액 | 발행한 주식수(주)
 | 상장일 또는 예정일 | 회차 | 종류 | 2026-09-14 | 52 | 제13회 무기명식 무보증 사모 전환사채 | 600,000,000 | 5,986 | 100,233 | 2026-09-28
 | 2026-10-15 | 52 | 제13회 무기명식 무보증 사모 전환사채 | 500,000,000 | 5,032 | 99,364 | 2026-10-29 | 전환사채 잔액 | (단위 : 원, 주)
 | 회차 | 발행당시 사채의 권면(전자등록)총액 | 신고일 현재 미전환사채 잔액 | 전환가액(원) | 전환가능 주식수(주)
 | 52 | 3,000,000,000 | KRW : South-Korean Won | 1,000,000,000 | KRW : South-Korean Won | 5,032 | 198,728"""
# 전부 전환돼 잔액을 '-'로 적은 공시(비비안 2026-04-24). 그 앞의 조정 공시에는 아직 100억이 남아 있다고 적혀 있다
VIVIEN3_CONV = """비비안/전환청구권·신주인수권·교환청구권 행사 | 일별 전환청구내역 | 회차 | 종류
 | 2026-04-24 | 3 | 무기명식 무이권부 무보증 사모 전환사채 | 10,000,000,000 | 11,057 | 904,404 | 2026-05-11 | 전환사채 잔액 | (단위 : 원, 주)
 | 회차 | 발행당시 사채의 권면(전자등록)총액 | 신고일 현재 미전환사채 잔액 | 전환가액(원) | 전환가능 주식수(주)
 | 3 | 10,000,000,000 | KRW : South-Korean Won | - | KRW : South-Korean Won | - | -"""
VIVIEN3_ADJ = krx_adjust("전환가액의 조정", "제3회차 무기명식 이권부 무보증 사모 전환사채", 3, "500", "11,057", "10,000,000,000", "2026-04-17")
TROBO6_ADJ = """티로보틱스/신주인수권행사가액의조정 신주인수권행사가액의 조정 | 1. 조정에 관한 사항 | 회차 | 상장여부 | 조정전 행사가액 (원) | 조정후 행사가액 (원)
 | 6 | 비상장 | 16,762 | 14,448 | 2. 행사가능주식수 변동 | 회차 | 미행사신주인수권 증권의 권면(전자등록)총액 (통화단위)
 | 조정전 행사가능 주식수(주) | 조정후 행사가능 주식수(주) | 6 | 2,010,000,000 | KRW : South-Korean Won | 119,914 | 139,119
 | 3. 조정사유 | 시가하락 | 5. 조정가액 적용일 | 2026-12-23 | ※관련공시 | 2023-06-21 신주인수권부사채권발행결정(제6회차)"""
TROBO6_BUY = """신주인수권부사채(해외신주인수권부사채 포함) 발행후 만기전 사채 취득 | 신주인수권부사채(해외신주인수권부사채) 취득 | 6 | 회차
 | 1. 만기전 취득 사채에 관한 사항 | 사채의 종류 | 무기명식 이권부 무보증 사모 신주인수권부사채 | 주당 신주인수권행사가액(원) | 16,762
 | 신주인수권 분리여부 | 미해당 | 2. 사채 취득금액 (통화단위) | 103,299,199 | KRW : South-Korean Won
 | - 취득한 사채의 권면(전자등록)총액 (통화단위) | 100,000,000 | KRW : South-Korean Won | - 취득일자 | 2026-09-23
 | 3. 취득후 사채의 권면(전자등록)잔액 (통화단위) | 2,010,000,000 | KRW : South-Korean Won | 4. 만기전 취득사유 및 향후 처리방법 | 말소"""
APACT4_EX = """에이팩트/신주인수권행사 | 일별 행사 내역 | 행사일 | 사채의 종류 | 행사금액 | 신주인수권 행사가액 | 발행주식수(주) | 상장예정일 | 회차 | 종류
 | 2026-11-30 | 4 | 무기명식 무보증 사모 신주인수권부사채 | 1,000,000,000 | 4,776 | 209,380 | 2026-12-18 | 신주인수권증권 잔액 | (단위 : 주)
 | 회차 | 발행당시 신주인수권증권의 권면(전자등록)총액 | 신고일 현재 미행사 신주인수권증권 잔액 | 행사가액(원) | 행사가능 주식수
 | 4 | 23,400,000,000 | KRW : South-Korean Won | 20,758,960,000 | KRW : South-Korean Won | 4,776 | 4,346,515"""

KRX_ADJ, KRX_EX = "전환가액ㆍ신주인수권행사가액ㆍ교환가액의조정(안내공시)", "전환청구권ㆍ신주인수권ㆍ교환청구권행사"


def cb(tm, price, face, **k):
    return {"rcept_no": "20250424000589", "bd_tm": str(tm), "bd_fta": face, "cv_prc": price, "bd_intr_ex": "3", "bd_intr_sf": "9",
            "bd_mtd": "2028년 04월 25일", "cvrqpd_bgd": "2026년 04월 25일", "cvrqpd_edd": "2028년 03월 25일", "pymd": "2025년 04월 25일", **k}


def bw(tm, price, face, div="비분리", **k):
    return {"rcept_no": "20251103000117", "bd_tm": str(tm), "bd_fta": face, "ex_prc": price, "bd_intr_ex": "3.0", "bd_intr_sf": "5.0",
            "bd_knd": "무기명식 이권부 무보증 \n공모 분리형 신주인수권부사채", "bd_mtd": "2028년 11월 10일", "expd_bgd": "2025년 12월 10일",
            "expd_edd": "2028년 10월 10일", "pymd": "2025년 11월 10일", "bdwt_div_atn": div, **k}


class Today(date):
    @classmethod
    def today(cls):
        return cls(2026, 12, 27)


class Titles(unittest.TestCase):
    def test_kinds(self):
        for t, c, w in (("전환가액의조정", "adjust", None), ("전환청구권행사", "convert", None), (KRX_ADJ, "adjust", "adjust"),
                        (KRX_EX, "convert", "exercise"), ("신주인수권행사가액의조정", None, "adjust"), ("신주인수권행사", None, "exercise"),
                        ("[기재정정]신주인수권행사가액의조정", None, "adjust"), ("신주인수권행사 (제6회차)", None, "exercise"),
                        ("교환가액의조정", None, None), ("교환청구권행사", None, None),
                        ("신주인수권부사채(해외신주인수권부사채포함)발행후만기전사채취득", None, "buy"),
                        ("주요사항보고서(신주인수권부사채권발행결정)", None, None),
                        ("투자유의안내 (유니켐 38WR의 신주인수권 행사기간 만료 및 상장폐지 예고)", None, None)):
            self.assertEqual((ca._cb_kind(t), ca._bw_kind(t)), (c, w), t)


class Parse(unittest.TestCase):
    def test_krx_adjust(self):
        self.assertEqual(ca.parse_cb_adjustments(UNICHEM40)[0],
                         {"회차": 40, "조정전 전환가액": 16560, "조정후 전환가액": 11592, "미전환 권면총액": 6120000000, "적용일": "2026-11-16"})
        self.assertEqual(ca.parse_bw_adjustments(UNICHEM40), [])
        self.assertEqual(ca.parse_cb_adjustments(UNICHEM41), [])  # BW 공시를 CB로 읽지 않는다
        self.assertEqual(ca.parse_bw_adjustments(UNICHEM41)[0], {"회차": 41, "조정전": 914, "조정후": 9140, "잔액": 29088962000, "적용일": "2026-06-16"})

    def test_krx_conversion_real_series(self):
        c = ca.parse_cb_conversion(KUMHO13_CONV)
        self.assertEqual([(b["회차"], b["미전환 잔액"], b["전환가액"]) for b in c["잔액"]], [(13, 1000000000, 5032)])
        self.assertEqual({x["회차"] for x in c["청구"]}, {13})

    def test_kosdaq_bw(self):
        self.assertEqual(ca.parse_bw_adjustments(TROBO6_ADJ), [{"회차": 6, "조정전": 16762, "조정후": 14448, "잔액": 2010000000, "적용일": "2026-12-23"}])
        self.assertEqual(ca.parse_bw_exercise(APACT4_EX), [{"회차": 4, "잔액": 20758960000, "행사가": 4776}])
        p = ca.parse_cb_buyback(TROBO6_BUY)
        self.assertEqual((p["회차"], p["취득후 잔액"], p["보고일 전환가액"]), (6, 2010000000, 16762))


def split(par, cnt, eff, head=""):
    return (f"X/주식병합결정 \n {head} 주식병합 결정 \n | 1. 주식병합 내용 \n | 구분 \n | 병합전 \n | 병합후 \n | 1주당 가액 (원) \n | {par[0]} \n | {par[1]} \n"
            f" | 발행주식총수 \n | 보통주식(주) \n | {cnt[0]} \n | {cnt[1]} \n | 종류주식(주) \n | - \n | - \n | 2. 주식병합 일정 \n | 주주총회예정일 \n"
            f" | 2026-10-29 \n | 신주의 효력발생일 \n | {eff} \n | 신주권상장예정일 \n | 2026-12-07 \n")


# TS트릴리온: 2026년에 5주를 1주로 두 번 합쳤고, 3회차 전환가(244원)는 조정 공시가 없다
TS1 = split(("100", "500"), ("145,883,557", "29,176,711"), "2026-04-16")
TS2 = split(("500", "2,500"), ("29,176,711", "5,835,342"), "2026-11-14")
TS4_ADJ = """전환가액의 조정 | 1. 조정에 관한 사항 | 회차 | 상장여부 | 조정전 전환가액 (원) | 조정후 전환가액 (원) | 4 | 비상장 | 1,216 | 5,550
 | 2. 전환가능주식수 변동 | 회차 | 미전환사채의 권면(전자등록)총액 (통화단위) | 조정전 전환가능 주식수 (주) | 조정후 전환가능 주식수 (주)
 | 4 | 1,000,000,000 | KRW : South-Korean Won | 822,368 | 180,180 | 3. 조정사유 | 시가변동 | 5. 조정가액 적용일 | 2026-11-16 | 6. 이사회"""
HALT, OPEN = "주권매매거래정지 (주식의 병합, 분할 등 전자등록 변경, 말소)", "주권매매거래정지해제 (액면병합 주권 변경상장)"
TS_DOCS = [("20261204900659", OPEN, ""), ("20261116902345", "전환가액의조정 (제4회차)", TS4_ADJ), ("20261109900447", HALT, ""), ("20261014900374", "주식병합결정", TS2),
           ("20260506900873", OPEN, ""), ("20260409901131", HALT, ""), ("20260316901620", "주식병합결정", TS1)]
TS_CB = [cb(3, "244", "4,900,000,000", rcept_no="20251222000001"),
         cb(4, "1,585", "1,000,000,000", rcept_no="20260507000568", act_mktprcfl_cvprc_lwtrsprc="1,110")]


class Split(unittest.TestCase):
    def test_parse(self):
        self.assertEqual(ca.parse_split(TS2), {"배율": 5.0, "효력일": date(2026, 11, 14), "전": 29176711, "후": 5835342})
        fixed = split(("100", "500"), ("39,696,247", "7,939,249"), "2026-08-25", "정정신고 | 발행주식총수 보통주식(주)(병합전) | 39,904,404 | 39,696,247 |")
        self.assertEqual((ca.parse_split(fixed)["전"], ca.parse_split(fixed)["후"]), (39696247, 7939249))
        for bad in ("표가 없음", split(("100", "500"), ("100", "50"), "2026-08-25"), split(("-", "-"), ("100", "20"), "2026-08-25")):
            self.assertIsNone(ca.parse_split(bad))

    def test_price_follows_merges(self):
        r = {x["회차"]: x for x in Status.run_with(self, ca.get_cb_status, TS_CB, TS_DOCS, "cvbdIsDecsn.json")["회차별"]}
        self.assertEqual((r[3]["현재 전환가(원)"], r[3]["전환 가능 주식 수"]), (6100, 803278))  # 244 × 5 × 5
        self.assertEqual((r[4]["현재 전환가(원)"], r[4]["리픽싱 하한(원)"]), (5550, 5550))  # 이미 병합 뒤 가격이라 그대로
        self.assertIn("2026-11-14 주식병합(5주를 1주로)", r[3]["전환가 기준"])
        self.assertNotIn("병합", r[4]["전환가 기준"])

    def test_dilution_uses_shares_after_merge(self):
        with mock.patch.object(ca, "_issued_shares", lambda c: (29176711, "2026년 3분기")):
            d = Status.run_with(self, ca.calc_dilution, TS_CB, TS_DOCS, "cvbdIsDecsn.json")
        self.assertEqual((d["현재 발행주식"], d["현재 대비 배수"]), (5835342, 1.17))
        after = lambda n, src: ca._shares_after_splits(n, src, [ca.parse_split(TS1), ca.parse_split(TS2)])[0]
        self.assertEqual((after(145883557, "2025년 사업보고서(연간)"), after(29176711, "2026년 반기"), after(5835342, "2026년 3분기")), (5835342, 5835342, 5835342))
        self.assertEqual(after(None, None), None)

    def test_not_applied_without_proof(self):
        """주주총회에서 부결되거나 철회한 병합은 셈에 넣지 않는다. 확인할 수 없으면 그렇다고 적는다."""
        run = lambda docs: Status.run_with(self, ca.get_cb_status, TS_CB[:1], docs, "cvbdIsDecsn.json")["회차별"][0]
        r = run([TS_DOCS[3]])
        self.assertEqual(r["현재 전환가(원)"], 244)
        self.assertIn("확인하지 못해", r["주의"])
        r = run([("20261101900001", "주식병합결정 (철회)", ""), TS_DOCS[3]])
        self.assertEqual((r["현재 전환가(원)"], r.get("주의")), (244, None))

    def test_price_told_just_before(self):
        s = [ca.parse_split(TS2)]
        self.assertEqual(ca._after_splits(5550, date(2026, 11, 10), s, 1216)[0], 5550)
        self.assertEqual(ca._after_splits(1000, date(2026, 11, 10), s, 1216)[0], 5000)
        self.assertEqual(ca._after_splits(5000, date(2026, 1, 1), [{"배율": 0.2, "효력일": date(2026, 5, 1)}])[0], 1000)


class Status(unittest.TestCase):
    def run_with(self, fn, issues, docs, path):
        def dart(p, **k):
            if p == path and k["bgn_de"] > "2021":
                return {"list": issues}
            if p == "list.json":
                return {"total_page": 1, "list": [{"rcept_dt": n[:8], "report_nm": t, "rcept_no": n, "flr_nm": "X"} for n, t, _ in docs]}
            return None
        with mock.patch.multiple(ca, _dart=dart, _doc_text=lambda n: {a: x for a, _, x in docs}[n], date=Today,
                                 _find=lambda c: ("X", "1", "000000")):
            return fn("X")

    def test_krx_cb_uses_latest(self):
        r = self.run_with(ca.get_cb_status, [cb(13, "1,235", "3,000,000,000")],
                          [("20261015800623", KRX_EX, KUMHO13_CONV), ("20260921800353", KRX_ADJ, KUMHO13_ADJ)], "cvbdIsDecsn.json")["회차별"][0]
        self.assertEqual((r["현재 전환가(원)"], r["미전환 잔액(원)"], r["납입일"]), (5032, 1000000000, "2025-04-25"))

    def test_krx_cb_all_converted(self):
        r = self.run_with(ca.get_cb_status, [cb(3, "500", "10,000,000,000")],
                          [("20260424800670", KRX_EX, VIVIEN3_CONV), ("20260416800388", KRX_ADJ, VIVIEN3_ADJ)], "cvbdIsDecsn.json")
        self.assertIn("info", r)
        self.assertEqual(r["잔액이 남지 않은 회차"][0]["회차"], 3)

    def bw(self, issue, docs):
        return self.run_with(ca.get_bw_status, [issue], docs, "bdwtIsDecsn.json")

    def test_bw_adjusted(self):
        docs = [("20261113801761", KRX_ADJ, UNICHEM40), ("20260612800160", KRX_ADJ, UNICHEM41)]
        r = self.bw(bw(41, "1,305", "30,000,000,000", "분리"), docs)["회차별"][0]
        self.assertEqual((r["현재 행사가(원)"], r["미행사 잔액(원)"], r["행사 가능 주식 수"], r["지금 행사 가능"]), (9140, 29088962000, 3182599, True))
        self.assertIn("20260612", r["기준"])

    def test_bw_buyback_only_when_not_detachable(self):
        docs = [("20260923900598", "신주인수권부사채(해외신주인수권부사채포함)발행후만기전사채취득", TROBO6_BUY)]
        self.assertEqual(self.bw(bw(6, "20,000", "40,000,000,000"), docs)["회차별"][0]["미행사 잔액(원)"], 2010000000)
        self.assertEqual(self.bw(bw(6, "20,000", "40,000,000,000", "분리"), docs)["회차별"][0]["미행사 잔액(원)"], 40000000000)

    def test_bw_unread_is_blank_not_old(self):
        docs = [("20261223900678", "신주인수권행사가액의조정", "신주인수권부사채 표 모양이 달라 읽지 못하는 글")]
        r = self.bw(bw(6, "20,000", "40,000,000,000"), docs)["회차별"][0]
        self.assertIsNone(r["현재 행사가(원)"])
        self.assertIn("읽지 못해", r["기준"])

    def test_bw_expired_or_none(self):
        self.assertIn("info", self.bw(bw(6, "20,000", "1,000", expd_edd="2026년 12월 01일"), []))
        self.assertIn("info", self.run_with(ca.get_bw_status, [], [], "x"))


if __name__ == "__main__":
    unittest.main()
