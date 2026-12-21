"""종목별 업종 (DART 기업개황의 표준산업분류 코드 → 알아보기 쉬운 업종 이름)

1) 업종 이름 정하기: group(ksic) — web_api.py와 site/build.py가 불러 쓴다.
2) 업종 자료 모으기: python industry.py collect [--all]
   DART corpCode.xml로 상장사 목록을 받고, 회사마다 company.json(기업개황)의 induty_code를 읽어
   data/industry.json에 {종목코드: 산업분류코드}로 저장한다. GitHub Actions(업종 자료 갱신)가 매일 돌린다.
   평소에는 새로 상장한 회사 + 전체의 1/7만 다시 읽어서(일주일이면 전부 한 번씩) DART 하루 한도를 아낀다.
   --all이면 전부 다시 읽는다. 필요 환경변수: DART_API_KEY
"""
import io
import json
import os
import sys
import time
import urllib.parse
import urllib.request
import zipfile
import zlib
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
PATH = os.path.join(HERE, "data", "industry.json")
DART = "https://opendart.fss.or.kr/api"
KST = timezone(timedelta(hours=9))

# (산업분류코드 앞자리들, 업종 이름, 큰 묶음) — 가장 긴 앞자리부터 맞춘다.
SECTIONS = ["정보통신·IT", "제조", "유통·운송", "건설", "금융·부동산", "서비스", "에너지·자원"]
RULES = [
    # 정보통신·IT
    (("5822",), "소프트웨어 (시스템·응용·보안)", "정보통신·IT"),
    (("582",), "소프트웨어 (시스템·응용·보안)", "정보통신·IT"),
    (("5821",), "게임", "정보통신·IT"),
    (("62",), "IT서비스 (SI·프로그래밍)", "정보통신·IT"),
    (("63",), "정보서비스 (포털·데이터)", "정보통신·IT"),
    (("61",), "통신서비스", "정보통신·IT"),
    (("581",), "출판 (책·신문·잡지)", "정보통신·IT"),
    (("59",), "영상·음악 콘텐츠", "정보통신·IT"),
    (("60",), "방송", "정보통신·IT"),
    (("58",), "소프트웨어 (시스템·응용·보안)", "정보통신·IT"),
    # 제조
    (("261",), "반도체", "제조"),
    (("262",), "전자부품 (디스플레이·PCB 등)", "제조"),
    (("263",), "컴퓨터·주변기기", "제조"),
    (("264",), "통신·방송장비", "제조"),
    (("265",), "영상·음향기기", "제조"),
    (("266", "26"), "기타 전자기기", "제조"),
    (("27",), "의료·정밀·광학기기", "제조"),
    (("28",), "전기장비 (배터리·전선 등)", "제조"),
    (("29",), "기계·장비", "제조"),
    (("30",), "자동차·부품", "제조"),
    (("31",), "조선·항공·철도 장비", "제조"),
    (("21",), "제약·바이오 (의약품)", "제조"),
    (("20",), "화학", "제조"),
    (("22",), "고무·플라스틱", "제조"),
    (("23",), "비금속광물 (시멘트·유리 등)", "제조"),
    (("24",), "철강·비철금속", "제조"),
    (("25",), "금속가공품", "제조"),
    (("10",), "식료품", "제조"),
    (("11",), "음료", "제조"),
    (("12",), "담배", "제조"),
    (("13",), "섬유", "제조"),
    (("14",), "의류", "제조"),
    (("15",), "가죽·가방·신발", "제조"),
    (("16",), "목재", "제조"),
    (("17",), "종이", "제조"),
    (("18",), "인쇄", "제조"),
    (("19",), "석유정제", "제조"),
    (("32",), "가구", "제조"),
    (("33",), "기타 제조 (화장품 용기·완구 등)", "제조"),
    (("34",), "산업용 기계 수리", "제조"),
    # 유통·운송
    (("45",), "자동차 판매", "유통·운송"),
    (("46",), "도매·무역", "유통·운송"),
    (("47",), "소매 (유통)", "유통·운송"),
    (("49",), "육상운송", "유통·운송"),
    (("50",), "해운", "유통·운송"),
    (("51",), "항공운송", "유통·운송"),
    (("52",), "물류·창고", "유통·운송"),
    # 건설
    (("41",), "종합건설", "건설"),
    (("42",), "전문공사 (설비·인테리어 등)", "건설"),
    # 금융·부동산
    (("64",), "금융 (은행·지주·여신 등)", "금융·부동산"),
    (("65",), "보험", "금융·부동산"),
    (("66",), "증권·자산운용 등 금융서비스", "금융·부동산"),
    (("68",), "부동산", "금융·부동산"),
    # 서비스
    (("70",), "연구개발 (바이오 연구 등)", "서비스"),
    (("71",), "전문서비스 (광고·컨설팅 등)", "서비스"),
    (("72", "73"), "엔지니어링·디자인 등 기술서비스", "서비스"),
    (("74",), "시설관리·조경", "서비스"),
    (("75",), "사업지원 (인력·여행·경비보안)", "서비스"),
    (("76",), "렌탈·임대", "서비스"),
    (("85",), "교육", "서비스"),
    (("86",), "병원·보건", "서비스"),
    (("90", "91"), "레저·예술·오락", "서비스"),
    (("55", "56"), "숙박·음식점", "서비스"),
    (("84", "87", "94", "95", "96"), "기타 서비스", "서비스"),
    # 에너지·자원
    (("35",), "전기·가스", "에너지·자원"),
    (("36", "37", "38", "39"), "폐기물·재활용·환경", "에너지·자원"),
    (("05", "06", "07", "08"), "광업", "에너지·자원"),
    (("01", "02", "03"), "농림어업", "에너지·자원"),
]
UNKNOWN = "미분류"
_ORDER = sorted(((p, label) for ps, label, _ in RULES for p in ps), key=lambda x: -len(x[0]))


