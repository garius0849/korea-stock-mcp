"""지도 앱용 /api/building, /api/nearby 테스트. 인터넷과 인증키 없이 가짜 공공데이터 응답으로 돈다.
실행: python -m unittest tests.test_map_api -v
"""
import io
import json
import os
import sys
import types
import unittest
import urllib.error
import urllib.parse
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("DATA_GO_KR_KEY", "test")
try:
    import mcp.server.fastmcp  # noqa: F401
    HAS_MCP = True
except ImportError:
    HAS_MCP = False

    class FastMCP:
        def __init__(self, *a, **k):
            pass

        def tool(self, *a, **k):
            return lambda f: f
    for n in ("mcp", "mcp.server", "mcp.server.fastmcp"):
        sys.modules[n] = types.ModuleType(n)
    sys.modules["mcp.server.fastmcp"].FastMCP = FastMCP

import realestate_server as rs  # noqa: E402

REGION_ROWS = [
    {"region_cd": "1168000000", "locatadd_nm": "서울특별시 강남구"},
    {"region_cd": "1168010100", "locatadd_nm": "서울특별시 강남구 역삼동"},
    {"region_cd": "1168010300", "locatadd_nm": "서울특별시 강남구 개포동"},
    {"region_cd": "1168010600", "locatadd_nm": "서울특별시 강남구 대치동"},
]


def bld(bun, ji, road, name, main="주건축물", area="1000.5"):
    return {"bldNm": name, "dongNm": "", "mainAtchGbCdNm": main, "mainPurpsCdNm": "업무시설", "etcPurps": "사무소",
            "strctCdNm": "철골철근콘크리트구조", "grndFlrCnt": "20", "ugrndFlrCnt": "6", "heit": "90", "totArea": area,
            "platArea": "3000", "archArea": "1500", "bcRat": "50.1", "vlRat": "800", "hhldCnt": "0", "rideUseElvtCnt": "8",
            "emgenUseElvtCnt": "2", "useAprDay": "19960412", "platPlc": f"서울특별시 강남구 역삼동 {int(bun)}번지",
            "newPlatPlc": f"서울특별시 강남구 {road} (역삼동)", "regstrKindCdNm": "일반건축물", "platGbCd": "0",
            "bun": bun, "ji": ji}


HUB_ROWS = [bld("0364", "0000", "테헤란로 152", "대륭강남타워"),
            bld("0364", "0000", "테헤란로 152", "부속창고", main="부속건축물", area="20"),
            bld("0737", "0001", "테헤란로 1520", "다른건물"),
            bld("0800", "0000", "논현로 85", "논현빌딩")]


def trade(umd, name, amt, day, jibun="364", floor="5"):
    return f"<item><umdNm>{umd}</umdNm><aptNm>{name}</aptNm><dealAmount>{amt}</dealAmount><dealYear>2026</dealYear>" \
           f"<dealMonth>12</dealMonth><dealDay>{day}</dealDay><excluUseAr>84.9</excluUseAr><floor>{floor}</floor>" \
           f"<jibun>{jibun}</jibun><cdealType></cdealType></item>"


def rent(umd, dep, mon, day, jibun="364", ctype="신규", tag="aptNm", name="역삼래미안"):
    return f"<item><umdNm>{umd}</umdNm><{tag}>{name}</{tag}><deposit>{dep}</deposit><monthlyRent>{mon}</monthlyRent>" \
           f"<dealYear>2026</dealYear><dealMonth>12</dealMonth><dealDay>{day}</dealDay><excluUseAr>84.9</excluUseAr>" \
           f"<floor>3</floor><contractType>{ctype}</contractType><buildYear>2005</buildYear>" \
           + (f"<jibun>{jibun}</jibun>" if jibun else "") + "</item>"


