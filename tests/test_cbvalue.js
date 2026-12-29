// CB·신주인수권 이론가 계산 검증. 실행: node tests/test_cbvalue.js
const assert = require('assert');
const V = require('../site/cbvalue.js');
const near = (a, b, e, m) => assert(Math.abs(a - b) <= e, `${m}: ${a} ≠ ${b}`);
const put = (s, k, t, v, r) => V.call(s, k, t, v, r) - s + k * Math.exp(-r * t);

// 1. 교과서 답 (Hull, Options Futures and Other Derivatives 예제·연습문제, MathWorks 도움말)
near(V.call(42, 40, 0.5, 0.2, 0.1), 4.76, 0.005, 'Hull 콜');
near(put(42, 40, 0.5, 0.2, 0.1), 0.81, 0.005, 'Hull 풋');
near(V.call(52, 50, 0.25, 0.3, 0.12), 5.06, 0.005, 'Hull 연습 콜');
near(put(50, 50, 0.25, 0.3, 0.1), 2.37, 0.007, 'Hull 연습 풋'); // 책은 표에서 찾은 값이라 끝자리가 조금 다름
near(put(69, 70, 0.5, 0.35, 0.05), 6.40, 0.005, 'Hull 연습 풋 2');
near(V.call(30, 29, 4 / 12, 0.25, 0.05), 2.52, 0.007, 'Hull 연습 콜 2');
near(V.call(100, 95, 0.25, 0.5, 0.01), 12.527923392521454, 1e-9, 'MathWorks');
// 2. 양 끝: 기간 끝, 변동성 0, 주가가 아주 높거나 낮을 때, 변동성이 크면 값도 크다
assert.strictEqual(V.call(100, 90, 0, 0.5, 0.03), 0);
near(V.call(100, 90, 1, 0, 0.03), 100 - 90 * Math.exp(-0.03), 1e-12, '변동성 0');
near(V.call(1e6, 1, 1, 0.5, 0.03), 1e6 - Math.exp(-0.03), 1e-6, '깊은 내가격');
assert(V.call(1, 1e6, 1, 0.5, 0.03) < 1e-9);
for (let v = 0.1, p = -1; v < 3; v += 0.1) { const c = V.call(100, 120, 1, v, 0.03); assert(c > p && c < 100); p = c; }
near(V.cdf(1.959963984540054), 0.975, 1e-12, '정규분포'); near(V.cdf(-7.5), 3.190891672910896e-14, 1e-19, '정규분포 꼬리');
// 3. 만기상환율: 디모아 6회차 공시 원문(표면 4%, 만기 7%, 3년)의 109.9188%와 조기상환율 표
const D = V.day;
near(V.redemption(4, 7, D('2025-02-07'), D('2028-02-07')) * 100, 109.9188, 0.0001, '만기상환율');
[['2026-02-07', 103.0797], ['2026-11-07', 105.5338], ['2027-11-07', 109.0111]].forEach(x => near(V.redemption(4, 7, D('2025-02-07'), D(x[0])) * 100, x[1], 0.0001, '조기상환율 ' + x[0]));
assert.strictEqual(V.redemption(0, 0, null, D('2028-01-01')), 1);
assert.strictEqual(V.redemption(4, 7, null, D('2028-01-01')), null);
// 4. 채권: 이자 없이 1년 뒤 원금, 할인율 10%
near(V.bond(0, 1, D('2026-01-01'), D('2027-01-01'), 10), 1 / 1.1, 1e-12, '할인채');
near(V.bond(8, 1, D('2026-01-01'), D('2027-01-01'), 0), 1.08, 1e-12, '이자 네 번');
// 5. 회차 계산
const row = (o) => Object.assign({ '회차': 6, '미전환 잔액(원)': 46e8, '현재 전환가(원)': 2379, '전환청구기간': '2026-02-07 ~ 2028-01-07', '만기': '2028-02-07', '납입일': '2025-02-07', '표면/만기 이자율(%)': '4 / 7' }, o);
const A = { price: 2755, vol: 53.6, rf: 3.46, credit: 10.05, today: '2026-12-27' };
const one = (o, a) => V.calc({ cb: { '회차별': [row(o)] }, bw: {} }, Object.assign({}, A, a)).cb[0];
let r = one({});
near(r.value, r.bond + r.opt, 1e-9, '합'); assert(r.state === 'now' && r.value > r.parity);
near(r.all, 46e8 * r.value / 2379, 1, '전체');
// 금액은 전환가만큼(주식 1주 몫) 기준: 바꾼 값은 주가 그대로, 만기에 받는 돈은 전환가 × 만기상환율
assert.strictEqual(r.parity, 2755); near(r.redeem, 2379 * 1.099188, 0.01, '만기에 받는 돈'); assert(r.value > 3140 && r.value < 3160);
near(one({ '현재 전환가(원)': 4758 }, { price: 5510 }).value, r.value * 2, 1e-6, '전환가와 주가가 두 배면 값도 두 배');
assert.strictEqual(one({ '전환청구기간': '2025-01-03 ~ 2026-12-03' }).opt, 0); // 전환 기간이 끝나면 채권만
r = one({}, { price: 100000 }); assert(r.floor && r.value === r.parity); // 지금 바꾼 값보다 낮지 않다
assert(one({ '전환청구기간': '2027-09-21 ~ 2028-01-07' }, { price: 100000 }).floor === false);
assert(/전환가/.test(one({ '현재 전환가(원)': null }).why));
assert(/납입일/.test(one({ '납입일': null }).why));
assert(/서버 업데이트/.test(V.calc({ cb: { '회차별': [row({ '납입일': undefined })] } }, A).cb[0].why)); // 예전 서버
assert(/이자율/.test(one({ '표면/만기 이자율(%)': 'None / None' }).why));
assert(/주가/.test(one({}, { price: null }).why));
assert(/구하지 못/.test(one({}, { vol: 0 }).why) && /구하지 못/.test(one({}, { vol: null }).why));
assert(/금리/.test(one({}, { rf: NaN }).why) && /변동성/.test(one({}, { vol: 900 }).why));
const bw = (o) => V.calc({ cb: {}, bw: { '회차별': [Object.assign({ '회차': 41, '현재 행사가(원)': 9140, '미행사 잔액(원)': 29088962000, '행사 가능 주식 수': 3182599, '행사 기간': '2025-12-10 ~ 2028-10-10', '기준': '20260612 행사가액 조정 공시' }, o)] } }, A).bw[0];
near(bw({}).value, V.call(2755, 9140, (D('2028-10-10') - D('2026-12-27')) / 864e5 / 365, 0.536, Math.log(1.0346)), 1e-9, 'BW');
assert(/읽지 못해/.test(bw({ '현재 행사가(원)': null, '기준': '20261223 공시를 읽지 못해 지금 값을 알 수 없음' }).why));
// 어떤 주가로 계산했는지 알려 주는 한 줄
const L = o => Object.assign({ price: 2760, at: '2026-12-28T14:32:05+09:00', open: true, today: '2026-12-28' }, o);
assert.strictEqual(V.atLine(L(), false), '2,760원(14:32 시세)으로 계산했어요. 장이 열려 있는 동안 30초마다 현재 주가로 바뀌어요.');
assert.strictEqual(V.atLine(L({ price: 2755, at: '2026-12-24T20:20:25+09:00', open: false }), false), '2,755원(12월 24일 종가)으로 계산했어요. 장이 열리면 현재 주가를 따라 바뀌어요.');
assert.strictEqual(V.atLine(L({ at: '2026-12-24T15:10:00+09:00', open: undefined }), false), '2,760원(12월 24일 15:10 시세)으로 계산했어요.');
assert.strictEqual(V.atLine(L({ fail: true }), false), '지금 주가를 받지 못해 2,760원(14:32 시세)으로 계산했어요. 잠시 뒤 다시 받아 볼게요.');
assert.strictEqual(V.atLine(L(), true), '직접 넣은 주가로 계산했어요. 현재 주가는 2,760원(14:32 시세)이에요.');
assert.strictEqual(V.atLine({ price: null }, false), '');
// 화면에 넣어 준 금리: 쓸 수 있는 값이면 그대로, 이상하면 파일에 적힌 값. 오래되면 알린다
assert.deepStrictEqual(V.rate({ day: '2026-12-28', rf: 3.5, credit: 10 }), { rf: 3.5, credit: 10, day: '2026.12.28' });
[undefined, null, {}, { day: '2026-12-28', rf: '3.5', credit: 10 }, { day: '2026-12-28', rf: 10, credit: 3.5 }, { day: '', rf: 3.5, credit: 10 }].forEach(x => assert.strictEqual(V.rate(x), null));
const from = day => { const src = require('fs').readFileSync(require.resolve('../site/cbvalue.js'), 'utf8'), w = { KSRATE: { day, rf: 3.2, credit: 9.5 } }; new Function('window', 'module', src)(w, undefined); return w.KSValue; };
const K = from('2026-12-28');
assert.strictEqual(K.RATE.rf, 3.2);
let q = K.calc({ cb: { '회차별': [row({})] }, bw: {} }, { price: 2755, vol: 53.6, today: '2026-12-28' });
assert(q.assume.rf === 3.2 && q.assume.credit === 9.5); // 안 넣으면 화면에 넣어 준 금리
assert.strictEqual(K.calc({}, { price: 1, vol: 1, rf: 5, credit: 12 }).assume.credit, 12); // 직접 넣은 값이 먼저
assert.strictEqual(K.rateNote('2027-01-07'), ''); assert(/2026\.12\.28 금리를 쓰고/.test(K.rateNote('2027-01-08')));
// 납입 전 회차: 아이오케이이엔엠의 2026-12-29 실제 숫자. 23회차는 희석에 넣지 않는다. company_server.py의 pay_wait와 같은 규칙
const FIRST = '발행 결정 공시(이후 잔액 공시를 찾지 못함)', PR = (no, sh, pay, src) => ({ '회차': no, '전환 가능 주식 수': sh, '납입일': pay, '잔액 기준': src || '20260807 전환가액 조정 공시' });
const CAP = { dilution: { '현재 발행주식': 6177188, '유증 예정 신주': 0, '합계(완전 희석)': 16604685 }, cb: { '회차별': [PR(21, 3361064, '2025-02-07'), PR(22, 1830831, '2024-07-10'), PR(23, 5235602, '2027-01-14', FIRST)] } };
let x = V.dilution(CAP, '2026-12-29');
near(x.pct, 84.05, 0.005, '납입 전을 뺀 희석'); assert(x.total === 11369083 && x.count === 2 && x.wait.join() === '23' && /23회차/.test(x.note));
[['2026-12-29', 'due'], ['2027-01-14', 'due'], ['2027-01-15', 'late'], ['2027-01-21', 'late'], ['2027-01-22', undefined]].forEach(d => assert.strictEqual((V.pay(CAP.cb['회차별'][2], d[0]) || {}).k, d[1], d[0]));
assert.strictEqual(V.pay(PR(23, 1, '2027-01-14'), '2027-01-16'), null); // 전환가 조정 공시가 나왔으면 바로 센다
assert.strictEqual(V.pay(CAP.cb['회차별'][2], '2026-12-29').tag, '납입예정 2027.01.14');
near(V.dilution(CAP, '2027-01-22').pct, 168.8, 0.05, '납입된 뒤'); assert.strictEqual(V.dilution(CAP, '2027-01-22').note, '');
assert.strictEqual(V.dilution({ dilution: { error: 'x' } }), null); assert.strictEqual(V.dilution({ dilution: CAP.dilution, cb: { error: 'x' } }).total, 16604685);
assert.strictEqual(V.dilution({ dilution: { '현재 발행주식': 100, '합계(완전 희석)': 100 }, cb: { info: '없음' } }).pct, 0);
assert.strictEqual(one({ '납입일': '2027-01-14' }).pay.k, 'due');
console.log('모두 맞음');
