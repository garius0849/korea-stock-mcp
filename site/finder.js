// 조건 검색: 조건 → 결과(산점도·목록) → 종목 상세(주가·실적·자금조달·주주/공시)
(function () {
  'use strict';
  var root = document.getElementById('fd');
  var API = (window.FINDER_API || root.dataset.api || '').replace(/\/$/, '');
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
  function mk(m) { return m === 'KOSPI' ? '코스피' : m === 'KOSDAQ' ? '코스닥' : (m || ''); }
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

  function api(path, onSlow) {
    var t0 = Date.now(), timer = onSlow ? setInterval(function () { onSlow(Math.round((Date.now() - t0) / 1000)); }, 1000) : null;
    var ctl = window.AbortController ? new AbortController() : null;
    var kill = setTimeout(function () { if (ctl) ctl.abort(); }, 150000);
    return fetch(API + path, ctl ? { signal: ctl.signal } : {}).then(function (r) {
      return r.json().catch(function () { return { error: '응답을 읽지 못했습니다 (' + r.status + ')' }; }).then(function (d) {
        if (!r.ok || (d && d.error)) throw new Error(d && d.error || ('오류 ' + r.status));
        return d;
      });
    }, function (e) {
      throw new Error(e && e.name === 'AbortError' ? '서버 응답이 너무 늦습니다. 잠시 뒤 다시 시도해 주세요.' : '서버에 연결하지 못했습니다. 잠시 뒤 다시 시도해 주세요.');
    }).finally(function () { if (timer) clearInterval(timer); clearTimeout(kill); });
  }
  function waitMsg(s) { return s < 4 ? '불러오는 중…' : s < 60 ? '서버를 깨우고 전 종목 데이터를 모으는 중이에요… ' + s + '초 (무료 서버라 처음엔 1분쯤 걸릴 수 있어요)' : '조금만 더 기다려 주세요… ' + s + '초'; }
  function skel(n) { var h = '<div class="skel">'; for (var i = 0; i < (n || 3); i++) h += '<i></i>'; return h + '</div>'; }
  function errBox(msg, retry) {
    var d = document.createElement('div'); d.className = 'fd-err';
    d.innerHTML = '<p>' + esc(msg) + '</p>' + (retry ? '<button class="btn ghost" type="button">다시 시도</button>' : '');
    if (retry) d.querySelector('button').onclick = retry;
    return d;
  }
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

  // ---------- 검색 폼 ----------
  // 조건만 고르고, 찾기 버튼을 눌렀을 때만 서버에 묻고 결과를 보여 준다.
  var form = $('#f'), state = { market: 'ALL' }, goBtn = $('#go');
  $$('[data-k="market"]', form).forEach(function (b) {
    b.onclick = function () { state.market = b.dataset.v; $$('[data-k="market"]', form).forEach(function (x) { x.setAttribute('aria-pressed', x === b); }); };
  });
  function markChip() {
    var a = form.cap_min.value, b = form.cap_max.value;
    $$('#capchips button').forEach(function (c) { c.setAttribute('aria-pressed', c.dataset.min === a && c.dataset.max === b); });
  }
  $$('#capchips button').forEach(function (c) { c.onclick = function () { form.cap_min.value = c.dataset.min; form.cap_max.value = c.dataset.max; markChip(); }; });
  form.cap_min.oninput = form.cap_max.oninput = markChip;

  function params() {
    var p = new URLSearchParams();
    if (state.market !== 'ALL') p.set('market', state.market);
    if (form.ind.value) p.set('ind', form.ind.value);
    ['cap_min', 'cap_max', 'por_max', 'pbr_max', 'roe_min'].forEach(function (k) { var v = form[k].value.trim().replace(/,/g, ''); if (v !== '' && !isNaN(+v)) p.set(k, v); });
    var ex = $$('input[name="ex"]:checked', form).map(function (x) { return x.value; });
    p.set('exclude', ex.join(',')); // 비어 있어도 적는다: 처음 상태(관리종목 빼기)와 구별하려고
    if (!form.holding.checked) p.set('holding', '0');
    if (form.sort.value !== 'score') p.set('sort', form.sort.value);
    return p;
  }
  function load(p) {
    state.market = p.get('market') || 'ALL';
    $$('[data-k="market"]', form).forEach(function (x) { x.setAttribute('aria-pressed', x.dataset.v === state.market); });
    ['cap_min', 'cap_max', 'por_max', 'pbr_max'].forEach(function (k) { form[k].value = p.get(k) || ''; });
    var iv = p.get('ind') || '';
    form.ind.value = $$('option', form.ind).some(function (o) { return o.value === iv; }) ? iv : '';
    form.roe_min.value = p.has('roe_min') ? p.get('roe_min') : '5';
    var ex = (p.has('exclude') ? p.get('exclude') : 'admin').split(',');
    $$('input[name="ex"]', form).forEach(function (x) { x.checked = ex.indexOf(x.value) >= 0; });
    form.holding.checked = p.get('holding') !== '0';
    form.sort.value = p.get('sort') || 'score';
    markChip();
  }

  var last = null, seq = 0;
  form.onsubmit = function (e) {
    e.preventDefault();
    var p = params(); p.set('limit', '60');
    history.replaceState(null, '', p.toString() ? '?' + p.toString() : location.pathname);
    runSearch(p, true);
  };
  function setGo() { goBtn.textContent = '찾기'; }
  // 찾기를 누르기 전에는 결과 자리에 안내만 둔다
  function guide() {
    $('#v-result').hidden = false; $('#st').textContent = '';
    $('#res').innerHTML = '<div class="fd-empty"><h2>조건을 고르고 찾기를 누르세요</h2><p class="lead">맞는 종목이 여기에 나옵니다.</p></div>';
  }
  function runSearch(p, scroll, tries) {
    var vr = $('#v-result'), st = $('#st'), res = $('#res'), my = tries ? seq : ++seq, t0 = tries ? runSearch.t0 : (runSearch.t0 = Date.now());
    showView('search');
    vr.hidden = false;
    if (!last) res.innerHTML = skel(6);
    res.classList.add('busy');
    st.textContent = waitMsg(0);
    goBtn.textContent = '찾는 중…';
    if (scroll) vr.scrollIntoView({ behavior: still ? 'auto' : 'smooth' });
    if (!p.has('limit')) p.set('limit', '60');
    api('/api/screen?' + p.toString(), function () { if (my === seq) st.textContent = waitMsg(Math.round((Date.now() - t0) / 1000)); }).then(function (d) {
      if (my !== seq) return;
      last = d; st.textContent = ''; res.classList.remove('busy');
      setGo();
      renderResults(d);
    }, function (e) {
      if (my !== seq) return;
      // 무료 서버가 잠에서 깨는 동안에는 연결이 끊기거나 502가 온다: 잠깐 뒤 저절로 다시 시도
      if ((tries || 0) < 6 && /연결하지 못|\((502|503|504)\)|오류 50[234]/.test(e.message)) {
        st.textContent = waitMsg(Math.max(5, Math.round((Date.now() - t0) / 1000)));
        setTimeout(function () { if (my === seq) runSearch(p, false, (tries || 0) + 1); }, 8000);
        return;
      }
      st.textContent = ''; res.classList.remove('busy'); setGo();
      res.innerHTML = ''; res.appendChild(errBox(e.message, function () { runSearch(p); }));
    });
  }

  // ---------- 결과 ----------
  function renderResults(d) {
    var res = $('#res'), R = d.results;
    if (!R.length) {
      res.innerHTML = '<div class="fd-empty"><h2>조건에 맞는 종목이 없어요</h2><p class="lead">' + '업종을 넓히거나, POR·PBR 상한을 올리거나 영업ROE 하한을 낮춰 보세요.' + '</p></div>';
      return;
    }
    // 새 조건은 서버를 새로 배포한 뒤부터 통한다(v: 2). 그 전에는 골라도 걸러지지 않으니 그렇게 알린다
    var asked = $$('input[name="ex"]:checked', form).filter(function (x) { return /^(line|qloss|cb)$/.test(x.value); }).length;
    if (asked && !d.v) $('#st').textContent = '상장 유지 기준·최근 분기 적자·CB 조건은 서버를 새로 올린 뒤부터 걸러져요.';
    var flagged = R.filter(function (r) { return r.flags.length; }).length;
    res.innerHTML =
      '<div class="fd-head"><div><p class="eyebrow fd-ey">' + esc(d.asof) + ' 기준 · ' + esc(d.fiscal) + '</p>' +
      '<h2>조건에 맞는 <span class="cu">' + fmt(d.total) + '</span>곳' + (d.total > R.length ? ' <small>상위 ' + R.length + '곳 표시</small>' : '') + '</h2></div>' +
      '<div class="fd-sum"><div><b class="cu num">' + fmt(median(R, 'por'), 2) + '배</b><span>POR 중앙값</span></div><div><b class="cu num">' + fmt(median(R, 'pbr'), 2) + '배</b><span>PBR 중앙값</span></div><div><b class="cu num">' + fmt(median(R, 'roe'), 1) + '%</b><span>영업ROE 중앙값</span></div><div><b class="cu num">' + flagged + '곳</b><span>점검할 신호 있음</span></div></div></div>' +
      '<div class="fd-card"><div class="fd-ch"><h3>한눈에 보기</h3><div class="seg sm" id="ax"><button type="button" data-v="roe" aria-pressed="true">세로 영업ROE</button><button type="button" data-v="pbr" aria-pressed="false">세로 PBR</button></div></div>' +
      '<p class="sub">왼쪽일수록 영업이익에 비해 시가총액이 작습니다(POR이 낮음). 점이 클수록 시가총액이 크고, 빨간 점은 점검할 신호가 있는 종목. 점을 누르면 상세로 갑니다.</p><div class="scw" id="scw"></div></div>' +
      '<ol class="fd-list" id="list"></ol>';
    var list = $('#list');
    var mx = Math.max.apply(null, R.map(function (r) { return r.score || 0; })) || 100;
    list.innerHTML = R.map(function (r, i) {
      var fl = r.flags.length ? r.flags.map(function (f) { return '<span class="flag">' + esc(f) + '</span>'; }).join('') : '<span class="okb">신호 없음</span>';
      return '<li style="--i:' + Math.min(i, 20) + '"><a href="#' + r.code + '" data-code="' + r.code + '">' +
        '<span class="rk num">' + (i + 1) + '</span>' +
        '<span class="nm"><b>' + esc(r.name) + '</b><small>' + r.code + ' · ' + mk(r.market) + (r.ind ? ' · ' + esc(r.ind) : '') + ' · 시총 ' + eok(r.cap) + '</small></span>' +
        '<span class="mt"><span><small>POR</small><b class="num">' + fmt(r.por, 2) + '</b></span><span><small>PBR</small><b class="num">' + fmt(r.pbr, 2) + '</b></span><span><small>영업ROE</small><b class="num">' + fmt(r.roe, 1) + '%</b></span></span>' +
        '<span class="sc2"><span class="meter"><i style="width:' + (r.score / mx * 100).toFixed(0) + '%"></i></span><b class="num">' + fmt(r.score, 1) + '</b></span>' +
        '<span class="fls">' + fl + '</span></a></li>';
    }).join('');
    countUp(res);
    reveal(list);
    var mode = 'roe';
    function draw() { drawScatter($('#scw'), R, mode); }
    draw();
    $$('#ax button').forEach(function (b) { b.onclick = function () { mode = b.dataset.v; $$('#ax button').forEach(function (x) { x.setAttribute('aria-pressed', x === b); }); moveScatter($('#scw'), R, mode); }; });
    onResize(function () { if (!$('#v-result').hidden && $('#scw')) draw(); });
  }
  function median(R, k) { var v = R.map(function (r) { return r[k]; }).filter(function (x) { return x != null; }).sort(function (a, b) { return a - b; }); if (!v.length) return null; var m = v.length >> 1; return v.length % 2 ? v[m] : (v[m - 1] + v[m]) / 2; }

  function scatterGeom(box, R, mode) {
    var W = width(box), H = Math.round(Math.min(420, Math.max(280, W * 0.5))), L = 46, Rr = 14, T = 24, B = 38;
    var xs = niceTicks(0, Math.max.apply(null, R.map(function (r) { return r.por; })) * 1.05, W < 500 ? 4 : 6);
    var ys = niceTicks(0, Math.max.apply(null, R.map(function (r) { return r[mode]; })) * 1.08, 5);
    var xm = xs[xs.length - 1], ym = ys[ys.length - 1];
    return { W: W, H: H, L: L, R: Rr, T: T, B: B, xs: xs, ys: ys, X: function (v) { return L + v / xm * (W - L - Rr); }, Y: function (v) { return H - B - v / ym * (H - T - B); } };
  }
  function drawScatter(box, R, mode) {
    var g = scatterGeom(box, R, mode), s = svg(g.W, g.H, '산점도'); s.classList.add('sc2c');
    var grid = el('g', { class: 'grid' }, s);
    g.xs.forEach(function (v) { el('line', { class: 'gl', x1: g.X(v), x2: g.X(v), y1: g.T, y2: g.H - g.B }, grid); text(grid, g.X(v), g.H - g.B + 16, v, 'ax', 'middle'); });
    g.ys.forEach(function (v) { el('line', { class: 'gl', x1: g.L, x2: g.W - g.R, y1: g.Y(v), y2: g.Y(v) }, grid); text(grid, g.L - 6, g.Y(v) + 4, v + (mode === 'roe' ? '%' : ''), 'ax', 'end'); });
    text(grid, g.W - g.R, g.H - 4, 'POR(배) → 높음', 'axt', 'end');
    text(grid, g.L, g.T - 8, mode === 'roe' ? '영업ROE ↑ 높음' : 'PBR ↑ 높음', 'axt');
    var mc = Math.max.apply(null, R.map(function (r) { return r.cap; }));
    var dots = el('g', {}, s);
    R.slice().sort(function (a, b) { return b.cap - a.cap; }).forEach(function (r, i) {
      var a = el('a', { href: '#' + r.code, class: 'pt', style: '--i:' + Math.min(i, 40) + ';transform:translate(' + g.X(r.por).toFixed(1) + 'px,' + g.Y(r[mode]).toFixed(1) + 'px)', 'data-code': r.code }, dots);
      el('circle', { r: (4 + 8 * Math.sqrt(r.cap / mc)).toFixed(1), class: 'dot' + (r.flags.length ? ' fl' : '') }, a);
      var t = el('title', {}, a); t.textContent = r.name + ' · POR ' + fmt(r.por, 2) + ' · PBR ' + fmt(r.pbr, 2) + ' · 영업ROE ' + fmt(r.roe, 1) + '%';
    });
    box.innerHTML = ''; box.appendChild(s); box._g = g; box._grid = grid;
    reveal(s);
  }
  function moveScatter(box, R, mode) {
    var g = scatterGeom(box, R, mode), s = box.querySelector('svg');
    if (!s) return drawScatter(box, R, mode);
    var by = {}; R.forEach(function (r) { by[r.code] = r; });
    $$('.pt', s).forEach(function (a) { var r = by[a.dataset.code]; a.style.transform = 'translate(' + g.X(r.por).toFixed(1) + 'px,' + g.Y(r[mode]).toFixed(1) + 'px)'; });
    var old = box._grid, ng = el('g', { class: 'grid fadein' });
    g.ys.forEach(function (v) { el('line', { class: 'gl', x1: g.L, x2: g.W - g.R, y1: g.Y(v), y2: g.Y(v) }, ng); text(ng, g.L - 6, g.Y(v) + 4, v + (mode === 'roe' ? '%' : ''), 'ax', 'end'); });
    g.xs.forEach(function (v) { el('line', { class: 'gl', x1: g.X(v), x2: g.X(v), y1: g.T, y2: g.H - g.B }, ng); text(ng, g.X(v), g.H - g.B + 16, v, 'ax', 'middle'); });
    text(ng, g.W - g.R, g.H - 4, 'POR(배) → 높음', 'axt', 'end');
    text(ng, g.L, g.T - 8, mode === 'roe' ? '영업ROE ↑ 높음' : 'PBR ↑ 높음', 'axt');
    s.insertBefore(ng, old); s.removeChild(old); box._grid = ng;
  }

  // ---------- 화면 전환 ----------
  function showView(v) {
    $('#v-search').hidden = v === 'detail';
    $('#v-result').hidden = v === 'detail' || !last && !$('#res').innerHTML;
    $('#v-detail').hidden = v !== 'detail';
  }
  function route() {
    var code = (location.hash || '').replace('#', '').toUpperCase();
    if (/^[0-9A-Z]{6}$/.test(code)) { showDetail(code); return; }
    showView('search');
    // 처음 들어오면 찾지 않는다: 찾기 버튼을 누를 때까지 안내만 보여 준다
    if (!last && !seq) guide();
  }
  window.addEventListener('hashchange', route);
  window.addEventListener('popstate', function () {
    load(new URLSearchParams(location.search));
    if (/^#[0-9A-Z]{6}$/i.test(location.hash)) { route(); return; }
    showView('search');
  });

  // ---------- 상세 ----------
  var curCode = null, curPrice = null;
  function showDetail(code) {
    showView('detail');
    window.scrollTo(0, 0);
    if (curCode === code) return;
    curCode = code; curPrice = null;
    var v = $('#v-detail');
    var back = last ? '<a class="fd-back" href="#" id="back">← 검색 결과로</a>' : '<a class="fd-back" href="finder.html">← 조건 검색으로</a>';
    v.innerHTML =
      '<section class="hero fd-dh"><div class="wrap">' + back + '<div id="dhead">' + skel(2) + '</div></div></section>' +
      '<section class="band"><div class="wrap"><div class="fd-ch"><h2>주가</h2><div class="seg sm" id="per"></div></div><div id="px">' + skel(3) + '</div></div></section>' +
      '<section class="band alt"><div class="wrap" data-ins="pstats"></div></section>' +
      '<section class="band"><div class="wrap"><h2>최근 5년 실적과 현금</h2><p class="lead" id="finb">DART 사업보고서 기준, 단위 억 원</p><div id="fin">' + skel(4) + '</div></div></section>' +
      '<section class="band alt"><div class="wrap" data-ins="trend"></div></section>' +
      '<section class="band"><div class="wrap" data-ins="anomaly"></div></section>' +
      '<section class="band alt"><div class="wrap" data-ins="position"></div></section>' +
      '<section class="band"><div class="wrap" data-ins="peers"></div></section>' +
      '<section class="band alt"><div class="wrap"><h2>전환사채·유상증자·희석</h2><p class="lead">미전환 CB가 모두 주식으로 바뀌면 주식 수가 얼마나 늘어나는지, 최근 3년 자금조달 공시가 언제 있었는지 봅니다.</p><div id="cap">' + skel(4) + '</div></div></section>' +
      '<section class="band"><div class="wrap"><h2>대주주 지분과 최근 공시</h2><div id="hold">' + skel(4) + '</div></div></section>' +
      '<section class="band alt"><div class="wrap"><p class="note">DART·네이버 금융 데이터를 자동으로 읽어 만든 화면이라 틀린 값이 있을 수 있습니다. 특정 종목의 매수·매도 권유가 아니며 투자 판단과 책임은 본인에게 있습니다. <a href="https://finance.naver.com/item/main.naver?code=' + code + '" rel="noopener">네이버 금융</a> · <a href="https://dart.fss.or.kr/dsab007/main.do" rel="noopener">DART 공시 검색</a></p></div></section>';
    var b = $('#back'); if (b) b.onclick = function (e) { e.preventDefault(); history.back(); };
    load1('summary', code, '#dhead', renderHead, function (s) { return s > 4 ? waitMsg(s) : ''; });
    load1('price', code, '#px', renderPrice);
    load1('fin', code, '#fin', renderFin);
    load1('capital', code, '#cap', renderCapital);
    load1('holders', code, '#hold', renderHolders);
    if (window.KSInsight) window.KSInsight.mount(v, code, API); // 깊이 보기(insight.js)
  }
  function load1(kind, code, sel, fn, slowMsg) {
    var box = $(sel);
    api('/api/stock/' + code + '/' + kind, slowMsg ? function (s) { var m = slowMsg(s); if (m && box.querySelector('.skel')) box.setAttribute('data-wait', m); } : null).then(function (d) {
      if (curCode !== code) return;
      box.removeAttribute('data-wait'); box.innerHTML = '';
      try { fn(box, d, code); } catch (e) { box.appendChild(errBox('그래프를 그리지 못했습니다: ' + e.message)); }
    }, function (e) {
      if (curCode !== code) return;
      box.removeAttribute('data-wait'); box.innerHTML = '';
      box.appendChild(errBox(e.message, function () { box.innerHTML = skel(3); load1(kind, code, sel, fn, slowMsg); }));
    });
  }

  // 최근 1년 영업이익이 나온 과정 (server: calc). 예전 서버면 아무것도 적지 않는다
  function howLine(d) {
    var c = d.calc; if (!c || c.a == null || c.p == null || c.c == null) return '';
    var dec = c.span.indexOf('1~') === 0, w = function (v) { return ' ' + fmt(v, 2) + '억'; }; // 12월 결산이 아니면 연도 대신 사업연도로 적는다
    return '<p class="fd-src">영업이익: ' + (dec ? c.year + '년 전체' : '지난 사업연도 전체') + w(c.a) + ' − 작년 ' + esc(c.span) + w(c.p) + ' + 올해 ' + esc(c.span) + w(c.c) + ' = 최근 1년' + w(c.t) + '</p>';
  }

  function renderHead(box, d) {
    document.title = d.name + ' 종목 분석 | 저평가 주식찾기';
    curPrice = num(d.price);
    var up = num(d.chg);
    var kp = function (v, u, l, dec) { return '<div><b class="num cu">' + (v == null ? '–' : fmt(v, dec)) + (v == null ? '' : u) + '</b><span>' + l + '</span></div>'; };
    box.innerHTML = '<h1>' + esc(d.name) + '</h1>' +
      '<div class="tags"><span class="tag num">' + esc(d.code) + '</span>' + (d.market ? '<span class="tag">' + mk(d.market) + '</span>' : '') + (d.ind ? '<span class="tag">' + esc(d.ind) + '</span>' : '') + (d.fs ? '<span class="tag">' + esc(d.fs) + '재무제표</span>' : '') + '</div>' +
      '<div class="mb-starw" data-star="' + esc(d.code) + '"></div>' +
      '<p class="fd-price"><b class="num cu">' + fmt(d.price) + '원</b>' + (up != null ? '<span class="' + (up > 0 ? 'up' : up < 0 ? 'dn' : '') + '">' + (up > 0 ? '▲ ' : up < 0 ? '▼ ' : '') + fmt(Math.abs(up), 2) + '%</span>' : '') + '</p>' +
      '<div class="kpis">' + kp(d.cap, '억', '시가총액') + kp(d.por, '배', 'POR', 2) + kp(d.pbr, '배', 'PBR', 2) + kp(d.roe, '%', '영업ROE', 1) + kp(d.debt_ratio, '%', '부채비율', 1) + '</div>' +
      (d.flags && d.flags.length ? '<div class="tags">' + d.flags.map(function (f) { return '<span class="flag">' + esc(f) + '</span>'; }).join('') + '</div>' : '') +
      '<p class="fd-src">' + esc(d.fiscal || '') + ' · 시세 ' + esc((d.traded_at || '').slice(0, 16).replace('T', ' ')) + '</p>' + howLine(d);
    if (window.KSMember) window.KSMember.scan(box); // 관심 종목 담기(member.js)
    countUp(box);
  }

  // 주가: 기간 선택 + 선 그래프 + 거래량 + 손가락으로 훑기
  function renderPrice(box, d) {
    var rows = d.rows, per = $('#per');
    var P = [['1개월', 22], ['3개월', 66], ['6개월', 126], ['1년', 250], ['3년', 9999]], cur = 250;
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
      var n = document.createElement('p'); n.className = 'ok'; n.textContent = '그래프 위를 손가락으로 훑으면 날짜별 값이 보여요. ' + (d.note || ''); box.appendChild(n);
      countUp(box);
      if (!still) { var len = line.getTotalLength ? line.getTotalLength() : 0; if (len) { line.style.strokeDasharray = len; line.style.strokeDashoffset = len; line.getBoundingClientRect(); line.style.transition = 'stroke-dashoffset 1.2s cubic-bezier(.3,.7,.3,1)'; line.style.strokeDashoffset = 0; } }
      reveal(s);
    }
    draw();
    onResize(function () { if (curCode && document.body.contains(box)) draw(); });
  }

  // 실적: 매출+영업이익률, 이익·현금 묶음 막대, 비율 타일
  function renderFin(box, d) {
    $('#finb').textContent = (d.basis || '') + ' · 단위 억 원';
    var P = d.periods, yrs = P.map(function (p) { return p['기간'].replace('년', ''); });
    var m = function (k) { return P.map(function (p) { return num((p['금액(억원)'] || {})[k]); }); };
    var r = function (k) { return P.map(function (p) { return num((p['지표'] || {})[k]); }); };
    var ni = m('지배주주순이익').some(function (v) { return v != null; }) ? m('지배주주순이익') : m('당기순이익');
    box.innerHTML = '<div class="two"><div class="fd-card"><h3>매출액과 영업이익률</h3><div id="c1"></div></div><div class="fd-card"><h3>이익은 현금으로 들어왔나</h3><div class="legend"><span><i class="k0"></i>영업이익</span><span><i class="k1"></i>순이익</span><span><i class="k2"></i>영업현금흐름</span><span><i class="k3"></i>FCF</span></div><div id="c2"></div></div></div><div class="tiles" id="c3"></div><ul class="list" id="c4"></ul>';
    function draw() {
      bars1($('#c1'), yrs, m('매출액'), r('영업이익률(%)'));
      groups($('#c2'), yrs, [m('영업이익'), ni, m('영업현금흐름'), m('FCF')]);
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
  function bars1(box, yrs, sales, margin) {
    var W = width(box), H = 260, L = 8, Rr = 8, T = 30, B = 26, n = yrs.length;
    var mx = Math.max.apply(null, sales.map(function (v) { return v || 0; })) || 1;
    var s = svg(W, H, '매출액과 영업이익률'), gw = (W - L - Rr) / n, bw = Math.min(46, gw * 0.55);
    var Y = function (v) { return H - B - v / mx * (H - T - B); };
    el('line', { class: 'zero', x1: L, x2: W - Rr, y1: H - B, y2: H - B }, s);
    sales.forEach(function (v, i) {
      var cx = L + gw * i + gw / 2;
      if (v != null) { el('rect', { class: 'gb op2', style: '--i:' + i, x: cx - bw / 2, y: Y(Math.max(v, 0)), width: bw, height: Math.max(2, H - B - Y(Math.max(v, 0))), rx: 4 }, s); text(s, cx, Y(Math.max(v, 0)) - 6, eok(v).replace('억', ''), 'bv', 'middle'); }
      text(s, cx, H - 8, yrs[i], 'ax', 'middle');
    });
    var mm = margin.filter(function (v) { return v != null; });
    if (mm.length) {
      var lo = Math.min(0, Math.min.apply(null, mm)), hi = Math.max.apply(null, mm), mY = function (v) { return T + 6 + (hi - v) / ((hi - lo) || 1) * (H - T - B - 40); };
      var pts = []; margin.forEach(function (v, i) { if (v != null) pts.push([L + gw * i + gw / 2, mY(v), v]); });
      el('polyline', { class: 'mline', points: pts.map(function (p) { return p[0].toFixed(1) + ',' + p[1].toFixed(1); }).join(' ') }, s);
      pts.forEach(function (p) { el('circle', { class: 'mdot', cx: p[0], cy: p[1], r: 4 }, s); text(s, p[0], p[1] - 9, fmt(p[2], 1) + '%', 'mlab', 'middle'); });
    }
    box.innerHTML = '<div class="legend"><span><i class="k5"></i>매출액(억)</span><span><i class="k4"></i>영업이익률</span></div>'; box.appendChild(s); reveal(s);
  }
  function groups(box, yrs, series) {
    var W = width(box), H = 280, L = 8, Rr = 8, T = 22, B = 28, n = yrs.length, k = series.length;
    var all = [].concat.apply([], series).filter(function (v) { return v != null; });
    var top = Math.max(0, Math.max.apply(null, all)), bot = Math.min(0, Math.min.apply(null, all)), rng = (top - bot) || 1;
    var Y = function (v) { return T + (top - v) / rng * (H - T - B); };
    var s = svg(W, H, '이익과 현금흐름'), gw = (W - L - Rr) / n, bw = Math.min(18, (gw * 0.8) / k);
    el('line', { class: 'zero', x1: L, x2: W - Rr, y1: Y(0), y2: Y(0) }, s);
    for (var i = 0; i < n; i++) {
      var cx = L + gw * i + gw / 2;
      series.forEach(function (ser, j) {
        var v = ser[i]; if (v == null) return;
        var x = cx - (k * bw) / 2 + j * bw, ya = Math.min(Y(0), Y(v)), h = Math.max(1.5, Math.abs(Y(v) - Y(0)));
        var rc = el('rect', { class: 'gb k' + j + (v < 0 ? ' neg' : ''), style: '--i:' + (i * k + j), x: x + 1, y: ya, width: bw - 2, height: h, rx: 2 }, s);
        var tt = el('title', {}, rc); tt.textContent = yrs[i] + ' ' + ['영업이익', '순이익', '영업현금흐름', 'FCF'][j] + ' ' + fmt(v) + '억';
      });
      text(s, cx, H - 8, yrs[i], 'ax', 'middle');
    }
    box.innerHTML = ''; box.appendChild(s); reveal(s);
  }

  // 자금조달
  function renderCapital(box, d, code) {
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
      var px = curPrice;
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

  // ---------- 시작 ----------
  load(new URLSearchParams(location.search));
  route();
  if (API) fetch(API + '/api/ping').catch(function () {}); // 무료 서버 미리 깨우기
})();