class FakePortal:
    def __init__(self, hub_mode="ok", apt_denied=False):
        self.calls = []
        self.hub_mode = hub_mode
        self.apt_denied = apt_denied
        self.rent_closed = ()    # 활용신청 안 한 전월세(실제 서버처럼 403)
        self.rent_broken = ()    # 잠깐 고장난 전월세
        self.max_rows = 100
        self.flaky = 0      # 쪽마다 처음 몇 번은 빈 응답/503
        self.seen = {}

    def __call__(self, url, params, timeout=25):
        self.calls.append((url, dict(params)))
        if "StanReginCd" in url:
            name = params["locatadd_nm"]
            rows = [r for r in REGION_ROWS if r["locatadd_nm"].startswith(name) or name in r["locatadd_nm"]]
            return json.dumps({"StanReginCd": [{"head": [{"totalCount": len(rows)}]}, {"row": rows}]}).encode()
        if "BldRgstHubService" in url:
            if self.hub_mode == "denied":
                return b"<OpenAPI_ServiceResponse><cmmMsgHeader><returnAuthMsg>SERVICE_ACCESS_DENIED_ERROR</returnAuthMsg></cmmMsgHeader></OpenAPI_ServiceResponse>"
            rows = HUB_ROWS if params["bjdongCd"] == "10100" else []
            if params.get("bun"):
                rows = [r for r in rows if r["bun"] == params["bun"] and r["ji"] == params["ji"]]
            n, p = int(params["numOfRows"]), int(params["pageNo"])
            if n > self.max_rows:  # 실제 서버처럼 많이 달라면 빈 응답
                return b""
            k = (params["bjdongCd"], p, params.get("bun"))
            self.seen[k] = self.seen.get(k, 0) + 1
            if self.seen[k] <= self.flaky:
                if self.seen[k] % 2:
                    return b""
                raise urllib.error.HTTPError(url, 503, "Service Unavailable", {}, None)
            page = rows[(p - 1) * n:p * n]
            items = {"item": page[0]} if len(page) == 1 else ({"item": page} if page else "")
            return json.dumps({"response": {"header": {"resultCode": "00", "resultMsg": "NORMAL SERVICE."},
                                            "body": {"items": items, "totalCount": len(rows)}}}).encode()
        if "Rent/" in url:
            if any(k in url for k in self.rent_closed):
                raise urllib.error.HTTPError(url, 403, "Forbidden", {}, None)
            if any(k in url for k in self.rent_broken):
                raise urllib.error.HTTPError(url, 500, "Server Error", {}, None)
            body, n = "", 0
            if params["DEAL_YMD"] == rs._months("", 1)[0]:
                rows = {"Apt": [rent("역삼동", "90,000", "0", "3"), rent("역삼동", "70,000", "0", "9", ctype="갱신"),
                                rent("역삼동", "10,000", "250", "5"), rent("역삼동", "80,000", "0", "20", jibun="737-1"),
                                rent("대치동", "50,000", "0", "21")],
                        "SH": [rent("역삼동", "5,000", "60", "7", jibun="", tag="houseType", name="다가구")]}
                hit = next((v for k, v in rows.items() if f"Svc{k}Rent" in url), [])
                body, n = "".join(hit), len(hit)
            return f"<response><header><resultCode>000</resultCode></header><body><items>{body}</items><totalCount>{n}</totalCount></body></response>".encode()
        if "RTMSDataSvc" in url:
            if self.apt_denied and "Apt" in url:
                return b"<OpenAPI_ServiceResponse><cmmMsgHeader><returnAuthMsg>SERVICE_ACCESS_DENIED_ERROR</returnAuthMsg></cmmMsgHeader></OpenAPI_ServiceResponse>"
            body = ""
            if "Apt" in url and params["DEAL_YMD"] == rs._months("", 1)[0]:
                body = trade("역삼동", "역삼래미안", "250,000", "3") + trade("역삼동", "역삼아이파크", "310,000", "20", jibun="737-1") \
                    + trade("대치동", "은마", "260,000", "5")
            return f"<response><header><resultCode>000</resultCode></header><body><items>{body}</items><totalCount>3</totalCount></body></response>".encode()
        raise AssertionError(url)


class Base(unittest.TestCase):
    def setUp(self):
        sp = mock.patch.object(rs._time, "sleep", lambda s: None)
        sp.start()
        self.addCleanup(sp.stop)
        rs._CACHE.clear()
        rs._HITS.clear()
        self.fake = FakePortal()
        p = mock.patch.object(rs, "_get", self.fake)
        p.start()
        self.addCleanup(p.stop)


