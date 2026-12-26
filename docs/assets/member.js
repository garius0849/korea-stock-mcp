// 내 종목: 패스키 로그인(지문·Face ID·아이폰 암호), 관심 종목, 공시·CB 알림. 서버는 web_api.py에 붙은 members.py.
// 모든 화면에 실린다: 종목 화면의 [data-star] 자리에 '관심 종목 담기' 버튼을 만들고, member.html에서는 내 종목 화면을 그린다.
(function () {
  'use strict';
  var me = document.currentScript, BASE = new URL('../', me ? me.src : location.href).href;
  var API = (window.MEMBER_API || (me && me.dataset.api) || '').replace(/\/$/, '');
  var $ = function (s, e) { return (e || document).querySelector(s); };
  function esc(s) { return String(s == null ? '' : s).replace(/[&<>"']/g, function (c) { return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]; }); }
  function fmt(v, d) { return v == null ? '–' : Number(v).toLocaleString('ko-KR', { minimumFractionDigits: d || 0, maximumFractionDigits: d || 0 }); }
  var store = {
    get: function (k) { try { return localStorage.getItem('ks_' + k); } catch (e) { return null; } },
    set: function (k, v) { try { if (v == null) localStorage.removeItem('ks_' + k); else localStorage.setItem('ks_' + k, v); } catch (e) { /* 저장이 막힌 브라우저 */ } }
  };
  function codes() { try { return JSON.parse(store.get('codes') || '[]'); } catch (e) { return []; } }

  // ---------- 서버 부르기: 잠든 무료 서버가 깨어날 때까지 8초마다 다시 ----------
  function call(path, body, onWait, tries) {
    var opt = { headers: {} }, t = store.get('token');
    if (t) opt.headers.Authorization = 'Bearer ' + t;
    if (body) { opt.method = 'POST'; opt.headers['Content-Type'] = 'application/json'; opt.body = JSON.stringify(body); }
    return fetch(API + path, opt).then(function (r) {
      return r.json().catch(function () { return null; }).then(function (d) {
        if (r.ok && d) return d;
        var e = new Error(d && d.error || '서버가 응답하지 않아요 (' + r.status + ')');
        e.status = r.status; e.raw = !d; throw e;
      });
    }, function () { var e = new Error('서버에 연결하지 못했어요.'); e.net = true; throw e; }).catch(function (e) {
      if ((tries || 0) < 8 && (e.net || (e.raw && e.status >= 502 && e.status <= 504))) {
        if (onWait) onWait();
        return new Promise(function (ok) { setTimeout(ok, 8000); }).then(function () { return call(path, body, onWait, (tries || 0) + 1); });
      }
      if (e.status === 401 && path.indexOf('/api/member/finish') !== 0) { store.set('token', null); store.set('codes', null); }
      throw e;
    });
  }

  // ---------- 관심 종목 버튼 ----------
  function paint(b) {
    var on = codes().indexOf(b.dataset.code) >= 0 && !!store.get('token');
    b.setAttribute('aria-pressed', on);
    b.textContent = on ? '★ 관심 종목에 담김' : '☆ 관심 종목 담기';
  }
  function scan(root) {
    Array.prototype.forEach.call((root || document).querySelectorAll('[data-star]:empty'), function (box) {
      var b = document.createElement('button');
      b.type = 'button'; b.className = 'mb-star'; b.dataset.code = box.dataset.star;
      paint(b); box.appendChild(b);
      var msg = document.createElement('span');
      msg.className = 'mb-starm'; msg.setAttribute('role', 'status'); box.appendChild(msg);
      b.onclick = function () {
        if (!store.get('token')) { store.set('pending', b.dataset.code); location.href = BASE + 'member.html'; return; }
        var on = b.getAttribute('aria-pressed') !== 'true';
        b.disabled = true; msg.textContent = '';
        call('/api/member/watch', { code: b.dataset.code, on: on }, function () { msg.textContent = '서버를 깨우는 중이에요…'; }).then(function (d) {
          store.set('codes', JSON.stringify(d.codes));
          msg.innerHTML = on ? '담았어요. <a href="' + BASE + 'member.html">내 종목 보기</a>' : '뺐어요.';
        }, function (e) {
          if (e.status === 401) { store.set('pending', b.dataset.code); location.href = BASE + 'member.html'; return; }
          msg.textContent = e.message;
        }).then(function () { b.disabled = false; paint(b); });
      };
    });
  }
  window.KSMember = { scan: scan };
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', function () { scan(); }); else scan();
  window.addEventListener('pageshow', function (e) { if (e.persisted) Array.prototype.forEach.call(document.querySelectorAll('.mb-star'), paint); });

  // ==================== 내 종목 화면 ====================
  var root = document.getElementById('mb');
  if (!root) return;
  var conf = null, ready = {}, my = null;
  var ios = /iPhone|iPad|iPod/.test(navigator.userAgent) || (navigator.platform === 'MacIntel' && navigator.maxTouchPoints > 1);
  var installed = navigator.standalone === true || (window.matchMedia && matchMedia('(display-mode: standalone)').matches);
  var hasPush = 'serviceWorker' in navigator && 'PushManager' in window && 'Notification' in window;

  // 패스키 자료는 글자(base64url)로 오가고, 브라우저는 바이트를 원한다
  function toB(s) { s = String(s).replace(/-/g, '+').replace(/_/g, '/'); while (s.length % 4) s += '='; return Uint8Array.from(atob(s), function (c) { return c.charCodeAt(0); }); }
  function toS(b) { var s = ''; new Uint8Array(b).forEach(function (x) { s += String.fromCharCode(x); }); return btoa(s).replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/, ''); }

  function wait(t) { root.innerHTML = '<div class="mb-wait" role="status"><div class="skel"><i></i><i></i></div><p class="ok">' + (t || '불러오는 중이에요…') + '</p></div>'; }
  function waking() { var p = $('.mb-wait p', root); if (p) p.textContent = '잠든 서버를 깨우는 중이에요. 처음엔 1분쯤 걸릴 수 있어요…'; }
  function fail(e, again) {
    root.innerHTML = '<div class="fd-err"><p>' + esc(e.message) + '</p><button class="btn" type="button">다시 시도</button></div>';
    $('button', root).onclick = again;
  }

  function start() {
    wait();
    call('/api/member/config', null, waking).then(function (c) {
      if (!c.ready) return soon();
      conf = c;
      return store.get('token') ? home() : login();
    }, function (e) { if (e.status === 404 || e.status === 503) soon(); else fail(e, start); });
  }
  function soon() {
    root.innerHTML = '<div class="fd-card"><h3>회원 기능을 준비하고 있어요</h3><p class="sub">곧 관심 종목을 담고 공시·CB 알림을 받을 수 있어요.</p></div>';
  }

  // ---------- 로그인 ----------
  function login(note) {
    if (!window.PublicKeyCredential || !navigator.credentials) {
      root.innerHTML = '<div class="fd-card"><h3>이 브라우저에서는 로그인할 수 없어요</h3><p class="sub">아이폰이라면 사파리나 홈 화면 아이콘으로 열어 주세요.</p></div>';
      return;
    }
    root.innerHTML = '<div class="fd-card mb-login"><h3>아이폰 잠금 풀듯이 시작해요</h3>' +
      '<p>지문이나 아이폰 암호면 돼요(Face ID가 있으면 Face ID). 비밀번호도, 이메일도 필요 없어요. 관심 종목을 담아 두면 새 공시와 CB 변동을 알려 드려요.</p>' +
      '<div class="ctl"><button class="btn big-btn" type="button" data-m="signup" disabled>새로 시작하기</button>' +
      '<button class="btn ghost big-btn" type="button" data-m="login" disabled>이미 회원이에요</button></div>' +
      '<p class="mb-msg" role="status">' + esc(note || '') + '</p>' +
      '<p class="ok">아이폰이 "패스키를 저장할까요?"라고 물으면 계속을 누르세요. 이름·이메일·전화번호는 받지 않고, 관심 종목과 알림 설정만 저장해요. 탈퇴하면 바로 모두 지워요.</p></div>';
    ['signup', 'login'].forEach(function (m) {
      var b = $('[data-m=' + m + ']', root);
      b.onclick = function () { go(m); };
      prepare(m);
    });
  }
  // 아이폰은 누른 바로 그 순간에만 본인 확인 창을 띄워 준다 → 서버 요청은 버튼을 켜기 전에 미리 받아 둔다
  function prepare(m) {
    ready[m] = null;
    var b = $('[data-m=' + m + ']', root);
    if (b) b.disabled = true;
    return call('/api/member/begin', { mode: m }).then(function (d) {
      d.at = Date.now(); ready[m] = d;
      var x = $('[data-m=' + m + ']', root); if (x) x.disabled = false;
    }, function (e) { say(e.message, true); });
  }
  function say(t, bad) { var p = $('.mb-msg', root); if (p) { p.textContent = t || ''; p.classList.toggle('neg', !!bad); } }
  function go(m) {
    var r = ready[m];
    if (!r || Date.now() - r.at > 9 * 60e3) { say('준비하는 중이에요. 잠시 뒤 한 번 더 눌러 주세요.'); prepare(m); return; }
    ready[m] = null; say('');
    var o = r.options, job;
    o.challenge = toB(o.challenge);
    if (m === 'signup') {
      o.user.id = toB(o.user.id);
      o.excludeCredentials = (o.excludeCredentials || []).map(function (c) { c.id = toB(c.id); return c; });
      job = navigator.credentials.create({ publicKey: o });
    } else {
      o.allowCredentials = (o.allowCredentials || []).map(function (c) { c.id = toB(c.id); return c; });
      job = navigator.credentials.get({ publicKey: o });
    }
    job.then(function (c) {
      var a = c.response, res = { clientDataJSON: toS(a.clientDataJSON) };
      if (m === 'signup') { res.attestationObject = toS(a.attestationObject); res.transports = a.getTransports ? a.getTransports() : []; }
      else { res.authenticatorData = toS(a.authenticatorData); res.signature = toS(a.signature); if (a.userHandle) res.userHandle = toS(a.userHandle); }
      say('확인하는 중이에요…');
      return call('/api/member/finish', { cid: r.cid, credential: { id: c.id, rawId: toS(c.rawId), type: c.type, response: res, clientExtensionResults: {} } });
    }).then(function (d) {
      store.set('token', d.token);
      var p = store.get('pending');
      store.set('pending', null);
      wait();
      return (p ? call('/api/member/watch', { code: p, on: true }).catch(function () { }) : Promise.resolve()).then(home);
    }, function (e) {
      say(e.name === 'NotAllowedError' ? (m === 'login' ? '취소됐거나 저장된 패스키가 없어요. 처음이면 새로 시작하기를 눌러 주세요.' : '취소됐어요. 다시 눌러 주세요.') : e.status ? e.message : '본인 확인 창을 열지 못했어요. 아이폰 설정에서 화면 잠금 암호와 iCloud 키체인이 켜져 있는지 봐 주세요.', true);
      prepare(m);
    });
  }

  // ---------- 내 종목 ----------
  function home() {
    return call('/api/member/me', null, waking).then(function (d) {
      my = d;
      store.set('codes', JSON.stringify(d.watch.map(function (w) { return w.code; })));
      draw();
    }, function (e) { if (e.status === 401) login('다시 로그인해 주세요.'); else fail(e, function () { wait(); home(); }); });
  }

  function draw() {
    root.innerHTML =
      '<section class="fd-card" id="mb-push"></section>' +
      '<section class="fd-card"><h3>관심 종목 <small class="num" id="mb-n"></small></h3>' +
      '<form class="mb-add" role="search" autocomplete="off"><input type="search" enterkeyhint="search" autocapitalize="off" spellcheck="false" aria-label="담을 회사 이름 또는 종목코드" placeholder="회사 이름이나 종목코드로 담기"><button class="btn" type="submit">찾기</button></form>' +
      '<div id="mb-sug" aria-live="polite"></div><ul class="mb-list" id="mb-list"></ul></section>' +
      '<section class="fd-card"><h3>알림 소식</h3><p class="sub">' + (my.checked ? '마지막 확인 ' + esc(my.checked) + '. ' : '') + '평일 오전 7시부터 저녁 8시까지 30분쯤마다 새 공시를 확인해요.</p>' +
      '<div class="seg sm" role="group" aria-label="알림 종류"><button type="button" data-w="all">모든 공시</button><button type="button" data-w="cb">CB·증자만</button></div>' +
      '<p class="mb-msg" role="status"></p><ul class="mb-news" id="mb-news"></ul></section>' +
      '<section class="mb-out"><button type="button" id="mb-exit">로그아웃</button><button type="button" id="mb-del">회원 탈퇴</button></section>';
    drawPush(); drawList(); drawNews(); wire();
    if (/^#news/.test(location.hash)) $('#mb-news').scrollIntoView();
  }

  function drawList() {
    var L = my.watch, ul = $('#mb-list');
    $('#mb-n').textContent = L.length + '/' + my.max;
    ul.innerHTML = L.length ? L.map(function (w) {
      var cb = w.cb.map(function (r) { return r.no + '회차 ' + (r.left == null ? '–' : fmt(Math.round(r.left / 1e7) / 10, r.left % 1e8 ? 1 : 0) + '억') + (r.price ? ' · ' + fmt(r.price) + '원' : ''); }).join(', ');
      return '<li data-c="' + esc(w.code) + '"><a href="review.html#' + esc(w.code) + '"><b>' + esc(w.name) + '</b><small>' + (cb ? 'CB ' + esc(cb) : esc(w.code)) + '</small></a><span class="mb-px num"></span><button type="button" aria-label="' + esc(w.name) + ' 빼기">✕</button></li>';
    }).join('') : '<li class="fd-none">아직 담은 종목이 없어요. 위에서 찾아 담아 보세요.</li>';
    if (!L.length) return;
    call('/api/quotes?codes=' + L.map(function (w) { return w.code; }).join(',')).then(function (d) {
      d.rows.forEach(function (r) {
        var x = $('[data-c="' + r.code + '"] .mb-px', ul); if (!x) return;
        var u = r.chg;
        x.innerHTML = '<b>' + fmt(r.price) + '원</b>' + (u == null ? '' : '<small class="' + (u > 0 ? 'up' : u < 0 ? 'dn' : '') + '">' + (u > 0 ? '▲ ' : u < 0 ? '▼ ' : '') + fmt(Math.abs(u), 2) + '%</small>');
      });
    }, function () { /* 시세가 안 와도 목록은 그대로 쓴다 */ });
  }

  function drawNews() {
    $('#mb-news').innerHTML = my.alerts.length ? my.alerts.map(function (a) {
      var url = /^https:\/\/dart\.fss\.or\.kr\//.test(a.url) || /^review\.html#[0-9A-Z]{6}$/.test(a.url) ? a.url : 'review.html#' + a.code;
      return '<li><a href="' + esc(url) + '" rel="noopener"><b>' + esc(a.name) + '</b> ' + esc(a.title) + (a.body ? '<em>' + esc(a.body) + '</em>' : '') + '<small class="num">' + esc(a.at) + '</small></a></li>';
    }).join('') : '<li class="fd-none">아직 소식이 없어요. 관심 종목에 새 공시가 뜨면 여기에 쌓여요.</li>';
    Array.prototype.forEach.call(root.querySelectorAll('[data-w]'), function (b) { b.setAttribute('aria-pressed', b.dataset.w === my.want); });
  }

  // ---------- 알림 켜기 ----------
  function reg() { return navigator.serviceWorker.register(BASE + 'sw.js', { scope: BASE }).then(function () { return navigator.serviceWorker.ready; }); }
  function pushBox(title, text, btns) {
    var box = $('#mb-push'); if (!box) return;
    box.innerHTML = '<h3>' + title + '</h3><p class="sub">' + text + '</p>' + (btns ? '<div class="ctl">' + btns + '</div>' : '') + '<p class="mb-pm" role="status"></p>';
  }
  function pm(t, bad) { var p = $('.mb-pm', root); if (p) { p.textContent = t || ''; p.classList.toggle('neg', !!bad); } }
  function drawPush() {
    if (!hasPush) {
      if (ios && !installed) pushBox('알림을 받으려면 홈 화면에 추가하세요', '사파리에서 공유 버튼을 누르고 "홈 화면에 추가"를 고른 뒤, 새로 생긴 아이콘으로 열면 알림을 켤 수 있어요.');
      else pushBox('이 기기에서는 알림을 받을 수 없어요', ios ? '아이폰을 iOS 16.4 이상으로 업데이트하면 켤 수 있어요.' : '아이폰이나 크롬에서 열어 보세요.');
      return;
    }
    if (Notification.permission === 'denied') { pushBox('알림이 막혀 있어요', '아이폰 설정 → 알림에서 이 앱의 알림 허용을 켜고 다시 열어 주세요.'); return; }
    pushBox('알림', '확인하는 중이에요…');
    reg().then(function (r) { return r.pushManager.getSubscription(); }).then(function (s) {
      if (s && Notification.permission === 'granted') {
        // 다른 계정으로 바뀌었거나 서버에서 지워졌어도 다시 맞춰 둔다
        return call('/api/member/push', { sub: s.toJSON() }).then(function () { pushOn(s); });
      }
      pushOff();
    }).catch(function (e) { pushOff(); pm(e.message, true); });
  }
  function pushOff() {
    pushBox('알림 켜기', '관심 종목에 새 공시나 CB 변동이 생기면 이 아이폰으로 알려 드려요.', '<button class="btn" type="button">알림 켜기</button>');
    $('#mb-push .btn').onclick = function () {
      var b = this; b.disabled = true;
      Notification.requestPermission().then(function (p) {
        if (p !== 'granted') { drawPush(); return; }
        pm('켜는 중이에요…');
        return reg().then(function (r) { return r.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: toB(conf.vapid) }); }).then(function (s) {
          return call('/api/member/push', { sub: s.toJSON() }).then(function () { pushOn(s); return test(); });
        });
      }).catch(function (e) { b.disabled = false; pm('알림을 켜지 못했어요: ' + e.message, true); });
    };
  }
  function test() {
    pm('시험 알림을 보내는 중이에요…');
    return call('/api/member/test', {}).then(function () { pm('시험 알림을 보냈어요. 곧 화면에 떠요.'); }, function (e) { pm(e.message, true); });
  }
  function pushOn(s) {
    pushBox('알림이 켜져 있어요', '새 공시나 CB 변동이 생기면 이 기기로 알려 드려요.', '<button class="btn ghost" type="button" data-t>시험 알림</button><button class="btn ghost" type="button" data-o>알림 끄기</button>');
    $('#mb-push [data-t]').onclick = test;
    $('#mb-push [data-o]').onclick = function () {
      call('/api/member/push', { off: s.endpoint }).then(function () { return s.unsubscribe(); }).then(pushOff, function (e) { pm(e.message, true); });
    };
  }

  // ---------- 누르기 ----------
  function watch(code, on) {
    return call('/api/member/watch', { code: code, on: on }).then(home);
  }
  function wire() {
    var sug = $('#mb-sug'), inp = $('.mb-add input', root);
    var note = function (t, bad) { sug.innerHTML = '<p class="rv-sh' + (bad ? ' rv-bad' : '') + '">' + esc(t) + '</p>'; };
    $('.mb-add', root).onsubmit = function (e) {
      e.preventDefault();
      var q = inp.value.trim(); if (!q) { inp.focus(); return; }
      inp.blur(); note('찾는 중…');
      call('/api/search?q=' + encodeURIComponent(q), null, function () { note('서버를 깨우는 중이에요…'); }).then(function (d) {
        if (!d.results.length) { note('\'' + q + '\'이 들어간 상장사를 찾지 못했어요.', true); return; }
        sug.innerHTML = '<p class="rv-sh">담을 회사를 누르세요</p><ul class="rv-sug">' + d.results.map(function (r) {
          return '<li><button type="button" data-code="' + esc(r.code) + '"><b>' + esc(r.name) + '</b><small class="num">' + esc(r.code) + '</small></button></li>';
        }).join('') + '</ul>';
      }, function (x) { note(x.message, true); });
    };
    sug.onclick = function (e) {
      var b = e.target.closest('button[data-code]'); if (!b) return;
      note('담는 중…');
      watch(b.dataset.code, true).catch(function (x) { note(x.message, true); });
    };
    $('#mb-list').onclick = function (e) {
      var b = e.target.closest('button'); if (!b) return;
      b.disabled = true;
      watch(b.parentNode.dataset.c, false).catch(function (x) { b.disabled = false; note(x.message, true); });
    };
    Array.prototype.forEach.call(root.querySelectorAll('[data-w]'), function (b) {
      b.onclick = function () {
        call('/api/member/settings', { want: b.dataset.w }).then(function (d) { my.want = d.want; drawNews(); say(d.want === 'cb' ? '전환사채와 증자·감자 공시만 알려 드려요.' : '새 공시를 모두 알려 드려요.'); }, function (x) { say(x.message, true); });
      };
    });
    $('#mb-exit').onclick = function () {
      // 로그아웃한 기기에는 알림도 보내지 않는다
      var off = hasPush ? navigator.serviceWorker.getRegistration(BASE).then(function (r) { return r && r.pushManager.getSubscription(); }).then(function (s) {
        return s && call('/api/member/push', { off: s.endpoint }).then(function () { return s.unsubscribe(); });
      }).catch(function () { }) : Promise.resolve();
      wait('로그아웃하는 중이에요…');
      off.then(function () { return call('/api/member/logout', {}); }).catch(function () { }).then(function () { store.set('token', null); store.set('codes', null); login('로그아웃했어요.'); });
    };
    var del = $('#mb-del');
    del.onclick = function () {
      if (!del.dataset.sure) { del.dataset.sure = '1'; del.textContent = '정말 탈퇴할까요? 한 번 더 누르면 모두 지워져요'; return; }
      call('/api/member/delete', {}).then(function () { store.set('token', null); store.set('codes', null); login('탈퇴했어요. 저장된 내용을 모두 지웠어요. 아이폰의 암호 앱에 남은 패스키는 직접 지울 수 있어요.'); }, function (e) { del.textContent = e.message; });
    };
  }
  start();
})();
