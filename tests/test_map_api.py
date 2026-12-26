"""지도 앱용 /api/building, /api/nearby 테스트. 인터넷과 인증키 없이 가짜 공공데이터 응답으로 돈다.
실행: python -m unittest tests.test_map_api -v
"""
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


class FakePortal:
    def __init__(self, hub_mode="ok", apt_denied=False):
        self.calls = []
        self.hub_mode = hub_mode
        self.apt_denied = apt_denied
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
        if "RTMSDataSvc" in url:
            if self.apt_denied and "Apt" in url:
                return b"<OpenAPI_ServiceResponse><cmmMsgHeader><returnAuthMsg>SERVICE_ACCESS_DENIED_ERROR</returnAuthMsg></cmmMsgHeader></OpenAPI_ServiceResponse>"
            body = ""
            if "Apt" in url and params["DEAL_YMD"].endswith("12"):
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