class Building(Base):
    def test_jibun_direct(self):
        out = rs.building_info("서울특별시 강남구", "역삼동", "364")
        self.assertTrue(out["찾음"])
        self.assertEqual(out["방법"], "지번")
        self.assertEqual(out["건물"][0]["건물명"], "대륭강남타워")  # 주건축물이 먼저
        self.assertEqual(out["건물"][0]["사용승인일"], "1996-04-12")
        self.assertEqual(out["건물"][0]["승강기"], 10)
        hub = [c for u, c in self.fake.calls if "BldRgst" in u]
        self.assertEqual((hub[0]["bjdongCd"], hub[0]["bun"], hub[0]["ji"], hub[0]["platGbCd"]), ("10100", "0364", "0000", "0"))

    def test_jibun_with_sub_and_san(self):
        rs.building_info("서울특별시 강남구", "역삼동", "산 737-1")
        hub = [c for u, c in self.fake.calls if "BldRgst" in u][-1]
        self.assertEqual((hub["platGbCd"], hub["bun"], hub["ji"]), ("1", "0737", "0001"))

    def test_road_address_from_haengjeong_dong(self):
        out = rs.building_info("서울특별시 강남구", "역삼1동", road="테헤란로", num="152")
        self.assertTrue(out["찾음"])
        self.assertEqual(out["법정동"], "역삼동")
        self.assertEqual(out["지번"], "364")
        self.assertEqual({b["건물명"] for b in out["건물"]}, {"대륭강남타워", "부속창고"})  # 1520은 안 걸림

    def test_road_scan_pages_through_many_buildings(self):
        many = [bld(f"{i:04d}", "0000", f"강남대로 {i}", f"건물{i}") for i in range(1, 251)]
        with mock.patch.object(sys.modules[__name__], "HUB_ROWS", HUB_ROWS + many):
            out = rs.building_info("서울특별시 강남구", "역삼1동", road="강남대로", num="250")
        self.assertTrue(out["찾음"])
        self.assertEqual(out["건물"][0]["건물명"], "건물250")
        pages = sorted(c["pageNo"] for u, c in self.fake.calls if "BldRgst" in u)
        self.assertEqual(pages, [1, 2, 3])

    def test_flaky_portal_is_retried(self):
        self.fake.flaky = 2  # 빈 응답 한 번, 503 한 번 뒤에 정상
        out = rs.building_info("서울특별시 강남구", "역삼1동", road="테헤란로", num="152")
        self.assertTrue(out["찾음"])
        out = rs.building_info("서울특별시 강남구", "역삼동", "737-1")
        self.assertTrue(out["찾음"])

    def test_road_scan_failure_falls_back_to_form(self):
        self.fake.flaky = 99
        out = rs.building_info("서울특별시 강남구", "역삼1동", road="테헤란로", num="152")
        self.assertFalse(out["찾음"])
        self.assertIn("건축물대장 서버", out["사유"])
        self.assertIn("역삼동", out["동목록"])

    def test_road_scan_is_cached(self):
        rs.building_info("서울특별시 강남구", "역삼1동", road="테헤란로", num="152")
        n = len(self.fake.calls)
        rs.building_info("서울특별시 강남구", "역삼1동", road="논현로", num="85")
        self.assertEqual(len(self.fake.calls), n)

    def test_not_found_gives_dong_list(self):
        out = rs.building_info("서울특별시 강남구", "청담동", road="없는로", num="1")
        self.assertFalse(out["찾음"])
        self.assertIn("역삼동", out["동목록"])

    def test_not_applied_message(self):
        self.fake.hub_mode = "denied"
        with self.assertRaisesRegex(RuntimeError, "활용신청"):
            rs.building_info("서울특별시 강남구", "역삼동", "364")

    def test_hdong_strip(self):
        self.assertEqual(rs._strip_hdong("상계3·4동"), "상계동")
        self.assertEqual(rs._strip_hdong("종로1·2·3·4가동"), "종로동")
        self.assertEqual(rs._strip_hdong("역삼1동"), "역삼동")
        self.assertEqual(rs._jibun_text({"bun": "0012", "ji": "0003", "platGbCd": "1"}), "산 12-3")


class Nearby(Base):
    def test_filters_dong_and_marks_same_jibun(self):
        out = rs.nearby_trades("서울특별시 강남구", "역삼동", 2, "364")
        apt = [k for k in out["결과"] if k["종류"] == "아파트"][0]
        self.assertEqual(apt["건수"], 2)  # 대치동 거래는 빠짐
        self.assertEqual(apt["최근"][0]["이름"], "역삼아이파크")  # 최근 것이 먼저
        self.assertTrue(apt["최근"][1]["같은지번"])
        self.assertFalse(apt["최근"][0]["같은지번"])
        self.assertEqual(apt["최근"][1]["가격"], "25억")

    def test_haengjeong_dong_name_also_works(self):
        out = rs.nearby_trades("서울특별시 강남구", "역삼1동", 1)
        self.assertEqual(out["결과"][0]["건수"], 2)

    def test_one_kind_failing_does_not_break_others(self):
        self.fake.apt_denied = True
        out = rs.nearby_trades("서울특별시 강남구", "역삼동", 1)
        self.assertIn("아파트", out["실패"])
        self.assertEqual(out["결과"], [])


