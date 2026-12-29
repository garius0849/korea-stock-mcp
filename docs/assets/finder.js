// 조건 검색: 조건 → 결과(산점도·목록). 종목을 누르면 종목 리뷰(review.html)로 간다
(function () {
  'use strict';
  var root = document.getElementById('fd');
  var API = (window.FINDER_API || root.dataset.api || '').replace(/\/$/, '');
  var $ = function (s, el) { return (el || document).querySelector(s); };
  var $$ = function (s, el) { return Array.prototype.slice.call((el || document).querySelectorAll(s)); };
  var still = window.matchMedia && matchMedia('(prefers-reduced-motion: reduce)').matches;
  var REVIEW = root.dataset.review || 'review.html';
  var NS = 'http://www.w3.org/2000/svg';

  // ---------- 공통 ----------
  function esc(s) { return String(s == null ? '' : s).replace(/[&<>"']/g, function (c) { return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]; }); }
  function num(v) { if (v == null || v === '') return null; var n = typeof v === 'number' ? v : parseFloat(String(v).replace(/[,%\s]/g, '')); return isNaN(n) ? null : n; }
  function fmt(v, d) { v = num(v); if (v == null) return '–'; return v.toLocaleString('ko-KR', { minimumFractionDigits: d || 0, maximumFractionDigits: d || 0 }); }
  function eok(v) { v = num(v); if (v == null) return '–'; return Math.abs(v) >= 10000 ? fmt(v / 10000, 2) + '조' : fmt(v) + '억'; }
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
    // 0.2를 여러 번 더하면 0.6000000000000001이 되므로 눈금 자릿수에 맞춰 반올림한다
    t.dec = Math.max(0, -Math.floor(Math.log10(step) + 1e-9));
    for (var i = Math.round(a / step), z = Math.round(b / step); i <= z; i++) t.push(+(i * step).toFixed(t.dec));
    return t;
  }
  function tickText(v, t) { return v ? fmt(v, t.dec) : '0'; }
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
  function markCb(v) { state.cb = v; $$('#cbchips button').forEach(function (b) { b.setAttribute('aria-pressed', b.dataset.v === v); }); }
  $$('#cbchips button').forEach(function (b) { b.onclick = function () { markCb(b.dataset.v); }; });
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
    if (state.cb) p.set('cb', state.cb);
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
    var cb = p.get('cb') || (ex.indexOf('cb') >= 0 ? 'low' : ''); // 예전 주소의 exclude=cb
    markCb(/^(low|has|high)$/.test(cb) ? cb : '');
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
    vr.hidden = false;
    if (!last) res.innerHTML = skel(6);
    res.classList.add('busy');
    st.textContent = waitMsg(0);
    goBtn.textContent = '찾는 중…';
    if (scroll) vr.scrollIntoView({ behavior: still ? 'auto' : 'smooth' });
    if (!p.has('limit')) p.set('limit', '60');
    api('/api/screen?' + p.toString(), function () { if (my === seq) st.textContent = waitMsg(Math.round((Date.now() - t0) / 1000)); }).then(function (d) {
      if (my !== seq) return;
      last = d; keep(d); st.textContent = ''; res.classList.remove('busy');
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
  // 남은 CB를 아직 읽지 못한 회사가 섞였으면 몇 곳인지 알린다
  function cbNote(d) {
    if (!d.cb_unknown) return '';
    return '<p class="fd-note cb-un">남은 CB를 아직 확인하지 못한 회사 ' + fmt(d.cb_unknown) + '곳은 ' + (d.cb === 'low' ? "빼지 않았어요. 목록에 'CB 확인 안 됨'으로 적혀 있어요." : '넣지 않았어요.') + '</p>';
  }
  // 회사마다 남은 CB. 값은 종목 리뷰의 '늘어나는 주식 수'와 같다. 서버가 모르는 값(undefined)이면 아무것도 적지 않는다
  function cbText(r) {
    if (r.cb === undefined) return '';
    if (!r.cb) return '<span class="cbn">CB 확인 안 됨</span>';
    var w = r.cb.wait ? '납입예정 CB ' + r.cb.wait + '건' : ''; // 돈이 아직 안 들어와 물량에 세지 않은 회차
    if (!r.cb.n) return '<span class="cbn">' + (w || 'CB 없음') + '</span>';
    return '<span class="' + (r.flags.some(isCb) ? 'flag' : 'cbn') + '">CB 물량 ' + (r.cb.up < 0.1 ? '0.1% 미만' : fmt(r.cb.up, 1) + '%') + (r.cb.held >= 0.1 ? ' (회사 보유 ' + fmt(r.cb.held, 1) + '%)' : '') + '</span>' + (w ? '<span class="cbn">' + w + '</span>' : '');
  }
  function isCb(f) { return f.indexOf('CB 물량') === 0; }
  function renderResults(d) {
    var res = $('#res'), R = d.results;
    if (!R.length) {
      res.innerHTML = '<div class="fd-empty"><h2>조건에 맞는 종목이 없어요</h2><p class="lead">' + '업종을 넓히거나, POR·PBR 상한을 올리거나 영업ROE 하한을 낮춰 보세요.' + '</p>' + cbNote(d) + '</div>';
      return;
    }
    // 새 조건은 서버를 새로 배포한 뒤부터 통한다(v: 2). 그 전에는 골라도 걸러지지 않으니 그렇게 알린다
    var asked = $$('input[name="ex"]:checked', form).filter(function (x) { return /^(line|qloss)$/.test(x.value); }).length;
    if (asked && !d.v) $('#st').textContent = '상장 유지 기준·최근 분기 적자 조건은 서버를 새로 올린 뒤부터 걸러져요.';
    if (state.cb && !(d.v >= 3)) $('#st').textContent = 'CB 조건은 서버를 새로 올린 뒤부터 걸러져요.';
    var flagged = R.filter(function (r) { return r.flags.length; }).length;
    res.innerHTML =
      '<div class="fd-head"><div><p class="eyebrow fd-ey">' + esc(d.asof) + ' 기준 · ' + esc(d.fiscal) + '</p>' +
      '<h2>조건에 맞는 <span class="cu">' + fmt(d.total) + '</span>곳' + (d.total > R.length ? ' <small>상위 ' + R.length + '곳 표시</small>' : '') + '</h2>' + cbNote(d) + '</div>' +
      '<div class="fd-sum"><div><b class="cu num">' + fmt(median(R, 'por'), 2) + '배</b><span>POR 중앙값</span></div><div><b class="cu num">' + fmt(median(R, 'pbr'), 2) + '배</b><span>PBR 중앙값</span></div><div><b class="cu num">' + fmt(median(R, 'roe'), 1) + '%</b><span>영업ROE 중앙값</span></div><div><b class="cu num">' + flagged + '곳</b><span>점검할 신호 있음</span></div></div></div>' +
      '<div class="fd-card"><div class="fd-ch"><h3>한눈에 보기</h3><div class="seg sm" id="ax"><button type="button" data-v="roe" aria-pressed="true">세로 영업ROE</button><button type="button" data-v="pbr" aria-pressed="false">세로 PBR</button></div></div>' +
      '<p class="sub">왼쪽일수록 영업이익에 비해 시가총액이 작습니다(POR이 낮음). 점이 클수록 시가총액이 크고, 빨간 점은 점검할 신호가 있는 종목. 점을 누르면 종목 리뷰가 열립니다.</p><div class="scw" id="scw"></div></div>' +
      '<ol class="fd-list" id="list"></ol>';
    var list = $('#list');
    var mx = Math.max.apply(null, R.map(function (r) { return r.score || 0; })) || 100;
    list.innerHTML = R.map(function (r, i) {
      var fs = r.cb ? r.flags.filter(function (f) { return !isCb(f); }) : r.flags;
      var fl = (r.flags.length ? fs.map(function (f) { return '<span class="flag">' + esc(f) + '</span>'; }).join('') : '<span class="okb">신호 없음</span>') + cbText(r);
      return '<li style="--i:' + Math.min(i, 20) + '"><a href="' + REVIEW + '#' + r.code + '" data-code="' + r.code + '">' +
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
    g.xs.forEach(function (v) { el('line', { class: 'gl', x1: g.X(v), x2: g.X(v), y1: g.T, y2: g.H - g.B }, grid); text(grid, g.X(v), g.H - g.B + 16, tickText(v, g.xs), 'ax', 'middle'); });
    g.ys.forEach(function (v) { el('line', { class: 'gl', x1: g.L, x2: g.W - g.R, y1: g.Y(v), y2: g.Y(v) }, grid); text(grid, g.L - 6, g.Y(v) + 4, tickText(v, g.ys) + (mode === 'roe' ? '%' : ''), 'ax', 'end'); });
    text(grid, g.W - g.R, g.H - 4, 'POR(배) → 높음', 'axt', 'end');
    text(grid, g.L, g.T - 8, mode === 'roe' ? '영업ROE ↑ 높음' : 'PBR ↑ 높음', 'axt');
    var mc = Math.max.apply(null, R.map(function (r) { return r.cap; }));
    var dots = el('g', {}, s);
    R.slice().sort(function (a, b) { return b.cap - a.cap; }).forEach(function (r, i) {
      var a = el('a', { href: REVIEW + '#' + r.code, class: 'pt', style: '--i:' + Math.min(i, 40) + ';transform:translate(' + g.X(r.por).toFixed(1) + 'px,' + g.Y(r[mode]).toFixed(1) + 'px)', 'data-code': r.code }, dots);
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
    g.ys.forEach(function (v) { el('line', { class: 'gl', x1: g.L, x2: g.W - g.R, y1: g.Y(v), y2: g.Y(v) }, ng); text(ng, g.L - 6, g.Y(v) + 4, tickText(v, g.ys) + (mode === 'roe' ? '%' : ''), 'ax', 'end'); });
    g.xs.forEach(function (v) { el('line', { class: 'gl', x1: g.X(v), x2: g.X(v), y1: g.T, y2: g.H - g.B }, ng); text(ng, g.X(v), g.H - g.B + 16, tickText(v, g.xs), 'ax', 'middle'); });
    text(ng, g.W - g.R, g.H - 4, 'POR(배) → 높음', 'axt', 'end');
    text(ng, g.L, g.T - 8, mode === 'roe' ? '영업ROE ↑ 높음' : 'PBR ↑ 높음', 'axt');
    s.insertBefore(ng, old); s.removeChild(old); box._grid = ng;
  }

  // ---------- 시작 ----------
  // 예전 주소(finder.html#종목코드)는 종목 리뷰로 보낸다
  function route() {
    var code = (location.hash || '').replace('#', '').toUpperCase();
    if (/^[0-9A-Z]{6}$/.test(code)) { location.replace(REVIEW + '#' + code); return true; }
  }
  window.addEventListener('hashchange', route);
  // 종목을 보고 뒤로 돌아오면 보던 결과를 그 자리에 다시 보여 준다(이 창 안에서만 기억)
  var KEEP = 'fd_last';
  function keep(d) { try { sessionStorage.setItem(KEEP, JSON.stringify({ q: location.search, d: d })); } catch (e) { /* 저장이 막힌 브라우저 */ } }
  function restore() {
    try {
      var nav = performance.getEntriesByType('navigation')[0], k = JSON.parse(sessionStorage.getItem(KEEP) || 'null');
      if (!k || !nav || nav.type !== 'back_forward' || k.q !== location.search) return false;
      last = k.d; $('#v-result').hidden = false; renderResults(last);
      if (k.y) setTimeout(function () { window.scrollTo(0, k.y); }, 0);
      return true;
    } catch (e) { return false; }
  }
  window.addEventListener('pagehide', function () {
    try { var k = JSON.parse(sessionStorage.getItem(KEEP) || 'null'); if (k && last) { k.y = Math.round(window.scrollY); sessionStorage.setItem(KEEP, JSON.stringify(k)); } } catch (e) { /* 저장이 막힌 브라우저 */ }
  });
  load(new URLSearchParams(location.search));
  // 처음 들어오면 찾지 않는다: 찾기 버튼을 누를 때까지 안내만 보여 준다
  if (!route() && !restore()) guide();
  if (API) fetch(API + '/api/ping').catch(function () {}); // 무료 서버 미리 깨우기
})();
