"""get_profitability 결과(JSON)를 site/data/fin.json 형식으로 바꾼다. site/update_rank.py가 쓴다.

손으로 한 종목만 넣을 때: python3 site/add_fin.py <종목코드> <get_profitability 결과를 저장한 json 파일> "2025년 사업보고서"
"""
import json, os, sys

HERE = os.path.dirname(os.path.abspath(__file__))
P = os.path.join(HERE, "data", "fin.json")
SKIP = "특별히 경고할 만한 신호는 없습니다."


def convert(code, raw, basis):
    fs = "별도" if "별도" in raw.get("기준", "") else "연결"
    ys = []
    for p in reversed(raw["기간별"]):
        a, k = p["금액(억원)"], p["지표"]
        ni = a.get("지배주주순이익", a.get("당기순이익"))
        ys.append([int(p["기간"][:4]), a.get("매출액"), a.get("영업이익"), ni,
                   a.get("영업현금흐름"), a.get("FCF"), k.get("영업이익률(%)"), k.get("부채비율(%)")])
    notes = [n.replace("됐습니다.", "됨").replace("넘습니다.", "넘음").rstrip(".")
             for n in raw.get("눈여겨볼 점") or [] if n != SKIP]
    if fs == "별도":
        notes.append("별도재무제표 기준")
    return {"name": raw.get("회사", code), "basis": basis, "fs": fs, "y": ys, "n": notes}


if __name__ == "__main__":
    code, raw_path, basis = sys.argv[1], sys.argv[2], sys.argv[3]
    fin = json.load(open(P, encoding="utf-8"))
    fin[code] = convert(code, json.load(open(raw_path, encoding="utf-8")), basis)
    json.dump(fin, open(P, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print("saved", code, fin[code]["name"], [y[0] for y in fin[code]["y"]])