def sale(umd, name, amt, back, day, area, jibun="91", floor="5", cancel=""):
    """back달 전의 아파트 매매 한 건 → (YYYYMM, 행)"""
    ym = rs._months("", 24)[back]
    return ym, {"umdNm": umd, "aptNm": name, "jibun": jibun, "dealAmount": amt, "excluUseAr": area, "floor": floor,
                "buildYear": "1991", "cdealType": cancel, "dealYear": ym[:4], "dealMonth": str(int(ym[4:])), "dealDay": day}


def lease(umd, name, dep, mon, back, day, area, jibun="91", floor="5", ctype="신규"):
    ym = rs._months("", 24)[back]
    return ym, {"umdNm": umd, "aptNm": name, "jibun": jibun, "deposit": dep, "monthlyRent": mon, "excluUseAr": area, "floor": floor,
                "contractType": ctype, "dealYear": ym[:4], "dealMonth": str(int(ym[4:])), "dealDay": day}


def land(umd, jimok, amt, area, back, share=""):
    ym = rs._months("", 24)[back]
    return ym, {"umdNm": umd, "jimok": jimok, "jibun": "1**", "dealAmount": amt, "dealArea": area, "landUse": "계획관리지역",
                "shareDealingType": share, "dealYear": ym[:4], "dealMonth": str(int(ym[4:])), "dealDay": "3"}


