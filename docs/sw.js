// 저평가 주식찾기 알림 받기. 화면 저장(캐시)은 하지 않는다: 예전 화면이 남는 문제를 만들지 않으려고
self.addEventListener('install', function () { self.skipWaiting(); });
self.addEventListener('activate', function (e) { e.waitUntil(self.clients.claim()); });
self.addEventListener('push', function (e) {
  var d = {};
  try { d = e.data.json(); } catch (x) { /* 내용이 없어도 알림은 띄운다 */ }
  e.waitUntil(self.registration.showNotification(d.title || '저평가 주식찾기', {
    body: d.body || '관심 종목에 새 소식이 있어요.', icon: 'icon-192.png', badge: 'icon-192.png',
    tag: d.tag || undefined, data: { url: d.url || 'member.html' }
  }));
});
self.addEventListener('notificationclick', function (e) {
  e.notification.close();
  var base = self.registration.scope, url = new URL((e.notification.data || {}).url || 'member.html', base);
  if (url.href.indexOf(base) !== 0) url = new URL('member.html', base); // 우리 사이트 화면만 연다
  e.waitUntil(self.clients.matchAll({ type: 'window', includeUncontrolled: true }).then(function (list) {
    for (var i = 0; i < list.length; i++) {
      if (list[i].url.indexOf(base) === 0 && 'focus' in list[i]) {
        return list[i].focus().then(function (c) { return c && c.navigate ? c.navigate(url.href) : null; })
          .catch(function () { return self.clients.openWindow(url.href); });
      }
    }
    return self.clients.openWindow(url.href);
  }));
});
