// 종목 리뷰: 회사 이름(일부)이나 종목코드를 넣으면 한 화면에 정리해 보여 준다.
// 자료는 web_api.py(Render)의 기존 종목 상세 주소를 그대로 쓰고, 새 주소 두 개(/api/search, /api/stock/{code}/profile)를 더한다.
// 쓰는 주소: search, summary, profile, trend, capital, holders, anomaly, pstats
(function () {
  'use strict';
  var root = document.getElementById('rv');
  if (!root) return;
  var API = (window.REVIEW_API || root.dataset.api || '').replace(/\/$/, '');
  var $ = function (s, e) { return (e || document).querySelector(s); };
  var $$ = function (s, e) { return Array.prototype.slice.call((e || document).querySelectorAll(s)); };
  var still = window.matchMedia && matchMedia('(prefers-reduced-motion: reduce)').matches;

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
  function esc(s) { return String(s == null ? '' : s).replace(/[&<>"']/g, function (c) { return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]; }); }
  // 서버가 문장으로 준 글: 큰 숫자에 쉼표를 넣고 20260520 같은 날짜는 2026.05.20으로
  function sayText(s) {
    return String(s == null ? '' : s)
      .replace(/(^|[^\d.,])(\d{4,})(?=\.\d+\s*(?:억|원|주|배|%|→|;|$)|\s*(?:억|원|주|배|%))/g, function (m, a, n) { return a + Number(n).toLocaleString('ko-KR'); })
      .replace(/(^|\D)(20\d\d)(0[1-9]|1[0-2])([0-3]\d)(?!\d)/g, '$1$2.$3.$4');
  }
  function say(s) { return esc(sayText(s)); }
  function num(v) { if (v == null || v === '' || typeof v === 'boolean') return null; var n = typeof v === 'number' ? v : parseFloat(String(v).replace(/[,%\s]/g, '')); return isNaN(n) ? null : n; }
  function fmt(v, d) { v = num(v); if (v == null) return '–'; return v.toLocaleString('ko-KR', { minimumFractionDigits: d || 0, maximumFractionDigits: d || 0 }); }
  function sg(v, d) { v = num(v); if (v == null) return '–'; return (v > 0 ? '+' : v < 0 ? '−' : '') + fmt(Math.abs(v), d); }
  function eok(v) { v = num(v); if (v == null) return '–'; return Math.abs(v) >= 10000 ? fmt(v / 10000, 2) + '조' : fmt(v) + '억'; }
  function ymd(s) { s = String(s || '').replace(/-/g, ''); return /^\d{8}/.test(s) ? s.slice(0, 4) + '.' + s.slice(4, 6) + '.' + s.slice(6, 8) : String(s || ''); }
  function mk(m) { return m === 'KOSPI' ? '코스피' : m === 'KOSDAQ' ? '코스닥' : (m || ''); }
  function skel(n) { var h = '<div class="skel">'; for (var i = 0; i < (n || 3); i++) h += '<i></i>'; return h + '</div>'; }
  function dart(rn) { return 'https://dart.fss.or.kr/dsaf001/main.do?rcpNo=' + encodeURIComponent(rn); }

  function api(path, onSlow) {
    var t0 = Date.now(), timer = onSlow ? setInterval(function () { onSlow(Math.round((Date.now() - t0) / 1000)); }, 1000) : null;
    var ctl = window.AbortController ? new AbortController() : null;
    var kill = setTimeout(function () { if (ctl) ctl.abort(); }, 150000);
    return fetch(API + path, ctl ? { signal: ctl.signal } : {}).then(function (r) {
      return r.json().catch(function () { return { error: '응답을 읽지 못했습니다 (' + r.status + ')', _raw: true }; }).then(function (d) {
        if (!r.ok || (d && d.error)) { var e = new Error(d && d.error || ('오류 ' + r.status)); e.status = r.status; e.raw = !!(d && d._raw); throw e; }
        return d;
      });
    }, function (e) {
      var x = new Error(e && e.name === 'AbortError' ? '서버 응답이 너무 늦습니다. 잠시 뒤 다시 시도해 주세요.' : '서버에 연결하지 못했습니다. 잠시 뒤 다시 시도해 주세요.');
      x.net = true; throw x;
    }).finally(function () { if (timer) clearInterval(timer); clearTimeout(kill); });
  }
  // 무료 서버가 잠에서 깨는 동안에는 연결이 끊기거나 502가 온다: 8초 뒤 저절로 다시 시도(최대 6번)
  function call(path, onSlow, tries) {
    return api(path, onSlow).catch(function (e) {
      if ((tries || 0) < 6 && (e.net || e.status === 502 || e.status === 503 || e.status === 504)) {
        return new Promise(function (ok) { setTimeout(ok, 8000); }).then(function () { return call(path, onSlow, (tries || 0) + 1); });
      }
      throw e;
    });
  }
  // 무료 서버(메모리 512MB)를 아끼려고 한 번에 3개까지만 부르고, 나머지는 줄 세운다
  var running = 0, queue = [];
  function slot(fn) {
    return new Promise(function (ok, no) {
      function go() { running++; fn().then(function (v) { running--; next(); ok(v); }, function (e) { running--; next(); no(e); }); }
      if (running < 3) go(); else queue.push(go);
    });
  }
  function next() { if (queue.length && running < 3) queue.shift()(); }
  function waitMsg(s) { return s < 5 ? '' : s < 70 ? '서버를 깨우고 자료를 모으는 중이에요… ' + s + '초 (무료 서버라 처음엔 1분쯤 걸릴 수 있어요)' : '조금만 더 기다려 주세요… ' + s + '초'; }
  function notDeployed(e) { return e && e.status === 404 && e.raw; }

  // ---------- 회사 찾기 ----------
  var form = $('#rf'), input = $('#q'), sug = $('#sug'), out = $('#out'), seq = 0, timer = null, lastList = null;

  function showSug(html) { sug.innerHTML = html; sug.hidden = !html; }
  function itemHtml(r) {
    return '<li><button type="button" data-code="' + esc(r.code) + '"><b>' + esc(r.name) + '</b><small class="num">' + esc(r.code) + (r.market ? ' · ' + esc(mk(r.market)) : '') + '</small></button></li>';
  }
  function listHtml(rs, head, tail) {
    return (head ? '<p class="rv-sh">' + head + '</p>' : '') + '<ul class="rv-sug">' + rs.map(itemHtml).join('') + '</ul>' + (tail ? '<p class="rv-sh">' + tail + '</p>' : '');
  }
  sug.addEventListener('click', function (e) {
    var b = e.target.closest ? e.target.closest('button[data-code]') : null;
    if (b) go(b.dataset.code, b.querySelector('b') ? b.querySelector('b').textContent : '');
  });

  // 이름으로 찾기. 서버가 아직 새 주소(/api/search)를 모르면 흑자 회사만 찾는 /api/screen으로 대신 찾는다.
  function find(q) {
    return call('/api/search?q=' + encodeURIComponent(q)).then(function (d) { d.partial = false; return d; }, function (e) {
      if (!notDeployed(e)) throw e;
      var p = new URLSearchParams({ q: q, roe_min: '-100000', holding: '0', limit: '15', sort: 'cap_desc' });
      return call('/api/screen?' + p.toString()).then(function (d) {
        return { q: q, total: d.total, partial: true, results: d.results.map(function (r) { return { code: r.code, name: r.name, market: r.market }; }) };
      });
    });
  }
  function norm(s) { return String(s || '').replace(/\(주\)|㈜|주식회사|\s/g, '').toLowerCase(); }

  input.addEventListener('input', function () {
    clearTimeout(timer);
    var q = input.value.trim();
    if (!q) { showSug(''); return; }
    if (/^\d{6}$/.test(q)) { showSug(listHtml([{ code: q, name: '종목코드 ' + q }], '이 코드로 바로 볼 수 있어요')); return; }
    timer = setTimeout(function () { suggest(q, false); }, 350);
  });
  function suggest(q, pick) {
    var my = ++seq;
    showSug('<p class="rv-sh">찾는 중…</p>');
    return find(q).then(function (d) {
      if (my !== seq) return;
      lastList = d;
      var R = d.results;
      var note = d.partial ? '지금은 흑자 회사만 이름으로 찾을 수 있어요. 종목코드 6자리를 넣으면 모든 상장사를 볼 수 있어요.' : '';
      if (!R.length) { showSug('<p class="rv-sh">\'' + esc(q) + '\'이 들어간 상장사를 찾지 못했어요. 이름을 조금 다르게 넣거나 종목코드 6자리를 넣어 보세요.</p>' + (note ? '<p class="rv-sh">' + note + '</p>' : '')); return; }
      if (pick) {
        var exact = R.filter(function (r) { return norm(r.name) === norm(q); });
        if (R.length === 1 || exact.length === 1) { var r = exact[0] || R[0]; go(r.code, r.name); return; }
      }
      var more = d.total > R.length ? '모두 ' + fmt(d.total) + '곳 중 ' + R.length + '곳만 보여요. 이름을 더 넣으면 줄어들어요.' : '';
      showSug(listHtml(R, pick ? '어느 회사인가요? 하나를 눌러 주세요' : '', [more, note].filter(Boolean).join(' ')));
    }, function (e) {
      if (my !== seq) return;
      showSug('<p class="rv-sh rv-bad">' + esc(e.message) + '</p>');
    });
  }
  form.addEventListener('submit', function (e) {
    e.preventDefault();
    clearTimeout(timer);
    var q = input.value.trim();
    if (!q) { input.focus(); return; }
    if (/^[0-9A-Za-z]{6}$/.test(q) && /\d/.test(q)) { go(q.toUpperCase(), ''); return; }
    input.blur();
    suggest(q, true);
  });

  function go(code, name) {
    showSug('');
    if (name && name.indexOf('종목코드') !== 0) input.value = name;
    if (location.hash !== '#' + code) location.hash = code; else show(code);
  }

  // ---------- 리뷰 ----------
  var cur = null, facts = {};
  function route() {
    var code = (location.hash || '').replace('#', '').toUpperCase();
    if (/^[0-9A-Z]{6}$/.test(code)) show(code);
  }
  window.addEventListener('hashchange', route);

  var CARDS = [
    ['profile', '회사 개요', '업종·대표·설립일 (DART 기업개황)'],
    ['trend', '재무 추세', '사업보고서로 본 매출과 영업이익의 흐름'],
    ['capital', '전환사채·유상증자와 희석', '미전환 CB, 최근 3년 자금조달·자본 변동 공시'],
    ['value', 'CB·신주인수권 이론가', '블랙숄즈 모형으로 계산한 참고용 값'],
    ['holders', '대주주 지분', '최대주주·5% 대량보유·임원 지분 변동'],
    ['risk', '상장 위험과 이상 신호', '상장 유지 기준, 관리종목 지정 위험, 회계 점검, 1년 주가'],
    ['disc', '최근 주요 공시', '최근 120일 공시 중 자본·지배구조·위험 관련']
  ];
  // 카드에서 [그래프로 보기]를 누르면 같은 자료를 그래프로 펼친다. 이미 받은 자료를 쓰므로 서버에 다시 묻지 않는다
  var I = window.KSInsight ? window.KSInsight.render : {}, D = window.KSDetail || {};
  var MORE = {
    anomaly: I.anomaly, pstats: I.pstats,
    capital: D.capital && function (b, d) { D.capital(b, d, facts.price); }, holders: D.holders
  };
  function more(box, kind, d) {
    var fn = MORE[kind];
    if (!fn || $('.fd-none:only-child', box)) return;
    var b = document.createElement('button'), x = document.createElement('div');
    b.type = 'button'; b.className = 'btn ghost rv-x'; b.textContent = '그래프로 보기'; b.setAttribute('aria-expanded', 'false');
    x.className = 'rv-xb'; x.hidden = true;
    b.onclick = function () {
      x.hidden = !x.hidden; b.textContent = x.hidden ? '그래프로 보기' : '그래프 접기'; b.setAttribute('aria-expanded', !x.hidden);
      if (!x.hidden && !x.innerHTML) try { fn(x, d); } catch (e) { x.innerHTML = '<p class="fd-none">그래프를 그리지 못했습니다: ' + esc(e.message) + '</p>'; }
    };
    box.appendChild(b); box.appendChild(x);
  }
  // 화면 가까이 왔을 때만 부른다(무료 서버·DART 한도 아끼기)
  function near(sel, fn) {
    var box = $(sel);
    if (!('IntersectionObserver' in window)) return fn();
    var o = new IntersectionObserver(function (es) { if (es[0].isIntersecting) { o.disconnect(); fn(); } }, { rootMargin: '500px 0px' });
    o.observe(box);
  }

  function show(code) {
    if (window.KSReport) { // PDF 리포트 화면(report.html): 같은 찾기와 도구로 화면 대신 PDF를 만든다
      window.KSReport.open(code, { num: num, fmt: fmt, sg: sg, eok: eok, ymd: ymd, mk: mk, dart: dart, sayText: sayText, api: api, call: call, slot: slot, waitMsg: waitMsg, canConvert: canConvert, howText: howText, sumLines: sumLines, KEY: KEY, WARN: WARN });
      return;
    }
    if (cur === code && out.innerHTML) { out.scrollIntoView({ behavior: still ? 'auto' : 'smooth' }); return; }
    cur = code; facts = { code: code };
    out.hidden = false;
    out.innerHTML =
      '<section class="hero rv-head"><div class="wrap"><div id="rv-h">' + skel(2) + '</div>' +
      '<div class="rv-sum" id="rv-sum"><h2>한 줄 요약</h2><ul id="rv-sl"><li class="rv-wait">자료를 모으는 중이에요…</li></ul></div></div></section>' +
      '<section class="band rv-px"><div class="wrap"><div class="fd-ch"><h2>주가</h2><div class="seg sm" id="per"></div></div><div id="px">' + skel(3) + '</div></div></section>' +
      '<section class="band rv-body"><div class="wrap"><div class="rv-grid">' +
      CARDS.map(function (c) {
        return '<article class="fd-card rv-card" id="c-' + c[0] + '"><h3>' + c[1] + '</h3><p class="sub">' + c[2] + '</p><div class="rv-b">' +
          (c[0] === 'risk' ? '<div id="r-listing">' + skel(1) + '</div><div id="r-anom">' + skel(1) + '</div><div id="r-px">' + skel(1) + '</div>' : skel(3)) + '</div></article>';
      }).join('') +
      '</div>' +
      '</div></section>' +
      '<section class="band"><div class="wrap"><h2>최근 5년 실적과 현금</h2><p class="lead" id="finb">DART 사업보고서 기준, 단위 억 원</p><div id="fin">' + skel(4) + '</div></div></section>' +
      '<section class="band"><div class="wrap" data-ins="position"></div></section>' +
      '<section class="band"><div class="wrap" data-ins="peers"></div></section>' +
      '<section class="band"><div class="wrap"><div class="ctl rv-more"><a class="btn ghost" href="https://finance.naver.com/item/main.naver?code=' + esc(code) + '" rel="noopener">네이버 금융</a>' +
      '<a class="btn ghost" href="https://dart.fss.or.kr/dsab007/main.do" rel="noopener">DART 공시 검색</a></div>' +
      '<p class="note">DART·네이버 금융 자료를 자동으로 읽어 정리한 화면입니다. 숫자는 원자료 그대로이며 틀린 값이 있을 수 있습니다. 특정 종목의 매수·매도 권유가 아니며 투자 판단과 책임은 본인에게 있습니다.</p>' +
      '</div></section>';
    out.scrollIntoView({ behavior: still ? 'auto' : 'smooth' });

    load('summary', '#rv-h', renderHead, true);
    if (D.price) load('price', '#px', D.price);
    load('profile', '#c-profile .rv-b', function (box, d) {
      var lc = num((d.listing || {})['시가총액(억 원)']); facts.capAlt = lc > 0 ? lc : null; showCap();
      renderProfile(box, d); renderListing($('#r-listing'), d);
    }, false, function (e) {
      var m = notDeployed(e) ? '서버 업데이트 뒤에 보여요.' : e.message;
      $('#r-listing').innerHTML = '<p class="fd-none">상장 유지 기준·관리종목 위험: ' + esc(m) + '</p>';
    });
    load('trend', '#c-trend .rv-b', function (box, d) { renderTrend(box, d); });
    load('holders', '#c-holders .rv-b', function (box, d) { renderHolders(box, d.holders || {}); more(box, 'holders', d); renderDisc($('#c-disc .rv-b'), d.disclosures); }, false, function (e) {
      $('#c-disc .rv-b').innerHTML = '<p class="fd-none">' + esc(e.message) + '</p>';
    });
    load('capital', '#c-capital .rv-b', function (box, d) { facts.capital = d; drawValue(); renderCapital(box, d); more(box, 'capital', d); }, false, function (e) {
      if (!facts.capital) $('#c-value .rv-b').innerHTML = '<p class="fd-none">' + esc(e.message) + '</p>';
    });
    load('anomaly', '#r-anom', function (box, d) { renderAnom(box, d); more(box, 'anomaly', d); });
    load('pstats', '#r-px', function (box, d) { renderPx(box, d); more(box, 'pstats', d); });
    if (D.fin) near('#fin', function () { load('fin', '#fin', D.fin); });
    if (window.KSInsight) window.KSInsight.mount(out, code, API); // 시장 안 위치, 동종 비교(insight.js)
  }

  function load(kind, sel, fn, slow, onFail) {
    var code = cur, box = $(sel);
    slot(function () { return cur === code ? call('/api/stock/' + code + '/' + kind, slow ? function (s) { var m = waitMsg(s); if (cur === code && m && box.querySelector('.skel')) box.setAttribute('data-wait', m); } : null) : Promise.reject(new Error('stale')); }).then(function (d) {
      if (cur !== code) return;
      box.removeAttribute('data-wait'); box.innerHTML = '';
      try { fn(box, d); } catch (e) { box.innerHTML = '<p class="fd-none">정리하지 못했습니다: ' + esc(e.message) + '</p>'; }
      summarize();
    }, function (e) {
      if (cur !== code) return;
      box.removeAttribute('data-wait');
      var m = notDeployed(e) ? '이 항목은 서버 업데이트 뒤에 보여요.' : e.message;
      if (e.status === 404) box.innerHTML = '<p class="fd-none">' + esc(m) + '</p>';
      else {
        box.innerHTML = '<div class="fd-err"><p>' + esc(m) + '</p><button class="btn ghost" type="button">다시 시도</button></div>';
        $('button', box).onclick = function () { box.innerHTML = skel(2); load(kind, sel, fn, slow, onFail); };
      }
      if (onFail) onFail(e);
      facts['fail_' + kind] = true; summarize();
    });
  }

  // 최근 1년 영업이익이 나온 과정 (server: calc). 예전 서버면 아무것도 적지 않는다
  function howLine(d) { var t = howText(d); return t && '<p class="fd-src">' + esc(t) + '</p>'; }
  function howText(d) {
    var c = d.calc; if (!c || c.a == null || c.p == null || c.c == null) return '';
    var dec = c.span.indexOf('1~') === 0, w = function (v) { return ' ' + fmt(v, 2) + '억'; }; // 12월 결산이 아니면 연도 대신 사업연도로 적는다
    return '영업이익: ' + (dec ? c.year + '년 전체' : '지난 사업연도 전체') + w(c.a) + ' − 작년 ' + c.span + w(c.p) + ' + 올해 ' + c.span + w(c.c) + ' = 최근 1년' + w(c.t);
  }

  // 머리: 이름·가격·핵심 지표 (summary)
  function renderHead(box, d) {
    document.title = d.name + ' 종목 리뷰 | 저평가 주식찾기';
    var cap = num(d.cap), op = num(d.op), ni = num(d.ni), eq = num(d.eq), up = num(d.chg);
    if (!(cap > 0)) cap = null; // 0이나 빈 값은 '없음'으로
    facts.name = d.name; facts.price = num(d.price); facts.at = d.traded_at; facts.cap = cap; facts.capAt = d.traded_at ? String(d.traded_at).slice(0, 10) : ''; facts.market = mk(d.market) || facts.market; facts.ind = d.ind || facts.ind;
    var ratio = function (base, bad) { return cap == null || base == null ? { v: null, t: '–' } : base > 0 ? { v: cap / base } : { v: null, t: bad }; };
    var per = ratio(ni, '적자'), pbr = ratio(eq, '자본잠식'), por = ratio(op, '영업적자');
    var roe = op != null && eq > 0 ? op / eq * 100 : null;
    var kp = function (x, u, l, dec) { return '<div><b class="num">' + (x.v == null ? esc(x.t) : fmt(x.v, dec) + u) + '</b><span>' + l + '</span></div>'; };
    box.innerHTML = '<p class="crumb"><a href="#" id="rv-top">종목 리뷰</a> / ' + esc(d.code) + '</p><h1>' + esc(d.name) + '</h1>' +
      '<div class="tags"><span class="tag num">' + esc(d.code) + '</span>' + (d.market ? '<span class="tag">' + mk(d.market) + '</span>' : '') + (d.ind ? '<span class="tag">' + esc(d.ind) + '</span>' : '') + (d.fs ? '<span class="tag">' + esc(d.fs) + '재무제표</span>' : '') + '</div>' +
      '<div class="mb-starw" data-star="' + esc(d.code) + '"></div>' +
      '<p class="fd-price"><b class="num">' + (d.price != null ? fmt(d.price) + '원' : '–') + '</b>' + (up != null ? '<span class="' + (up > 0 ? 'up' : up < 0 ? 'dn' : '') + '">' + (up > 0 ? '▲ ' : up < 0 ? '▼ ' : '') + fmt(Math.abs(up), 2) + '%</span>' : '') + '</p>' +
      '<p class="rv-cap" id="rv-cap"></p>' +
      '<div class="kpis rv-kpis">' + kp(per, '배', 'PER', 2) + kp(pbr, '배', 'PBR', 2) + kp(por, '배', 'POR', 2) + kp({ v: roe }, '%', '영업ROE', 1) + kp({ v: num(d.debt_ratio) }, '%', '부채비율', 1) + '</div>' +
      '<p class="fd-src">' + esc(d.fiscal || '') + (d.sales != null ? ' 매출 ' + eok(d.sales) + ' · 영업이익 ' + eok(op) + ' · 순이익 ' + eok(ni) : '') + (d.traded_at ? ' · 시세 ' + esc(String(d.traded_at).slice(0, 16).replace('T', ' ')) : '') + '</p>' + howLine(d) +
      (d.flags && d.flags.length ? '<div class="tags">' + d.flags.map(function (f) { return '<span class="flag">' + esc(f) + '</span>'; }).join('') + '</div>' : '');
    if (d.calc && /^최근 1년/.test(d.fiscal || '')) { facts.ttm = { sales: num(d.sales), op: op, fs: d.fs, label: d.fiscal }; drawTrend(); }
    showCap(); drawValue();
    if (window.KSMember) window.KSMember.scan(box); // 관심 종목 담기(member.js)
    $('#rv-top', box).onclick = function (e) { e.preventDefault(); window.scrollTo({ top: 0, behavior: still ? 'auto' : 'smooth' }); input.focus(); };
  }

  // 주가 바로 아래 시가총액. 먼저 네이버 금융 시세(summary), 없으면 상장 점검 자료(profile) 값, 둘 다 없으면 '없음'
  function showCap() {
    var el = $('#rv-cap'); if (!el) return;
    var v = facts.cap != null ? facts.cap : facts.capAlt, src = facts.cap != null ? '네이버 금융 시세 기준' + (facts.capAt ? ' · ' + facts.capAt : '') : facts.capAlt != null ? '상장 점검 자료 기준' : '시세 자료를 찾지 못했어요';
    el.className = 'rv-cap' + (v == null ? ' none' : '');
    el.innerHTML = '<span class="rv-cap-l">시가총액</span><b class="num">' + (v == null ? '없음' : eok(v) + ' 원') + '</b><small>' + src + '</small>';
  }

  function row(k, v) { return v == null || v === '' ? '' : '<div><dt>' + k + '</dt><dd>' + v + '</dd></div>'; }

  // 회사 개요 (profile)
  function renderProfile(box, d) {
    facts.market = facts.market || d.market; facts.ind = facts.ind || d.ind; facts.name = facts.name || d.name;
    var est = d.est && d.est.length === 8 ? ymd(d.est) : d.est;
    var home = d.home ? String(d.home).replace(/^https?:\/\//, '') : '';
    box.innerHTML = '<dl class="rv-dl">' +
      row('업종', d.ind ? esc(d.ind) + (d.ksic ? ' <small class="num">(표준산업분류 ' + esc(d.ksic) + ')</small>' : '') : null) +
      row('시장', esc(d.market)) + row('대표', esc(d.ceo)) + row('설립일', esc(est)) +
      row('결산월', d.acc_mt ? esc(+d.acc_mt) + '월' : null) + row('본사', esc(d.addr)) +
      row('홈페이지', home ? '<a href="https://' + esc(home) + '" rel="noopener nofollow">' + esc(home) + '</a>' : null) +
      '</dl><p class="ok">사업 내용은 사업보고서의 \'II. 사업의 내용\'에서 확인하세요. <a href="https://dart.fss.or.kr/dsab007/main.do" rel="noopener">DART 공시 검색</a></p>';
  }

  // 재무 추세 (trend): 매출·영업이익·영업이익률 추세선. 머리 자료(summary)가 오면 맨 끝에 최근 1년을 덧붙인다
  function renderTrend(box, d) {
    var Y = d['연도별'] || [], S = d['요약'] || {};
    if (!Y.length) { box.innerHTML = '<p class="fd-none">재무 자료가 없습니다.</p>'; return; }
    var last = Y[Y.length - 1];
    facts.trend = { n: Y.length, wins: S['영업흑자 연수'], year: last['연도'], sales: num(last['매출액']), g: num(last['매출 증가율(%)']), op: num(last['영업이익']) };
    var cols = [['매출액', 0], ['영업이익', 0], ['당기순이익', 0], ['영업이익률(%)', 1], ['ROE(%)', 1], ['부채비율(%)', 0]];
    box.innerHTML = '<div class="rv-tl"></div><p class="ok rv-tn"></p>' +
      '<dl class="rv-dl rv-two">' +
      row('매출 연평균 성장률', S['매출 연평균 성장률(CAGR, %)'] != null ? sg(S['매출 연평균 성장률(CAGR, %)'], 1) + '%' : '계산 안 됨') +
      row('영업흑자 연수', esc(S['영업흑자 연수'])) + row('이익 안정성', esc(S['이익 안정성'])) +
      row('부채비율(' + last['연도'] + ')', fmt(last['부채비율(%)'], 1) + '%') + '</dl>' +
      ((d['눈여겨볼 점'] || []).length ? '<ul class="list">' + d['눈여겨볼 점'].map(function (t) { return '<li>' + say(t) + '</li>'; }).join('') + '</ul>' : '') +
      '<details class="ins-more"><summary>연도별 숫자 보기 (억 원, %)</summary><div class="tbl"><table><thead><tr><th class="l">항목</th>' + Y.map(function (y) { return '<th>' + esc(y['연도']) + '</th>'; }).join('') + '</tr></thead><tbody>' +
      cols.map(function (c) { return '<tr><td class="l">' + c[0] + '</td>' + Y.map(function (y) { var v = num(y[c[0]]); return '<td class="num' + (v < 0 ? ' neg' : '') + '">' + fmt(v, c[1]) + '</td>'; }).join('') + '</tr>'; }).join('') + '</tbody></table></div></details>' +
      '<p class="ok">' + esc(d['기준'] || '') + '</p>';
    facts.trendRaw = d; drawTrend();
  }
  function drawTrend() {
    var d = facts.trendRaw, box = $('#c-trend .rv-tl'), t = facts.ttm;
    if (!d || !box || !D.lines) return;
    var Y = d['연도별'], by = {}, a = +Y[0]['연도'], b = +Y[Y.length - 1]['연도'], xs = [], y;
    Y.forEach(function (r) { by[r['연도']] = r; });
    for (y = a; y <= b; y++) xs.push(String(y)); // 빠진 해도 자리를 비워 둔다
    var col = function (k) { return xs.map(function (x) { return by[x] ? num(by[x][k]) : null; }); };
    var sales = col('매출액'), op = col('영업이익'), mg = col('영업이익률(%)');
    // 연결·별도 기준이 같을 때만 최근 1년을 잇는다
    var add = t && t.fs && (d['기준'] || '').indexOf('(' + t.fs + ' ') >= 0;
    if (add) { xs = xs.concat('최근 1년'); sales.push(t.sales); op.push(t.op); mg.push(t.sales > 0 && t.op != null ? t.op / t.sales * 100 : null); }
    D.lines(box, xs, [{ name: '매출액', v: sales }, { name: '영업이익', v: op }, { name: '영업이익률', v: mg, unit: '%', dec: 1 }], { dash: add, label: '재무 추세' });
    var gap = sales.concat(op).some(function (v) { return v == null; });
    $('#c-trend .rv-tn').textContent = (add ? '점선 끝의 빈 점은 ' + t.label + '예요. 올해 분기 누적이 아니라 가장 최근 네 분기를 더한 값입니다. ' : '') + '칸마다 눈금이 따로이고, 빨간색은 적자입니다.' + (gap ? ' 자료가 없는 해는 잇지 않았어요.' : '');
  }
  window.addEventListener('resize', function () { clearTimeout(drawTrend.t); drawTrend.t = setTimeout(drawTrend, 150); });

  // 자본 변동·희석 (capital)
  function renderCapital(box, d) {
    var cb = d.cb || {}, dil = d.dilution || {}, ri = d.rights || {}, ev = d.events || {}, html = '';
    var X = KSValue.dilution(d);
    if (X) {
      var pct = X.pct, base = X.base, tot = X.total;
      facts.dil = pct; facts.cbn = X.count; facts.cbw = X.wait.length;
      html += '<div class="rv-big"><b class="num' + (pct >= 20 ? ' neg' : '') + '">' + (pct > 0 ? '+' : '') + fmt(pct, 1) + '%</b><span>미전환 CB가 모두 주식이 되면 늘어나는 주식 수<br><small class="num">' + fmt(base) + '주 → ' + fmt(tot) + '주 (' + esc(dil['발행주식 기준'] || '') + ' 발행주식 기준)</small></span></div>' +
        (X.note ? '<p class="ok">' + esc(X.note) + '</p>' : '');
    } else if (dil.error) html += '<p class="fd-none">희석 계산: ' + esc(dil.error) + '</p>';
    var rows = cb['회차별'] || [];
    if (rows.length) {
      // 표 대신 회차별 카드: 아이폰 좁은 화면에서도 글자가 겹치거나 잘리지 않게
      html += '<ul class="rv-cbs">' + rows.map(function (r) {
        var now = canConvert(r), p = KSValue.pay(r);
        return '<li><div class="rv-cbh"><b>' + esc(r['회차']) + '회차</b>' + (p ? '<span class="vb">' + p.tag + '</span>' : now ? '<span class="vb bad">지금 전환 가능</span>' : now === false ? '<span class="vb">전환 기간 아님</span>' : '<span class="vb">기간 확인 필요</span>') + '</div>' +
          '<dl><div><dt>미전환 잔액</dt><dd class="num">' + eok(num(r['미전환 잔액(원)']) / 1e8) + '</dd></div><div><dt>현재 전환가</dt><dd class="num">' + fmt(r['현재 전환가(원)']) + '원</dd></div>' +
          '<div><dt>전환 가능 주식</dt><dd class="num">' + fmt(r['전환 가능 주식 수']) + '주</dd></div><div><dt>만기</dt><dd class="num">' + esc(r['만기'] || '–') + '</dd></div></dl>' +
          (r['전환청구기간'] ? '<p class="ok">전환청구기간 ' + esc(r['전환청구기간']) + '</p>' : '') + (p ? '<p class="ok">' + KSValue.payNote(p) + '</p>' : '') + '</li>';
      }).join('') + '</ul>';
    } else if (cb.error) html += '<p class="fd-none">전환사채: ' + esc(cb.error) + '</p>';
    else html += '<p class="fd-none">만기가 남은 전환사채가 없습니다.</p>';
    // 최근 유상증자 (정정 이력 포함)
    var R = (ri['건별 이력'] || []).slice(0, 3);
    if (R.length) {
      html += '<h4 class="rv-h4">최근 유상증자</h4><ul class="rv-ev">' + R.map(function (g) {
        var c = g['현재'] || {}, n = (g['공시 목록'] || []).filter(function (x) { return /정정/.test(x['제목']); }).length;
        return '<li><b class="num">' + esc(g['최초 공시일'] || '') + '</b> ' + esc(c['증자방식'] || '') + ' ' + fmt(c['신주수']) + '주 · 발행가 ' + fmt(c['발행가액']) + '원 · 납입일 ' + esc(c['납입일'] || '–') + (c['배정대상자'] ? ' · ' + esc(c['배정대상자']) : '') + (n ? ' <span class="vb bad">정정 ' + n + '회</span>' : '') + '</li>';
      }).join('') + '</ul>';
    }
    // 3년 자본 변동 공시 건수
    var cnt = [];
    Object.keys(ev).forEach(function (k) { if (Array.isArray(ev[k]) && ev[k].length) cnt.push(esc(k) + ' <b class="num">' + ev[k].length + '건</b>'); });
    facts.ev = cnt.length;
    html += '<p class="rv-cnt">' + (cnt.length ? '최근 3년 주요사항보고서: ' + cnt.join(' · ') : '최근 3년 유상·무상증자, 감자, CB·BW 발행, 자사주, 소송 주요사항보고서가 없습니다.') + '</p>';
    html += '<p class="ok">전환 가능 주식 수는 현재 전환가 기준이라, 전환가가 내려가면(리픽싱) 늘어납니다.</p>';
    box.innerHTML = html;
  }

  // CB·신주인수권 이론가 (cbvalue.js): 자본 자료가 오면 그리고, 주가와 변동성이 오면 채워 다시 계산한다
  function drawValue() {
    var box = $('#c-value .rv-b');
    if (!facts.capital || !box || !window.KSValue) return;
    var q = facts.quote || { price: facts.price, traded_at: facts.at };
    try { window.KSValue.render(box, facts.capital, { price: q.price, at: q.traded_at, open: q.open, fail: facts.quoteFail, vol: facts.vol, halt: facts.halt }); } catch (e) { box.innerHTML = '<p class="fd-none">계산하지 못했습니다: ' + esc(e.message) + '</p>'; }
    var C = facts.capital, some = function (d) { return ((d || {})['회차별'] || []).length > 0; };
    if (!facts.follow && (some(C.cb) || some(C.bw))) { facts.follow = true; quote(); }
  }

  // 이론가가 현재 주가를 따라가게 한다: 계산할 회차가 있을 때만, 화면을 보고 있을 때만 주가 하나를 다시 받는다.
  // 장중 30초, 장이 닫혔으면 3분, 못 받았으면 1분마다. 위쪽 '주가' 칸은 건드리지 않는다
  var live = { timer: 0, at: 0, n: 0, busy: '' };
  function later(ms) { clearTimeout(live.timer); live.timer = setTimeout(quote, ms); }
  function quote() {
    var code = cur;
    if (!facts.follow || facts.noQuote || document.hidden || live.busy === code && Date.now() - live.at < 20e3) return; // 가려진 동안은 쉬고, 돌아오면 visibilitychange가 다시 부른다
    var my = ++live.n;
    live.busy = code; live.at = Date.now(); clearTimeout(live.timer);
    api('/api/stock/' + code + '/quote').then(function (d) {
      if (my !== live.n) return; // 더 늦게 부른 것이 있으면 버린다
      live.busy = '';
      if (cur !== code) return;
      facts.quote = d; facts.quoteFail = false; later(d.open ? 30e3 : 180e3); drawValue();
    }, function (e) {
      if (my !== live.n) return;
      live.busy = '';
      if (cur !== code) return;
      if (notDeployed(e)) { facts.noQuote = true; return; } // 주소를 모르는 예전 서버: 화면을 열 때 받은 주가 그대로
      facts.quoteFail = true; later(60e3); drawValue();
    });
  }
  document.addEventListener('visibilitychange', function () { if (!document.hidden && Date.now() - live.at > 10e3) quote(); });

  // 대주주 지분 (holders.holders)
  function renderHolders(box, d) {
    if (d.error) { box.innerHTML = '<p class="fd-none">' + esc(d.error) + '</p>'; return; }
    var M = (d['최대주주 현황'] || {}), L = M['명단'] || [], html = '';
    if (L.length) {
      var sum = L.reduce(function (a, r) { return a + (num(r['지분율(%)']) || 0); }, 0);
      var top = L.slice().sort(function (a, b) { return (num(b['지분율(%)']) || 0) - (num(a['지분율(%)']) || 0); });
      facts.major = { name: top[0]['이름'], pct: num(top[0]['지분율(%)']), sum: sum };
      html += '<div class="rv-big"><b class="num">' + fmt(sum, 2) + '%</b><span>최대주주와 특수관계인 지분 합계<br><small>' + esc(M['기준보고서'] || '') + ' 정기보고서 기준</small></span></div>' +
        '<ul class="rv-hold">' + top.slice(0, 6).map(function (r) {
          var p = num(r['지분율(%)']) || 0;
          return '<li><span class="nm">' + esc(r['이름']) + ' <small>' + esc(r['관계'] || '') + '</small></span><span class="rv-bar"><i class="k0" style="width:' + Math.min(100, p * 2).toFixed(1) + '%"></i></span><b class="num">' + fmt(p, 2) + '%</b></li>';
        }).join('') + '</ul>' + (L.length > 6 ? '<p class="ok">외 ' + (L.length - 6) + '명</p>' : '');
    } else html += '<p class="fd-none">최대주주 현황을 찾지 못했습니다.</p>';
    var B = (d['5% 대량보유 보고 (최근)'] || []).slice(0, 3);
    if (B.length) html += '<h4 class="rv-h4">최근 5% 대량보유 보고</h4><ul class="rv-ev">' + B.map(function (r) {
      var c = num(r['증감(%p)']);
      return '<li><b class="num">' + esc(r['날짜']) + '</b> ' + esc(r['보고자']) + ' ' + fmt(r['지분율(%)'], 2) + '%' + (c ? ' <span class="num ' + (c > 0 ? 'up' : 'dn') + '">(' + sg(c, 2) + '%p)</span>' : '') + '<small>' + esc(String(r['사유'] || '').replace(/\s+/g, ' ')) + '</small></li>';
    }).join('') + '</ul>';
    var X = (d['임원·주요주주 지분 변동 (최근)'] || []).slice(0, 3);
    if (X.length) html += '<h4 class="rv-h4">최근 임원·주요주주 지분 변동</h4><ul class="rv-ev">' + X.map(function (r) {
      var c = num(r['증감']);
      return '<li><b class="num">' + esc(r['날짜']) + '</b> ' + esc(r['보고자']) + (r['직위'] && r['직위'] !== '-' ? ' (' + esc(r['직위']) + ')' : '') + ' ' + fmt(r['보유주식수']) + '주' + (c ? ' <span class="num ' + (c > 0 ? 'up' : 'dn') + '">' + sg(c) + '주</span>' : '') + '</li>';
    }).join('') + '</ul>';
    html += '<p class="ok">' + esc(d['참고'] || '') + '</p>';
    box.innerHTML = html;
  }

  // 상장 유지 기준·관리종목 지정 위험 (profile.listing, profile.predict)
  function renderListing(box, d) {
    var L = d.listing || {}, P = d.predict || {}, html = '<h4 class="rv-h4">상장 유지 기준</h4>';
    if (L.error) html += '<p class="fd-none">' + esc(L.error) + '</p>';
    else if (L['판정']) {
      var bad = /미달|주의/.test(L['판정']);
      facts.listing = L['판정'];
      html += '<p class="rv-line"><span class="vb ' + (bad ? 'bad' : 'good') + '">' + esc(L['판정']) + '</span> 시가총액 ' + eok(L['시가총액(억 원)']) + ' · 기준 ' + eok(L['현재 기준(억 원)']) + (L['기준 대비 여유(%)'] != null ? ' · 여유 ' + sg(L['기준 대비 여유(%)'], 1) + '%' : '') + (L['기준선 주가(추정)'] ? ' · 기준선 주가 약 ' + fmt(L['기준선 주가(추정)']) + '원' : '') + '</p>' +
        (L['동전주 주의'] ? '<p class="rv-line neg">' + esc(L['동전주 주의']) + '</p>' : '') +
        (L['이익요건'] ? '<p class="ok">이익요건(' + esc(L['이익요건']['시행'] || '') + '): ' + esc(L['이익요건']['충족'] || '') + '</p>' : '');
    } else html += '<p class="fd-none">' + esc(L['참고'] || '시가총액 기준을 계산하지 못했습니다.') + '</p>';
    html += '<h4 class="rv-h4">관리종목 지정 위험 (학습 모델)</h4>';
    if (P.error) html += '<p class="fd-none">' + esc(P.error) + '</p>';
    else {
      var rec = P['최근 관리종목 관련 공시'] || [];
      facts.kwan = rec.length;
      html += '<p class="rv-line"><span class="vb ' + (/높|매우/.test(P['위험 등급'] || '') ? 'bad' : '') + '">' + esc(P['위험 등급'] || '') + '</span> 1년 안 지정 확률 <b class="num">' + fmt(P['지정 확률(%)'], 1) + '%</b> (전체 평균 ' + fmt(P['전체 평균(%)'], 1) + '%의 ' + fmt(P['평균 대비(배)'], 1) + '배, ' + esc(P['기준 사업보고서'] || '') + ' 사업보고서)</p>' +
        ((P['위험을 높인 요인'] || []).length ? '<p class="ok">높인 요인: ' + P['위험을 높인 요인'].map(function (x) { return esc(x.replace(/\s*\([+−-][\d.]+\)$/, '')); }).join(', ') + '</p>' : '') +
        (rec.length ? '<ul class="list">' + rec.map(function (x) { return '<li class="w">' + esc(String(x).replace(/\s+/g, ' ')) + '</li>'; }).join('') + '</ul>' : '') +
        (P['주의'] ? '<p class="rv-line neg">' + esc(P['주의']) + '</p>' : '');
    }
    box.innerHTML = html;
  }

  // 회계 이상 신호 (anomaly)
  function renderAnom(box, d) {
    var C = (d['점검 결과'] || []).filter(function (c) { return c['판정'] === '주의'; });
    var all = (d['점검 결과'] || []).length; facts.anom = { n: C.length, all: all };
    box.innerHTML = '<h4 class="rv-h4">회계 이상 신호 점검</h4><p class="rv-line"><span class="vb ' + (C.length ? 'bad' : 'good') + '">주의 ' + C.length + '개</span> 점검 ' + all + '개 중 주의 ' + C.length + '개' + (C.length ? ': ' + C.map(function (c) { return esc(c['점검']); }).join(', ') : '') + '</p>' +
      (C.length ? '<ul class="list">' + C.map(function (c) { return '<li class="w">' + esc(c['점검']) + '<small class="rv-why">' + say(c['근거']) + '</small></li>'; }).join('') + '</ul>' : '') +
      '<p class="ok">' + esc(d['기준'] || '') + '. 주의는 확인해 볼 신호이지 분식의 증거가 아닙니다.</p>';
  }

  // 1년 주가 (pstats)
  function renderPx(box, d) {
    var R = d['수익률·위험'] || {}, M = d['최대 낙폭'] || {};
    facts.px = { ret: num(R['기간 수익률(%)']), mdd: num(M['낙폭(%)']) };
    facts.vol = num(R['연환산 변동성(%)']); facts.halt = +(String(d['데이터 점검'] || '').match(/거래량 0인 날 (\d+)일/) || [])[1] || 0; drawValue();
    var chk = d['데이터 점검'];
    chk = Array.isArray(chk) ? chk : chk ? [chk] : [];
    box.innerHTML = '<h4 class="rv-h4">최근 1년 주가</h4><dl class="rv-dl rv-two">' +
      row('기간 수익률', '<span class="num ' + (num(R['기간 수익률(%)']) >= 0 ? 'up' : 'dn') + '">' + sg(R['기간 수익률(%)'], 1) + '%</span>') +
      row('연환산 변동성', fmt(R['연환산 변동성(%)'], 1) + '%') +
      row('최대 낙폭', '<span class="num neg">' + fmt(M['낙폭(%)'], 1) + '%</span>') +
      row('기간 고점 대비 지금', sg(M['현재 기간 고점 대비(%)'] != null ? M['현재 기간 고점 대비(%)'] : d['현재 기간 고점 대비(%)'], 1) + '%') + '</dl>' +
      (chk.length ? '<p class="ok">' + chk.map(function (x) { return say(typeof x === 'string' ? x : JSON.stringify(x)); }).join(' ') + '</p>' : '');
  }

  // 최근 주요 공시 (holders.disclosures)
  var KEY = /주요사항|전환|신주인수권|교환사채|유상증자|무상증자|감자|대량보유|최대주주|관리종목|투자주의|투자경고|불성실|거래정지|매매거래|횡령|배임|소송|감사|합병|분할|양수|양도|공개매각|자기주식|투자판단|단일판매|공급계약|타법인|상장폐지|회생|부도/;
  var WARN = /관리종목|불성실|거래정지|매매거래정지|횡령|배임|상장폐지|회생|부도|감사의견|투자경고|투자위험/;
  function renderDisc(box, L) {
    if (!box) return;
    if (!Array.isArray(L)) { box.innerHTML = '<p class="fd-none">' + esc((L && L.error) || '공시 목록을 읽지 못했습니다.') + '</p>'; return; }
    var imp = L.filter(function (x) { return KEY.test(x['제목'] || ''); });
    facts.warnDisc = imp.filter(function (x) { return WARN.test(x['제목'] || ''); }).length;
    var show = imp.slice(0, 10);
    box.innerHTML = (show.length ? '<ul class="rv-disc">' + show.map(function (x) {
      var w = WARN.test(x['제목'] || '');
      return '<li' + (w ? ' class="w"' : '') + '><a href="' + esc(x['링크'] || dart(x.rcept_no)) + '" rel="noopener"><b class="num">' + ymd(x['날짜']) + '</b><span>' + esc(String(x['제목'] || '').replace(/\s+/g, ' ')) + '</span>' + (x['제출인'] && x['제출인'] !== facts.name ? '<small>' + esc(x['제출인']) + '</small>' : '') + '</a></li>';
    }).join('') + '</ul>' : '<p class="fd-none">최근 120일 동안 자본·지배구조·위험 관련 공시가 없습니다.</p>') +
      '<p class="ok">최근 120일 공시 ' + L.length + '건 중 ' + imp.length + '건' + (imp.length > show.length ? ' (최근 ' + show.length + '건 표시)' : '') + '. 빨간 줄은 관리종목·거래정지 등 위험 공시. 제목을 누르면 DART 원문.</p>';
  }

  // 한 줄 요약: 들어온 자료로 사실만 짧게 (판단·권유 없음)
  function sumLines(f) {
    var L = [];
    if (f.name) {
      var who = [f.market, f.ind].filter(Boolean).join(' ');
      L.push((who ? who + ' 회사' : '상장사') + (f.cap != null || f.capAlt != null ? ', 시가총액 ' + eok(f.cap != null ? f.cap : f.capAlt) + ' 원' : '') + '.');
    }
    if (f.trend) {
      var t = f.trend, w = String(t.wins || '').match(/^(\d+)\/(\d+)/);
      L.push((w ? '최근 ' + w[2] + '년 중 영업흑자 ' + w[1] + '년' : '') + (t.sales != null ? (w ? ', ' : '') + t.year + '년 매출 ' + eok(t.sales) + (t.g != null ? '(전년 대비 ' + sg(t.g, 1) + '%)' : '') + ', 영업이익 ' + eok(t.op) : '') + '.');
    }
    var wait = f.cbw ? '납입 전 전환사채 ' + f.cbw + '건' : '';
    if (f.dil != null) L.push(f.dil > 0.05 ? '미전환 전환사채 ' + (f.cbn || '') + '건이 모두 전환되면 주식 수 ' + sg(f.dil, 1) + '%' + (wait ? '(' + wait + ' 제외)' : '') + '.' : wait ? wait + '이 있고, 납입된 전환사채로 늘어날 주식은 없음.' : '미전환 전환사채로 늘어날 주식은 없음.');
    if (f.major) L.push('최대주주 ' + f.major.name + ' ' + fmt(f.major.pct, 2) + '%, 특수관계인 합계 ' + fmt(f.major.sum, 2) + '%.');
    var risk = [];
    if (f.kwan) risk.push('최근 1년 관리종목 관련 공시 ' + f.kwan + '건');
    if (f.listing && /미달|주의/.test(f.listing)) risk.push('상장 유지 기준: ' + f.listing);
    if (f.anom && f.anom.n) risk.push('회계 점검 ' + f.anom.all + '개 중 주의 ' + f.anom.n + '개');
    if (f.warnDisc) risk.push('최근 120일 위험 관련 공시 ' + f.warnDisc + '건');
    if (risk.length) L.push(risk.join(', ') + '.');
    else if (f.anom) L.push('회계 점검 ' + f.anom.all + '개 항목에서 주의 신호 없음.');
    return { lines: L, risk: risk.length > 0 }; // risk: 마지막 줄이 점검할 신호인지
  }
  function summarize() {
    var S = sumLines(facts), L = S.lines, ul = $('#rv-sl');
    if (!ul) return;
    ul.innerHTML = L.length ? L.map(function (x, i) { return '<li' + (i === L.length - 1 && S.risk ? ' class="w"' : '') + '>' + esc(x) + '</li>'; }).join('') : '<li class="rv-wait">자료를 모으는 중이에요…</li>';
  }

  // 처음 열 때: 주소에 #코드가 있으면 바로 보여 준다. 이름만 있으면(?q=) 찾기부터.
  var qp = new URLSearchParams(location.search).get('q');
  if (qp && !location.hash) { input.value = qp; suggest(qp, true); }
  route();
})();