class Price(Base):
    SGG, DONG = "경기도 성남시 분당구", "서현동"
    SALES = [sale("서현동", "시범한양", "100,000", 1, "3", "28.71"), sale("서현동", "시범한양", "110,000", 1, "9", "28.71"),
             sale("서현동", "시범한양", "90,000", 9, "9", "28.71"), sale("서현동", "시범한양", "999,000", 1, "9", "28.71", cancel="O"),
             sale("서현동", "시범한양", "210,000", 2, "9", "84.99"), sale("서현동", "시범한양", "230,000", 2, "1", "84.93"),
             sale("서현동", "시범한신", "180,000", 1, "5", "59.9", jibun="87"), sale("서현동", "시범삼성", "190,000", 1, "5", "59.9", jibun="87"),
             sale("서현동", "효자촌(동아)", "188,000", 1, "5", "84.72", jibun="291"), sale("야탑동", "장미마을(동부)", "100,200", 1, "5", "59.76", jibun="330")]
    RENTS = [lease("서현동", "시범한양", "28,000", "0", 1, "3", "28.71"), lease("서현동", "시범한양", "28,000", "0", 1, "3", "28.0", ctype=""),
             lease("서현동", "시범한양", "30,000", "0", 1, "4", "28.71", ctype="갱신"), lease("서현동", "시범한양", "1,000", "80", 1, "4", "28.71"),
             lease("서현동", "시범한신", "60,000", "0", 1, "4", "59.9", jibun="87"), lease("삼평동", "시범한양", "90,000", "0", 1, "4", "28.71")]
    LANDS = [land("남양읍 문호리", "임야", "10,000", "330.5785", 1), land("남양읍 남양리", "대", "50,000", "330.5785", 1),
             land("남양읍 남양리", "대", "1", "330.5785", 1, share="지분"), land("송산면 고정리", "대", "9,000", "67", 1)]

    def setUp(self):
        super().setUp()
        self.closed, self.broken, self.asked = set(), set(), []

        def fetch(path, code, ym):
            self.asked.append((path, code, ym))
            if any(c in path for c in self.closed):
                raise urllib.error.HTTPError(path, 403, "Forbidden", {}, None)
            if (code, ym) in self.broken:
                raise urllib.error.HTTPError(path, 500, "x", {}, None)
            src = self.LANDS if "Land" in path else self.RENTS if "AptRent" in path else self.SALES if "AptTrade" in path else []
            return [dict(r) for m, r in src if m == ym and code != "41593"]
        for p in (mock.patch.object(rs, "_fetch", fetch),
                  mock.patch.object(rs, "_resolve", lambda s: ("41135", "경기도 성남시 분당구") if "분당" in s
                                    else ("41591,41593", "경기도 화성시 전체(2개 구 합산)"))):
            p.start()
            self.addCleanup(p.stop)

    def test_complex_by_jibun(self):
        out = rs.price_view(self.SGG, self.DONG, "아파트", "시범단지한양아파트", "91")
        self.assertEqual((out["보기"], out["이름"], out["준공"]), ("단지", "시범한양", "1991"))
        small, big = out["평형"]  # 28.0·28.71, 84.93·84.99는 한 평형
        self.assertEqual(small["매매"], {"건수": 2, "중간값": 105000, "최저": 100000, "최고": 110000})  # 해제·6개월 지난 거래는 뺌
        self.assertEqual((small["전세"]["건수"], small["전세"]["중간값"]), (2, 29000))  # 두 번 들어온 계약은 한 번만
        self.assertEqual(small["월세"], {"건수": 1, "보증금": 1000, "월": 80})
        self.assertEqual((big["매매"]["건수"], big["매매"]["중간값"]), (2, 220000))
        flow = small["흐름"]["매매"]
        self.assertEqual((len(flow), flow[-2]["건수"], flow[-2]["값"], flow[-10]["값"], flow[-1]["값"]), (12, 2, 105000, 90000, None))

    def test_two_complexes_on_one_jibun(self):
        out = rs.price_view(self.SGG, self.DONG, "아파트", "시범단지한신아파트", "87")
        self.assertEqual((out["이름"], out["같은번지"]), ("시범한신", ["시범삼성"]))
        self.assertEqual(out["평형"][0]["전세"]["건수"], 1)
        out = rs.price_view(self.SGG, self.DONG, "아파트", "시범삼성", "87")
        self.assertIsNone(out["평형"][0]["전세"])

    def test_name_beats_odd_jibun(self):
        self.assertEqual(rs.price_view(self.SGG, self.DONG, "아파트", "효자촌동아아파트", "")["이름"], "효자촌(동아)")
        self.assertEqual(rs.price_view(self.SGG, self.DONG, "아파트", "효자촌동아아파트", "91")["이름"], "효자촌(동아)")

    def test_unknown_complex_falls_back_to_town(self):
        out = rs.price_view(self.SGG, self.DONG, "아파트", "없는아파트", "5")
        self.assertEqual(out["보기"], "동네")
        self.assertIn("없는아파트", out["안내"])

    def test_kind_is_found_when_unknown(self):
        self.closed = {"OffiTrade", "RHTrade"}
        self.assertEqual(rs.price_view(self.SGG, self.DONG, "", "시범한양", "91")["종류"], "아파트")
        self.assertEqual(rs.price_view(self.SGG, self.DONG, "", "강남빌딩", "777")["보기"], "동네")

    def test_town_list(self):
        out = rs.price_view(self.SGG, self.DONG, "아파트")
        self.assertEqual([x["이름"] for x in out["단지"]][0], "시범한양")
        self.assertNotIn("장미마을(동부)", [x["이름"] for x in out["단지"]])
        self.assertEqual(out["건수"], 7)
        self.assertFalse([a for a in self.asked if "Rent" in a[0]])  # 동네 목록은 전월세를 부르지 않음

    def test_closed_sale_shows_rents(self):
        self.closed = {"AptTrade"}
        out = rs.price_view(self.SGG, self.DONG, "아파트")
        self.assertEqual((out["기준"], out["미신청"]), ("전세", ["아파트 매매"]))
        self.assertEqual(len([a for a in self.asked if "AptTrade" in a[0]]), 1)  # 막힌 자료는 한 번만 물음
        one = rs.price_view(self.SGG, self.DONG, "아파트", "시범한양", "91")
        self.assertIsNone(one["평형"][0]["매매"])
        self.assertEqual(one["평형"][0]["전세"]["건수"], 2)

    def test_all_closed(self):
        self.closed = {"RHTrade", "RHRent"}
        out = rs.price_view(self.SGG, self.DONG, "빌라")
        self.assertEqual((out["단지"], out["미신청"]), ([], ["빌라 매매", "빌라 전월세"]))

    def test_failed_month_is_reported_and_retried_later(self):
        ym = rs._months("", 3)[2]
        self.broken = {("41135", ym)}
        self.assertEqual(rs.price_view(self.SGG, self.DONG, "아파트")["못가져옴"], [f"{ym[:4]}-{ym[4:]}"])
        self.broken = set()
        self.assertEqual(rs.price_view(self.SGG, self.DONG, "아파트")["못가져옴"], [])

    def test_land(self):
        out = rs.price_view("경기도 화성시", "남양읍", "토지")
        self.assertEqual([g["지목"] for g in out["지목"]], ["대", "임야"])
        self.assertEqual((out["지목"][0]["평당가"]["중간값"], out["지목"][0]["거래수"], out["지분"]), (500, 1, 1))  # 지분 거래는 뺌
        self.assertEqual(out["지목"][1]["평당가"]["중간값"], 100)

    HOUSES = [{"umdNm": "서현동", "houseType": "단독", "jibun": "2**", "dealAmount": "200,000", "totalFloorAr": "200", "plottageAr": "330.5785", "buildYear": "1995"},
              {"umdNm": "서현동", "houseType": "단독", "jibun": "3**", "dealAmount": "300,000", "totalFloorAr": "250", "plottageAr": "330.5785", "buildYear": "2001"},
              {"umdNm": "서현동", "houseType": "다가구", "jibun": "4**", "dealAmount": "250,000", "totalFloorAr": "400", "plottageAr": "", "buildYear": ""},
              {"umdNm": "야탑동", "houseType": "단독", "jibun": "1**", "dealAmount": "90,000", "totalFloorAr": "90", "plottageAr": "100"}]
    HOUSE_RENTS = [{"umdNm": "서현동", "houseType": "다가구", "deposit": "5,000", "monthlyRent": "60", "totalFloorAr": "33"}] * 2 \
        + [{"umdNm": "서현동", "houseType": "다가구", "deposit": "12,000", "monthlyRent": "0", "totalFloorAr": "50", "contractType": "갱신"}]

    def _houses(self, back=1):
        ym = rs._months("", 12)[back]
        when = {"dealYear": ym[:4], "dealMonth": str(int(ym[4:])), "dealDay": "7"}

        def fetch(path, code, m):
            if any(c in path for c in self.closed):
                raise urllib.error.HTTPError(path, 403, "Forbidden", {}, None)
            src = self.HOUSES if "SHTrade" in path else self.HOUSE_RENTS if "SHRent" in path else []
            return [{**r, **when} for r in src] if m == ym else []
        p = mock.patch.object(rs, "_fetch", fetch)
        p.start()
        self.addCleanup(p.stop)

    def test_house(self):
        self._houses()
        out = rs.price_view(self.SGG, self.DONG, "단독", "", "255-1")
        self.assertEqual((out["보기"], [g["유형"] for g in out["유형"]]), ("단독", ["단독", "다가구"]))
        self.assertIn("번지", out["안내"])
        one, multi = out["유형"]
        self.assertEqual((one["매매"]["건수"], one["매매"]["중간값"], one["매매"]["개월"]), (2, 250000, 6))  # 야탑동은 빠짐
        self.assertEqual(one["매매"]["대지평당"], {"건수": 2, "중간값": 2500, "최저": 2000, "최고": 3000})
        self.assertEqual((one["흐름"][-2]["건수"], one["흐름"][-2]["값"]), (2, 2500))
        self.assertEqual(one["최근"]["매매"][0]["지번"], "2**")
        self.assertIsNone(multi["매매"]["대지평당"])  # 대지면적이 비어 있어도 멈추지 않음
        self.assertEqual(multi["월세"], {"건수": 2, "개월": 6, "보증금": 5000, "월": 60})  # 같은 조건의 다른 방일 수 있어 합치지 않음
        self.assertEqual((multi["전세"]["중간값"], multi["최근"]["전세"][0]["갱신"]), (12000, True))

    def test_house_uses_a_year_when_quiet(self):
        self._houses(back=9)
        self.assertEqual(rs.price_view(self.SGG, self.DONG, "단독다가구")["유형"][0]["매매"]["개월"], 12)

    def test_house_closed(self):
        self._houses()
        self.closed = {"SHTrade", "SHRent"}
        out = rs.price_view(self.SGG, self.DONG, "단독")
        self.assertEqual((out["유형"], out["미신청"]), ([], ["단독·다가구 매매", "단독·다가구 전월세"]))
        self.closed = {"SHTrade"}
        self.assertEqual([g["유형"] for g in rs.price_view(self.SGG, self.DONG, "단독")["유형"]], ["다가구"])

    def test_house_in_nearby_list(self):
        self._houses()
        out = rs.nearby_trades(self.SGG, self.DONG, 3, "255-1")
        h = [k for k in out["결과"] if k["종류"] == "단독다가구"][0]
        self.assertEqual((h["건수"], h["최근"][0]["대지"], h["최근"][0]["같은지번"]), (3, 330.5785, False))

    def test_bad_input(self):
        for a in (("", ""), (self.SGG, self.DONG, "공장")):
            with self.assertRaises(ValueError):
                rs.price_view(*a)

    def test_cache_is_bounded(self):
        with mock.patch.object(rs, "_PX_MAX", 5):
            rs.price_view(self.SGG, self.DONG, "아파트", "시범한양", "91")
        self.assertLessEqual(len([k for k in rs._CACHE if k[0] == "px"]), 10)


