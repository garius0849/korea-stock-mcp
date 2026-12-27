// 종목 그래프: 주가 · 5년 실적과 현금 · 전환사채와 희석 · 주주와 공시. 종목 리뷰(review.js)가 쓴다.
(function () {
  'use strict';
  var $ = function (s, el) { return (el || document).querySelector(s); };
  var $$ = function (s, el) { return Array.prototype.slice.call((el || document).querySelectorAll(s)); };
  var still = window.matchMedia && matchMedia('(prefers-reduced-motion: reduce)').matches;
  var NS = 'http://www.w3.org/2000/svg';

  // ---------- 공통 ----------
  // CB 지금 전환 가능 여부: API 값(true/false, 예전 '예'/'아니오'), 없으면 전환청구기간(YYYY-MM-DD ~ YYYY-MM-DD)과 오늘(한국 날짜) 비교
  function canConvert(r) {
    var v = r['지금 전환 가능'];
    if (v === true || v === '예') return true;
    if (v === false || v === '아니오') return false;
    var m = String(r['전환청구기간'] || '').match(/(\d{4})\D?(\d{2})\D?(\d{2}).*?(\d{4})\D?(\d{2})\D?(\d{2})/);
    if (!m) return null;
    var t = new Date(Date.now() + 9 * 3600e3).toISOString().slice(0, 10).replace(/-/g, '');
    return m[1] + m[2] + m[3] <= t && t <= m[4] + m[5] + m[6];
  }
  // 게이지 눈금 이름이 카드 밖으로 나가지 않게: 왼쪽 끝은 왼쪽 정렬, 오른쪽 끝은 오른쪽 정렬
  function edge(x) { var v = parseFloat(x); return v < 14 ? ' gl' : v > 86 ? ' gr' : ''; }
  function esc(s) { return String(s == null ? '' : s).replace(/[&<>"']/g, function (c) { return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]; }); }
  function num(v) { if (v == null || v === '') return null; var n = typeof v === 'number' ? v : parseFloat(String(v).replace(/[,%\s]/g, '')); return isNaN(n) ? null : n; }
  function fmt(v, d) { v = num(v); if (v == null) return '–'; return v.toLocaleString('ko-KR', { minimumFractionDigits: d || 0, maximumFractionDigits: d || 0 }); }
  function eok(v) { v = num(v); if (v == null) return '–'; return Math.abs(v) >= 10000 ? fmt(v / 10000, 2) + '조' : fmt(v) + '억'; }
  function ymd(s) { s = String(s || '').replace(/-/g, ''); return /^\d{8}/.test(s) ? s.slice(0, 4) + '.' + s.slice(4, 6) + '.' + s.slice(6, 8) : s; }
  function el(tag, attrs, parent) {
    var e = document.createElementNS(NS, tag);
    for (var k in attrs) if (attrs[k] != null) e.setAttribute(k, attrs[k]);
    if (parent) parent.appendChild(e);
    return e;
  }
  function svg(w, h, label) { var s = el('svg', { viewBox: '0 0 ' + w + ' ' + h, width: w, height: h, class: 'chart fx', role: 'img', 'aria-label': label || '' }); return s; }
  function text(p, x, y, t, cls, anchor) { var e = el('text', { x: x, y: y, class: cls || 'ax', 'text-anchor': anchor || 'start' }, p); e.textContent = t; return e; }
  function niceTicks(lo, hi, n) {
    if (hi === lo) { hi = lo + 1; }
    var span = hi - lo, step = Math.pow(10, Math.floor(Math.log10(span / n))), err = span / n / step;
    step *= err >= 7.5 ? 10 : err >= 3.5 ? 5 : err >= 1.5 ? 2 : 1;
    var a = Math.floor(lo / step) * step, b = Math.ceil(hi / step) * step, t = [];
    for (var v = a; v <= b + step / 2; v += step) t.push(Math.round(v / step) * step);
    return t;
  }
  function width(node) { return Math.max(280, Math.floor((node.clientWidth || 600))); }

  function countUp(node) {
    if (still) return;
    $$('.cu', node).forEach(function (e) {
      var tn = e.firstChild; if (!tn || tn.nodeType !== 3) return;
      var m = tn.nodeValue.match(/^(-?[\d,]+(?:\.(\d+))?)(.*)$/); if (!m) return;
      var end = parseFloat(m[1].replace(/,/g, '')), dec = m[2] ? m[2].length : 0, t0 = null;
      function step(t) { if (t0 === null) t0 = t; var p = Math.min(1, (t - t0) / 900), k = 1 - Math.pow(1 - p, 3); tn.nodeValue = fmt(end * k, dec) + m[3]; if (p < 1) requestAnimationFrame(step); }
      requestAnimationFrame(step);
    });
  }
  // 그래프가 화면에 들어오면 .in 붙이기 (등장 애니메이션)
  var io = ('IntersectionObserver' in window) ? new IntersectionObserver(function (es) {
    es.forEach(function (e) { if (e.isIntersecting) { e.target.classList.add('in'); io.unobserve(e.target); } });
  }, { threshold: 0, rootMargin: '0px 0px -12% 0px' }) : null;
  function reveal(node) { if (still || !io) node.classList.add('in'); else io.observe(node); }
  function onResize(fn) { var t; window.addEventListener('resize', function () { clearTimeout(t); t = setTimeout(fn, 150); }); }

  // 주가: 기간 선택 + 선 그래프 + 거래량 + 손가락으로 훑기
  function renderPrice(box, d) {
    var rows = d.rows, per = $('#per');
    var P = [['1개월', 22], ['3개월', 66], ['6개월', 126], ['1년', 250], ['3년', 9999]], cur = 250;
    P = P.filter(function (p, i) { return !i || rows.length > P[i - 1][1]; }); // 자료가 짧은 회사는 더 긴 기간 단추를 빼 둔다
    if (cur > P[P.length - 1][1]) cur = P[P.length - 1][1];
    per.innerHTML = P.map(function (p) { return '<button type="button" data-n="' + p[1] + '" aria-pressed="' + (p[1] === cur) + '">' + p[0] + '</button>'; }).join('');
    $$('button', per).forEach(function (b) { b.onclick = function () { cur = +b.dataset.n; $$('button', per).forEach(function (x) { x.setAttribute('aria-pressed', x === b); }); draw(); }; });
    function draw() {
      var R = rows.slice(-cur), W = width(box), H = Math.round(Math.min(380, Math.max(260, W * 0.45))), L = 8, Rr = 58, T = 16, VB = 54, B = 24;
      var c = R.map(function (r) { return r[1]; }), lo = Math.min.apply(null, c), hi = Math.max.apply(null, c);
      var ticks = niceTicks(lo, hi, 4), y0 = ticks[0], y1 = ticks[ticks.length - 1];
      var X = function (i) { return L + i / Math.max(1, R.length - 1) * (W - L - Rr); };
      var Y = function (v) { return T + (y1 - v) / (y1 - y0) * (H - T - B - VB); };
      var chg = (c[c.length - 1] / c[0] - 1) * 100, cls = chg >= 0 ? 'up' : 'dn';
      var s = svg(W, H, '주가 그래프'); s.classList.add('pxc', cls);
      ticks.forEach(function (v) { el('line', { class: 'gl', x1: L, x2: W - Rr, y1: Y(v), y2: Y(v) }, s); text(s, W - Rr + 6, Y(v) + 4, fmt(v), 'ax'); });
      var pts = R.map(function (r, i) { return X(i).toFixed(1) + ',' + Y(r[1]).toFixed(1); });
      var defs = el('defs', {}, s), gr = el('linearGradient', { id: 'pg', x1: 0, x2: 0, y1: 0, y2: 1 }, defs);
      el('stop', { offset: '0', class: 'gs0' }, gr); el('stop', { offset: '1', class: 'gs1' }, gr);
      el('path', { class: 'area', d: 'M' + pts.join('L') + 'L' + X(R.length - 1).toFixed(1) + ',' + (H - B - VB) + 'L' + X(0) + ',' + (H - B - VB) + 'Z', fill: 'url(#pg)' }, s);
      var line = el('path', { class: 'line', d: 'M' + pts.join('L') }, s);
      // 거래가 없던 날(거래정지 등)은 회색 띠
      var off = R.map(function (r) { return !r[2]; }), halt = off.filter(Boolean).length, dx = (W - L - Rr) / Math.max(1, R.length - 1);
      if (halt) for (var i0 = 0; i0 < R.length; i0++) if (off[i0]) {
        for (var i1 = i0; off[i1 + 1]; i1++);
        s.insertBefore(el('rect', { class: 'halt', x: Math.max(L, X(i0) - dx / 2).toFixed(1), y: T, width: Math.max(2, (i1 - i0 + 1) * dx).toFixed(1), height: H - B - T }), s.firstChild);
        i0 = i1;
      }
      var vmax = Math.max.apply(null, R.map(function (r) { return r[2] || 0; })) || 1, bw = Math.max(1, (W - L - Rr) / R.length - 1);
      var vg = el('g', { class: 'vol' }, s);
      R.forEach(function (r, i) { var h = (r[2] || 0) / vmax * (VB - 8); el('rect', { x: (X(i) - bw / 2).toFixed(1), y: (H - B - h).toFixed(1), width: bw.toFixed(1), height: h.toFixed(1) }, vg); });
      text(s, L, H - B - VB + 10, '거래량', 'ax');
      var lab = [0, Math.floor(R.length / 2), R.length - 1];
      lab.forEach(function (i, k) { text(s, X(i), H - 6, ymd(R[i][0]), 'ax', k === 0 ? 'start' : k === 2 ? 'end' : 'middle'); });
      // 최고·최저 표시
      var hiI = c.indexOf(hi), loI = c.indexOf(lo);
      [[hiI, '최고 ', -8], [loI, '최저 ', 16]].forEach(function (m) { var x = X(m[0]); text(s, Math.min(Math.max(x, 40), W - Rr - 40), Y(c[m[0]]) + m[2], m[1] + fmt(c[m[0]]), 'mk', 'middle'); el('circle', { cx: x, cy: Y(c[m[0]]), r: 3, class: 'mkd' }, s); });
      // 훑기
      var cross = el('g', { class: 'cross', style: 'opacity:0' }, s), vl = el('line', { y1: T, y2: H - B }, cross), cd = el('circle', { r: 5 }, cross);
      var tip = document.createElement('div'); tip.className = 'ptip'; tip.hidden = true;
      function at(ev) {
        var rc = s.getBoundingClientRect(), x = (ev.clientX - rc.left) * (W / rc.width);
        var i = Math.max(0, Math.min(R.length - 1, Math.round((x - L) / (W - L - Rr) * (R.length - 1)))), r = R[i];
        vl.setAttribute('x1', X(i)); vl.setAttribute('x2', X(i)); cd.setAttribute('cx', X(i)); cd.setAttribute('cy', Y(r[1])); cross.style.opacity = 1;
        var pc = (r[1] / c[0] - 1) * 100;
        tip.innerHTML = '<b>' + ymd(r[0]) + '</b><span class="num">' + fmt(r[1]) + '원</span><span class="num ' + (pc >= 0 ? 'up' : 'dn') + '">기간 시작 대비 ' + (pc >= 0 ? '+' : '') + fmt(pc, 1) + '%</span><span class="num">거래량 ' + fmt(r[2]) + '</span>';
        tip.hidden = false;
        var px = X(i) / W * rc.width; tip.style.left = Math.max(0, Math.min(px - 80, rc.width - 170)) + 'px';
      }
      s.addEventListener('pointermove', at); s.addEventListener('pointerdown', at);
      s.addEventListener('pointerleave', function () { cross.style.opacity = 0; tip.hidden = true; });
      box.innerHTML = '<div class="fd-sum sm"><div><b class="num cu ' + cls + '">' + (chg >= 0 ? '+' : '') + fmt(chg, 1) + '%</b><span>기간 수익률</span></div><div><b class="num cu">' + fmt(hi) + '</b><span>최고 종가</span></div><div><b class="num cu">' + fmt(lo) + '</b><span>최저 종가</span></div><div><b class="num cu">' + fmt(c[c.length - 1]) + '</b><span>마지막 종가</span></div></div>';
      var wrap = document.createElement('div'); wrap.className = 'pxw'; wrap.appendChild(s); wrap.appendChild(tip); box.appendChild(wrap);
      var n = document.createElement('p'); n.className = 'ok'; n.textContent = ymd(R[0][0]) + '부터 ' + ymd(R[R.length - 1][0]) + '까지의 종가예요. ' + (rows.length < 700 && R.length === rows.length ? '시세 자료가 있는 첫날부터 그렸어요. ' : '') + (halt ? '회색 띠는 거래가 없던 ' + halt + '일(거래정지 등)이에요. ' : '') + '그래프 위를 손가락으로 훑으면 날짜별 값이 보여요. ' + (d.note || ''); box.appendChild(n);
      countUp(box);
      if (!still) { var len = line.getTotalLength ? line.getTotalLength() : 0; if (len) { line.style.strokeDasharray = len; line.style.strokeDashoffset = len; line.getBoundingClientRect(); line.style.transition = 'stroke-dashoffset 1.2s cubic-bezier(.3,.7,.3,1)'; line.style.strokeDashoffset = 0; } }
      reveal(s);
    }
    draw();
    onResize(function () { if (document.body.contains(box)) draw(); });
  }

  // 실적: 매출·영업이익률, 이익·현금 추세선, 비율 타일
  function renderFin(box, d) {
    $('#finb').textContent = (d.basis || '') + ' · 단위 억 원';
    var P = d.periods, yrs = P.map(function (p) { return p['기간'].replace('년', ''); });
    var m = function (k) { return P.map(function (p) { return num((p['금액(억원)'] || {})[k]); }); };
    var r = function (k) { return P.map(function (p) { return num((p['지표'] || {})[k]); }); };
    var ni = m('지배주주순이익').some(function (v) { return v != null; }) ? m('지배주주순이익') : m('당기순이익');
    box.innerHTML = '<div class="two"><div class="fd-card"><h3>매출액과 영업이익률</h3><div id="c1"></div></div><div class="fd-card"><h3>이익은 현금으로 들어왔나</h3><p class="ok">네 칸의 눈금이 같아서 높이를 그대로 견줄 수 있어요.</p><div id="c2"></div></div></div><div class="tiles" id="c3"></div><ul class="list" id="c4"></ul>';
    function draw() {
      lines($('#c1'), yrs, [{ name: '매출액', v: m('매출액') }, { name: '영업이익률', v: r('영업이익률(%)'), unit: '%', dec: 1 }]);
      lines($('#c2'), yrs, [{ name: '영업이익', v: m('영업이익') }, { name: '순이익', v: ni }, { name: '영업현금흐름', v: m('영업현금흐름') }, { name: 'FCF(잉여현금흐름)', v: m('FCF') }], { shared: true, h: 92 });
    }
    draw(); onResize(function () { if (document.body.contains(box)) draw(); });
    var T = [['매출총이익률(%)', '매출총이익률', '%', 1], ['영업이익률(%)', '영업이익률', '%', 1], ['ROE(%)', 'ROE', '%', 1], ['부채비율(%)', '부채비율', '%', 0], ['이자보상배율(배)', '이자보상배율', '배', 1]];
    $('#c3').innerHTML = T.map(function (t) {
      var v = r(t[0]), lastv = v[v.length - 1];
      return '<div class="tile"><span>' + t[1] + '</span><b class="num cu">' + (lastv == null ? '–' : fmt(lastv, t[3]) + t[2]) + '</b>' + spark(v) + '<small>' + yrs[0] + '→' + yrs[yrs.length - 1] + '</small></div>';
    }).join('');
    $('#c4').innerHTML = (d.notes || []).map(function (n) { return '<li>' + esc(n) + '</li>'; }).join('');
    countUp(box); reveal($('#c3'));
  }
  function spark(v) {
    var ok = v.filter(function (x) { return x != null; }); if (ok.length < 2) return '<svg class="tsp"></svg>';
    var lo = Math.min.apply(null, ok), hi = Math.max.apply(null, ok), W = 120, H = 34;
    var pts = []; v.forEach(function (x, i) { if (x != null) pts.push((i / (v.length - 1) * (W - 6) + 3).toFixed(1) + ',' + (H - 4 - (x - lo) / ((hi - lo) || 1) * (H - 8)).toFixed(1)); });
    var lp = pts[pts.length - 1].split(',');
    return '<svg class="tsp" viewBox="0 0 ' + W + ' ' + H + '" preserveAspectRatio="none" aria-hidden="true"><polyline points="' + pts.join(' ') + '"/><circle cx="' + lp[0] + '" cy="' + lp[1] + '" r="3"/></svg>';
  }
  // 추세선: 항목마다 칸을 나눠 제 눈금으로 그린다(shared면 칸끼리 같은 눈금). 0 기준선, 점마다 값, 적자는 빨강.
  // 값이 없는 해는 잇지 않고 '없음'으로 적는다. dash: 마지막 칸이 '최근 1년'이면 점선과 빈 점으로 구분
  var clipN = 0;
  function lines(box, xs, series, opt) {
    opt = opt || {};
    var W = width(box), n = xs.length, PH = opt.h || 112, TT = 24, PT = 20, PB = 24, B = 24, L = 4, R = 4;
    var H = series.length * (TT + PH) + B, gw = (W - L - R) / n, X = function (i) { return L + gw * i + gw / 2; };
    var s = svg(W, H, (opt.label || '연도별 추세') + ': ' + series.map(function (q) { return q.name + ' ' + xs.map(function (x, i) { return x + ' ' + (q.v[i] == null ? '없음' : fmt(q.v[i], q.dec) + (q.unit || '억')); }).join(', '); }).join(' / '));
    s.classList.add('tln');
    var all = [].concat.apply([], series.map(function (q) { return q.v; })).filter(function (v) { return v != null; });
    xs.forEach(function (x, i) { el('line', { class: 'gl', x1: X(i), x2: X(i), y1: TT, y2: H - B }, s); text(s, X(i), H - 6, x, 'ax', 'middle'); });
    series.forEach(function (q, k) {
      var y0 = k * (TT + PH), ok = q.v.filter(function (v) { return v != null; });
      // 10조 원이 넘는 회사는 칸 전체를 조 단위로 적는다(숫자가 옆 해와 겹치지 않게)
      var jo = q.unit !== '%' && (opt.shared ? all : ok).some(function (v) { return Math.abs(v) >= 1e5; });
      text(s, L, y0 + 15, q.name + (q.unit === '%' ? '(%)' : jo ? '(조)' : '(억)'), 'axt');
      if (!ok.length) { text(s, W / 2, y0 + TT + PH / 2, '자료 없음', 'ax', 'middle'); return; }
      var ref = opt.shared ? all : ok, hi = Math.max(0, Math.max.apply(null, ref)), lo = Math.min(0, Math.min.apply(null, ref)); if (hi === lo) hi = lo + 1;
      var Y = function (v) { return y0 + TT + PT + (hi - v) / (hi - lo) * (PH - PT - PB); }, z = Y(0);
      el('line', { class: 'zero', x1: L, x2: W - R, y1: z, y2: z }, s); text(s, W - R, z - 3, '0', 'ax z0', 'end');
      // 0 위는 초록, 아래는 빨강
      var id = 'tl' + (++clipN), defs = el('defs', {}, s);
      [['p', y0, z - y0], ['n', z, y0 + TT + PH - z]].forEach(function (c) { el('rect', { x: 0, y: c[1], width: W, height: Math.max(0, c[2]) }, el('clipPath', { id: id + c[0] }, defs)); });
      for (var i = 1; i < n; i++) if (q.v[i] != null && q.v[i - 1] != null) ['p', 'n'].forEach(function (c) {
        el('path', { class: 'tll ' + c + (opt.dash && i === n - 1 ? ' ttm' : ''), d: 'M' + X(i - 1).toFixed(1) + ',' + Y(q.v[i - 1]).toFixed(1) + 'L' + X(i).toFixed(1) + ',' + Y(q.v[i]).toFixed(1), 'clip-path': 'url(#' + id + c + ')' }, s);
      });
      q.v.forEach(function (v, i) {
        if (v == null) { text(s, X(i), z - 6, '없음', 'ax', 'middle'); return; }
        var a = q.v[i - 1], b = q.v[i + 1], dip = (a != null || b != null) && (a == null || v < a) && (b == null || v < b);
        el('circle', { class: 'tld' + (v < 0 ? ' n' : '') + (opt.dash && i === n - 1 ? ' ttm' : ''), cx: X(i).toFixed(1), cy: Y(v).toFixed(1), r: 4 }, s);
        text(s, X(i), Y(v) + (dip ? 17 : -9), jo ? fmt(v / 1e4, 1) : fmt(v, q.dec), 'bv' + (v < 0 ? ' n' : ''), 'middle');
      });
    });
    box.innerHTML = ''; box.appendChild(s); reveal(s);
  }

  // 자금조달
  function renderCapital(box, d, price) {
    var cb = d.cb || {}, dil = d.dilution || {}, ri = d.rights || {}, ev = d.events || {};
    var html = '';
    var base = num(dil['현재 발행주식']), cbn = cb['합계'] ? num(cb['합계']['전환 가능 주식 수']) : 0, pend = num(dil['유증 예정 신주']) || 0;
    if (base) {
      var tot = base + (cbn || 0) + pend, pct = function (v) { return (v / tot * 100); };
      html += '<div class="fd-card"><h3>완전 희석 시 주식 수</h3><p class="dil-big"><b class="num cu">' + fmt((tot / base - 1) * 100, 1) + '%</b> 늘어남 <small>(' + fmt(base) + '주 → ' + fmt(tot) + '주)</small></p>' +
        '<div class="dil" role="img" aria-label="주식 수 구성"><span class="d0" style="--w:' + pct(base).toFixed(2) + '%"></span>' + (cbn ? '<span class="d1" style="--w:' + pct(cbn).toFixed(2) + '%"></span>' : '') + (pend ? '<span class="d2" style="--w:' + pct(pend).toFixed(2) + '%"></span>' : '') + '</div>' +
        '<div class="legend"><span><i class="k5"></i>현재 발행주식 ' + fmt(pct(base), 1) + '%</span>' + (cbn ? '<span><i class="k6"></i>CB 전환 가능 ' + fmt(cbn) + '주 · ' + fmt(pct(cbn), 1) + '%</span>' : '<span>미전환 CB 없음</span>') + (pend ? '<span><i class="k7"></i>유증 예정 ' + fmt(pend) + '주</span>' : '') + '</div></div>';
    } else if (dil.error) html += '<p class="ok">희석 계산: ' + esc(dil.error) + '</p>';
    var rows = cb['회차별'] || [];
    if (rows.length) {
      var px = num(price);
      html += '<h3 class="fd-h3">미전환 전환사채 ' + rows.length + '건</h3><div class="cbs">' + rows.map(function (r) {
        var cv = num(r['현재 전환가(원)']), fl = num(r['리픽싱 하한(원)']), gap = px && cv ? (px / cv - 1) * 100 : null;
        var lo = Math.min.apply(null, [cv, fl, px].filter(Boolean)) * 0.85, hi = Math.max.apply(null, [cv, fl, px].filter(Boolean)) * 1.15;
        var P = function (v) { return ((v - lo) / (hi - lo) * 100).toFixed(1) + '%'; };
        var can = canConvert(r);
        return '<div class="fd-card cb"><div class="cb-h"><b>' + esc(r['회차']) + '회차</b><span class="' + (can ? 'pill on' : 'pill') + '">' + (can ? '지금 전환 가능' : can === false ? '전환 기간 아님' : '전환 기간 확인 필요') + '</span></div>' +
          '<div class="cb-k"><div><small>미전환 잔액</small><b class="num">' + eok(num(r['미전환 잔액(원)']) / 1e8) + '</b></div><div><small>전환 가능 주식</small><b class="num">' + fmt(r['전환 가능 주식 수']) + '주</b></div><div><small>만기</small><b class="num">' + esc(r['만기'] || '–') + '</b></div></div>' +
          (cv ? '<div class="gauge">' + (fl ? '<i class="g-fl' + edge(P(fl)) + '" style="--x:' + P(fl) + '"><span>하한 ' + fmt(fl) + '</span></i>' : '') + '<i class="g-cv' + edge(P(cv)) + '" style="--x:' + P(cv) + '"><span>전환가 ' + fmt(cv) + '</span></i>' + (px ? '<i class="g-px' + edge(P(px)) + '" style="--x:' + P(px) + '"><span>주가 ' + fmt(px) + '</span></i>' : '') + '</div>' : '') +
          (gap != null ? '<p class="cb-n ' + (gap > 0 ? 'w' : '') + '">' + (gap > 0 ? '주가가 전환가보다 ' + fmt(gap, 1) + '% 높아 전환 후 매도 물량이 나올 수 있어요.' : '주가가 전환가보다 ' + fmt(-gap, 1) + '% 낮아 당장 전환 이점은 적어요. 리픽싱으로 전환가가 내려갈 수 있어요.') + '</p>' : '') +
          '<p class="ok">전환청구기간 ' + esc(r['전환청구기간'] || '–') + ' · 이자율 ' + esc(r['표면/만기 이자율(%)'] || '–') + '%</p></div>';
      }).join('') + '</div>';
    } else html += '<p class="fd-none">만기가 남은 전환사채가 없습니다.</p>';
    // 3년 타임라인
    var items = [], colors = { '전환사채(CB) 발행': 'k6', '신주인수권부사채(BW) 발행': 'k6', '유상증자': 'k7', '무상증자': 'k5', '감자': 'k3', '자기주식 취득': 'k2', '소송': 'k1' };
    Object.keys(ev).forEach(function (k) { if (Array.isArray(ev[k])) ev[k].forEach(function (x) { var dt = String(x.rcept_no || '').slice(0, 8); if (dt.length === 8) items.push({ d: dt, t: k, link: x['링크'], c: colors[k] || 'k0' }); }); });
    (ri['건별 이력'] || []).forEach(function (g) { (g['공시 목록'] || []).forEach(function (x) { if (/정정/.test(x['제목'])) items.push({ d: String(x['제출일']), t: '유상증자 정정', link: 'https://dart.fss.or.kr/dsaf001/main.do?rcpNo=' + x.rcept_no, c: 'k4' }); }); });
    items.sort(function (a, b) { return a.d < b.d ? -1 : 1; });
    html += '<div class="fd-card"><h3>최근 3년 자금조달·자본 변동 공시</h3><div id="tl"></div><ul class="tl-list" id="tll"></ul></div>';
    (ri['건별 이력'] || []).forEach(function (g) {
      var c = g['현재'] || {}, ch = g['변경 이력'] || {};
      html += '<div class="fd-card ri"><h3>유상증자 · 최초 공시 ' + esc(g['최초 공시일']) + '</h3><div class="cb-k"><div><small>방식</small><b>' + esc(c['증자방식'] || '–') + '</b></div><div><small>신주</small><b class="num">' + esc(c['신주수'] || '–') + '주</b></div><div><small>발행가</small><b class="num">' + esc(c['발행가액'] || '–') + '원</b></div><div><small>납입일</small><b class="num">' + esc(c['납입일'] || '–') + '</b></div></div>' +
        ((ch['납입일'] || []).length > 1 ? '<div class="steps">' + ch['납입일'].map(function (x, i) { return '<span style="--i:' + i + '">' + esc(x) + '</span>'; }).join('<i>→</i>') + '</div><p class="cb-n w">납입일이 ' + (ch['납입일'].length - 1) + '번 미뤄졌어요.</p>' : '') +
        (c['배정대상자'] ? '<p class="ok">배정대상자: ' + esc(c['배정대상자']) + '</p>' : '') + '</div>';
    });
    box.innerHTML = html;
    function drawTl() {
      var tb = $('#tl', box); if (!tb) return;
      if (!items.length) { tb.innerHTML = '<p class="fd-none">최근 3년 동안 해당 공시가 없습니다.</p>'; return; }
      var W = width(tb), H = 92, L = 10, Rr = 10, now = new Date(), start = new Date(now.getFullYear() - 3, now.getMonth(), now.getDate());
      var X = function (s) { var t = new Date(+s.slice(0, 4), +s.slice(4, 6) - 1, +s.slice(6, 8)); return L + (t - start) / (now - start) * (W - L - Rr); };
      var sv = svg(W, H, '공시 타임라인'); el('line', { class: 'zero', x1: L, x2: W - Rr, y1: 46, y2: 46 }, sv);
      for (var y = start.getFullYear() + 1; y <= now.getFullYear(); y++) { var xx = X(y + '0101'); el('line', { class: 'gl', x1: xx, x2: xx, y1: 30, y2: 62 }, sv); text(sv, xx, 80, y + '년', 'ax', 'middle'); }
      var lanes = {};
      items.forEach(function (it, i) {
        var x = X(it.d), lane = 0; while (lanes[lane] != null && x - lanes[lane] < 14) lane++; lanes[lane] = x;
        var a = el('a', { href: it.link || '#', target: '_blank', rel: 'noopener', class: 'tl-pt', style: '--i:' + i }, sv);
        el('circle', { cx: x, cy: 46 - lane * 13 * (lane % 2 ? -1 : 1) - (lane ? 0 : 0), r: 6, class: 'tl ' + it.c }, a);
        var t = el('title', {}, a); t.textContent = ymd(it.d) + ' ' + it.t;
      });
      tb.innerHTML = ''; tb.appendChild(sv); reveal(sv);
    }
    drawTl(); onResize(function () { if (document.body.contains(box)) drawTl(); });
    var ll = $('#tll', box); if (ll) ll.innerHTML = items.slice().reverse().slice(0, 12).map(function (it) { return '<li><i class="' + it.c + '"></i><span class="num">' + ymd(it.d) + '</span><a href="' + esc(it.link || '#') + '" rel="noopener" target="_blank">' + esc(it.t) + '</a></li>'; }).join('');
    countUp(box); $$('.dil, .gauge, .steps', box).forEach(reveal);
  }

  // 주주·공시
  function renderHolders(box, d) {
    var h = d.holders || {}, ds = Array.isArray(d.disclosures) ? d.disclosures : [], html = '';
    var top = (h['최대주주 현황'] || {})['명단'] || [];
    var common = top.filter(function (r) { return !r['주식종류'] || /보통/.test(r['주식종류']); });
    var sum = common.reduce(function (a, r) { return a + (num(r['지분율(%)']) || 0); }, 0);
    if (common.length) {
      var R = 70, C = 2 * Math.PI * R, off = 0, segs = '', cols = ['var(--em)', '#2f7d63', '#5e8f80', '#8aa39a', '#a9beb6', '#c8d6d0'];
      common.slice(0, 6).forEach(function (r, i) { var p = (num(r['지분율(%)']) || 0) / 100; segs += '<circle r="' + R + '" cx="90" cy="90" class="seg' + '" style="stroke:' + cols[i] + ';--d:' + (p * C).toFixed(1) + ';--o:' + (-off * C).toFixed(1) + ';--i:' + i + '" stroke-dasharray="' + (p * C).toFixed(1) + ' ' + C.toFixed(1) + '" stroke-dashoffset="' + (-off * C).toFixed(1) + '"/>'; off += p; });
      html += '<div class="two"><div class="fd-card"><h3>최대주주와 특수관계인</h3><p class="sub">' + esc((h['최대주주 현황'] || {})['기준보고서'] || '') + ' 기준 · 보통주</p><div class="donut-w"><svg class="donut" viewBox="0 0 180 180" role="img" aria-label="지분율"><circle r="' + R + '" cx="90" cy="90" class="track"/>' + segs + '<text x="90" y="88" text-anchor="middle" class="dn-v">' + fmt(sum, 1) + '%</text><text x="90" y="110" text-anchor="middle" class="dn-l">합계</text></svg>' +
        '<ul class="hl">' + common.slice(0, 8).map(function (r, i) { return '<li><i style="background:' + (cols[i] || '#ccc') + '"></i><span>' + esc(r['이름']) + ' <small>' + esc(r['관계'] || '') + '</small></span><b class="num">' + esc(r['지분율(%)']) + '%</b></li>'; }).join('') + '</ul></div></div>';
    } else html += '<div class="two"><div class="fd-card"><h3>최대주주</h3><p class="fd-none">정기보고서 최대주주 현황을 찾지 못했습니다.</p></div>';
    var big = h['5% 대량보유 보고 (최근)'] || [], exe = h['임원·주요주주 지분 변동 (최근)'] || [];
    html += '<div class="fd-card"><h3>최근 지분 변동 보고</h3>' +
      (big.length || exe.length ? '<ul class="tl-list">' + big.map(function (r) { var c = num(r['증감(%p)']); return '<li><i class="' + (c < 0 ? 'k1' : 'k0') + '"></i><span class="num">' + ymd(r['날짜']) + '</span><span>' + esc(r['보고자']) + ' <b class="num">' + esc(r['지분율(%)']) + '%</b> <small class="' + (c < 0 ? 'dn' : 'up') + '">' + (c > 0 ? '+' : '') + esc(r['증감(%p)'] || '') + '%p</small> <small>5% 보고 · ' + esc(r['사유'] || '') + '</small></span></li>'; }).join('') +
        exe.map(function (r) { var c = num(r['증감']); return '<li><i class="' + (c < 0 ? 'k1' : 'k2') + '"></i><span class="num">' + ymd(r['날짜']) + '</span><span>' + esc(r['보고자']) + ' <small>' + esc(r['직위'] || '') + '</small> <b class="num ' + (c < 0 ? 'dn' : 'up') + '">' + (c > 0 ? '+' : '') + fmt(c) + '주</b></span></li>'; }).join('') + '</ul>' : '<p class="fd-none">최근 보고가 없습니다.</p>') + '</div></div>';
    html += '<div class="fd-card"><h3>최근 120일 공시 ' + ds.filter(function (x) { return x['제목']; }).length + '건</h3>' + (ds.length && ds[0]['제목'] ? '<ul class="disc">' + ds.slice(0, 30).map(function (x) {
      var t = x['제목'] || '', c = /소유|대량|지분/.test(t) ? 'k2' : /전환|사채|유상|증자|감자|신주/.test(t) ? 'k6' : /보고서/.test(t) ? 'k5' : 'k0';
      return '<li><i class="' + c + '"></i><span class="num">' + ymd(x['날짜']) + '</span><a href="' + esc(x['링크']) + '" target="_blank" rel="noopener">' + esc(t) + '</a></li>';
    }).join('') + '</ul>' : '<p class="fd-none">최근 공시가 없습니다.</p>') + '</div>';
    box.innerHTML = html; $$('.donut', box).forEach(reveal);
  }

  window.KSDetail = {
    price: renderPrice, fin: renderFin, capital: renderCapital, holders: renderHolders, lines: lines
  };
})();
