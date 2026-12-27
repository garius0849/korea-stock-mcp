"""PDF 리포트에 넣는 글꼴 만들기 (한 번만 돌리면 된다. 결과 report-r.ttf, report-b.ttf를 저장소에 둔다)

Wanted Sans(SIL OFL 1.1, OFL.txt)에서 자주 쓰는 글자만 남긴다. site/pdf.js가 글자 모양을 쉽게 골라 담도록
겹글자(composite)를 풀고, 숫자는 폭이 같은 모양(tnum)으로 바꾸고, 화면용 보정 정보는 뺀다.
여기에 없는 글자는 pdf.js가 휴대폰 글꼴로 그려 그림으로 넣는다.

쓰는 법: python site/fonts/make_report_font.py <WantedSans-Regular.ttf> <WantedSans-Bold.ttf>
필요: pip install fonttools, 원본은 npm 꾸러미 wanted-sans 1.0.3의 fonts/ttf/
"""
import os
import sys

from fontTools.pens.recordingPen import DecomposingRecordingPen
from fontTools.pens.ttGlyphPen import TTGlyphPen
from fontTools.subset import Options, Subsetter
from fontTools.ttLib import TTFont

HERE = os.path.dirname(os.path.abspath(__file__))


def ksx1001():
    """완성형 한글 2,350자."""
    out = []
    for hi in range(0xB0, 0xC9):
        for lo in range(0xA1, 0xFF):
            out.append(ord(bytes([hi, lo]).decode("euc-kr")))
    return out


def tnum(font):
    """숫자 → 폭이 같은 숫자 글자 이름."""
    gsub, out = font["GSUB"].table, {}
    for fr in gsub.FeatureList.FeatureRecord:
        if fr.FeatureTag != "tnum":
            continue
        for i in fr.Feature.LookupListIndex:
            for st in gsub.LookupList.Lookup[i].SubTable:
                st = getattr(st, "ExtSubTable", st)
                out.update(getattr(st, "mapping", {}))
    return out


def make(src, dst):
    f = TTFont(src)
    sub = tnum(f)
    for t in f["cmap"].tables:
        if t.isUnicode():
            for u in range(0x30, 0x3A):
                if t.cmap.get(u) in sub:
                    t.cmap[u] = sub[t.cmap[u]]
    have = f.getBestCmap()
    want = [u for u in [*range(0x20, 0x7F), *range(0xA0, 0x100), *range(0x2000, 0x2E00), *range(0x3000, 0x3300), *ksx1001()] if u in have]
    o = Options()
    o.hinting, o.layout_features, o.notdef_outline, o.name_IDs = False, [], True, [0, 1, 2, 4, 5, 6, 13, 14]
    o.drop_tables += ["GSUB", "GPOS", "GDEF", "DSIG"]
    s = Subsetter(o)
    s.populate(unicodes=want)
    s.subset(f)
    gs = f.getGlyphSet()
    for g in f.getGlyphOrder():
        if f["glyf"][g].isComposite():
            rec, pen = DecomposingRecordingPen(gs), TTGlyphPen(None)
            gs[g].draw(rec)
            rec.replay(pen)
            f["glyf"][g] = pen.glyph()
    # 겹글자를 풀고 나면 아무 데서도 쓰지 않는 조각이 남는다
    s = Subsetter(o)
    s.populate(unicodes=want)
    s.subset(f)
    f.save(dst)
    d = [f["hmtx"][f.getBestCmap()[u]][0] for u in range(0x30, 0x3A)]
    print(dst, os.path.getsize(dst), "bytes", len(f.getGlyphOrder()), "glyphs, 숫자 폭", set(d),
          "겹글자", sum(f["glyf"][g].isComposite() for g in f.getGlyphOrder()))


if __name__ == "__main__":
    make(sys.argv[1], os.path.join(HERE, "report-r.ttf"))
    make(sys.argv[2], os.path.join(HERE, "report-b.ttf"))
