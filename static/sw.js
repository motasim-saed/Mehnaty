/**
 * sw.js — Service Worker لمنصة مِهنَتي
 * يعالج Web Push حتى مع إغلاق المتصفح تماماً.
 * النسخة الفعلية المُسجّلة هي التي يخرجها accounts.views.service_worker على /sw.js،
 * وهذه النسخة متطابقة معها كمرجع احتياطي.
 */

self.addEventListener('install', function (event) {
  self.skipWaiting();
});

self.addEventListener('activate', function (event) {
  event.waitUntil(self.clients.claim());
});

function readPushPayload(event) {
  var data = {
    title: 'مِهنَتي',
    body: 'لديك إشعار جديد في منصة مِهنَتي',
    url: '/accounts/notifications/',
    icon: '/static/images/mehnaty.jpg',
    badge: '/static/images/mehnaty.jpg',
    tag: ''
  };
  if (!event.data) return data;

  var parsed = null;
  try {
    parsed = event.data.json();
  } catch (e) {
    parsed = null;
  }

  if (parsed && typeof parsed === 'object') {
    data.title = parsed.title || data.title;
    data.body = parsed.body || parsed.message || data.body;
    data.url = parsed.url || data.url;
    data.icon = parsed.icon || data.icon;
    data.badge = parsed.badge || data.badge;
    data.tag = parsed.tag || '';
  } else {
    try {
      data.body = event.data.text() || data.body;
    } catch (e) {}
  }
  return data;
}

self.addEventListener('push', function (event) {
  var data = readPushPayload(event);
  var options = {
    body: data.body,
    icon: data.icon,
    badge: data.badge,
    dir: 'rtl',
    lang: 'ar',
    vibrate: [200, 100, 200],
    data: { url: data.url },
    tag: data.tag || 'mehnaty-notification',
    renotify: true,
    actions: [
      { action: 'open', title: 'فتح' },
      { action: 'close', title: 'تجاهل' }
    ]
  };
  event.waitUntil(self.registration.showNotification(data.title, options));
});

self.addEventListener('notificationclick', function (event) {
  event.notification.close();
  if (event.action === 'close') return;

  var notificationData = event.notification.data || {};
  var targetUrl = notificationData.url || '/accounts/notifications/';

  event.waitUntil(
    self.clients.matchAll({ type: 'window', includeUncontrolled: true }).then(function (clientList) {
      for (var i = 0; i < clientList.length; i++) {
        var client = clientList[i];
        if ('focus' in client) {
          client.focus();
          if ('navigate' in client) return client.navigate(targetUrl);
          return;
        }
      }
      if (self.clients.openWindow) {
        return self.clients.openWindow(targetUrl);
      }
    })
  );
});