class Portal(unittest.TestCase):
    def test_villa_sale_uses_the_new_address(self):
        # 2026-12에 이 자료만 주소 끝에 2가 붙음. 나머지는 그대로
        self.assertEqual(rs.KINDS["연립다세대"], ("RTMSDataSvcRHTrade2/getRTMSDataSvcRHTrade2", "RTMSDataSvcRHRent/getRTMSDataSvcRHRent"))
        self.assertEqual(rs.KINDS["오피스텔"][0], "RTMSDataSvcOffiTrade/getRTMSDataSvcOffiTrade")

    def test_new_villa_reply_is_read(self):  # 공식 명세의 응답 칸 이름
        row = ("<item><sggCd>11170</sggCd><umdNm>후암동</umdNm><mhouseNm>드림빌</mhouseNm><jibun>48-8</jibun><buildYear>2015</buildYear>"
               "<excluUseAr>29.9</excluUseAr><landAr>15.1</landAr><dealYear>2026</dealYear><dealMonth>11</dealMonth><dealDay>3</dealDay>"
               "<dealAmount>40,000</dealAmount><floor>2</floor><cdealType> </cdealType></item>")
        xml = f"<response><header><resultCode>000</resultCode></header><body><items>{row}</items><totalCount>1</totalCount></body></response>"
        asked = []
        with mock.patch.object(rs, "_get", lambda url, params, timeout=25: asked.append(url) or xml.encode()), \
                mock.patch.dict(os.environ, {"DATA_GO_KR_KEY": "k"}):
            got = rs._px_month("11170", "연립다세대", "202611", False)
        self.assertTrue(asked[0].endswith("/1613000/RTMSDataSvcRHTrade2/getRTMSDataSvcRHTrade2"))
        self.assertEqual((got[0]["이름"], got[0]["값"], got[0]["면적"], got[0]["날짜"]), ("드림빌", 40000, 29.9, "2026-11-03"))

    def test_refusal_reason_is_kept_and_key_hidden(self):
        key = "ab+/c=="
        body = io.BytesIO(f"<e><msg>SERVICE KEY {urllib.parse.quote_plus(key)} / {key} DENIED</msg></e>".encode())
        err = urllib.error.HTTPError("u", 403, "Forbidden", {}, body)
        with mock.patch.object(rs.urllib.request, "urlopen", side_effect=err), self.assertRaises(urllib.error.HTTPError) as cm:
            rs._get("https://x", {"serviceKey": key})
        self.assertTrue(rs._denied(cm.exception))
        self.assertIn("DENIED", str(cm.exception))
        self.assertNotIn(key, str(cm.exception))
        self.assertNotIn(urllib.parse.quote_plus(key), str(cm.exception))


