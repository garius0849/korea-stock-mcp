// 휴대폰 안에서 PDF를 만드는 작은 도구. 서버도, 바깥 라이브러리도 쓰지 않는다. report.js가 쓴다.
// 쪽마다 그릴 것(글, 선, 네모, 길, 동그라미, 링크)을 목록으로 모아 두고, 같은 목록을 두 군데에 그린다.
//   blob(): PDF 파일. 글은 진짜 글자(찾기·복사 됨), 그래프는 선이라 크게 봐도 또렷하다.
//   canvas(): 화면 미리보기.
// 글꼴은 assets/fonts/report-r.ttf, report-b.ttf(site/fonts/make_report_font.py). 쓴 글자만 골라 파일에 담는다.
// 좌표는 pt, 왼쪽 위가 (0,0).
(function (G) {
  'use strict';
  var W = 595.28, H = 841.89, KAPPA = 0.5523;

  // ---------- 글꼴 ----------
  function Font(buf) {
    var v = new DataView(buf), n = v.getUint16(4), t = {}, i;
    for (i = 0; i < n; i++) {
      var p = 12 + i * 16;
      t[String.fromCharCode(v.getUint8(p), v.getUint8(p + 1), v.getUint8(p + 2), v.getUint8(p + 3))] = { o: v.getUint32(p + 8), n: v.getUint32(p + 12) };
    }
    this.buf = buf; this.v = v; this.t = t;
    this.em = v.getUint16(t.head.o + 18);
    this.box = [36, 38, 40, 42].map(function (k) { return v.getInt16(t.head.o + k); });
    this.asc = v.getInt16(t.hhea.o + 4); this.desc = v.getInt16(t.hhea.o + 6);
    this.long = v.getInt16(t.head.o + 50) === 1; this.nh = v.getUint16(t.hhea.o + 34);
    this.map = this.cmap();
  }
  Font.prototype.cmap = function () {
    var v = this.v, o = this.t.cmap.o, n = v.getUint16(o + 2), m = {}, i, s;
    for (i = 0; i < n; i++) { // 유니코드 표(형식 4) 하나만 읽는다
      s = o + v.getUint32(o + 4 + i * 8 + 4);
      if (v.getUint16(s) !== 4) continue;
      var c = v.getUint16(s + 6) / 2, e = s + 14, st = e + c * 2 + 2, d = st + c * 2, r = d + c * 2;
      for (var k = 0; k < c; k++) {
        var a = v.getUint16(st + k * 2), b = v.getUint16(e + k * 2), dl = v.getUint16(d + k * 2), ro = v.getUint16(r + k * 2);
        for (var u = a; u <= b && u !== 0xffff; u++) {
          var g = ro ? v.getUint16(r + k * 2 + ro + (u - a) * 2) : u;
          if (g) g = (g + dl) & 0xffff;
          if (g) m[u] = g;
        }
      }
      break;
    }
    return m;
  };
  Font.prototype.adv = function (g) { return this.v.getUint16(this.t.hmtx.o + Math.min(g, this.nh - 1) * 4); };
  Font.prototype.lsb = function (g) { return this.v.getInt16(this.t.hmtx.o + (g < this.nh ? g * 4 + 2 : this.nh * 4 + (g - this.nh) * 2)); };
  Font.prototype.loca = function (g) { return this.long ? this.v.getUint32(this.t.loca.o + g * 4) : this.v.getUint16(this.t.loca.o + g * 2) * 2; };
  Font.prototype.bytes = function (tag) { return new Uint8Array(this.buf, this.t[tag].o, this.t[tag].n); };
  // 쓴 글자만 담은 트루타입 파일. gs: 원래 글자 번호 목록(0번 포함), 새 번호는 목록의 차례
  Font.prototype.subset = function (gs) {
    var self = this, n = gs.length, len = 0, off = [0];
    gs.forEach(function (g) { len += (self.loca(g + 1) - self.loca(g) + 3) & ~3; off.push(len); });
    var glyf = new Uint8Array(len), loca = new DataView(new ArrayBuffer(4 * (n + 1))), hmtx = new DataView(new ArrayBuffer(4 * n));
    gs.forEach(function (g, i) {
      glyf.set(new Uint8Array(self.buf, self.t.glyf.o + self.loca(g), self.loca(g + 1) - self.loca(g)), off[i]);
      hmtx.setUint16(i * 4, self.adv(g)); hmtx.setInt16(i * 4 + 2, self.lsb(g));
    });
    off.forEach(function (o, i) { loca.setUint32(i * 4, o); });
    var head = this.bytes('head').slice(), hhea = this.bytes('hhea').slice(), maxp = this.bytes('maxp').slice();
    var hv = new DataView(head.buffer); hv.setUint32(8, 0); hv.setInt16(50, 1);
    new DataView(hhea.buffer).setUint16(34, n); new DataView(maxp.buffer).setUint16(4, n);
    var T = [['glyf', glyf], ['head', head], ['hhea', hhea], ['hmtx', new Uint8Array(hmtx.buffer)], ['loca', new Uint8Array(loca.buffer)], ['maxp', maxp]];
    var at = 12 + T.length * 16, tot = at; T.forEach(function (x) { tot += (x[1].length + 3) & ~3; });
    var out = new Uint8Array(tot), o = new DataView(out.buffer), hp = 0;
    var sum = function (a, b) { var s = 0; for (var i = a; i < b; i += 4) s = (s + o.getUint32(i)) >>> 0; return s; };
    o.setUint32(0, 0x10000); o.setUint16(4, T.length); o.setUint16(6, 64); o.setUint16(8, 2); o.setUint16(10, T.length * 16 - 64);
    T.forEach(function (x, i) {
      out.set(x[1], at); if (x[0] === 'head') hp = at;
      var p = 12 + i * 16, l = (x[1].length + 3) & ~3;
      for (var k = 0; k < 4; k++) out[p + k] = x[0].charCodeAt(k);
      o.setUint32(p + 4, sum(at, at + l)); o.setUint32(p + 8, at); o.setUint32(p + 12, x[1].length);
      at += l;
    });
    o.setUint32(hp + 8, (0xB1B0AFBA - sum(0, tot)) >>> 0);
    return out;
  };

  var ready = null;
  function load(base) {
    if (ready) return ready;
    var one = function (f) {
      return fetch(base + f).then(function (r) { if (!r.ok) throw new Error('글꼴을 받지 못했습니다 (' + r.status + ')'); return r.arrayBuffer(); });
    };
    ready = Promise.all([one('report-r.ttf'), one('report-b.ttf')]).then(function (b) {
      var fonts = { r: new Font(b[0]), b: new Font(b[1]) };
      if (!G.FontFace || !G.document) return fonts;
      return Promise.all([new FontFace('KSReport', b[0], { weight: '400' }).load(), new FontFace('KSReport', b[1], { weight: '700' }).load()]).then(function (f) {
        f.forEach(function (x) { document.fonts.add(x); }); return fonts;
      });
    });
    ready.catch(function () { ready = null; }); // 다음에 다시 받을 수 있게
    return ready;
  }

  // ---------- 문서 ----------
  function Doc(fonts) { this.f = fonts; this.pages = []; this.p = null; }
  Doc.prototype.page = function () { this.p = []; this.pages.push(this.p); return this; };
  // 글꼴에 없는 글자는 비슷한 글자로 바꾸고(㎡ → m2), 그래도 없으면 그대로 두어 그림으로 넣는다
  Doc.prototype.clean = function (s) {
    var m = this.f.r.map, out = '';
    s = String(s == null ? '' : s).normalize('NFC').replace(/[\u318d\u2027\u30fb\uff65]/g, '·').replace(/[\s\u200b\ufeff]+/g, ' ');
    for (var ch of s) {
      if (m[ch.codePointAt(0)]) { out += ch; continue; }
      var k = ch.normalize('NFKC'), ok = k !== ch;
      for (var c of k) if (!m[c.codePointAt(0)]) ok = false;
      out += ok ? k : ch;
    }
    return out;
  };
  Doc.prototype.width = function (s, size, bold) {
    var f = bold ? this.f.b : this.f.r, w = 0;
    for (var ch of s) { var g = f.map[ch.codePointAt(0)]; w += g ? f.adv(g) : f.em; }
    return w / f.em * size;
  };
  // 폭에 맞춰 줄 나누기: 띄어쓰기에서 나누고, 한 낱말이 너무 길면 글자에서 나눈다
  Doc.prototype.wrap = function (s, size, w, bold) {
    var self = this, L = [], cur = '';
    this.clean(s).trim().split(' ').forEach(function (word) {
      var t = cur ? cur + ' ' + word : word;
      if (self.width(t, size, bold) <= w) { cur = t; return; }
      if (cur) L.push(cur);
      cur = '';
      for (var ch of word) { if (cur && self.width(cur + ch, size, bold) > w) { L.push(cur); cur = ''; } cur += ch; }
    });
    if (cur) L.push(cur);
    return L;
  };
  // o: {b 굵게, c 색, a 정렬 'l'|'c'|'r'}. y는 글자가 앉는 줄
  Doc.prototype.text = function (x, y, s, size, o) {
    o = o || {}; s = this.clean(s);
    var w = this.width(s, size, o.b);
    this.p.push({ k: 't', x: o.a === 'r' ? x - w : o.a === 'c' ? x - w / 2 : x, y: y, s: s, z: size, b: !!o.b, c: o.c || '#13201a' });
    return w;
  };
  Doc.prototype.line = function (x1, y1, x2, y2, c, w, dash) { this.p.push({ k: 'p', d: [['M', x1, y1], ['L', x2, y2]], s: c, w: w || 0.6, dash: dash }); };
  // pts: [[x,y],…]. o: {s 선색, f 채움색, w 굵기, dash, z 닫기, clip [x,y,w,h]}
  Doc.prototype.path = function (pts, o) {
    var d = pts.map(function (q, i) { return [i ? 'L' : 'M', q[0], q[1]]; }); if (o.z) d.push(['Z']);
    this.p.push({ k: 'p', d: d, s: o.s, f: o.f, w: o.w || 1, dash: o.dash, clip: o.clip });
  };
  Doc.prototype.rect = function (x, y, w, h, f, r) {
    r = Math.min(r || 0, w / 2, h / 2);
    var k = r * (1 - KAPPA), d = r ? [['M', x + r, y], ['L', x + w - r, y], ['C', x + w - k, y, x + w, y + k, x + w, y + r], ['L', x + w, y + h - r], ['C', x + w, y + h - k, x + w - k, y + h, x + w - r, y + h],
      ['L', x + r, y + h], ['C', x + k, y + h, x, y + h - k, x, y + h - r], ['L', x, y + r], ['C', x, y + k, x + k, y, x + r, y], ['Z']]
      : [['M', x, y], ['L', x + w, y], ['L', x + w, y + h], ['L', x, y + h], ['Z']];
    this.p.push({ k: 'p', d: d, f: f });
  };
  Doc.prototype.dot = function (x, y, r, f, s, w) {
    var k = r * KAPPA;
    this.p.push({ k: 'p', d: [['M', x + r, y], ['C', x + r, y + k, x + k, y + r, x, y + r], ['C', x - k, y + r, x - r, y + k, x - r, y], ['C', x - r, y - k, x - k, y - r, x, y - r], ['C', x + k, y - r, x + r, y - k, x + r, y], ['Z']], f: f, s: s, w: w });
  };
  Doc.prototype.link = function (x, y, w, h, url) { if (/^https:\/\/[\x21-\x7e]+$/.test(url || '')) this.p.push({ k: 'a', x: x, y: y, w: w, h: h, u: url }); };

  // ---------- 화면 미리보기 ----------
  Doc.prototype.canvas = function (i, wpx) {
    var cv = document.createElement('canvas'), k = wpx / W, x = cv.getContext('2d');
    cv.width = Math.round(wpx); cv.height = Math.round(H * k);
    x.fillStyle = '#fff'; x.fillRect(0, 0, cv.width, cv.height); x.scale(k, k);
    this.pages[i].forEach(function (o) {
      if (o.k === 't') { x.font = (o.b ? '700 ' : '400 ') + o.z + 'px KSReport,"Apple SD Gothic Neo",sans-serif'; x.fillStyle = o.c; x.fillText(o.s, o.x, o.y); return; }
      if (o.k !== 'p') return;
      x.save();
      if (o.clip) { x.beginPath(); x.rect.apply(x, o.clip); x.clip(); }
      x.beginPath();
      o.d.forEach(function (c) { if (c[0] === 'M') x.moveTo(c[1], c[2]); else if (c[0] === 'L') x.lineTo(c[1], c[2]); else if (c[0] === 'C') x.bezierCurveTo(c[1], c[2], c[3], c[4], c[5], c[6]); else x.closePath(); });
      if (o.f) { x.fillStyle = o.f; x.fill(); }
      if (o.s) { x.strokeStyle = o.s; x.lineWidth = o.w; x.lineJoin = 'round'; x.lineCap = o.dash ? 'butt' : 'round'; x.setLineDash(o.dash || []); x.stroke(); }
      x.restore();
    });
    return cv;
  };

  // ---------- PDF 파일 ----------
  var enc = new TextEncoder();
  function n2(v) { return String(Math.round(v * 100) / 100); }
  function rgb(c) { return [1, 3, 5].map(function (i) { return n2(parseInt(c.substr(i, 2), 16) / 255 * 1); }).join(' '); }
  function hex4(n) { return ('000' + n.toString(16)).slice(-4); }
  function utf16(s) { var h = ''; for (var i = 0; i < s.length; i++) h += hex4(s.charCodeAt(i)); return h; }
  function deflate(u8) {
    if (!G.CompressionStream) return Promise.resolve(null);
    return new Response(new Blob([u8]).stream().pipeThrough(new CompressionStream('deflate'))).arrayBuffer().then(function (b) { return new Uint8Array(b); }, function () { return null; });
  }
  // 글꼴에 없는 글자 한 자를 휴대폰 글꼴로 그린 그림(투명도만). 못 그리는 환경이면 null
  function glyphImage(ch, bold) {
    if (!G.document) return null;
    var S = 96, cv = document.createElement('canvas'), x; cv.width = cv.height = S; x = cv.getContext('2d', { willReadFrequently: true });
    x.font = (bold ? '700 ' : '400 ') + S * 0.8 + 'px "Apple SD Gothic Neo",sans-serif'; x.textAlign = 'center'; x.textBaseline = 'alphabetic';
    x.fillText(ch, S / 2, S * 0.8, S);
    var d = x.getImageData(0, 0, S, S).data, a = new Uint8Array(S * S);
    for (var i = 0; i < a.length; i++) a[i] = d[i * 4 + 3];
    return { n: S, a: a };
  }

  // meta: {title, date Date}
  Doc.prototype.blob = async function (meta) {
    var objs = [], doc = this; // objs[i] = 객체 번호 i+1의 내용(Uint8Array 조각들)
    function add(parts) { objs.push(parts); return objs.length; }
    async function stream(dict, u8) {
      var z = await deflate(u8), small = z && z.length < u8.length;
      return add([enc.encode('<<' + dict + (small ? '/Filter/FlateDecode' : '') + '/Length ' + (small ? z : u8).length + '>>stream\n'), small ? z : u8, enc.encode('\nendstream')]);
    }
    // 쓴 글자 모으기
    var used = { r: { gs: [0], id: {}, u: [''] }, b: { gs: [0], id: {}, u: [''] } }, imgs = {}, xobj = '';
    function gid(k, ch) {
      var g = doc.f[k].map[ch.codePointAt(0)], U = used[k];
      if (!g) return -1;
      if (U.id[g] == null) { U.id[g] = U.gs.length; U.gs.push(g); U.u.push(ch); }
      return U.id[g];
    }
    var pageStreams = [];
    for (var pg of this.pages) {
      var s = '1 j\n', ann = [];
      for (var o of pg) {
        if (o.k === 'a') { ann.push(o); continue; }
        if (o.k === 't') {
          var f = o.b ? 'b' : 'r', x = o.x, run = '', rx = x;
          var flush = function () { if (run) s += 'BT /F' + f + ' ' + n2(o.z) + ' Tf ' + rgb(o.c) + ' rg 1 0 0 1 ' + n2(rx) + ' ' + n2(H - o.y) + ' Tm <' + run + '> Tj ET\n'; run = ''; };
          for (var ch of o.s) {
            var g = gid(f, ch);
            if (g >= 0) { if (!run) rx = x; run += hex4(g); x += this.f[f].adv(used[f].gs[g]) / this.f[f].em * o.z; continue; }
            flush();
            var key = f + ch + o.c;
            if (!(key in imgs)) {
              var im = glyphImage(ch, o.b); imgs[key] = null;
              if (im) {
                var m = await stream('/Type/XObject/Subtype/Image/Width ' + im.n + '/Height ' + im.n + '/ColorSpace/DeviceGray/BitsPerComponent 8', im.a);
                var px = new Uint8Array(3); px.set([1, 3, 5].map(function (i) { return parseInt(o.c.substr(i, 2), 16); }));
                imgs[key] = 'I' + m; xobj += '/I' + m + ' ' + (await stream('/Type/XObject/Subtype/Image/Width 1/Height 1/ColorSpace/DeviceRGB/BitsPerComponent 8/SMask ' + m + ' 0 R', px)) + ' 0 R';
              }
            }
            // 찾기·복사가 되도록 원래 글자를 함께 적는다
            var side = o.z * 1.25;
            if (imgs[key]) s += '/Span<</ActualText<feff' + utf16(ch) + '>>>BDC q ' + n2(side) + ' 0 0 ' + n2(side) + ' ' + n2(x - o.z * 0.125) + ' ' + n2(H - o.y - side * 0.2) + ' cm /' + imgs[key] + ' Do Q EMC\n';
            x += o.z;
          }
          flush();
          continue;
        }
        s += 'q ';
        if (o.clip) s += n2(o.clip[0]) + ' ' + n2(H - o.clip[1] - o.clip[3]) + ' ' + n2(o.clip[2]) + ' ' + n2(o.clip[3]) + ' re W n ';
        if (o.f) s += rgb(o.f) + ' rg ';
        if (o.s) s += rgb(o.s) + ' RG ' + n2(o.w) + ' w ' + (o.dash ? '0 J [' + o.dash.join(' ') + '] 0 d ' : '1 J ');
        o.d.forEach(function (c) {
          if (c[0] === 'Z') { s += 'h '; return; }
          for (var i = 1; i < c.length; i += 2) s += n2(c[i]) + ' ' + n2(H - c[i + 1]) + ' ';
          s += c[0] === 'M' ? 'm ' : c[0] === 'L' ? 'l ' : 'c ';
        });
        s += (o.f && o.s ? 'B' : o.f ? 'f' : 'S') + ' Q\n';
      }
      pageStreams.push([s, ann]);
    }
    // 글꼴
    var fr = '';
    for (var k of ['r', 'b']) {
      var F = this.f[k], U = used[k], q = 1000 / F.em, name = 'KSRPT' + (k === 'r' ? 'A' : 'B') + '+WantedSans-' + (k === 'r' ? 'Regular' : 'Bold'), sub = F.subset(U.gs);
      var file = await stream('/Length1 ' + sub.length, sub);
      var desc = add('<</Type/FontDescriptor/FontName/' + name + '/Flags 4/FontBBox[' + F.box.map(function (v) { return Math.round(v * q); }).join(' ') + ']/ItalicAngle 0/Ascent ' + Math.round(F.asc * q) + '/Descent ' + Math.round(F.desc * q) + '/CapHeight 720/StemV ' + (k === 'r' ? 80 : 140) + '/FontFile2 ' + file + ' 0 R>>');
      var cid = add('<</Type/Font/Subtype/CIDFontType2/BaseFont/' + name + '/CIDSystemInfo<</Registry(Adobe)/Ordering(Identity)/Supplement 0>>/FontDescriptor ' + desc + ' 0 R/CIDToGIDMap/Identity/DW 1000/W[0[' + U.gs.map(function (g) { return Math.round(F.adv(g) * q); }).join(' ') + ']]>>');
      var bf = '';
      for (var i = 1; i < U.gs.length; i += 100) { var part = U.u.slice(i, i + 100); bf += part.length + ' beginbfchar\n' + part.map(function (c, j) { return '<' + hex4(i + j) + '> <' + utf16(c) + '>\n'; }).join('') + 'endbfchar\n'; }
      var tu = await stream('', enc.encode('/CIDInit /ProcSet findresource begin\n12 dict begin\nbegincmap\n/CIDSystemInfo <</Registry (Adobe) /Ordering (UCS) /Supplement 0>> def\n/CMapName /Adobe-Identity-UCS def\n/CMapType 2 def\n1 begincodespacerange\n<0000> <ffff>\nendcodespacerange\n' + bf + 'endcmap\nCMapName currentdict /CMap defineresource pop\nend\nend\n'));
      fr += '/F' + k + ' ' + add('<</Type/Font/Subtype/Type0/BaseFont/' + name + '/Encoding/Identity-H/DescendantFonts[' + cid + ' 0 R]/ToUnicode ' + tu + ' 0 R>>') + ' 0 R';
    }
    var res = add('<</Font<<' + fr + '>>' + (xobj ? '/XObject<<' + xobj + '>>' : '') + '>>'), kids = [], tree = objs.length + 1; add('');
    for (var P of pageStreams) {
      var c = await stream('', enc.encode(P[0]));
      var as = P[1].map(function (a) { return add('<</Type/Annot/Subtype/Link/Rect[' + [a.x, H - a.y - a.h, a.x + a.w, H - a.y].map(n2).join(' ') + ']/Border[0 0 0]/A<</S/URI/URI(' + a.u.replace(/[\\()]/g, '\\$&') + ')>>>>') + ' 0 R'; });
      kids.push(add('<</Type/Page/Parent ' + tree + ' 0 R/MediaBox[0 0 ' + W + ' ' + H + ']/Resources ' + res + ' 0 R/Contents ' + c + ' 0 R' + (as.length ? '/Annots[' + as.join(' ') + ']' : '') + '>>') + ' 0 R');
    }
    objs[tree - 1] = '<</Type/Pages/Count ' + kids.length + '/Kids[' + kids.join(' ') + ']>>';
    var root = add('<</Type/Catalog/Pages ' + tree + ' 0 R/Lang(ko-KR)/ViewerPreferences<</DisplayDocTitle true>>>>');
    var info = add('<</Title<feff' + utf16(meta.title) + '>/Creator<feff' + utf16(meta.creator || '') + '>/CreationDate(D:' + meta.date.toISOString().replace(/[-:T]/g, '').slice(0, 14) + 'Z)>>');
    // 파일로 잇기
    var out = [], at = 0, pos = [], push = function (u) { if (typeof u === 'string') u = enc.encode(u); out.push(u); at += u.length; };
    push('%PDF-1.7\n'); push(new Uint8Array([37, 226, 227, 207, 211, 10]));
    objs.forEach(function (b, i) { pos.push(at); push((i + 1) + ' 0 obj\n'); (Array.isArray(b) ? b : [b]).forEach(push); push('\nendobj\n'); });
    var x0 = at;
    push('xref\n0 ' + (objs.length + 1) + '\n0000000000 65535 f \n' + pos.map(function (p) { return ('000000000' + p).slice(-10) + ' 00000 n \n'; }).join('') + 'trailer\n<</Size ' + (objs.length + 1) + '/Root ' + root + ' 0 R/Info ' + info + ' 0 R>>\nstartxref\n' + x0 + '\n%%EOF\n');
    return new Blob(out, { type: 'application/pdf' });
  };

  G.KSPdf = { W: W, H: H, Font: Font, Doc: Doc, load: load };
})(typeof window !== 'undefined' ? window : globalThis);