def group(ksic):
    """표준산업분류 코드(예: '58221') → 업종 이름. 코드가 없으면 '미분류'."""
    k = "".join(ch for ch in str(ksic or "") if ch.isdigit())
    if not k:
        return UNKNOWN
    for p, label in _ORDER:
        if k.startswith(p):
            return label
    return UNKNOWN


def options():
    """화면 고르기 목록: [(큰 묶음, [업종 이름, ...]), ...] (같은 이름은 한 번만)."""
    out = []
    for sec in SECTIONS:
        names = []
        for _, label, s in RULES:
            if s == sec and label not in names:
                names.append(label)
        out.append((sec, names))
    return out


# ------------------------------------------------------------ 자료 모으기

def _get(path, params, timeout=30):
    url = f"{DART}/{path}?{urllib.parse.urlencode(params)}"
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 korea-stock-mcp industry"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


def _corps(key):
    raw = _get("corpCode.xml", {"crtfc_key": key}, 120)
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        root = ET.fromstring(z.read(z.namelist()[0]))
    out = {}
    for e in root.iter("list"):
        stock = e.findtext("stock_code", "").strip()
        if stock:
            out[stock] = e.findtext("corp_code", "").strip()
    return out


class Stop(Exception):
    pass


def collect(full=False):
    key = os.environ["DART_API_KEY"].strip()
    old = {}
    if os.path.exists(PATH):
        old = json.load(open(PATH, encoding="utf-8")).get("codes", {})
    corps = _corps(key)
    day = datetime.now(KST).timetuple().tm_yday
    todo = [s for s in corps if full or s not in old or zlib.crc32(s.encode()) % 7 == day % 7]
    print(f"상장사 {len(corps)}곳, 이번에 읽을 곳 {len(todo)}곳")
    codes = {s: old[s] for s in corps if s in old}
    stop = []

    def one(stock):
        if stop:
            return stock, None
        for attempt in range(3):
            try:
                d = json.loads(_get("company.json", {"crtfc_key": key, "corp_code": corps[stock]}))
                st = d.get("status")
                if st == "000":
                    return stock, (d.get("induty_code") or "").strip()
                if st == "020":
                    stop.append("DART 하루 조회 한도를 넘었습니다.")
                    return stock, None
                if st in ("010", "011", "012", "901"):
                    stop.append(f"DART 인증키 오류: {d.get('message')}")
                    return stock, None
                return stock, None
            except Exception:
                time.sleep(1 + attempt)
        return stock, None

    got = 0
    with ThreadPoolExecutor(max_workers=4) as ex:
        for stock, ksic in ex.map(one, todo):
            if ksic:
                codes[stock] = ksic
                got += 1
    if stop:
        print("멈춤:", stop[0])
    print(f"읽음 {got}곳, 저장 {len(codes)}곳")
    if not codes:
        raise SystemExit("업종 자료를 하나도 얻지 못했습니다.")
    os.makedirs(os.path.dirname(PATH), exist_ok=True)
    data = {"asof": datetime.now(KST).strftime("%Y-%m-%d %H:%M"), "source": "DART 기업개황 induty_code (표준산업분류)",
            "codes": dict(sorted(codes.items()))}
    with open(PATH, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, separators=(",", ":"))
    if stop and stop[0].startswith("DART 인증키"):
        raise SystemExit(stop[0])


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "collect":
        collect(full="--all" in sys.argv)
    else:
        print(__doc__)
