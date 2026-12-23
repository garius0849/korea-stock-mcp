"""순위 서버(server.py) 자료 읽기 테스트. 인터넷·인증키 없이 가짜 자료로 돈다.
실행: python -m unittest discover -s tests -v
"""
import asyncio
import io
import json
import os
import sys
import tempfile
import types
import unittest
import zipfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("DART_API_KEY", "test")
for name, probe in (("mcp", "mcp.server.fastmcp"), ("httpx", "httpx")):
    try:
        __import__(probe)
    except ImportError:  # 패키지가 없는 곳에서도 돌도록 껍데기로 대신함
        if name == "mcp":
            class FastMCP:
                def __init__(self, *a, **k):
                    pass

                def tool(self, *a, **k):
                    return lambda f: f
            for n in ("mcp", "mcp.server", "mcp.server.fastmcp"):
                sys.modules[n] = types.ModuleType(n)
            sys.modules["mcp.server.fastmcp"].FastMCP = FastMCP
        else:
            sys.modules["httpx"] = types.ModuleType("httpx")
            sys.modules["httpx"].AsyncClient = object

import server as rs  # noqa: E402


def corp_zip(path, items):
    xml = "<result>" + "".join(
        f"<list><corp_code>{c}</corp_code><corp_name>회사</corp_name><stock_code>{s}</stock_code></list>"
        for c, s in items) + "</result>"
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("CORPCODE.xml", xml)


class CorpCodes(unittest.TestCase):
    def test_only_listed_kept(self):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "c.zip")
            corp_zip(p, [("00000001", "005930"), ("00000002", " "), ("00000003", "016670")])
            self.assertEqual(rs._parse_corp_zip(p), {"005930": "00000001", "016670": "00000003"})

    def test_not_zip_is_key_error(self):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "c.zip")
            with open(p, "wb") as f:
                f.write(b'{"status":"010","message":"bad key"}')
            with self.assertRaisesRegex(RuntimeError, "키 확인"):
                rs._parse_corp_zip(p)


class Resp:
    def __init__(self, obj):
        self.obj = obj

    def json(self):
        return self.obj


class FinClient:
    async def get(self, url, params=None):
        rows = []
        for c in params["corp_code"].split(","):
            if c == "A":  # 연결·별도 둘 다 → 연결
                rows += [{"corp_code": c, "fs_div": "OFS", "account_nm": "영업이익", "thstrm_amount": "1"},
                         {"corp_code": c, "fs_div": "CFS", "account_nm": "영업이익", "thstrm_amount": "10"},
                         {"corp_code": c, "fs_div": "CFS", "account_nm": "자본총계", "thstrm_amount": "100"}]
            elif c == "B":  # 별도만
                rows += [{"corp_code": c, "fs_div": "OFS", "account_nm": "영업이익", "thstrm_amount": "-5"},
                         {"corp_code": c, "fs_div": "OFS", "account_nm": "매출액", "thstrm_amount": "9"}]
        return Resp({"status": "000", "list": rows})


class Financials(unittest.TestCase):
    def test_keeps_two_accounts_consolidated_first(self):
        codes = ["A", "B"] + [f"X{i}" for i in range(150)]  # 100개씩 두 번에 나뉨
        out = asyncio.run(rs._financials(FinClient(), codes, 2024))
        self.assertEqual(out, {"A": {"영업이익": 10.0, "자본": 100.0}, "B": {"영업이익": -5.0}})


if __name__ == "__main__":
    unittest.main()
