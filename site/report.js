// PDF 리포트: 회사를 고르면 종목 리뷰와 같은 자료를 받아 휴대폰 안에서 A4 PDF로 만든다(pdf.js).
// 회사 찾기, 서버 부르기, 한 줄 요약 문장은 review.js 것을 그대로 쓴다. 화면(report.html)에서 이 파일이 먼저 실리고,
// 회사를 고르면 review.js가 KSReport.open(종목코드, 도구들)을 부른다. 매수·매도 의견은 넣지 않는다.
(function () {
  'use strict';
  var P = window.KSPdf, K, out, turn = 0;
  var INK = '#13201a', MUT = '#56635c', LINE = '#dce4e0', EM = '#00744f', HEAD = '#0f3d2e', PANEL = '#f1f5f3', WARN = '#c93526', UP = '#d0342a', DN = '#2a5bc0';
  var L = 44, CW = P.W - L * 2, TOP = 62, BOT = P.H - 52;
  var KINDS = [['summary', '시세와 지표'], ['price', '주가'], ['profile', '회사 개요와 상장 기준'], ['trend', '재무 추세'], ['fin', '현금흐름'], ['pstats', '주가 통계'],
    ['position', '시장 안 위치'], ['peers', '동종 회사 비교'], ['capital', '전환사채와 유상증자'], ['holders', '대주주와 공시'], ['anomaly', '회계 점검']];
  function $(s, e) { return (e || document).querySelector(s); }
  function has(v) { return v != null && v !== ''; }
  // 음수 기호는 −로 통일하고, 반올림해 0이 되는 작은 값은 '-0' 대신 소수 한 자리까지(그래도 0이면 0)
  function fmt(v, d) {
    var n = K.num(v); if (n == null) return '–';
    var t = K.fmt(n, d); if (n && /^-?0$/.test(t)) t = K.fmt(n, 1);
    return /^-[0.]+$/.test(t) ? t.slice(1) : t.replace('-', '−');
  }
  function neg(v, d) { return /^−/.test(fmt(v, d)); }

  // ---------- 쪽 위에 차례로 쌓기 ----------
  // g: 간격 단계. 마지막 쪽에 몇 줄만 남으면 build가 다른 단계로 다시 쌓는다
  var GAP = [{ sec: 20, row: 6, lh: 1.55, cell: 128, px: 168 }, { sec: 15, row: 4.5, lh: 1.48, cell: 114, px: 152 }, { sec: 12, row: 3.5, lh: 1.42, cell: 102, px: 138 }, { sec: 28, row: 8, lh: 1.62, cell: 140, px: 186 }];
  function Flow(fonts, name, g) { this.d = new P.Doc(fonts); this.name = name; this.g = GAP[g || 0]; this.d.page(); this.y = 0; }
  Flow.prototype = {
    next: function () { this.d.page(); this.d.text(L, 36, this.name, 8.5, { c: MUT }); this.d.line(L, 44, L + CW, 44, LINE); this.y = TOP; },
    need: function (h) { if (this.y + h > BOT) this.next(); },
    // 절 제목. h: 제목 바로 아래에 함께 있어야 할 높이
    sec: function (t, sub, h) {
      if (this.y > TOP) this.y += this.g.sec;
      this.need(34 + (h || 40));
      this.d.text(L, this.y + 13, t, 14, { b: 1 });
      if (sub) this.d.text(L + CW, this.y + 13, sub, 8, { c: MUT, a: 'r' });
      this.d.line(L, this.y + 21, L + CW, this.y + 21, INK, 0.9);
      this.y += 32;
    },
    sub: function (t, h) { this.y += 5; this.need(16 + (h || 14)); this.d.text(L, this.y + 9, t, 10, { b: 1 }); this.y += 17; },
    para: function (s, o) {
      o = o || {}; var z = o.z || 9.5, lh = z * this.g.lh, x = L + (o.x || 0), f = this;
      var A = this.d.wrap(s, z, o.w || CW - (o.x || 0), o.b);
      this.need(lh * Math.min(4, A.length)); // 짧은 문단은 쪽 사이에서 끊지 않는다
      A.forEach(function (t, i) {
        f.need(lh); if (!i && o.dot) f.d.dot(x - 7, f.y + lh * 0.72 - z * 0.33, 1.6, o.dot);
        f.d.text(x, f.y + lh * 0.72, t, z, { c: o.c, b: o.b }); f.y += lh;
      });
      this.y += o.gap == null ? 3 : o.gap;
    },
    list: function (A, warn) { var f = this; (A || []).forEach(function (t) { f.para(t, { x: 10, dot: warn ? WARN : EM, c: warn ? WARN : INK, gap: 1.5 }); }); this.y += 3; },
    note: function (s) { this.para(s, { z: 8, c: MUT }); },
    // 이름표와 값을 두 줄(칸)로
    kv: function (A, cols) {
      var f = this, w = CW / (cols || 2), lw = 84; A = A.filter(function (a) { return a && has(a[1]); });
      for (var i = 0; i < A.length; i += cols || 2) {
        var row = A.slice(i, i + (cols || 2)).map(function (a) { return [a[0], f.d.wrap(a[1], 9.5, w - lw - 10), a[2]]; });
        var h = Math.max.apply(null, row.map(function (r) { return r[1].length; })) * 14 + 5;
        f.need(h);
        row.forEach(function (r, j) { f.d.text(L + w * j, f.y + 11, r[0], 8.5, { c: MUT }); r[1].forEach(function (t, k) { f.d.text(L + w * j + lw, f.y + 11 + k * 14, t, 9.5, { c: r[2] || INK }); }); });
        f.d.line(L, f.y + h, L + CW, f.y + h, LINE, 0.5); f.y += h + 1;
      }
      this.y += 6;
    },
    // cols: [[제목, 폭, 정렬]]. 칸은 글이나 {t 글, c 색, b 굵게, u 링크}
    table: function (cols, rows) {
      var f = this, z = 9, tw = cols.reduce(function (a, c) { return a + c[1]; }, 0), xs = [], x = L;
      cols.forEach(function (c) { xs.push(x); x += c[1] / tw * CW; }); xs.push(x);
      var ind = function (j) { return j && cols[j][2] !== 'r' && cols[j - 1][2] === 'r' ? 20 : 5; }; // 오른쪽으로 붙인 숫자 옆의 글은 조금 띄운다
      var cell = function (j, t, y, o) { var r = cols[j][2] === 'r'; f.d.text(r ? xs[j + 1] - 5 : xs[j] + ind(j), y, t, z, { c: o.c, b: o.b, a: r ? 'r' : 'l' }); };
      var head = function () { f.d.rect(L, f.y, CW, 18, PANEL); cols.forEach(function (c, j) { f.d.text(c[2] === 'r' ? xs[j + 1] - 5 : xs[j] + ind(j), f.y + 12.3, c[0], 8, { c: MUT, a: c[2] === 'r' ? 'r' : 'l' }); }); f.y += 18; };
      this.need(18 + 34); head();
      rows.forEach(function (r, i) {
        var C = r.map(function (c, j) { c = c && typeof c === 'object' ? c : { t: c }; return { l: f.d.wrap(has(c.t) ? c.t : '–', z, xs[j + 1] - xs[j] - 5 - ind(j), c.b), o: c }; });
        var h = Math.max.apply(null, C.map(function (c) { return c.l.length; })) * 12.5 + f.g.row, n = f.d.pages.length;
        f.need(h + (i === rows.length - 1 ? 34 : 0)); // 표 바로 아래 설명 한두 줄이 다음 쪽에 혼자 남지 않게 if (f.d.pages.length > n) head();
        C.forEach(function (c, j) { c.l.forEach(function (t, k) { cell(j, t, f.y + 12 + k * 12.5, c.o); }); if (c.o.u) f.d.link(xs[j], f.y, xs[j + 1] - xs[j], h, c.o.u); });
        f.d.line(L, f.y + h, L + CW, f.y + h, LINE, 0.5); f.y += h;
      });
      this.y += 8;
    }
  };

  // ---------- 그래프 ----------
  function ticks(lo, hi, n) {
    if (hi === lo) { hi += 1; lo -= 1; }
    var s = Math.pow(10, Math.floor(Math.log10((hi - lo) / n))), e = (hi - lo) / n / s, t = []; s = Math.max(1, s * (e >= 7.5 ? 10 : e >= 3.5 ? 5 : e >= 1.5 ? 2 : 1)); // 주가 눈금은 1원보다 잘게 나누지 않는다
    for (var v = Math.floor(lo / s) * s; v <= Math.ceil(hi / s) * s + s / 2; v += s) t.push(Math.round(v / s) * s);
    return t;
  }
  function priceChart(f, R) {
    var d = f.d, h = f.g.px, vb = 30, w = CW - 46, x0 = L, y0 = f.y + 10, c = R.map(function (r) { return r[1]; });
    var T = ticks(Math.min.apply(null, c), Math.max.apply(null, c), 4), a = T[0], b = T[T.length - 1], ph = h - vb - 26;
    var X = function (i) { return x0 + i / Math.max(1, R.length - 1) * w; }, Y = function (v) { return y0 + (b - v) / (b - a) * ph; };
    var col = c[c.length - 1] >= c[0] ? UP : DN, dx = w / Math.max(1, R.length - 1), base = y0 + ph + vb;
    for (var i = 0; i < R.length; i++) if (!R[i][2]) { var j = i; while (j + 1 < R.length && !R[j + 1][2]) j++; d.rect(Math.max(x0, X(i) - dx / 2), y0, Math.max(1, (j - i + 1) * dx), ph + vb, '#e9efec'); i = j; }
    T.forEach(function (v) { d.line(x0, Y(v), x0 + w, Y(v), LINE, 0.5); d.text(x0 + w + 6, Y(v) + 3, fmt(v), 8, { c: MUT }); });
    var vm = Math.max.apply(null, R.map(function (r) { return r[2] || 0; })) || 1;
    R.forEach(function (r, i) { var q = (r[2] || 0) / vm * (vb - 8); var bw = Math.min(8, dx * 0.7); if (q > 0.1) d.rect(Math.min(Math.max(X(i) - bw / 2, x0), x0 + w - bw), base - q, bw, q, '#b9c9c1'); });
    d.path(R.map(function (r, i) { return [X(i), Y(r[1])]; }), { s: col, w: 1.4 });
    var hi = c.indexOf(Math.max.apply(null, c)), lo = c.indexOf(Math.min.apply(null, c));
    [[hi, '최고 ', -6], [lo, '최저 ', 12]].forEach(function (m) { d.dot(X(m[0]), Y(c[m[0]]), 2, col); d.text(Math.min(Math.max(X(m[0]), x0 + 34), x0 + w - 34), Y(c[m[0]]) + m[2], m[1] + fmt(c[m[0]]), 8, { b: 1, a: 'c' }); });
    d.text(x0, y0 + ph + 8, '거래량', 7, { c: MUT });
    [[0, 'l'], [Math.floor(R.length / 2), 'c'], [R.length - 1, 'r']].forEach(function (m) { d.text(X(m[0]), base + 12, K.ymd(R[m[0]][0]), 8, { c: MUT, a: m[1] }); });
    f.y += h + 6;
  }
  // 추세선 한 칸. 0 위는 초록, 아래는 빨강. ttm: 마지막이 '최근 1년'이면 점선과 빈 점
  function trendCell(f, x, y, w, h, name, xs, V, o) {
    var d = f.d, ok = V.filter(function (v) { return v != null; }), pct = o.unit === '%', jo = !pct && ok.some(function (v) { return Math.abs(v) >= 1e5; });
    d.rect(x, y, w, h, PANEL, 8);
    d.text(x + 12, y + 17, name + (pct ? ' (%)' : jo ? ' (조 원)' : ' (억 원)'), 9.5, { b: 1 });
    var gw = (w - 16) / xs.length, X = function (i) { return x + 8 + gw * (i + 0.5); };
    xs.forEach(function (t, i) { d.text(X(i), y + h - 8, t, 7.5, { c: MUT, a: 'c' }); });
    if (!ok.length) { d.text(x + w / 2, y + h / 2 + 4, '자료 없음', 9, { c: MUT, a: 'c' }); return; }
    var hi = Math.max(0, Math.max.apply(null, ok)), lo = Math.min(0, Math.min.apply(null, ok)); if (hi === lo) hi = 1;
    var t0 = y + 40, t1 = y + h - 32, Y = function (v) { return t0 + (hi - v) / (hi - lo) * (t1 - t0); }, z = Y(0);
    d.line(x + 8, z, x + w - 8, z, '#9aa8a1', 0.6);
    for (var i = 1; i < V.length; i++) if (V[i] != null && V[i - 1] != null) [[EM, y, z - y, 1], [WARN, z, y + h - z, -1]].forEach(function (c) {
      if (V[i] * c[3] <= 0 && V[i - 1] * c[3] <= 0) return;
      d.path([[X(i - 1), Y(V[i - 1])], [X(i), Y(V[i])]], { s: c[0], w: 1.6, clip: [x, c[1], w, c[2]], dash: o.ttm && i === V.length - 1 ? [3, 2.5] : null });
    });
    V.forEach(function (v, i) {
      if (v == null) { d.text(X(i), z - 4, '없음', 7.5, { c: MUT, a: 'c' }); return; }
      var a = V[i - 1], b = V[i + 1], dip = (a != null || b != null) && (a == null || v < a) && (b == null || v < b) && (v < 0 || Y(v) + 14 < z), c = v < 0 ? WARN : EM, open = o.ttm && i === V.length - 1;
      d.dot(X(i), Y(v), 2.5, open ? PANEL : c, open ? c : null, 1.3);
      d.text(X(i), Y(v) + (dip ? 11.5 : -6), pct ? fmt(v, 1) : jo ? fmt(v / 1e4, 1) : fmt(v), 8, { b: 1, a: 'c', c: v < 0 ? WARN : INK });
    });
  }

  // ---------- 리포트 내용 ----------
  function layout(fonts, code, D, E, g) {
    var num = K.num, sg = K.sg, eok = function (v) { return K.eok(v).replace('-', '−'); }, ymd = K.ymd, s = D.summary || {}, pr = D.profile || {}, facts = { code: code };
    var name = s.name || pr.name || (D.price || {}).name || code, now = new Date(Date.now() + 9 * 36e5).toISOString(), day = now.slice(0, 10).split('-').map(Number).join('. ') + '.';
    var mkt = K.mk(s.market) || pr.market || '', cap = num(s.cap), op = num(s.op), ni = num(s.ni), eq = num(s.eq);
    if (!(cap > 0)) cap = num((pr.listing || {})['시가총액(억 원)']); if (!(cap > 0)) cap = null;
    var f = new Flow(fonts, name + ' ' + code + ' · 종목 리포트', g), d = f.d;
    // 404는 그 회사에 자료가 없다는 뜻, 나머지는 받는 데 실패한 것
    var gone = function (k) { var e = E[k]; return e && e.status !== 404 ? '자료를 받지 못해 비워 두었습니다.' : '이 회사는 자료가 없습니다. 최근에 상장했거나 금융업이면 없을 수 있습니다.'; };
    // 서버 안내문에서 개발자용 문장(영어 이름이 든 것)은 뺀다
    var tidy = function (t) { return String(t || '').split(/(?<=\.)\s+/).filter(function (x) { return !/[a-z_]{4,}/.test(x); }).join(' ') || '계산하지 못했습니다.'; };
    // 화면 글(해요체)을 문서 말투로
    var stiff = function (t) { return String(t || '').replace(/(이에|예)요/g, '입니다').replace(/돼요/g, '됩니다').replace(/([가-힣])[어아]요/g, '$1습니다').replace(/져요/g, '집니다'); };
    // 해만 다르고 말이 같은 줄은 '2021·2022년 …' 한 줄로
    var byYear = function (A) {
      var at = {}, R = [];
      A.forEach(function (t) { var m = /^(\d{4})년 (.+)$/.exec(t); if (m && at[m[2]] != null) R[at[m[2]]].y.push(m[1]); else { if (m) at[m[2]] = R.length; R.push(m ? { y: [m[1]], t: m[2] } : { t: t }); } });
      return R.map(function (r) { return r.y ? r.y.join('·') + '년 ' + r.t : r.t; });
    };
    // 한 절이 잘못돼도 나머지는 나오게
    function part(kind, title, sub, h, fn) {
      if (!D[kind]) { f.sec(title, '', 20); f.para(gone(kind), { c: MUT }); return; }
      f.sec(title, sub, h);
      var n = f.d.p.length, pgs = f.d.pages.length;
      try { fn(D[kind]); } catch (e) { if (f.d.pages.length === pgs) f.d.p.length = n; f.para('정리하지 못했습니다: ' + e.message, { c: MUT }); }
    }

    // 머리
    d.rect(0, 0, P.W, 128, HEAD);
    d.dot(L + 5, 29, 4.2, null, '#7fe0b8', 1.8); d.dot(L + 5, 29, 1.6, '#7fe0b8');
    d.text(L + 16, 32.5, '저평가 주식찾기', 10, { b: 1, c: '#ffffff' });
    d.text(L + CW, 32.5, '종목 리포트 · ' + day + ' 만듦', 9, { c: '#a9c6ba', a: 'r' });
    var px = num(s.price), up = num(s.chg), pw = px == null ? 0 : d.width(fmt(px) + '원', 22, 1);
    if (px == null && D.price && D.price.rows.length) { px = D.price.rows[D.price.rows.length - 1][1]; pw = d.width(fmt(px) + '원', 22, 1); }
    var nz = 26; while (nz > 13 && d.width(d.clean(name), nz, 1) > CW - pw - 24) nz -= 1;
    d.text(L, 82, name, nz, { b: 1, c: '#ffffff' });
    d.text(L, 104, [code, mkt, s.ind || pr.ind, s.fs ? s.fs + '재무제표' : ''].filter(Boolean).join('  ·  '), 9.5, { c: '#a9c6ba' });
    if (px != null) d.text(L + CW, 82, fmt(px) + '원', 22, { b: 1, c: '#ffffff', a: 'r' });
    d.text(L + CW, 104, (up != null ? (up > 0 ? '+' : up < 0 ? '−' : '') + fmt(Math.abs(up), 2) + '%  ·  ' : '') + (s.traded_at ? '시세 ' + String(s.traded_at).slice(0, 16).replace('T', ' ').replace(/-/g, '.') : ''), 9.5, { c: '#a9c6ba', a: 'r' });
    f.y = 144;

    // 핵심 지표
    var ratio = function (b, bad) { return b == null || cap == null ? '–' : b > 0 ? fmt(cap / b, 2) + '배' : bad; };
    var KP = [['시가총액', cap == null ? '–' : eok(cap)], ['PER', ratio(ni, '적자')], ['PBR', ratio(eq, '자본잠식')], ['POR', ratio(op, '영업적자')], ['영업ROE', op != null && eq > 0 ? fmt(op / eq * 100, 1) + '%' : '–'], ['부채비율', num(s.debt_ratio) == null ? '–' : fmt(s.debt_ratio, 1) + '%']];
    KP.forEach(function (k, i) { var w = (CW - 40) / 6, x = L + i * (w + 8); d.rect(x, f.y, w, 46, PANEL, 7); d.text(x + w / 2, f.y + 21, k[1], 12.5, { b: 1, a: 'c' }); d.text(x + w / 2, f.y + 36, k[0], 8, { c: MUT, a: 'c' }); });
    f.y += 56;
    if (D.summary) {
      f.note([s.fiscal, s.sales != null ? '매출 ' + eok(s.sales) + ' 원, 영업이익 ' + eok(op) + ' 원, 순이익 ' + eok(ni) + ' 원' : ''].filter(Boolean).join(' · '));
      var how = K.howText(s); if (how) f.note(how);
    } else f.para('시세와 지표: ' + gone('summary'), { c: MUT });

    // 한 줄 요약에 쓸 사실 모으기 (review.js의 summarize와 같은 이름)
    facts.name = name; facts.cap = cap; facts.market = mkt; facts.ind = s.ind || pr.ind;
    var TR = D.trend || {}, TY = TR['연도별'] || [], TS = TR['요약'] || {}, last = TY[TY.length - 1];
    if (last) facts.trend = { wins: TS['영업흑자 연수'], year: last['연도'], sales: num(last['매출액']), g: num(last['매출 증가율(%)']), op: num(last['영업이익']) };
    var C = D.capital || {}, dil = C.dilution || {}, cb = C.cb || {}, CR = cb['회차별'] || [], DX = window.KSValue.dilution(C), b0 = DX && DX.base, b1 = DX && DX.total;
    if (DX) { facts.dil = DX.pct; facts.cbn = DX.count; facts.cbw = DX.wait.length; }
    var HO = (D.holders || {}).holders || {}, HM = HO['최대주주 현황'] || {}, HL = (HM['명단'] || []).slice().sort(function (a, b) { return (num(b['지분율(%)']) || 0) - (num(a['지분율(%)']) || 0); });
    var hsum = HL.reduce(function (a, r) { return a + (num(r['지분율(%)']) || 0); }, 0);
    if (HL.length) facts.major = { name: HL[0]['이름'], pct: num(HL[0]['지분율(%)']), sum: hsum };
    var LI = pr.listing || {}, PD = pr.predict || {}; facts.listing = LI['판정']; facts.kwan = PD.error ? 0 : (PD['최근 관리종목 관련 공시'] || []).length;
    var AC = (D.anomaly || {})['점검 결과'] || [], AW = AC.filter(function (c) { return c['판정'] === '주의'; });
    if (D.anomaly) facts.anom = { n: AW.length, all: AC.length };
    var DS = (D.holders || {}).disclosures, IM = Array.isArray(DS) ? DS.filter(function (x) { return K.KEY.test(x['제목'] || ''); }) : [];
    facts.warnDisc = IM.filter(function (x) { return K.WARN.test(x['제목'] || ''); }).length;
    var sum = K.sumLines(facts);

    // 한 줄 요약
    var SL = sum.lines.map(function (t) { return d.wrap(t, 9.5, CW - 34); }), sh = SL.reduce(function (a, l) { return a + l.length * 15 + 2; }, 0) + 34;
    f.y += 4; f.need(sh); d.rect(L, f.y, CW, sh, PANEL, 9); d.text(L + 12, f.y + 19, '한 줄 요약', 10.5, { b: 1 });
    var yy = f.y + 36;
    SL.forEach(function (l, i) { var w = sum.risk && i === SL.length - 1; d.dot(L + 15, yy - 3.2, 1.6, w ? WARN : EM); l.forEach(function (t) { d.text(L + 22, yy, t, 9.5, { c: w ? WARN : INK, b: w }); yy += 15; }); yy += 2; });
    f.y += sh + 6;
    if ((s.flags || []).length) f.para('점검할 신호: ' + s.flags.join(', '), { c: WARN, b: 1 });

    // 주가
    var rows = ((D.price || {}).rows || []).slice(-250);
    part('price', '주가', rows.length ? ymd(rows[0][0]) + ' ~ ' + ymd(rows[rows.length - 1][0]) + ' 종가' : '', 190, function () {
      if (!rows.length) { f.para('주가 자료가 없습니다.', { c: MUT }); return; }
      priceChart(f, rows);
      var c = rows.map(function (r) { return r[1]; }), ps = D.pstats || {}, q = ps['수익률·위험'] || {}, m = ps['최대 낙폭'] || {}, chg = (c[c.length - 1] / c[0] - 1) * 100, halt = rows.filter(function (r) { return !r[2]; }).length;
      f.kv([[rows.length < 240 ? '기간 수익률' : '1년 수익률', sg(chg, 1) + '%', chg >= 0 ? UP : DN], ['마지막 종가', fmt(c[c.length - 1]) + '원'], ['최고 종가', fmt(Math.max.apply(null, c)) + '원'], ['최저 종가', fmt(Math.min.apply(null, c)) + '원'],
        ['연환산 변동성', num(q['연환산 변동성(%)']) == null ? '' : fmt(q['연환산 변동성(%)'], 1) + '%'], ['최대 낙폭', num(m['낙폭(%)']) == null ? '' : fmt(m['낙폭(%)'], 1) + '%']]);
      if (halt) f.note('회색 띠는 거래가 없던 ' + halt + '일(거래정지 등)입니다.');
      var chk = [].concat(ps['데이터 점검'] || []).filter(function (x) { return typeof x === 'string' && x !== '이상 없음'; }); if (chk.length) f.note(K.sayText(chk.join(' ')));
    });

    // 회사 개요
    part('profile', '회사 개요', 'DART 기업개황', 60, function (p) {
      f.kv([['대표', p.ceo], ['설립일', p.est ? ymd(p.est) : ''], ['결산월', p.acc_mt ? +p.acc_mt + '월' : ''], ['본사', p.addr], ['홈페이지', /\./.test(p.home || '') ? String(p.home).replace(/^https?:\/\//, '') : ''], ['업종', p.ind]]);
    });

    // 재무 추세와 현금: 사업보고서 연도별 자료(trend)에 현금흐름(fin)을 잇는다
    f.sec('재무 추세', TR['기준'] || (D.fin || {}).basis || '', 150);
    if (!TY.length && !D.fin) f.para(gone('trend'), { c: MUT });
    else {
      var by = {}, fy = {}, ys = [];
      TY.forEach(function (r) { by[r['연도']] = r; ys.push(+r['연도']); });
      ((D.fin || {}).periods || []).forEach(function (p) { var m = /^(\d{4})년$/.exec(p['기간']); if (m) { fy[m[1]] = p; ys.push(+m[1]); } });
      if (!TY.length) Object.keys(fy).forEach(function (y) { var a = fy[y]['금액(억원)'] || {}, b = fy[y]['지표'] || {}; by[y] = { '매출액': a['매출액'], '영업이익': a['영업이익'], '당기순이익': a['당기순이익'], '영업이익률(%)': b['영업이익률(%)'], 'ROE(%)': b['ROE(%)'], '부채비율(%)': b['부채비율(%)'] }; });
      var xs = []; for (var y = Math.min.apply(null, ys); y <= Math.max.apply(null, ys); y++) xs.push(String(y));
      var col = function (k) { return xs.map(function (x) { return by[x] ? num(by[x][k]) : null; }); }, off = [];
      // 현금흐름은 다른 주소(fin)에서 온다. 매출액(없으면 자산)이 같은 해만 이어, 연결과 별도 숫자가 한 표에 섞이지 않게 한다
      var same = function (x) {
        var m = (fy[x] || {})['금액(억원)']; if (!m) return false; if (!TY.length) return true;
        var k = num(m['매출액']) != null && by[x] && num(by[x]['매출액']) != null ? '매출액' : '자산총계', a = num(m[k]), b = by[x] ? num(by[x][k]) : null;
        var ok = a != null && b != null && Math.abs(a - b) <= Math.max(0.2, Math.abs(b) * 0.005); if (!ok) off.push(x); return ok;
      };
      xs.forEach(function (x) { if (fy[x] && !same(x)) delete fy[x]; });
      var amt = function (k) { return xs.map(function (x) { return fy[x] ? num((fy[x]['금액(억원)'] || {})[k]) : null; }); };
      // 연결·별도 기준이 같을 때만 최근 1년을 잇는다 (review.js drawTrend와 같은 규칙)
      var ttm = !!(s.calc && /^최근 1년/.test(s.fiscal || '') && s.fs && (TR['기준'] || '').indexOf('(' + s.fs + ' ') >= 0), sal = num(s.sales);
      var tl = function (a, v) { return ttm ? a.concat([v]) : a; }, xt = tl(xs, '최근 1년'), w = (CW - 12) / 2, h = f.g.cell;
      var cells = [['매출액', tl(col('매출액'), sal), ttm, ''], ['영업이익', tl(col('영업이익'), op), ttm, ''], ['영업이익률', tl(col('영업이익률(%)'), sal > 0 && op != null ? op / sal * 100 : null), ttm, '%'], ['영업현금흐름', amt('영업현금흐름'), false, '']];
      cells.forEach(function (c, i) { if (i % 2 === 0) f.need(h); trendCell(f, L + (i % 2) * (w + 12), f.y, w, h, c[0], c[2] ? xt : xs, c[1], { ttm: c[2], unit: c[3] }); if (i % 2) f.y += h + 12; });
      if (ttm) f.note('점선 끝의 빈 점은 ' + s.fiscal + '입니다. 가장 최근 네 분기를 더한 값입니다. 빨간색은 적자입니다.');
      if (!D.fin) f.note('현금흐름: ' + gone('fin'));
      if (off.length) f.note(off.join(', ') + '년 현금흐름은 연결과 별도 등 기준이 달라 넣지 않았습니다.');
      var G = [['매출액', col('매출액'), 0], ['영업이익', col('영업이익'), 0], ['당기순이익', col('당기순이익'), 0], ['영업현금흐름', amt('영업현금흐름'), 0], ['잉여현금흐름(FCF)', amt('FCF'), 0], ['영업이익률(%)', col('영업이익률(%)'), 1], ['ROE(순이익, %)', col('ROE(%)'), 1], ['부채비율(%)', col('부채비율(%)'), 1]];
      f.sub('연도별 숫자 (억 원)', 120);
      f.table([['항목', 118]].concat(xs.map(function (x) { return [x, 64, 'r']; })), G.filter(function (g) { return g[1].some(function (v) { return v != null; }); }).map(function (g) { return [g[0]].concat(g[1].map(function (v) { return { t: fmt(v, g[2]), c: neg(v, g[2]) ? WARN : INK }; })); }));
      f.note((TY.length ? 'ROE는 그해 순이익을 연초와 연말 자본의 평균으로 나눈 값입니다. ' : '') + '1쪽의 영업ROE는 순이익 대신 최근 1년 영업이익을 지금 자본으로 나눈 값이라 서로 다릅니다.');
      f.kv([['매출 연평균 성장률', num(TS['매출 연평균 성장률(CAGR, %)']) == null ? '' : sg(TS['매출 연평균 성장률(CAGR, %)'], 1) + '%'], ['영업흑자 연수', TS['영업흑자 연수']], ['이익 안정성', TS['이익 안정성']]]);
      f.list(byYear([].concat(TR['눈여겨볼 점'] || [], (D.fin || {}).notes || []).map(K.sayText).filter(function (t, i, a) { return a.indexOf(t) === i; })));
    }

    // 시장 안 위치
    part('position', '시장 안 위치', s.fiscal || '', 120, function (p) {
      var Q = p['지표 비교'], mk = p['시장'], mn = K.mk(mk), rg = p['비교 범위'] || {};
      if (!Q) { f.para(String(p['판정'] || '비교할 수 없습니다.').replace(/없다\.$/, '없습니다.')); return; }
      var M = [['POR', 'POR', '배', 2, 0], ['PBR', 'PBR', '배', 2, 0], ['영업ROE(%)', '영업ROE', '%', 1, 1]];
      f.table([['지표', 60], ['이 회사', 70, 'r'], [mn + ' 중앙값', 80, 'r'], ['비슷한 시총 중앙값', 95, 'r'], ['시장 안에서', 170]], M.map(function (m) {
        var c = Q[m[0]] || {}, pa = num(c[mk + ' 내 백분위']);
        return [{ t: m[1], b: 1 }, { t: fmt(c['이 종목'], m[3]) + m[2], b: 1 }, fmt(c[mk + ' 중앙값'], m[3]) + m[2], fmt(c['비슷한 시총 중앙값'], m[3]) + m[2], pa == null ? '–' : '100곳 중 낮은 순으로 ' + fmt(Math.max(1, Math.round(pa))) + '번째쯤'];
      }));
      f.note(mn + ' 흑자 보통주 ' + fmt(rg[mk + ' 흑자 보통주']) + '곳과 견줬습니다. 영업적자와 자본잠식 회사는 계산에서 빠집니다. POR은 시가총액을 영업이익으로, PBR은 자본총계로 나눈 값입니다.');
    });

    // 동종 비교
    part('peers', '동종 회사 비교', '', 150, function (X) {
      var r = X.result || X, T = r['회사별 표'] || [], V = r['지표별 비교'] || {}, pk = X.pick || {};
      var M = [['매출 증가율(%)', '매출 증가율', '%', 1], ['영업이익률(%)', '영업이익률', '%', 1], ['순이익률(%)', '순이익률', '%', 1], ['ROE(%)', 'ROE', '%', 1], ['부채비율(%)', '부채비율', '%', 0], ['PER(배)', 'PER', '배', 0], ['POR(배)', 'POR', '배', 0], ['PBR(배)', 'PBR', '배', 0]];
      // 새 서버는 계산식을 함께 준다. 예전 서버는 지난 사업보고서로 계산해 1쪽(최근 1년)과 숫자가 다르다
      var fx = r['계산식'], old = !fx, rx = fx || { 'ROE(%)': '순이익 ÷ 기말 자본', 'PER(배)': '시가총액 ÷ 순이익', 'POR(배)': '시가총액 ÷ 영업이익', 'PBR(배)': '시가총액 ÷ 자본', '매출 증가율(%)': '그해 매출을 전년과 비교' };
      f.para('비교한 회사 ' + (T.length - 1) + '곳: ' + T.slice(1).map(function (p) { return p['회사'] + '(' + eok(p['시가총액(억)']) + ')'; }).join(', '));
      f.table([['지표', 74], ['계산 방법', 176], ['이 회사', 70, 'r'], ['동종 중앙값', 74, 'r'], ['동종과 견주면', 100]], M.map(function (m) {
        var c = V[m[0]] || {}, x = num(c['이 회사']), j = c['판정'] || '', g = /좋음/.test(j) ? 1 : /나쁨/.test(j) ? 0 : null, q = m[2] === '배' ? 2 : 1;
        return [m[1], { t: rx[m[0]] || { '영업이익률(%)': '영업이익 ÷ 매출', '순이익률(%)': '순이익 ÷ 매출', '부채비율(%)': '부채 ÷ 자본' }[m[0]], c: MUT }, { t: x == null ? '계산 불가' : fmt(x, q) + m[2], b: 1, c: neg(x, 1) ? WARN : INK }, num(c['동종 중앙값']) == null ? '–' : fmt(c['동종 중앙값'], q) + m[2], g == null ? (j && x != null ? '비슷함' : '–') : g === m[3] ? '높은 편' : '낮은 편'];
      }));
      f.note('이 표의 기준: ' + (r['기준'] || '표시 없음') + '. ' + (old ? '1쪽 지표는 ' + (s.fiscal || '최근 1년') + ' 기준이라 PER·POR·PBR이 이 표와 다릅니다.' : '1쪽 지표와 같은 기간입니다.'));
      f.note((pk.method ? '비교 회사: ' + pk.method + '. ' : '') + (pk.size ? '업종 분류가 넓어 하는 일은 서로 다를 수 있습니다. ' : '업종 대표 대형주가 많아 회사 크기 차이도 섞여 있습니다. ') + '적자 회사는 PER·POR 중앙값에서 빠집니다. ' + (r['눈여겨볼 점'] || []).map(function (t) { return K.sayText(t).replace(/\s*[—–]\s*/g, '. ').replace(/[.]?$/, '.'); }).join(' '));
    });

    // 전환사채·유상증자
    part('capital', '전환사채·유상증자와 희석', '', 60, function () {
      if (facts.dil != null && !CR.length && facts.dil < 0.05) f.para('지금 발행주식은 ' + fmt(b0) + '주입니다.');
      else if (facts.dil != null) f.para('남은 전환사채가 모두 주식이 되면 주식 수가 ' + fmt(b0) + '주에서 ' + fmt(b1) + '주로 ' + (facts.dil > 0.05 ? fmt(facts.dil, 1) + '% 늘어납니다.' : '거의 그대로입니다.'), { b: 1, c: facts.dil >= 20 ? WARN : INK });
      if (DX && DX.note) f.para(stiff(DX.note));
      else if (dil.error) f.para('희석 계산: ' + tidy(dil.error), { c: MUT });
      if (CR.length) { f.table([['회차', 38], ['남은 금액', 110, 'r'], ['현재 전환가', 60, 'r'], ['바꿀 수 있는 주식', 80, 'r'], ['만기', 62, 'r'], ['전환청구기간', 142]], CR.map(function (r) {
        var now = K.canConvert(r), p = window.KSValue.pay(r); var own = num(r['회사 보유분(원)']); return [r['회차'] + '회차', eok(num(r['미전환 잔액(원)']) / 1e8) + (own > 0 ? ' (회사 보유 ' + eok(own / 1e8) + ')' : ''), fmt(r['현재 전환가(원)']) + '원', fmt(r['전환 가능 주식 수']) + '주', r['만기'], (r['전환청구기간'] || '–') + (p ? ' (' + p.tag + ')' : now ? ' (지금 전환 가능)' : now === false ? ' (전환 기간 아님)' : '')];
      })); CR.forEach(function (r) { var p = window.KSValue.pay(r); if (p) f.note(r['회차'] + '회차: ' + stiff(window.KSValue.payNote(p))); });
        f.note('바꿀 수 있는 주식 수는 현재 전환가 기준이라, 전환가가 내려가면(리픽싱) 늘어납니다.'); }
      else f.para(cb.error ? '전환사채: ' + tidy(cb.error) : '만기가 남은 전환사채가 없습니다.');
      var RI = ((C.rights || {})['건별 이력'] || []).slice(0, 3), ev = C.events || {}, cnt = [];
      Object.keys(ev).forEach(function (k) { if (Array.isArray(ev[k]) && ev[k].length) cnt.push(k + ' ' + ev[k].length + '건'); });
      f.para(cnt.length ? '최근 3년 주요사항보고서: ' + cnt.join(', ') : ev.error ? '최근 3년 주요사항보고서: ' + tidy(ev.error) : '최근 3년 유상·무상증자, 감자, CB·BW 발행, 자사주, 소송 주요사항보고서가 없습니다.');
      if (RI.length) { f.sub('최근 유상증자'); f.list(RI.map(function (g) {
        var c = g['현재'] || {}, n = (g['공시 목록'] || []).filter(function (x) { return /정정/.test(x['제목']); }).length;
        return [(g['최초 공시일'] || '') + ' ' + (c['증자방식'] || ''), has(c['신주수']) ? fmt(c['신주수']) + '주' : '', has(c['발행가액']) ? '발행가 ' + fmt(c['발행가액']) + '원' : '', c['납입일'] ? '납입일 ' + c['납입일'] : '', c['배정대상자'], n ? '정정 ' + n + '회' : ''].filter(Boolean).join(' · ');
      })); }
    });

    // CB·신주인수권 이론가: 계산은 종목 리뷰 화면과 같은 cbvalue.js. 회차가 없으면 절을 만들지 않는다
    var KV = window.KSValue, hal = +(String((D.pstats || {})['데이터 점검'] || '').match(/거래량 0인 날 (\d+)일/) || [])[1] || 0;
    var W = KV && D.capital ? KV.calc(D.capital, { price: px, vol: ((D.pstats || {})['수익률·위험'] || {})['연환산 변동성(%)'] }) : null;
    if (W && (W.cb.length || W.bw.length)) part('capital', 'CB·신주인수권 참고용 이론가', '블랙숄즈 모형', 110, function () {
      var won = function (v) { return v == null ? '–' : v > 0 && v < 0.5 ? '1원 미만' : fmt(Math.round(v)) + '원'; }, as = W.assume;
      var left = function (o) { var m = Math.round(o.years * 12); return o.state === 'over' ? '끝남' : (m < 1 ? '1개월 미만' : (m >= 12 ? Math.floor(m / 12) + '년 ' : '') + (m % 12 ? m % 12 + '개월' : '')).trim() + (o.state === 'before' ? ' (시작 전)' : ''); };
      var ok = function (o) { return !o.why; }, why = function (o) { return o.why; }, B = W.cb.filter(ok), S = W.bw.filter(ok);
      if (B.length) f.table([['전환사채', 46], ['전환가', 56, 'r'], ['전환가당 이론가', 74, 'r'], ['채권 가치', 60, 'r'], ['주식으로 바꿀 권리', 82, 'r'], ['지금 주식으로 바꾸면', 86, 'r'], ['남은 전환 기간', 88]], B.map(function (o) {
        return [o.no + '회차', won(o.strike), { t: won(o.value), b: 1 }, won(o.bond), won(Math.max(0, o.opt)), o.state === 'over' ? '–' : won(o.parity), left(o)];
      }));
      B.concat(S).forEach(function (o) { if (o.pay) f.note(o.no + '회차 ' + (o.kind === 'cb' ? '전환사채' : '신주인수권') + ': ' + o.pay.tag); });
      if (B.length) f.note('전환사채 금액은 모두 전환가만큼, 곧 주식 1주로 바뀌는 몫의 값이라 주가와 바로 견줄 수 있습니다.');
      if (S.length) f.table([['신주인수권', 48], ['1주를 살 권리의 이론가', 100, 'r'], ['지금 행사하면 남는 돈', 96, 'r'], ['남은 기간의 가치', 80, 'r'], ['행사가', 62, 'r'], ['남은 행사 기간', 106]], S.map(function (o) {
        return [o.no + '회차', { t: won(o.value), b: 1 }, won(o.now), won(Math.max(0, o.time)), won(o.strike), left(o)];
      }));
      W.cb.concat(W.bw).filter(why).forEach(function (o) { f.para(o.no + '회차 ' + (o.kind === 'cb' ? '전환사채' : '신주인수권') + ': ' + stiff(o.why), { c: MUT }); });
      if (W.cbError || W.bwError) f.note(tidy(W.cbError || W.bwError));
      if (B.length || S.length) f.note('넣은 값: 주가 ' + won(as.price) + (KV.when(s.traded_at, s.open) ? '(' + KV.when(s.traded_at, s.open, '-') + ')' : '') + ', 최근 1년 변동성 ' + fmt(as.vol, 1) + '%, 무위험 금리 ' + fmt(as.rf, 3) + '%(국고채 3년, ' + KV.RATE.day + ')' + (B.length ? ', 채권 할인율 ' + fmt(as.credit, 3) + '%(회사채 BBB- 3년, ' + KV.RATE.day + ')' : '') + '. 금리 출처: ' + KV.RATE_SRC + '.' + (KV.rateNote() ? ' ' + stiff(KV.rateNote()) : '') + ' 값을 바꾸면 결과도 달라집니다.' + (hal ? ' 최근 1년에 거래가 없던 날이 ' + hal + '일 있어 실제와 더 다를 수 있습니다.' : ''));
      f.note('모형으로 계산한 참고용 값입니다. 적정 가격이 아니며 사고팔라는 뜻도 아닙니다. ' + (W.bwOld ? '신주인수권은 서버 업데이트 뒤에 나옵니다.' : W.bw.length ? stiff(KV.SCOPE) : ''));
      if (B.length || S.length) f.sub('이 값에 들어 있지 않은 것', KV.LIMITS.length * 14);
      if (B.length || S.length) KV.LIMITS.forEach(function (x) { f.para(x[0] + ': ' + stiff(x[1]), { z: 8.5, x: 10, dot: EM, gap: 0 }); });
    });

    // 대주주
    part('holders', '대주주 지분', HM['기준보고서'] ? HM['기준보고서'] + ' 정기보고서' : '', 60, function () {
      if (HO.error) f.para(tidy(HO.error), { c: MUT });
      else if (!HL.length) f.para('최대주주 현황을 찾지 못했습니다.', { c: MUT });
      else {
        f.para('최대주주와 특수관계인 합계 ' + fmt(hsum, 2) + '%', { b: 1 });
        HL.slice(0, 6).forEach(function (r) {
          var p = num(r['지분율(%)']) || 0; f.need(17);
          d.text(L, f.y + 11, d.wrap(r['이름'] + (r['관계'] ? ' (' + r['관계'] + ')' : ''), 9.5, 190)[0], 9.5); d.rect(L + 200, f.y + 4, CW - 260, 8, '#e6eeea', 4);
          if (p > 0) d.rect(L + 200, f.y + 4, Math.max(3, (CW - 260) * Math.min(100, p) / 100), 8, EM, 4); d.text(L + CW, f.y + 11, fmt(p, 2) + '%', 9.5, { b: 1, a: 'r' }); f.y += 17;
        });
        if (HL.length > 6) f.note('외 ' + (HL.length - 6) + '명');
        f.y += 4;
      }
      var B = (HO['5% 대량보유 보고 (최근)'] || []).slice(0, 3), Z = (HO['임원·주요주주 지분 변동 (최근)'] || []).slice(0, 3);
      if (B.length) { f.sub('최근 5% 대량보유 보고'); f.list(B.map(function (r) { var c = num(r['증감(%p)']); return r['날짜'] + ' ' + r['보고자'] + ' ' + fmt(r['지분율(%)'], 2) + '%' + (c ? ' (' + sg(c, 2) + '%p)' : '') + (r['사유'] ? ' · ' + String(r['사유']).replace(/^[-\s]+/, '') : ''); })); }
      if (Z.length) { f.sub('최근 임원·주요주주 지분 변동'); f.list(Z.map(function (r) { var c = num(r['증감']); return r['날짜'] + ' ' + r['보고자'] + (r['직위'] && r['직위'] !== '-' ? ' (' + r['직위'] + ')' : '') + ' ' + fmt(r['보유주식수']) + '주' + (c ? ' (' + sg(c) + '주)' : ''); })); }
    });

    // 상장 위험과 회계 점검
    f.sec('상장 기준과 점검', '', 60);
    f.sub('상장 유지 기준');
    if (!D.profile) f.para(gone('profile'), { c: MUT });
    else {
      if (LI['판정']) {
        f.para(LI['판정'] + ' · 시가총액 ' + eok(LI['시가총액(억 원)']) + ', 기준 ' + eok(LI['현재 기준(억 원)']) + (LI['기준 대비 여유(%)'] != null ? ', 여유 ' + sg(LI['기준 대비 여유(%)'], 1) + '%' : ''), { b: 1, c: /미달|주의/.test(LI['판정']) ? WARN : INK });
        if (LI['동전주 주의']) f.para(LI['동전주 주의'], { c: WARN });
        if (LI['이익요건']) f.note('이익요건(' + (LI['이익요건']['시행'] || '') + '): ' + (LI['이익요건']['충족'] || ''));
      } else f.para(tidy(LI.error || LI['참고']), { c: MUT });
      f.sub('관리종목 지정 위험 (학습 모델의 추정)');
      if (PD.error || PD['지정 확률(%)'] == null) f.para(tidy(PD.error), { c: MUT });
      else {
        f.para((PD['위험 등급'] || '') + ' · 1년 안 지정 확률 ' + fmt(PD['지정 확률(%)'], 1) + '% (전체 평균 ' + fmt(PD['전체 평균(%)'], 1) + '%, ' + (PD['기준 사업보고서'] || '') + ' 사업보고서)', { c: /높|매우/.test(PD['위험 등급'] || '') ? WARN : INK });
        f.list((PD['최근 관리종목 관련 공시'] || []).map(K.sayText), 1);
        if (PD['주의']) f.para(PD['주의'], { c: WARN });
      }
    }
    f.sub('회계 이상 신호 점검', 48);
    if (!D.anomaly) f.para(gone('anomaly'), { c: MUT });
    else {
      f.para('점검 ' + AC.length + '개 중 주의 ' + AW.length + '개', { b: 1, c: AW.length ? WARN : INK });
      f.note((D.anomaly['기준'] ? D.anomaly['기준'] + '. ' : '') + '주의는 확인해 볼 신호이지 분식의 증거가 아닙니다.');
      f.list(AW.map(function (c) { return c['점검'] + ': ' + K.sayText(c['근거']); }));
    }

    // 공시
    f.sec('최근 주요 공시', '최근 120일', 60);
    if (!Array.isArray(DS)) f.para(DS && DS.error ? tidy(DS.error) : gone('holders'), { c: MUT });
    else if (!IM.length) f.para('최근 120일 동안 자본·지배구조·위험 관련 공시가 없습니다.');
    else {
      f.table([['날짜', 62], ['공시 제목', 330], ['제출인', 110]], IM.slice(0, 15).map(function (x) {
        var w = K.WARN.test(x['제목'] || ''); return [ymd(x['날짜']), { t: x['제목'], c: w ? WARN : INK, u: x['링크'] || K.dart(x.rcept_no) }, x['제출인']];
      }));
      f.note('전체 ' + DS.length + '건 중 자본·지배구조·위험 관련 ' + IM.length + '건' + (IM.length > 15 ? '(최근 15건 표시)' : '') + '입니다. 빨간 줄은 관리종목·거래정지 등 위험 공시이고, 제목을 누르면 DART 원문이 열립니다.');
    }

    // 자료와 안내
    f.y += 6; f.need(58); d.line(L, f.y, L + CW, f.y, LINE); f.y += 5;
    f.note('자료: 금융감독원 전자공시 DART(재무·공시·지분), 네이버 금융(시세' + (s.traded_at ? ' ' + String(s.traded_at).slice(0, 16).replace('T', ' ').replace(/-/g, '.') : '') + '). 실적 기준: ' + (s.fiscal || TR['기준'] || '표시 없음') + '. 만든 때: ' + day + ' ' + now.slice(11, 16) + '(한국 시간).');
    f.note('자동으로 읽어 정리한 자료라 틀린 값이 있을 수 있습니다. 특정 종목의 매수·매도 권유가 아니며 투자 판단과 책임은 본인에게 있습니다.');

    // 쪽 번호
    d.pages.forEach(function (p, i) { d.p = p; d.line(L, P.H - 38, L + CW, P.H - 38, LINE); d.text(L, P.H - 24, '저평가 주식찾기 · 매수·매도 권유가 아닌 참고 자료', 8, { c: MUT }); d.text(L + CW, P.H - 24, (i + 1) + ' / ' + d.pages.length, 8, { c: MUT, a: 'r' }); });
    var fn = (name + '_' + code + '_종목리포트_' + now.slice(0, 10).replace(/-/g, '') + '.pdf').normalize('NFC').replace(/[\\/:*?"<>|\s]+/g, '');
    return { doc: d, name: name, file: fn, fill: (f.y - TOP) / (BOT - TOP) };
  }
  // 간격 단계마다 쌓아 보고, 마지막 쪽이 1/4 넘게 찬 것 중 가장 짧은 것(같으면 앞 단계)을 쓴다. 그런 것이 없으면 짧고 많이 찬 것
  function build(fonts, code, D, E) {
    var A = GAP.map(function (_, g) { return layout(fonts, code, D, E, g); }), ok = A.filter(function (x) { return x.fill >= 0.25; }), n = function (x) { return x.doc.pages.length; };
    var r = (ok.length ? ok : A).reduce(function (a, x) { return n(x) < n(a) || (!ok.length && n(x) === n(a) && x.fill > a.fill) ? x : a; });
    return r.doc.blob({ title: r.name + ' ' + code + ' 종목 리포트', creator: '저평가 주식찾기', date: new Date() }).then(function (b) { r.blob = b; return r; });
  }

  // ---------- 화면 ----------
  // code: 종목코드, kit: review.js가 넘겨주는 도구. again: 못 받은 것만 다시 받을 때 앞서 받은 자료
  function open(code, kit, again) {
    K = kit; out = $('#out'); out.hidden = false;
    var my = ++turn, D = again || {}, E = {}, todo = KINDS.filter(function (k) { return !D[k[0]]; }), done = 0;
    out.innerHTML = '<section class="band"><div class="wrap rp"><h2 id="rp-h">자료를 모으고 있어요</h2><p class="lead" id="rp-l" role="status"></p><div class="rp-bar"><i></i></div></div></section>';
    out.scrollIntoView({ behavior: 'smooth' });
    var tell = function (x) { if (my === turn) { $('#rp-l').textContent = x || KINDS.length + '가지 가운데 ' + (KINDS.length - todo.length + done) + '가지를 받았어요. 다 받으면 PDF를 만들어요.'; $('.rp-bar i').style.width = (KINDS.length - todo.length + done) / KINDS.length * 100 + '%'; } };
    tell();
    var font = P.load($('#rv').dataset.fonts);
    font.catch(function () {});
    Promise.all(todo.map(function (k, i) {
      return K.slot(function () { return my === turn ? K.call('/api/stock/' + code + '/' + k[0], i ? null : function (s) { var m = K.waitMsg(s); if (m && !done) tell(m); }) : Promise.reject(new Error('stale')); })
        .then(function (d) { D[k[0]] = d; }, function (e) { E[k[0]] = e; }).then(function () { done++; tell(); });
    })).then(function () {
      if (my !== turn) return;
      if (!D.summary && !D.profile && !D.price) throw E.summary || new Error('자료를 받지 못했습니다.');
      // 자료를 모으는 데 1분쯤 걸리기도 하니, 만들기 직전에 지금 주가를 다시 받는다. 못 받으면 앞서 받은 시세를 쓴다
      return D.summary && K.api ? K.api('/api/stock/' + code + '/quote').then(function (q) { D.summary = Object.assign({}, D.summary, q); }, function () {}) : null;
    }).then(function () {
      if (my !== turn) return;
      return font.then(function (f) { return build(f, code, D, E); }).then(function (r) { if (my === turn) show(code, r, D, E); });
    }).catch(function (e) {
      if (my !== turn) return;
      $('.rp', out).innerHTML = '<div class="fd-err"><p></p><button class="btn ghost" type="button">다시 시도</button></div>';
      $('.fd-err p', out).textContent = '리포트를 만들지 못했어요. ' + e.message;
      $('.fd-err button', out).onclick = function () { open(code, kit, D); };
    });
  }

  function show(code, r, D, E) {
    var file = null; try { file = new File([r.blob], r.file, { type: 'application/pdf' }); } catch (e) { /* 아래에서 내려받기로 */ }
    // 아이폰 홈 화면 앱에서는 새 창이나 내려받기로 열면 돌아올 길이 없다. 공유 창은 그 자리에서 떴다 닫히고, 파일에 저장과 보내기가 모두 된다
    var share = !!(file && navigator.canShare && navigator.canShare({ files: [file] }));
    var miss = KINDS.filter(function (k) { return E[k[0]] && E[k[0]].status !== 404; });
    $('.rp', out).innerHTML = '<h2></h2><p class="lead">' + r.doc.pages.length + '쪽, ' + K.fmt(Math.max(1, r.blob.size / 1024)) + 'KB예요. 아래에서 미리 볼 수 있어요.</p>' +
      (miss.length ? '<div class="fd-err rp-miss"><p></p><button class="btn ghost" type="button">빠진 것 다시 받기</button></div>' : '') +
      '<div class="ctl">' + (share ? '<button class="btn big-btn" id="rp-go" type="button">저장하거나 보내기</button>' : '<a class="btn big-btn" id="rp-go">PDF 내려받기</a>') + '</div>' +
      '<p class="ok" id="rp-n" role="status">' + (share ? '누르면 공유 창이 떠요. \'파일에 저장\'을 고르면 저장되고, 메일이나 메신저를 고르면 보낼 수 있어요.' : '') + '</p><div class="rp-pages"></div>';
    $('.rp h2', out).textContent = r.name + ' 종목 리포트';
    if (miss.length) {
      $('.rp-miss p', out).textContent = miss.map(function (k) { return k[1]; }).join(', ') + ' 자료를 받지 못해 빠져 있어요.';
      $('.rp-miss button', out).onclick = function () { open(code, K, D); };
    }
    var go = $('#rp-go', out);
    if (share) go.onclick = function () {
      navigator.share({ files: [file] }).then(function () { $('#rp-n').textContent = '공유 창을 닫았어요. 다시 누르면 또 저장하거나 보낼 수 있어요.'; }, function (e) {
        if (e.name !== 'AbortError') $('#rp-n').textContent = '공유 창을 열지 못했어요. 한 번 더 눌러 주세요.';
      });
    };
    else { go.href = URL.createObjectURL(r.blob); go.download = r.file; }
    var box = $('.rp-pages', out), px = Math.min(1600, Math.max(1000, box.clientWidth * (window.devicePixelRatio || 1)));
    r.doc.pages.forEach(function (p, i) { var c = r.doc.canvas(i, px); c.setAttribute('role', 'img'); c.setAttribute('aria-label', '리포트 ' + (i + 1) + '쪽 미리보기'); box.appendChild(c); });
  }

  window.KSReport = { open: open, build: function (fonts, code, D, E, kit) { K = kit; return build(fonts, code, D, E || {}); } };
})();
