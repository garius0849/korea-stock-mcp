// 화면에 들어오는 절마다 그래프를 움직이고 숫자를 세어 올린다.
(function () {
  var still = window.matchMedia && matchMedia('(prefers-reduced-motion: reduce)').matches;

  // ---------- 메뉴 서랍: 세 줄 버튼으로 열고, 바깥·✕·Esc로 닫는다 ----------
  var dr = document.getElementById('menu'), op = document.getElementById('menu-open');
  if (dr && op) {
    var timer = 0;
    var done = function () { clearTimeout(timer); timer = 0; dr.classList.remove('bye'); if (dr.open) { if (dr.close) dr.close(); else dr.removeAttribute('open'); } op.setAttribute('aria-expanded', 'false'); };
    var close = function () { if (!dr.open || timer) return; if (still) { done(); return; } dr.classList.add('bye'); timer = setTimeout(done, 160); };
    op.addEventListener('click', function () {
      done();
      if (dr.showModal) dr.showModal(); else dr.setAttribute('open', ''); // 아주 오래된 아이폰(iOS 15.3 이하)은 showModal이 없다
      op.setAttribute('aria-expanded', 'true');
    });
    document.getElementById('menu-close').addEventListener('click', close);
    // 서랍 안쪽은 .dr-in이 다 덮으므로, dialog 자신이 눌렸으면 바깥(가림막)을 누른 것이다
    dr.addEventListener('click', function (e) { if (e.target === dr) close(); });
    dr.addEventListener('cancel', function (e) { e.preventDefault(); close(); });
    dr.addEventListener('close', function () { if (!dr.open) done(); });
    window.addEventListener('pagehide', done); // 뒤로 가기로 돌아왔을 때 열린 채로 남지 않게
  }

  // ---------- 순위가 며칠째 그대로면 첫 화면에 알린다 ----------
  var sl = document.querySelector('.stale[data-day]');
  if (sl) {
    var p = sl.dataset.day.split('-'), n = 0, now = new Date();
    for (var t = new Date(+p[0], p[1] - 1, +p[2] + 1); t <= now; t.setDate(t.getDate() + 1)) if (t.getDay() % 6) n++; // 지난 평일 수
    if (n > 3) {
      sl.textContent = '순위는 ' + (+p[1]) + '월 ' + (+p[2]) + '일 종가로 계산한 것이고, 그 뒤로 새로 고쳐지지 않았어요. 긴 연휴가 아니라면 지금 시세를 따로 확인해 주세요.';
      sl.hidden = false;
    }
  }

  var secs = document.querySelectorAll('main section');
  function count(el) {
    if (el.dataset.done) return;
    el.dataset.done = 1;
    var node = null;
    for (var i = 0; i < el.childNodes.length; i++) {
      if (el.childNodes[i].nodeType === 3 && /\d/.test(el.childNodes[i].nodeValue)) { node = el.childNodes[i]; break; }
    }
    if (!node) return;
    var m = node.nodeValue.match(/^(\s*)([\d,]+(?:\.(\d+))?)(.*)$/);
    if (!m) return;
    var end = parseFloat(m[2].replace(/,/g, '')), dec = m[3] ? m[3].length : 0, t0 = null, dur = 1100;
    function fmt(v) { return v.toLocaleString('ko-KR', { minimumFractionDigits: dec, maximumFractionDigits: dec }); }
    function step(t) {
      if (t0 === null) t0 = t;
      var p = Math.min(1, (t - t0) / dur), e = 1 - Math.pow(1 - p, 3);
      node.nodeValue = m[1] + fmt(end * e) + m[4];
      if (p < 1) requestAnimationFrame(step);
    }
    node.nodeValue = m[1] + fmt(0) + m[4];
    requestAnimationFrame(step);
  }
  function go(s) {
    s.classList.add('in');
    if (!still) s.querySelectorAll('.figs b, .kpis b, .big.num, .c-score').forEach(count);
  }
  if (still || !('IntersectionObserver' in window)) { secs.forEach(go); return; }
  var io = new IntersectionObserver(function (es) {
    es.forEach(function (e) { if (e.isIntersecting) { go(e.target); io.unobserve(e.target); } });
  }, { threshold: 0, rootMargin: '0px 0px -12% 0px' });
  secs.forEach(function (s) { s.classList.add('rev'); io.observe(s); });
})();