class Rents(Base):
    SGG = "서울특별시 강남구"

    def test_this_building_first_and_split_by_type(self):
        out = rs.nearby_rents(self.SGG, "역삼동", 3, "364")
        j, w = out["전세"], out["월세"]
        self.assertEqual((j["이건물"]["건수"], j["이건물"]["보증금"]), (2, "8억"))
        self.assertEqual([x["보증금"] for x in j["이건물"]["최근"]], ["7억", "9억"])  # 최근 것 먼저
        self.assertEqual([x["갱신"] for x in j["이건물"]["최근"]], [True, False])
        self.assertEqual([(k["종류"], k["건수"]) for k in j["동네"]], [("아파트", 1)])  # 대치동은 빠짐
        self.assertEqual((w["이건물"]["최근"][0]["보증금"], w["이건물"]["최근"][0]["월세"]), ("1억", "250만"))
        self.assertEqual([(k["종류"], k["월세"]) for k in w["동네"]], [("단독다가구", "60만")])  # 지번 없는 주택은 동네로
        self.assertEqual((out["미신청"], out["실패"]), ([], []))

    def test_without_jibun(self):
        out = rs.nearby_rents(self.SGG, "역삼1동", 1)
        self.assertIsNone(out["전세"]["이건물"])
        self.assertEqual(out["전세"]["동네"][0]["건수"], 3)

    def test_closed_kinds_are_quiet_and_open_later_by_themselves(self):
        self.fake.rent_closed = ("Apt", "Offi", "RH", "SH")
        out = rs.nearby_rents(self.SGG, "역삼동", 3, "364")
        self.assertEqual(out["미신청"], list(rs.RENT_KINDS))
        self.assertEqual(out["전세"], {"이건물": None, "동네": []})
        self.fake.rent_closed = ("Offi", "RH", "SH")  # 아파트만 승인됨 → 코드도 재시작도 없이
        out = rs.nearby_rents(self.SGG, "역삼동", 3, "364")
        self.assertEqual(out["미신청"], ["오피스텔", "연립다세대", "단독다가구"])
        self.assertEqual(out["전세"]["이건물"]["건수"], 2)

    def test_broken_kind_is_not_called_closed(self):
        self.fake.rent_broken = ("Offi",)
        out = rs.nearby_rents(self.SGG, "역삼동", 1, "364")
        self.assertEqual((out["미신청"], out["실패"]), ([], ["오피스텔"]))

    def test_cached_and_small(self):
        rs.nearby_rents(self.SGG, "역삼동", 3, "364")
        n = len(self.fake.calls)
        rs.nearby_rents(self.SGG, "대치동", 3)
        self.assertEqual(len(self.fake.calls), n)
        row = [v[1] for k, v in rs._CACHE.items() if k[0] == "rt" and v[1]][0][0]
        self.assertNotIn("buildYear", row)
        for i in range(80):
            rs._cached(("rt", "아파트", str(i), "202612"), 9, lambda i=i: rs._rent_month("아파트", str(i), "202612"))
        self.assertLessEqual(len([k for k in rs._CACHE if k[0] == "rt"]), 49)

    def test_sale_result_unchanged(self):
        self.fake.rent_closed = ("Apt", "Offi", "RH", "SH")
        self.assertEqual(rs.nearby_trades(self.SGG, "역삼동", 1)["결과"][0]["건수"], 2)


