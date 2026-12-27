// 종목 상세 '깊이 보기': 시장 안 위치 · 동종 비교 · 6년 재무 추세 · 회계 이상 신호 · 1년 주가 통계
// web_api.py의 /api/stock/{code}/position|peers|trend|anomaly|pstats 를 화면에 들어올 때 하나씩 부른다.
// 쓰는 곳: 조건 검색 상세(finder.js)와 순위 종목 상세(stocks/*.html). 자리: [data-ins="종류"] 요소.
(function () {
  'use strict';
  var NS = 'http://www.w3.org/2000/svg';
  var still = window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches;

  // ---------- 공통 ----------
  function esc(s) { return String(s == null ? '' : s).replace(/[&<>"']/g, function (c) { return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]; }); }
  function num(v) { if (v == null || v === '') return null; var n = typeof v === 'number' ? v : parseFloat(String(v).replace(/[,%\s]/g, '')); return isNaN(n) ? null : n; }
  function fmt(v, d) { v = num(v); if (v == null) return '–'; return v.toLocaleString('ko-KR', { minimumFractionDigits: d || 0, maximumFractionDigits: d || 0 }); }
  function sg(v, d) { v = num(v); if (v == null) return '–'; return (v > 0 ? '+' : v < 0 ? '−' : '') + fmt(Math.abs(v), d); }
  function eok(v) { v = num(v); if (v == null) return '–'; return Math.abs(v) >= 10000 ? fmt(v / 10000, 1) + '조' : fmt(v) + '억'; }
  function ymd(s) { s = String(s || ''); return s.length >= 8 ? s.slice(0, 4) + '.' + s.slice(4, 6) + '.' + s.slice(6, 8) : s; }
  function md(s) { s = String(s || ''); return s.length >= 8 ? (+s.slice(4, 6)) + '.' + (+s.slice(6, 8)) : s; }
  function $(s, el) { return (el || document).querySelector(s); }
  function $$(s, el) { return Array.prototype.slice.call((el || document).querySelectorAll(s)); }
  function el(tag, attrs, parent, txt) {
    var e = document.createElementNS(NS, tag);
    for (var k in attrs) if (attrs[k] != null) e.setAttribute(k, attrs[k]);
    if (txt != null) e.textContent = txt;
    if (parent) parent.appendChild(e);
    return e;
  }
  function skel(n) { var h = '<div class="skel">'; for (var i = 0; i < (n || 3); i++) h += '<i></i>'; return h + '</div>'; }
  function width(node) { return Math.max(280, Math.floor(node.clientWidth || 600)); }
  function clamp(v, a, b) { return Math.max(a, Math.min(b, v)); }
  var io = ('IntersectionObserver' in window) ? new IntersectionObserver(function (es) {
    es.forEach(function (e) { if (e.isIntersecting) { e.target.classList.add('in'); io.unobserve(e.target); } });
  }, { threshold: 0, rootMargin: '0px 0px -10% 0px' }) : null;
  function reveal(node) { if (!node) return; if (still || !io) node.classList.add('in'); else io.observe(node); }
  var resizers = [];
  window.addEventListener('resize', function () { clearTimeout(window.__insR); window.__insR = setTimeout(function () { resizers.forEach(function (f) { f(); }); }, 150); });

  function api(base, path, onSlow) {
    var t0 = Date.now(), timer = onSlow ? setInterval(function () { onSlow(Math.round((Date.now() - t0) / 1000)); }, 1000) : null;
    var ctl = window.AbortController ? new AbortController() : null;
    var kill = setTimeout(function () { if (ctl) ctl.abort(); }, 150000);
    return fetch(base + path, ctl ? { signal: ctl.signal } : {}).then(function (r) {
      return r.json().catch(function () { return { error: '응답을 읽지 못했습니다 (' + r.status + ')' }; }).then(function (d) {
        if (!r.ok || (d && d.error)) { var e = new Error(d && d.error || ('오류 ' + r.status)); e.status = r.status; throw e; }
        return d;
      });
    }, function (e) {
      throw new Error(e && e.name === 'AbortError' ? '서버 응답이 너무 늦습니다. 잠시 뒤 다시 시도해 주세요.' : '서버에 연결하지 못했습니다. 잠시 뒤 다시 시도해 주세요.');
    }).finally(function () { if (timer) clearInterval(timer); clearTimeout(kill); });
  }
  function waitMsg(s) { return s < 5 ? '' : s < 60 ? '서버를 깨우는 중이에요… ' + s + '초 (무료 서버라 처음엔 1분쯤 걸릴 수 있어요)' : '조금만 더 기다려 주세요… ' + s + '초'; }

  // 절 머리
  var META = {
    position: ['시장 안에서 어디쯤인가', '같은 시장의 흑자 보통주 전체, 그리고 시가총액이 비슷한 종목들 사이에서 몇 번째쯤인지 봅니다. 오른쪽으로 갈수록 싸거나(POR·PBR) 잘 버는(영업ROE) 쪽입니다.'],
    peers: ['동종 회사와 나란히', '같은 업종 회사들과 성장·수익성·재무·가격을 견줍니다. 초록 점이 이 회사, 흐린 점이 동종 회사, 세로 눈금이 동종 중앙값입니다.'],
    trend: ['6년 재무 추세', '여섯 해 사업보고서를 이어 붙여 매출과 영업이익률의 흐름, 성장률, 이익이 얼마나 고른지 봅니다.'],
    anomaly: ['회계 이상 신호 점검', '최근 5년 전체 재무제표로 숫자가 맞는지, 장부 이익이 현금으로 들어왔는지, 매출채권·재고가 매출보다 빨리 느는지 등을 점검합니다. 빨간 칸은 확인해 볼 신호이지 분식의 증거가 아닙니다.'],
    pstats: ['1년 주가 통계', '최근 250거래일 주가의 흔들림, 최대 낙폭, 이동평균, 평소와 다른 날을 통계로 요약합니다.']
  };

  function mount(box, kind, code, base) {
    var m = META[kind];
    box.innerHTML = '<div class="ins-h"><h2>' + m[0] + '</h2><p class="lead">' + m[1] + '</p></div><div class="ins-b">' + skel(kind === 'peers' ? 4 : 3) + '</div>';
    var body = $('.ins-b', box);
    function go() {
      body.innerHTML = skel(3);
      api(base, '/api/stock/' + code + '/' + kind, function (s) { var w = waitMsg(s); if (w && body.querySelector('.skel')) body.setAttribute('data-wait', w); }).then(function (d) {
        body.removeAttribute('data-wait'); body.innerHTML = '';
        try { R[kind](body, d); } catch (e) { body.innerHTML = '<div class="fd-err"><p>그리지 못했습니다: ' + esc(e.message) + '</p></div>'; }
      }, function (e) {
        body.removeAttribute('data-wait');
        if (e.status === 404) { body.innerHTML = '<p class="fd-none ins-na">' + esc(e.message) + '</p>'; return; }
        body.innerHTML = '<div class="fd-err"><p>' + esc(e.message) + '</p><button class="btn ghost" type="button">다시 시도</button></div>';
        $('button', body).onclick = go;
      });
    }
    // 화면 가까이 왔을 때만 부른다(무료 서버·DART 한도 아끼기)
    if (!('IntersectionObserver' in window)) return go();
    var lo = new IntersectionObserver(function (es) { if (es[0].isIntersecting) { lo.disconnect(); go(); } }, { rootMargin: '600px 0px' });
    lo.observe(box);
  }

  // ---------- 그리기 ----------
  var R = {};

  // 1) 시장 안 위치: 백분위 자 3개
  R.position = function (box, d) {
    if (!d['지표 비교']) {
      box.innerHTML = '<div class="ins-verdict"><b>비교할 수 없어요</b><p>' + esc(d['판정'] || '') + '</p></div>' +
        '<p class="ok">' + esc(d['재무기준']) + ' · 영업이익 ' + fmt(d['영업이익(억)']) + '억 · 자본총계 ' + fmt(d['자본총계(억)']) + '억</p>';
      return;
    }
    var mkt = d['시장'] === 'KOSPI' ? '코스피' : '코스닥', C = d['지표 비교'], rng = d['비교 범위'] || {};
    var keys = [['POR', 'POR', '배', 2, false], ['PBR', 'PBR', '배', 2, false], ['영업ROE(%)', '영업ROE', '%', 1, true]];
    var rank = String(d['종합점수 순위(전체 흑자 보통주)'] || '').match(/^(\d+)\/(\d+)위\s*\(점수\s*([\d.]+)\)/);
    var html = '';
    if (rank) html += '<div class="ins-rank"><div><small>종합점수 순위 · 전체 흑자 보통주</small><b class="num">' + fmt(rank[1]) + '<span>/ ' + fmt(rank[2]) + '위</span></b></div><div><small>점수</small><b class="num">' + esc(rank[3]) + '</b></div></div>';
    html += '<div class="pct-list">' + keys.map(function (k, i) {
      var c = C[k[0]] || {}, pa = num(c[d['시장'] + ' 내 백분위']), pb = num(c['비슷한 시총 내 백분위']);
      var ga = pa == null ? null : (k[4] ? pa : 100 - pa), gb = pb == null ? null : (k[4] ? pb : 100 - pb);
      // 서버의 판정 말(매력적 등)은 권유로 읽힐 수 있어 화면에는 높고 낮음만 적는다
      var less = /덜/.test(c['판정'] || ''), more = !less && /매력적$/.test(c['판정'] || ''), tone = more ? 'good' : less ? 'bad' : '';
      var say = !(more || less) ? (c['판정'] ? '시장 가운데쯤' : '') : '시장보다 ' + (more === k[4] ? '높은 편' : '낮은 편');
      return '<div class="pct" style="--i:' + i + '"><div class="pct-h"><b>' + k[1] + ' <span class="num">' + fmt(c['이 종목'], k[3]) + k[2] + '</span></b><span class="vb ' + tone + '">' + say + '</span></div>' +
        '<div class="pct-t" role="img" aria-label="' + k[1] + ' 백분위: ' + mkt + ' 전체 상위 ' + (ga == null ? '–' : fmt(100 - ga)) + '%">' +
        '<span class="q" style="left:25%"></span><span class="q" style="left:50%"></span><span class="q" style="left:75%"></span>' +
        (gb != null ? '<em class="b" style="--x:' + gb + '%" title="비슷한 시총 사이"></em>' : '') +
        (ga != null ? '<em class="a" style="--x:' + ga + '%" title="' + mkt + ' 전체"></em>' : '') + '</div>' +
        '<div class="pct-l"><span>' + (k[4] ? '낮음' : '비쌈') + '</span><span>' + (k[4] ? '높음' : '쌈') + '</span></div>' +
        '<p class="pct-n">' + mkt + ' 전체 중앙값 <b class="num">' + fmt(c[d['시장'] + ' 중앙값'], k[3]) + k[2] + '</b> · 비슷한 시총 중앙값 <b class="num">' + fmt(c['비슷한 시총 중앙값'], k[3]) + k[2] + '</b></p></div>';
    }).join('') + '</div>';
    html += '<div class="legend"><span><i class="lg-a"></i>' + mkt + ' 흑자 보통주 ' + fmt(rng[d['시장'] + ' 흑자 보통주']) + '곳 사이</span><span><i class="lg-b"></i>비슷한 시총(' + (rng['비슷한 시총 구간(억)'] ? fmt(rng['비슷한 시총 구간(억)'][0]) + '~' + fmt(rng['비슷한 시총 구간(억)'][1]) + '억' : '') + ') ' + fmt(rng['구간 종목 수']) + '곳 사이</span></div>';
    html += '<p class="ok">' + esc(d['재무기준']) + ', 시가총액 ' + esc(d['조회시각']) + ' 기준. 영업적자·자본잠식 종목은 계산에서 빠집니다.</p>';
    box.innerHTML = html; reveal($('.pct-list', box));
  };

  // 2) 동종 비교: 지표별 점 띠
  var PM = [['매출 증가율(%)', '매출 증가율', '%', true, '성장·수익성'], ['영업이익률(%)', '영업이익률', '%', true], ['순이익률(%)', '순이익률', '%', true], ['ROE(%)', 'ROE', '%', true],
    ['부채비율(%)', '부채비율', '%', false, '재무·가격'], ['PER(배)', 'PER', '배', false], ['POR(배)', 'POR', '배', false], ['PBR(배)', 'PBR', '배', false]];
  R.peers = function (box, D) {
    var d = D.result || D, pick = D.pick || {}, T = d['회사별 표'] || [], me = T[0] || {}, P = T.slice(1), C = d['지표별 비교'] || {}, out = d['동종 안의 이상값(사분위 범위 밖)'] || {};
    var html = '<div class="peer-who"><p class="sub">' + esc(pick.method || d['비교 대상'] || '') + '</p><ul class="chips">' +
      P.map(function (p) { return '<li><b>' + esc(p['회사']) + '</b><small class="num">' + eok(p['시가총액(억)']) + '</small></li>'; }).join('') + '</ul>' +
      ((pick.dropped || []).length ? '<p class="ok">업종이 달라 뺀 회사: ' + pick.dropped.map(function (x) { return esc(x.name); }).join(', ') + '</p>' : '') + '</div>';
    var cnt = { good: 0, bad: 0 };
    html += '<div class="peer-grid">';
    PM.forEach(function (k, i) {
      var c = C[k[0]] || {}, x = num(c['이 회사']), med = num(c['동종 중앙값']), v = c['판정'] || '';
      var tone = /좋음/.test(v) ? 'good' : /나쁨/.test(v) ? 'bad' : '';
      if (tone) cnt[tone]++;
      var say = tone ? '동종보다 ' + ((tone === 'good') === k[3] ? '높은 편' : '낮은 편') : v ? '동종과 비슷' : '';
      if (k[4]) html += '<h3 class="peer-sec">' + k[4] + '</h3>';
      var vals = P.map(function (p) { return { n: p['회사'], v: num(p[k[0]]), o: (out[k[0]] || []).indexOf(p['회사']) >= 0 }; }).filter(function (p) { return p.v != null; });
      var inl = vals.filter(function (p) { return !p.o; }).map(function (p) { return p.v; });
      if (x != null) inl.push(x);
      if (med != null) inl.push(med);
      var lo = Math.min.apply(null, inl), hi = Math.max.apply(null, inl), pad = (hi - lo) * 0.08 || Math.abs(hi) * 0.1 || 1;
      lo -= pad; hi += pad;
      var X = function (v) { return clamp((v - lo) / (hi - lo) * 100, 0, 100); };
      var dots = vals.map(function (p, j) { var off = p.v < lo ? ' ol' : p.v > hi ? ' or' : ''; return '<i class="pd' + off + '" style="--x:' + X(p.v).toFixed(1) + '%;--j:' + j + '" title="' + esc(p.n) + ' ' + fmt(p.v, 1) + k[2] + '"></i>'; }).join('');
      var zero = lo < 0 && hi > 0 ? '<span class="z0" style="left:' + X(0).toFixed(1) + '%"></span>' : '';
      var right = (k[3] ? '높음' : '낮음');
      html += '<div class="prow" style="--i:' + i + '"><div class="pr-h"><b>' + k[1] + '</b><span class="vb ' + tone + '">' + say + '</span></div>' +
        '<div class="pr-t">' + zero + (med != null ? '<span class="md" style="left:' + X(med).toFixed(1) + '%"></span>' : '') + dots +
        (x != null ? '<em class="' + (X(x) > 66 ? 'r' : X(x) < 20 ? 'l' : '') + (x < 0 && /%/.test(k[2]) ? ' neg' : '') + '" style="--x:' + X(x).toFixed(1) + '%"><span class="num">' + fmt(x, 1) + k[2] + '</span></em>' : '') + '</div>' +
        '<p class="pr-n">' + (x == null ? '이 회사는 계산 불가(적자·자본잠식) · ' : '') + '동종 중앙값 <b class="num">' + fmt(med, 1) + k[2] + '</b>' + (k[3] ? '' : ' · 낮을수록 부담이 적은 지표') + '</p></div>';
    });
    html += '</div>';
    var head = '<div class="ins-verdict"><b>' + P.length + '곳과 견준 8개 지표</b><p><span class="vb good">앞선 지표 ' + cnt.good + '</span> <span class="vb bad">뒤진 지표 ' + cnt.bad + '</span> <span class="vb">비슷·계산 불가 ' + (8 - cnt.good - cnt.bad) + '</span></p></div>';
    var flags = (d['눈여겨볼 점'] || []).concat(['동종 회사는 대개 업종 대표 대형주라, PER·POR·PBR 차이에는 회사 크기 차이도 섞여 있습니다.']);
    html += '<ul class="list">' + flags.map(function (f) { return '<li>' + esc(f) + '</li>'; }).join('') + '</ul>';
    html += '<p class="ok">' + esc(d['기준'] || '') + '. 점을 누르거나 길게 누르면 회사 이름이 보여요.</p>';
    box.innerHTML = head + html; reveal($('.peer-grid', box));
  };

  // 3) 6년 추세: 합계 줄 + 매출 막대·영업이익률 막대 + 눈여겨볼 점
  R.trend = function (box, d) {
    var Y = d['연도별'] || [], S = d['요약'] || {}, dist = S['영업이익률 분포(%)'] || {};
    var won = String(S['영업흑자 연수'] || '').split('/'), wn = +won[0] || 0, wt = +String(won[1] || '').replace(/\D/g, '') || Y.length;
    var cagr = num(S['매출 연평균 성장률(CAGR, %)']);
    var stab = S['이익 안정성'] || '–';
    var tally = ''; Y.forEach(function (r) { var op = num(r['영업이익']); tally += '<i class="' + (op == null ? '' : op > 0 ? 'p' : 'n') + '" title="' + r['연도'] + '년 영업이익 ' + fmt(op, 1) + '억"></i>'; });
    var html = '<div class="fd-sum ins-sum">' +
      '<div><b class="num' + (cagr != null && cagr < 0 ? ' neg' : '') + '">' + (cagr == null ? '–' : sg(cagr, 1) + '%') + '</b><span>매출 연평균 성장률</span></div>' +
      '<div><b class="num">' + wn + '<small>/' + wt + '년</small></b><span>영업흑자 낸 해</span><span class="tally">' + tally + '</span></div>' +
      '<div><b class="num' + (num(dist['중앙값']) < 0 ? ' neg' : '') + '">' + fmt(dist['중앙값'], 1) + '%</b><span>영업이익률 중앙값 (±' + fmt(dist['표준편차'], 1) + '%p)</span></div>' +
      '<div><b class="' + (stab === '들쭉날쭉' ? 'neg' : '') + '">' + esc(stab) + '</b><span>이익 안정성</span></div></div>';
    html += '<div class="fd-card"><h3>매출과 영업이익률, ' + esc(S['기간'] || '') + '</h3><div class="legend"><span><i class="lg-s"></i>매출액(억)</span><span><i class="lg-op"></i>영업이익률 흑자</span><span><i class="lg-fl"></i>영업이익률 적자</span><span><i class="lg-md"></i>중앙값</span></div><div class="tr-c"></div></div>';
    var fl = d['눈여겨볼 점'] || [];
    html += '<h3 class="fd-h3">눈여겨볼 점</h3><ul class="list">' + fl.map(function (f) { return '<li class="' + (/특별히 튀는 값은 없/.test(f) ? '' : 'w') + '">' + esc(f) + '</li>'; }).join('') + '</ul>';
    var cols = [['매출액', 1], ['영업이익', 1], ['당기순이익', 1], ['영업이익률(%)', 1], ['ROE(%)', 1], ['부채비율(%)', 0]];
    html += '<details class="ins-more"><summary>연도별 숫자 보기 (억 원, %)</summary><div class="tbl"><table><thead><tr><th class="l">항목</th>' + Y.map(function (r) { return '<th>' + r['연도'] + '</th>'; }).join('') + '</tr></thead><tbody>' +
      cols.map(function (c) { return '<tr><td class="l">' + c[0] + '</td>' + Y.map(function (r) { var v = num(r[c[0]]); return '<td class="num' + (v != null && v < 0 ? ' neg' : '') + '">' + fmt(v, c[1]) + '</td>'; }).join('') + '</tr>'; }).join('') + '</tbody></table></div></details>';
    html += '<p class="ok">' + esc(d['기준'] || '') + ' · ' + esc(d['참고'] || '') + '</p>';
    box.innerHTML = html;
    var cb = $('.tr-c', box);
    function draw() {
      var W = width(cb), n = Y.length, H = 300, L = 6, Rr = 6, top = 18, mid = 132, bot = 270;
      var s = el('svg', { viewBox: '0 0 ' + W + ' ' + H, width: W, height: H, class: 'chart fx trc', role: 'img', 'aria-label': '연도별 매출과 영업이익률' });
      var gw = (W - L - Rr) / n, bw = Math.min(40, gw * 0.5);
      var sales = Y.map(function (r) { return num(r['매출액']) || 0; }), smax = Math.max.apply(null, sales) || 1;
      var mg = Y.map(function (r) { return num(r['영업이익률(%)']); }), ok = mg.filter(function (v) { return v != null; });
      var mlo = Math.min(0, Math.min.apply(null, ok)), mhi = Math.max(0, Math.max.apply(null, ok)); if (mhi === mlo) mhi = mlo + 1;
      var mt = 162, mb = bot - 4, MY = function (v) { return mt + (mhi - v) / (mhi - mlo) * (mb - mt); };
      // 위: 매출 막대
      el('line', { class: 'zero', x1: L, x2: W - Rr, y1: mid, y2: mid }, s);
      text(s, L, top - 4, '매출액', 'axt');
      Y.forEach(function (r, i) {
        var cx = L + gw * i + gw / 2, h = sales[i] / smax * (mid - top - 18);
        el('rect', { class: 'gb sal', style: '--i:' + i, x: (cx - bw / 2).toFixed(1), y: (mid - h).toFixed(1), width: bw.toFixed(1), height: Math.max(1.5, h).toFixed(1), rx: 2 }, s);
        text(s, cx, mid - h - 5, eok(sales[i]).replace('억', ''), 'bv', 'middle');
      });
      // 아래: 영업이익률 막대(0 기준) + 중앙값 점선
      text(s, L, mt - 10, '영업이익률', 'axt');
      el('line', { class: 'zero', x1: L, x2: W - Rr, y1: MY(0), y2: MY(0) }, s);
      var md0 = num(dist['중앙값']);
      if (md0 != null) { el('line', { class: 'mdl', x1: L, x2: W - Rr, y1: MY(md0), y2: MY(md0) }, s); text(s, W - Rr, MY(md0) - 4, '중앙값 ' + fmt(md0, 1) + '%', 'mdt', 'end'); }
      mg.forEach(function (v, i) {
        var cx = L + gw * i + gw / 2;
        if (v != null) {
          var y0 = MY(0), y1 = MY(v), ya = Math.min(y0, y1), h = Math.max(1.5, Math.abs(y1 - y0));
          el('rect', { class: 'gb ' + (v < 0 ? 'neg mneg' : 'mpos'), style: '--i:' + (i + n), x: (cx - bw / 2).toFixed(1), y: ya.toFixed(1), width: bw.toFixed(1), height: h.toFixed(1), rx: 2 }, s);
          text(s, cx, v < 0 ? ya + h + 13 : ya - 5, fmt(v, 1), 'bv' + (v < 0 ? ' n' : ''), 'middle');
        }
        text(s, cx, H - 6, String(Y[i]['연도']), 'ax', 'middle');
      });
      cb.innerHTML = ''; cb.appendChild(s); reveal(s);
    }
    draw(); resizers.push(function () { if (document.body.contains(cb)) draw(); });
  };
  function text(p, x, y, t, cls, anchor) { return el('text', { x: x, y: y, class: cls || 'ax', 'text-anchor': anchor || 'start' }, p, t); }

  // 4) 회계 이상 신호: 점검 칸 + 주의 먼저 + M점수 눈금
  R.anomaly = function (box, d) {
    var C = d['점검 결과'] || [], warn = C.filter(function (c) { return c['판정'] === '주의'; }), rest = C.filter(function (c) { return c['판정'] !== '주의'; });
    var gap = C.filter(function (c) { return c['판정'] === '자료 부족'; }).length;
    var cells = C.map(function (c, i) { return '<i class="' + (c['판정'] === '주의' ? 'w' : c['판정'] === '양호' ? 'o' : 'x') + '" style="--i:' + i + '" title="' + esc(c['점검']) + ': ' + esc(c['판정']) + '"></i>'; }).join('');
    var html = '<div class="an-top"><div class="an-big"><b class="num' + (warn.length ? ' neg' : '') + '">' + warn.length + '<small>/' + C.length + '</small></b><span>주의 신호</span></div><div class="an-cells" role="img" aria-label="점검 ' + C.length + '개 중 주의 ' + warn.length + '개, 자료 부족 ' + gap + '개">' + cells + '</div>' +
      '<div class="legend"><span><i class="lg-fl sq"></i>주의 ' + warn.length + '</span><span><i class="lg-op sq"></i>양호 ' + (C.length - warn.length - gap) + '</span><span><i class="lg-x sq"></i>자료 부족 ' + gap + '</span></div></div>';
    function row(c) {
      var cls = c['판정'] === '주의' ? 'w' : c['판정'] === '양호' ? 'o' : 'x';
      return '<li class="' + cls + '"><span class="an-b">' + esc(c['판정']) + '</span><div><b>' + esc(c['점검']) + '</b><small>' + esc(c['근거']) + '</small></div></li>';
    }
    html += warn.length ? '<ul class="an-list">' + warn.map(row).join('') + '</ul>' : '<div class="ins-verdict"><b>주의 신호 없음</b><p>점검한 항목이 모두 양호하거나 자료가 부족했습니다.</p></div>';
    if (rest.length) html += '<details class="ins-more"><summary>양호·자료 부족 ' + rest.length + '개 보기</summary><ul class="an-list">' + rest.map(row).join('') + '</ul></details>';
    var B = d['Beneish M-score'] || {}, m = num(B['M점수']);
    html += '<div class="fd-card"><h3>이익 조작 가능성 통계 모형 (Beneish M-score)</h3>';
    if (m != null) {
      var lo = -4, hi = 0, X = function (v) { return clamp((v - lo) / (hi - lo) * 100, 0, 100); };
      html += '<div class="mg" role="img" aria-label="M점수 ' + fmt(m, 2) + ', 기준선 -1.78"><span class="mg-z" style="left:' + X(-1.78) + '%"><small>−1.78</small></span><em class="' + (m > -1.78 ? 'w' : '') + '" style="--x:' + X(m).toFixed(1) + '%"><span class="num">' + fmt(m, 2) + '</span></em></div>' +
        '<div class="pct-l"><span>−4 · 조작 기업과 다른 모양</span><span>0 · 비슷한 모양</span></div><p class="sub">' + esc(B['판정'] || '') + '</p>';
    } else html += '<p class="sub">' + esc(B['판정'] || '계산하지 못했습니다.') + '</p>';
    html += '</div><p class="ok">' + esc(d['기준'] || '') + ' · ' + esc(d['참고'] || '') + '</p>';
    box.innerHTML = html; reveal($('.an-top', box)); reveal($('.mg', box));
  };

  // 5) 주가 통계
  R.pstats = function (box, d) {
    var r = d['수익률·위험'] || {}, dd = d['최대 낙폭'] || {}, pos = num(d['기간 내 위치(%)']), ma = d['이동평균'] || {}, ret = num(r['기간 수익률(%)']);
    var html = '<div class="fd-sum ins-sum">' +
      '<div><b class="num' + (ret < 0 ? ' neg' : '') + '">' + sg(ret, 1) + '%</b><span>1년 수익률</span></div>' +
      '<div><b class="num">' + fmt(r['연환산 변동성(%)'], 1) + '%</b><span>연환산 변동성</span></div>' +
      '<div><b class="num neg">' + sg(dd['낙폭(%)'], 1) + '%</b><span>최대 낙폭 ' + (dd['고점 날짜'] ? md(dd['고점 날짜']) + '→' + md(dd['저점 날짜']) : '') + '</span></div>' +
      '<div><b class="num">' + fmt(r['상승일 비율(%)'], 1) + '%</b><span>오른 날 비율</span></div></div>';
    if (pos != null) html += '<div class="fd-card"><h3>1년 최저가와 최고가 사이 지금 위치</h3><div class="rng" role="img" aria-label="기간 내 위치 ' + fmt(pos, 1) + '%"><em style="--x:' + pos + '%"><span class="num">' + fmt(d['현재가']) + '원 · ' + fmt(pos, 0) + '%</span></em></div><div class="pct-l"><span>최저</span><span>최고 대비 ' + sg(dd['현재 기간 고점 대비(%)'], 1) + '%</span></div>' +
      (dd['고점 회복'] === false ? '<p class="sub">최대 낙폭 뒤 아직 고점을 되찾지 못했어요.</p>' : '') + '</div>';
    var mk = Object.keys(ma);
    if (mk.length) {
      var mx = Math.max.apply(null, mk.map(function (k) { return Math.abs(num(ma[k]['현재가 괴리(%)']) || 0); })) || 1;
      html += '<div class="fd-card"><div class="fd-ch"><h3>이동평균과 현재가 차이</h3>' + (d['이동평균 배열'] ? '<span class="vb">' + esc(d['이동평균 배열']) + '</span>' : '') + '</div><div class="mab">' + mk.map(function (k, i) {
        var g = num(ma[k]['현재가 괴리(%)']), w = Math.abs(g) / mx * 50;
        return '<div class="ma" style="--i:' + i + '"><span>' + k + '<small class="num">' + fmt(ma[k]['이동평균']) + '원</small></span><div class="ma-t"><i class="' + (g < 0 ? 'n' : 'p') + '" style="' + (g < 0 ? 'right:50%' : 'left:50%') + ';width:' + w.toFixed(1) + '%"></i></div><b class="num' + (g < 0 ? ' neg' : '') + '">' + sg(g, 1) + '%</b></div>';
      }).join('') + '</div></div>';
    }
    var big = (d['큰 가격 변동일(상위 10)'] || []).slice(0, 5);
    if (big.length) html += '<h3 class="fd-h3">평소와 크게 다른 날 ' + big.length + '곳</h3><ul class="tl-list days">' + big.map(function (b) {
      var c = num(b['등락률(%)']); return '<li><i class="' + (c < 0 ? 'kd' : 'ku') + '"></i><span class="num">' + ymd(b['날짜']) + '</span><span><b class="num ' + (c < 0 ? 'dn' : 'up') + '">' + sg(c, 1) + '%</b> <small>' + (b['거래량 배수(직전 20일 중앙값 대비)'] ? '거래량 평소의 ' + fmt(b['거래량 배수(직전 20일 중앙값 대비)'], 1) + '배' : '') + '</small></span></li>';
    }).join('') + '</ul><p class="ok">이런 날은 공시와 날짜를 맞춰 보세요.</p>';
    var chk = (d['데이터 점검'] || []).filter(function (x) { return x !== '이상 없음'; });
    if (chk.length) html += '<ul class="list">' + chk.map(function (x) { return '<li class="w">' + esc(x) + '</li>'; }).join('') + '</ul>';
    html += '<p class="ok">' + esc(d['기간'] || '') + ' · ' + esc(d['참고'] || '') + '</p>';
    box.innerHTML = html; $$('.rng, .mab', box).forEach(reveal);
  };

  window.KSInsight = {
    render: R,
    // root 안의 [data-ins] 자리마다 붙인다
    mount: function (root, code, base) {
      $$('[data-ins]', root).forEach(function (b) { mount(b, b.getAttribute('data-ins'), code, (base || '').replace(/\/$/, '')); });
    }
  };
  // 순위 종목 상세(정적 페이지): <div id="ins" data-api data-code>
  var auto = document.getElementById('ins');
  if (auto && auto.dataset.code) window.KSInsight.mount(document, auto.dataset.code, auto.dataset.api);
})();
