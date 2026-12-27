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