@unittest.skipUnless(HAS_MCP and hasattr(rs.mcp, "custom_route"), "mcp 1.x 필요")
class Routes(Base):
    def setUp(self):
        super().setUp()
        from starlette.testclient import TestClient
        self.c = TestClient(rs.mcp.streamable_http_app())

    def test_cors_and_json(self):
        r = self.c.get("/api/building?" + urllib.parse.urlencode({"sgg": "서울특별시 강남구", "dong": "역삼동", "jibun": "364"}),
                       headers={"Origin": "https://garius0849.github.io"})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.headers["access-control-allow-origin"], "*")
        self.assertTrue(r.json()["찾음"])

    def test_error_is_400_with_message(self):
        r = self.c.get("/api/nearby?sgg=" + urllib.parse.quote("서울특별시 강남구"))
        self.assertEqual(r.status_code, 400)
        self.assertIn("동", r.json()["error"])
        self.assertEqual(self.c.get("/api/ping").json()["ok"], True)

    def test_rents_route(self):
        r = self.c.get("/api/rents?" + urllib.parse.urlencode({"sgg": "서울특별시 강남구", "dong": "역삼동", "jibun": "364"}),
                       headers={"Origin": "https://garius0849.github.io"})
        self.assertEqual((r.status_code, r.headers["access-control-allow-origin"]), (200, "*"))
        self.assertEqual(r.json()["전세"]["이건물"]["건수"], 2)

    def test_price_route(self):
        r = self.c.get("/api/price?" + urllib.parse.urlencode({"sgg": "서울특별시 강남구", "dong": "역삼동", "name": "역삼래미안", "jibun": "364"}),
                       headers={"Origin": "https://garius0849.github.io"})
        self.assertEqual((r.status_code, r.headers["access-control-allow-origin"]), (200, "*"))
        self.assertEqual((r.json()["보기"], r.json()["이름"]), ("단지", "역삼래미안"))

    def test_hubtest_hides_key(self):
        r = self.c.get("/api/hubtest?" + urllib.parse.urlencode({"sgg": "서울특별시 강남구", "dong": "역삼동"}))
        self.assertEqual(r.status_code, 200)
        self.assertEqual(len(r.json()["결과"]), 4)
        self.assertNotIn("test", json.dumps(r.json()["결과"]))

    def test_rate_limit(self):
        codes = [self.c.get("/api/ping").status_code for _ in range(45)]
        self.assertIn(429, codes)


if __name__ == "__main__":
    unittest.main()
