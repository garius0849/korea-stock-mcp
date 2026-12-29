// CB·신주인수권(BW)의 참고용 이론가. 블랙숄즈 모형으로 이 기기에서 계산한다(서버에 다시 묻지 않는다).
// 계산과 화면을 나눠 두었다: KSValue.calc(자본 자료, 가정)는 숫자만 돌려주므로 다른 화면(PDF 등)에서도 그대로 쓴다.
//   자본 자료 = /api/stock/{코드}/capital 응답, 가정 = { price 주가(원), vol 변동성(%), rf 무위험 금리(%), credit 채권 할인율(%), today 'YYYY-MM-DD'(없으면 오늘), halt 거래가 없던 날 수(화면 안내용),
//     at 그 주가의 시각, open 장이 열려 있는지(모르면 비움), fail 지금 주가를 못 받았는지(셋 다 화면 안내용) }
(function (root) {
  'use strict';
  var DAY = 864e5;
  // 처음 보여 주는 금리: 국고채 3년(rf), 회사채 BBB- 3년(credit). 화면에 날짜와 함께 적고 이용자가 바꿀 수 있다.
  // 평일마다 update_rates.py가 받은 값을 build.py가 화면에 KSRATE로 넣어 준다. 그 값이 없거나 이상할 때만 아래 값을 쓴다
  var RATE = rate(root.KSRATE) || { rf: 3.456, credit: 9.972, day: '2026.12.24' };
  var RATE_SRC = '한국은행 경제통계시스템(ECOS) 시장금리(일별)';
  function rate(r) {
    var ok = r && typeof r.rf === 'number' && typeof r.credit === 'number' && r.rf > 0 && r.rf < r.credit && r.credit < 40 && /^\d{4}-\d\d-\d\d$/.test(r.day);
    return ok ? { rf: r.rf, credit: r.credit, day: r.day.replace(/-/g, '.') } : null;
  }
  // 금리가 오래됐으면 알린다. 긴 연휴에도 헛알림이 뜨지 않게 열흘을 넘을 때만
  function rateNote(today) {
    return (day(today) || day(todayKST())) - day(RATE.day) > 10 * DAY ? '새 금리를 받지 못해 ' + RATE.day + ' 금리를 쓰고 있어요. 지금 금리와 다를 수 있어요.' : '';
  }

  // ---------- 계산 ----------
  // 표준정규분포 누적확률 (Hart 근사, 오차 1e-14 안팎)
  function cdf(x) {
    var a = Math.abs(x), e, b, c;
    if (a > 37) return x > 0 ? 1 : 0;
    e = Math.exp(-a * a / 2);
    if (a < 7.07106781186547) {
      b = ((((((3.52624965998911e-2 * a + 0.700383064443688) * a + 6.37396220353165) * a + 33.912866078383) * a + 112.079291497871) * a + 221.213596169931) * a + 220.206867912376);
      c = (((((((8.83883476483184e-2 * a + 1.75566716318264) * a + 16.064177579207) * a + 86.7807322029461) * a + 296.564248779674) * a + 637.333633378831) * a + 793.826512519948) * a + 440.413735824752);
      c = e * b / c;
    } else c = e / (a + 1 / (a + 2 / (a + 3 / (a + 4 / (a + 0.65))))) / 2.506628274631;
    return x > 0 ? 1 - c : c;
  }
  // 블랙숄즈 콜옵션. s 주가, k 행사가, t 남은 햇수, v 변동성(0.5 = 50%), r 연속복리 금리. 배당은 없다고 본다
  function call(s, k, t, v, r) {
    if (!(s > 0) || !(k > 0)) return null;
    if (!(t > 0)) return 0; // 기간이 끝난 권리는 값이 없다
    if (!(v > 0)) return Math.max(0, s - k * Math.exp(-r * t));
    var d1 = (Math.log(s / k) + (r + v * v / 2) * t) / (v * Math.sqrt(t));
    return s * cdf(d1) - k * Math.exp(-r * t) * cdf(d1 - v * Math.sqrt(t));
  }
  function n(v) { if (v == null || v === '') return null; v = typeof v === 'number' ? v : parseFloat(String(v).replace(/[,%\s]/g, '')); return isFinite(v) ? v : null; }
  function day(s) { var m = String(s || '').match(/(\d{4})\D(\d{1,2})\D(\d{1,2})/); return m ? Date.UTC(+m[1], m[2] - 1, +m[3]) : null; }
  function todayKST() { return new Date(Date.now() + 9 * 3600e3).toISOString().slice(0, 10); }
  function back3(t, k) { // t에서 3개월씩 k번 앞선 날(그 달에 그 날이 없으면 말일)
    var d = new Date(t), y = d.getUTCFullYear(), m = d.getUTCMonth() - 3 * k;
    return Math.min(Date.UTC(y, m, d.getUTCDate()), Date.UTC(y, m + 1, 0));
  }
  // 만기상환율(원금 1에 대해). 만기이자율과 표면이자율의 차이를 3개월 복리로 쌓아 만기에 한꺼번에 준다고 본다(국내 CB의 흔한 방식)
  function redemption(coupon, ytm, from, to) {
    if (coupon == null || ytm == null) return null;
    if (ytm <= coupon) return 1;
    if (from == null || to == null || !(to > from)) return null;
    var a = new Date(from), b = new Date(to), i = ytm / 400;
    var q = ((b.getUTCFullYear() - a.getUTCFullYear()) * 12 + b.getUTCMonth() - a.getUTCMonth() + (b.getUTCDate() - a.getUTCDate()) / 30) / 3;
    var g = Math.pow(1 + i, q);
    return g - coupon / 400 * (g - 1) / i;
  }
  // 채권 가치(원금 1에 대해): 남은 3개월 이자와 만기상환금을 할인율(연복리)로 지금 값으로 바꾼다
  function bond(coupon, red, now, to, credit) {
    var pv = function (t) { return Math.pow(1 + credit / 100, -(t - now) / DAY / 365); }, v = red * pv(to), k, t;
    for (k = 0; coupon > 0 && k < 400 && (t = back3(to, k)) > now; k++) v += coupon / 400 * pv(t);
    return v;
  }
  // 회차(CB·BW)에 돈이 들어왔는지. company_server.py의 pay_wait와 같은 규칙이다. 납입일은 서버가 가장 최근 정정 공시 것을 준다
  // due: 예정일이 오늘이거나 아직 안 됨. late: 예정일이 지난 지 7일이 안 됐고 그 뒤 잔액 공시도 없어 아직 확인하지 못함. null: 납입된 것으로 본다
  function pay(r, today) {
    var t = day(r['납입일']), now = day(today) || day(todayKST());
    if (t == null) return null;
    if (t >= now) return { k: 'due', t: t, tag: '납입예정 ' + dot(t) };
    return now - t <= 7 * DAY && /^발행 결정 공시/.test(r['잔액 기준'] || r['기준'] || '') ? { k: 'late', t: t, tag: '납입 확인 전' } : null;
  }
  function payNote(p) {
    return p.k === 'due' ? '아직 돈이 들어오지 않은 회차예요. 납입예정일은 ' + dot(p.t) + '이고, 정정 공시로 바뀔 수 있어요.'
      : '납입예정일 ' + dot(p.t) + '이 지났지만 납입됐는지 아직 확인하지 못했어요.';
  }
  // 남은 CB가 모두 주식이 될 때의 주식 수. 납입 전 회차는 세지 않는다. count 센 회차 수, wait 납입 전이라 뺀 회차 번호, note 뺀 것을 알리는 한 줄
  function dilution(cap, today) {
    var c = cap || {}, d = c.dilution || {}, base = n(d['현재 발행주식']), rows = (c.cb || {})['회차별'] || [], wait = [], cb = 0;
    if (!base) return null;
    rows.forEach(function (r) { if (pay(r, today)) wait.push(r['회차']); else cb += n(r['전환 가능 주식 수']) || 0; });
    var pend = n(d['유증 예정 신주']) || 0, tot = rows.length ? base + pend + cb : n(d['합계(완전 희석)']);
    if (!tot) return null;
    return { base: base, cb: rows.length ? cb : tot - base - pend, pend: pend, total: tot, pct: (tot / base - 1) * 100, count: rows.length - wait.length, wait: wait,
      note: wait.length ? '아직 납입 전인 ' + wait.map(function (x) { return x + '회차'; }).join(', ') + '는 세지 않았어요.' : '' };
  }
  function span(s) { var m = String(s || '').split('~'); return { from: day(m[0]), to: day(m[1]) }; }
  function rates(s) { var m = String(s || '').split('/'); return { coupon: n(m[0]), ytm: n(m[1]) }; }
  function badAssume(a) {
    if (!(a.price > 0)) return '주가를 넣으면 계산돼요.';
    if (a.vol == null || a.vol === 0) return '최근 주가가 움직이지 않았거나 자료가 없어 변동성을 구하지 못했어요. 직접 넣으면 계산돼요.';
    if (!(a.vol > 0 && a.vol <= 500)) return '변동성을 0보다 크고 500보다 작게 넣어 주세요.';
    if (a.rf == null || a.credit == null || !(a.rf >= 0 && a.rf <= 50) || !(a.credit >= 0 && a.credit <= 100)) return '금리를 다시 확인해 주세요.';
    return '';
  }

  // CB 한 회차. 금액은 모두 전환가만큼의 CB(주식 1주로 바꿀 수 있는 몫) 기준이라 주가와 바로 견줄 수 있다. all은 잔액 전체(원)
  function cbOne(r, a) {
    var now = day(a.today) || day(todayKST()), k = n(r['현재 전환가(원)']), left = n(r['미전환 잔액(원)']), w = span(r['전환청구기간']), end = day(r['만기']), i = rates(r['표면/만기 이자율(%)']);
    var o = { kind: 'cb', no: r['회차'], strike: k, left: left, own: n(r['회사 보유분(원)']) || 0, from: w.from, to: w.to, end: end, basis: r['전환가 기준'] || '', start: day(r['납입일']) };
    if (!(k > 0)) o.why = '공시에서 지금 전환가를 찾지 못해 계산할 수 없어요.';
    else if (!end) o.why = '공시에서 만기를 찾지 못해 계산할 수 없어요.';
    else if (!w.to) o.why = '공시에서 전환할 수 있는 기간을 찾지 못해 계산할 수 없어요.';
    else if (i.coupon == null || i.ytm == null) o.why = '공시에서 이자율을 찾지 못해 계산할 수 없어요.';
    else if ((o.red = redemption(i.coupon, i.ytm, o.start, end)) == null) o.why = '발행일(납입일)을 몰라 만기에 받을 돈을 계산할 수 없어요.';
    if (o.why || (o.why = badAssume(a))) return o;
    var t = Math.max(0, (w.to - now) / DAY / 365);
    o.years = t; o.state = now > w.to ? 'over' : now < w.from ? 'before' : 'now';
    o.pay = pay(r, a.today);
    o.x = k * o.red;                                              // 주식으로 바꾸려면 포기해야 하는 만기상환금(1주당)
    o.opt1 = call(a.price, o.x, t, a.vol / 100, Math.log(1 + a.rf / 100)); // 권리 1주 몫
    o.bond = k * bond(i.coupon, o.red, now, end, a.credit);
    o.redeem = o.x;
    o.parity = a.price;                                           // 지금 주식으로 바꾼 값(1주)
    o.value = o.bond + o.opt1;
    o.floor = o.state === 'now' && o.parity > o.value;            // 지금 바꿀 수 있으면 그 값보다 쌀 수 없다
    if (o.floor) o.value = o.parity;
    o.opt = o.value - o.bond;
    o.all = left == null ? null : left / k * o.value;
    return o;
  }
  // BW에서 떼어 낸 신주인수권. 금액은 1주를 살 권리 기준
  function bwOne(r, a) {
    var now = day(a.today) || day(todayKST()), w = span(r['행사 기간']);
    var o = { kind: 'bw', no: r['회차'], strike: n(r['현재 행사가(원)']), left: n(r['미행사 잔액(원)']), shares: n(r['행사 가능 주식 수']), split: String(r['분리 여부'] || '').trim(), from: w.from, to: w.to, basis: r['기준'] || '', start: day(r['납입일']) };
    if (!(o.strike > 0)) o.why = /읽지 못해/.test(o.basis) ? '최근 공시를 읽지 못해 지금 행사가를 알 수 없어요.' : '공시에서 지금 행사가를 찾지 못해 계산할 수 없어요.';
    else if (!w.to) o.why = '공시에서 행사할 수 있는 기간을 찾지 못해 계산할 수 없어요.';
    if (o.why || (o.why = badAssume(a))) return o;
    o.years = Math.max(0, (w.to - now) / DAY / 365);
    o.state = now > w.to ? 'over' : now < w.from ? 'before' : 'now';
    o.pay = pay(r, a.today);
    o.value = call(a.price, o.strike, o.years, a.vol / 100, Math.log(1 + a.rf / 100));
    o.now = Math.max(0, a.price - o.strike); // 지금 행사하면 남는 돈
    o.time = o.value - o.now;
    o.all = o.shares == null ? null : o.shares * o.value;
    return o;
  }
  function calc(cap, a) {
    var cb = (cap || {}).cb || {}, bw = (cap || {}).bw;
    a = { price: n(a.price), vol: n(a.vol), rf: a.rf == null ? RATE.rf : n(a.rf), credit: a.credit == null ? RATE.credit : n(a.credit), today: a.today };
    return {
      assume: a,
      cb: (cb['회차별'] || []).map(function (r) { var o = cbOne(r, a); if (!bw && o.why && o.start == null) o.why = '서버 업데이트 뒤에 계산돼요.'; return o; }), cbError: cb.error || '',
      bw: ((bw || {})['회차별'] || []).map(function (r) { return bwOne(r, a); }), bwError: (bw || {}).error || '', bwOld: !bw // bwOld: 신주인수권을 모르는 예전 서버
    };
  }

  // 이 값에 들어 있지 않은 것. 화면과 PDF가 같은 글을 쓴다
  var LIMITS = [
    ['리픽싱', '주가가 내리면 전환가·행사가도 내려가는 조건이에요. 이 조건이 있으면 실제 가치는 더 높을 수 있어요.'],
    ['콜옵션(매도청구권)', '회사나 회사가 정한 사람이 CB를 되사 갈 수 있는 권리예요. 이 조건이 있으면 투자자 몫은 더 작을 수 있어요.'],
    ['조기상환청구권', '투자자가 만기 전에 돈을 돌려 달라고 할 수 있는 권리예요. 이 조건이 있으면 실제 가치는 더 높을 수 있어요.'],
    ['회사의 신용', '채권 할인율 하나로만 어림했어요. 돈을 못 갚을 위험이 크면 가치는 더 낮아져요.'],
    ['희석', '주식으로 바뀌면 주식 수가 늘어 한 주의 가치가 줄 수 있어요. 그 영향은 빠져 있어요.'],
    ['거래', '사고파는 사람이 적어 실제 거래 가격은 이 값과 많이 다를 수 있어요.']
  ];
  var SCOPE = '여기서 말하는 신주인수권은 신주인수권부사채(BW)에 붙은 권리(신주인수권증권)예요. 유상증자 때 주주가 받는 신주인수권증서는 계산하지 않아요.';

  // ---------- 화면 ----------
  function esc(s) { return String(s == null ? '' : s).replace(/[&<>"']/g, function (c) { return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]; }); }
  function fmt(v, d) { return v == null ? '–' : v.toLocaleString('ko-KR', { minimumFractionDigits: d || 0, maximumFractionDigits: d || 0 }); }
  function won(v) { return v == null ? '–' : v > 0 && v < 0.5 ? '1원 미만' : fmt(Math.round(v)) + '원'; }
  function eok(v) { return v == null ? '–' : v > 0 && v < 5e6 ? '0.1억 미만' : fmt(v / 1e8, v < 1e10 ? 1 : 0).replace(/\.0$/, '') + '억 원'; }
  function dot(t) { return t == null ? '–' : new Date(t).toISOString().slice(0, 10).replace(/-/g, '.'); }
  function long(y) { var m = Math.round(y * 12); return m < 1 ? Math.max(1, Math.round(y * 365)) + '일' : (m >= 12 ? Math.floor(m / 12) + '년 ' : '') + (m % 12 ? m % 12 + '개월' : ''); }
  function src(s) { return esc(s).replace(/(20\d\d)(\d\d)(\d\d)(?!\d)/g, '$1.$2.$3'); }
  function cell(k, v) { return '<div><dt>' + k + '</dt><dd class="num">' + v + '</dd></div>'; }
  function bar(a, b, la, lb) {
    var p = a + b > 0 ? a / (a + b) * 100 : 0;
    return '<div class="kv-bar" aria-hidden="true"><i style="width:' + p.toFixed(1) + '%"></i><i class="b" style="width:' + (100 - p).toFixed(1) + '%"></i></div>' +
      '<p class="kv-lg"><span><i></i>' + la + ' <b class="num">' + won(a) + '</b></span><span><i class="b"></i>' + lb + ' <b class="num">' + won(b) + '</b></span></p>';
  }
  function item(o) {
    var isCb = o.kind === 'cb', act = isCb ? '전환' : '행사', st = o.pay ? o.pay.tag : { now: '지금 ' + act + ' 가능', before: act + ' 기간 전', over: act + ' 기간 끝남' }[o.state];
    var h = '<li><div class="rv-cbh"><b>' + esc(o.no) + '회차 ' + (isCb ? '전환사채' : '신주인수권') + '</b>' + (st ? '<span class="vb">' + st + '</span>' : '') + '</div>';
    if (o.why) return h + '<p class="kv-why">' + esc(o.why) + '</p>' + (o.basis ? '<p class="ok">' + src(o.basis) + '</p>' : '') + '</li>';
    if (isCb) {
      h += '<div class="rv-big"><b class="num">' + won(o.value) + '</b><span>전환가 ' + won(o.strike) + '당 참고용 이론가' + (o.all != null ? '<br><small class="num">남은 ' + eok(o.left) + ' 전체로는 약 ' + eok(o.all) + '</small>' : '') + '</span></div>' +
        bar(o.bond, Math.max(0, o.opt), '채권', '주식으로 바꿀 권리') +
        '<dl>' + cell('전환가', won(o.strike)) + cell('지금 주식으로 바꾸면', o.state === 'over' ? '바꿀 수 없음' : won(o.parity)) + cell('만기에 받는 돈', won(o.redeem)) +
        cell('남은 전환 기간', o.state === 'over' ? '없음' : long(o.years)) + '</dl>';
      h += '<p class="ok">' + (o.state === 'over' ? '금액은 모두 이 CB를 ' + won(o.strike) + '어치 가졌을 때의 값이에요.' : '이 CB는 ' + won(o.strike) + '어치가 주식 1주로 바뀌어요. 금액은 모두 그 1주 몫이라 주가와 바로 견줄 수 있어요.') + '</p>';
      if (o.pay) h += '<p class="ok">' + payNote(o.pay) + '</p>';
      if (o.floor) h += '<p class="ok">지금 주식으로 바꾼 값이 모형 값보다 높아서, 바꾼 값을 그대로 적었어요.</p>';
      if (o.state === 'over') h += '<p class="ok">전환할 수 있는 기간이 ' + dot(o.to) + '에 끝나 채권 가치만 남았어요. 만기는 ' + dot(o.end) + '이에요.</p>';
      if (o.own > 0) h += '<p class="ok">남은 금액에는 회사가 사들여 갖고 있는 ' + eok(o.own) + '이 들어 있어요.</p>';
    } else {
      h += '<div class="rv-big"><b class="num">' + won(o.value) + '</b><span>1주를 살 권리의 참고용 이론가' + (o.all != null ? '<br><small class="num">남은 ' + fmt(o.shares) + '주 전체로는 약 ' + eok(o.all) + '</small>' : '') + '</span></div>' +
        bar(o.now, Math.max(0, o.time), '지금 행사하면 남는 돈', '남은 기간의 가치') +
        '<dl>' + cell('행사가', won(o.strike)) + cell('남은 행사 기간', o.state === 'over' ? '없음' : long(o.years)) + '</dl>' +
        (o.split ? '<p class="ok">' + (o.split === '분리' ? '사채와 따로 사고팔 수 있는 분리형이에요.' : '사채와 따로 팔 수 없는 비분리형이라, 권리만 떼어 낸 값이에요.') + '</p>' : '') +
        (o.pay ? '<p class="ok">' + payNote(o.pay) + '</p>' : '');
    }
    return h + '<p class="ok">' + (isCb ? '전환가' : '행사가') + ' 출처: ' + src(o.basis) + '</p></li>';
  }
  function list(d) {
    var h = '';
    if (d.cbError) h += '<p class="fd-none">전환사채: ' + esc(d.cbError) + '</p>';
    if (d.bwError) h += '<p class="fd-none">신주인수권: ' + esc(d.bwError) + '</p>';
    if (d.bwOld) h += '<p class="fd-none">신주인수권은 서버 업데이트 뒤에 보여요.</p>';
    return '<ul class="rv-cbs kv">' + d.cb.concat(d.bw).map(item).join('') + '</ul>' + h;
  }
  // 어떤 주가로 계산했는지 한 줄. 오늘 장중 시세면 시각만, 장이 닫혔으면 종가로 적는다
  function when(at, open, today) {
    var m = String(at || '').match(/^(\d{4}-(\d\d)-(\d\d))T(\d\d:\d\d)/);
    if (!m) return '';
    var d = +m[2] + '월 ' + +m[3] + '일';
    return open === false ? d + ' 종가' : (m[1] === (today || todayKST()) ? '' : d + ' ') + m[4] + ' 시세';
  }
  function atLine(a, own) {
    if (a.price == null) return own ? '직접 넣은 주가로 계산했어요.' : '';
    var w = when(a.at, a.open, a.today), p = fmt(a.price) + '원' + (w ? '(' + w + ')' : '');
    if (own) return '직접 넣은 주가로 계산했어요. ' + (a.open === false ? '마지막 주가는 ' : '현재 주가는 ') + p + '이에요.';
    if (a.fail) return '지금 주가를 받지 못해 ' + p + '으로 계산했어요. 잠시 뒤 다시 받아 볼게요.';
    return p + '으로 계산했어요.' + (a.open === true ? ' 장이 열려 있는 동안 30초마다 현재 주가로 바뀌어요.' : a.open === false ? ' 장이 열리면 현재 주가를 따라 바뀌어요.' : '');
  }
  var F = [['price', '주가', '원', 0], ['vol', '변동성', '%', 1], ['rf', '무위험 금리', '%', 3], ['credit', '채권 할인율', '%', 3]];

  // box에 그린다. a.price·a.vol이 늦게 오면 같은 box로 다시 부르면 되고, 이용자가 고친 칸은 건드리지 않는다
  function render(box, cap, a) {
    var d = calc(cap, a), st = box._kv;
    if (!d.cb.length && !d.bw.length) {
      box._kv = null;
      box.innerHTML = d.cbError || d.bwError || d.bwOld ? list(d) : '<p class="fd-none">계산할 전환사채나 신주인수권이 없어요.</p>';
      return;
    }
    if (!st) {
      st = box._kv = { own: {} };
      box.innerHTML = '<div class="kv-in">' + F.map(function (f) { return '<label><span>' + f[1] + '</span><input type="text" inputmode="decimal" autocomplete="off" data-k="' + f[0] + '" aria-label="' + f[1] + ' (' + f[2] + ')"><em>' + f[2] + '</em></label>'; }).join('') + '</div>' +
        '<p class="ok kv-at"></p><p class="ok kv-src"></p><button type="button" class="btn ghost kv-re" hidden>처음 값으로</button><div class="kv-out" aria-live="polite"></div>' +
        '<details class="ins-more kv-m"><summary>이 값에 들어 있지 않은 것</summary><ul class="kv-lim">' + LIMITS.map(function (x) { return '<li><b>' + x[0] + '</b> ' + x[1] + '</li>'; }).join('') + '</ul></details>' +
        '<details class="ins-more kv-m"><summary>어떻게 계산했나요</summary><ul class="kv-lim">' +
        '<li><b>신주인수권</b> 주가, 행사가, 남은 기간, 변동성, 무위험 금리를 블랙숄즈 식에 넣었어요. 배당은 없다고 봤어요.</li>' +
        '<li><b>전환사채</b> 남은 이자와 만기에 받는 돈을 채권 할인율로 지금 값으로 바꾸고, 주식으로 바꿀 권리의 블랙숄즈 값을 더했어요.</li>' +
        '<li><b>금액의 기준</b> 전환사채는 전환가만큼, 그러니까 주식 1주로 바뀌는 몫의 값이에요. 신주인수권은 1주를 살 권리의 값이에요. 전환가가 바뀌면 이 기준도 바뀌어요.</li>' +
        '<li><b>전환의 행사가</b> 주식으로 바꾸면 만기에 받을 돈을 포기하니, 전환가에 만기상환율을 곱한 값을 썼어요. 만기상환율은 만기이자를 3개월 복리로 쌓아 계산했어요.</li>' +
        '<li><b>범위</b> ' + SCOPE + '</li></ul></details>' +
        '<p class="ok">모형으로 계산한 참고용 값이에요. 적정 가격이나 사고팔라는 뜻이 아니에요.</p>';
      box.addEventListener('input', function (e) { var k = e.target.dataset && e.target.dataset.k; if (k) { st.own[k] = 1; draw(); } });
      box.querySelector('.kv-re').onclick = function () { st.own = {}; fill(); draw(); };
    }
    st.cap = cap; st.a = { price: d.assume.price, at: a.at, open: a.open, fail: a.fail, today: a.today }; st.halt = a.halt || 0; st.def = { price: d.assume.price, vol: d.assume.vol || null, rf: d.assume.rf, credit: d.assume.credit };
    function inp(k) { return box.querySelector('input[data-k="' + k + '"]'); }
    function fill() {
      F.forEach(function (f) {
        var k = f[0], v = st.def[k];
        if (st.own[k]) return;
        if (k === 'price') { if (st.sig && document.activeElement === inp(k)) return; st.used = st.a; } // 고치려고 누른 칸은 다음 차례까지 건드리지 않는다
        inp(k).value = v == null ? '' : fmt(v, f[3]);
      });
    }
    function draw() {
      var x = {}; F.forEach(function (f) { var v = n(inp(f[0]).value); x[f[0]] = v == null ? NaN : v; });
      var sig = JSON.stringify(x);
      if (st.sig !== sig || st.drawn !== st.cap) { box.querySelector('.kv-out').innerHTML = list(calc(st.cap, x)); st.sig = sig; st.drawn = st.cap; } // 값이 그대로면 다시 그리지 않는다
      box.querySelector('.kv-at').textContent = st.own.price ? atLine(st.a, true) : atLine(st.used, false);
      box.querySelector('.kv-re').hidden = !Object.keys(st.own).length;
      box.querySelector('.kv-src').textContent = '네 칸을 바꾸면 바로 다시 계산돼요. 주가 말고 나머지 칸에는 최근 1년 주가 변동성, 국고채 3년 금리와 회사채 BBB- 3년 금리(' + RATE.day + ')를 넣어 두었어요. 변동성이 클수록 권리 값이 커져요. 금리 출처: ' + RATE_SRC + '.' + (rateNote() ? ' ' + rateNote() : '') + (st.halt ? ' 최근 1년에 거래가 없던 날이 ' + st.halt + '일 있어, 주가와 변동성이 실제와 다를 수 있어요.' : '');
    }
    fill(); draw();
  }

  var api = { RATE: RATE, RATE_SRC: RATE_SRC, rate: rate, rateNote: rateNote, LIMITS: LIMITS, SCOPE: SCOPE, cdf: cdf, call: call, redemption: redemption, bond: bond, day: day, pay: pay, payNote: payNote, dilution: dilution, when: when, atLine: atLine, calc: calc, render: render };
  if (typeof module !== 'undefined' && module.exports) module.exports = api; else root.KSValue = api;
})(typeof window !== 'undefined' ? window : this);
