// 화면에 들어오는 절마다 그래프를 움직이고 숫자를 세어 올린다.
(function () {
  // 메뉴가 화면보다 길면 지금 보는 메뉴가 보이는 자리까지 옮겨 둔다
  var menu = document.querySelector('.menu'), cur = menu && menu.querySelector('[aria-current]');
  if (cur) menu.scrollLeft = cur.offsetLeft - (menu.clientWidth - cur.offsetWidth) / 2;
  var still = window.matchMedia && matchMedia('(prefers-reduced-motion: reduce)').matches;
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
