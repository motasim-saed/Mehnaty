/**
 * sw.js — Service Worker لمنصة مِهنَتي
 * يعالج Web Push حتى مع إغلاق المتصفح تماماً
 */

var CACHE_NAME = 'mehnaty-sw-v1';

// ── تثبيت الـ Service Worker ──────────────────────────────────────────────
self.addEventListener('install', function (event) {
  self.skipWaiting(); // تفعيل فوري بدون انتظار
});

// ── تفعيل الـ Service Worker ──────────────────────────────────────────────
self.addEventListener('activate', function (event) {
  event.waitUntil(clients.claim()); // السيطرة الفورية على جميع الصفحات
});

// ── استقبال الـ Push من الخادم ────────────────────────────────────────────
self.addEventListener('push', function (event) {
  var data = {
    title: 'مِهنَتي',
    body: 'لديك إشعار جديد',
    url: '/',
    icon: '/static/images/mehnaty.jpg',
    badge: '/static/images/mehnaty.jpg',
  };

  if (event.data) {
    try {
      var parsed = event.data.json();
      data.title = parsed.title || data.title;
      data.body  = parsed.body  || data.body;
      data.url   = parsed.url   || data.url;
      data.icon  = parsed.icon  || data.icon;
      data.badge = parsed.badge || data.badge;
    } catch (e) {
      // إذا لم يكن JSON — استخدم النص كـ body
      data.body = event.data.text() || data.body;
    }
  }

  var options = {
    body:    data.body,
    icon:    data.icon,
    badge:   data.badge,
    dir:     'rtl',
    lang:    'ar',
    vibrate: [200, 100, 200],
    data:    { url: data.url },
    actions: [
      { action: 'open', title: 'فتح' },
      { action: 'close', title: 'تجاهل' }
    ]
  };

  event.waitUntil(
    self.registration.showNotification(data.title, options)
  );
});

// ── النقر على الإشعار ─────────────────────────────────────────────────────
self.addEventListener('notificationclick', function (event) {
  event.notification.close();

  if (event.action === 'close') return;

  var targetUrl = (event.notification.data && event.notification.data.url)
    ? event.notification.data.url
    : '/';

  event.waitUntil(
    clients.matchAll({ type: 'window', includeUncontrolled: true })
      .then(function (clientList) {
        // إذا كان التطبيق مفتوحاً — ركّز عليه وانتقل للصفحة
        for (var i = 0; i < clientList.length; i++) {
          var c = clientList[i];
          if ('focus' in c) {
            c.focus();
            if ('navigate' in c) c.navigate(targetUrl);
            return;
          }
        }
        // إذا لم يكن مفتوحاً — افتح تبويباً جديداً
        if (clients.openWindow) {
          return clients.openWindow(targetUrl);
        }
      })
  );
});

// ── إغلاق الإشعار ─────────────────────────────────────────────────────────
self.addEventListener('notificationclose', function (event) {
  // يمكن هنا إرسال تحليلات أو تتبع إغلاق الإشعار مستقبلاً
});
