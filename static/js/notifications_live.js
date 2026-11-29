/**
 * notifications_live.js — محرك الإشعارات الفورية والداخلية لمنصة مِهنَتي
 * - طلب إذن إشعارات المتصفح (Web Push) عند الدخول.
 * - اشتراك VAPID حقيقي يوصل الإشعار خارج المتصفح طالما يوجد اتصال بالإنترنت.
 * - إشعارات داخلية منبثقة (In-App Toasts) فور وصول أي إشعار أثناء التصفح.
 * - تحديث عداد الإشعارات في الهيدر والفوتر لحظياً.
 */
(function () {
  'use strict';

  var POLL_INTERVAL_MS = 5000;
  var lastSeenId = parseInt(localStorage.getItem('mehnaty_last_notif_id') || '0', 10);
  var fetching = false;

  var promptModal = document.getElementById('pushNotificationPromptModal');
  var btnAllow = document.getElementById('btnEnablePushNotifications');
  var btnLater = document.getElementById('btnDismissPushNotifications');
  var toastContainer = document.getElementById('mehnatyInAppToastContainer');

  // ── VAPID: تحويل المفتاح العام من Base64Url إلى Uint8Array ──────────────
  function urlBase64ToUint8Array(base64String) {
    if (!base64String) return null;
    var padding = '='.repeat((4 - base64String.length % 4) % 4);
    var base64 = (base64String + padding).replace(/-/g, '+').replace(/_/g, '/');
    try {
      var rawData = window.atob(base64);
      var outputArray = new Uint8Array(rawData.length);
      for (var i = 0; i < rawData.length; ++i) {
        outputArray[i] = rawData.charCodeAt(i);
      }
      return outputArray;
    } catch (e) {
      console.debug('[Push] خطأ في تحويل VAPID key:', e);
      return null;
    }
  }

  function escapeHtml(value) {
    return String(value == null ? '' : value)
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;')
      .replace(/'/g, '&#039;');
  }

  // ── 1. نغمة تنبيه صوتية ناعمة عبر Web Audio API ─────────────────────────
  function playNotificationChime() {
    try {
      var AudioContext = window.AudioContext || window.webkitAudioContext;
      if (!AudioContext) return;
      var ctx = new AudioContext();

      var osc = ctx.createOscillator();
      var gain = ctx.createGain();

      osc.type = 'sine';
      osc.frequency.setValueAtTime(784, ctx.currentTime);
      osc.frequency.exponentialRampToValueAtTime(1046.5, ctx.currentTime + 0.12);

      gain.gain.setValueAtTime(0.12, ctx.currentTime);
      gain.gain.exponentialRampToValueAtTime(0.001, ctx.currentTime + 0.35);

      osc.connect(gain);
      gain.connect(ctx.destination);

      osc.start();
      osc.stop(ctx.currentTime + 0.36);
    } catch (e) {
      // الصوت قد يكون مقيداً بسياسة المتصفح — لا بأس.
    }
  }

  // ── 2. نافذة طلب إذن الإشعارات الفورية ──────────────────────────────────
  function checkPushPermissionPrompt() {
    if (!('Notification' in window)) return;

    var declined = sessionStorage.getItem('mehnaty_push_declined') === 'true';
    if (Notification.permission === 'default' && !declined) {
      setTimeout(function () {
        if (promptModal) {
          promptModal.style.display = 'block';
          promptModal.setAttribute('aria-hidden', 'false');
        }
      }, 1200);
    } else if (Notification.permission === 'granted') {
      registerServiceWorkerAndSubscribe();
    }
  }

  // ── 3. تسجيل الـ Service Worker والاشتراك في الـ Push (VAPID) ────────────
  function registerServiceWorkerAndSubscribe() {
    if (!('serviceWorker' in navigator) || !('PushManager' in window)) return;

    var vapidPublicKey = document.body
      ? document.body.dataset.vapidPublicKey || ''
      : '';
    var applicationServerKey = urlBase64ToUint8Array(vapidPublicKey);

    if (!applicationServerKey) {
      console.debug('[Push] VAPID public key غير متوفر — تم تخطي الاشتراك.');
      return;
    }

    navigator.serviceWorker.register('/sw.js', { scope: '/' })
      .then(function (registration) {
        return registration.pushManager.getSubscription().then(function (subscription) {
          if (subscription) {
            sendSubscriptionToServer(subscription);
            return subscription;
          }
          return registration.pushManager.subscribe({
            userVisibleOnly: true,
            applicationServerKey: applicationServerKey
          }).then(function (newSub) {
            sendSubscriptionToServer(newSub);
            return newSub;
          });
        });
      })
      .catch(function (err) {
        console.debug('[Push] تعذر تفعيل اشتراك المتصفح:', err);
      });
  }

  function sendSubscriptionToServer(subscription) {
    if (!subscription) return;
    try {
      var raw = subscription.toJSON();
      if (!raw.keys || !raw.keys.p256dh || !raw.keys.auth) return;

      var csrfToken = (document.querySelector('[name=csrfmiddlewaretoken]') || {}).value;
      if (!csrfToken) {
        var match = document.cookie.match(/csrftoken=([^;]+)/);
        if (match) csrfToken = match[1];
      }

      fetch('/accounts/api/push/subscribe/', {
        method: 'POST',
        credentials: 'same-origin',
        headers: {
          'Content-Type': 'application/json',
          'X-CSRFToken': csrfToken || ''
        },
        body: JSON.stringify(raw)
      }).catch(function () {});
    } catch (e) {}
  }

  // ── 4. أزرار نافذة الإذن ────────────────────────────────────────────────
  if (btnAllow) {
    btnAllow.addEventListener('click', function () {
      if (!('Notification' in window)) {
        if (promptModal) promptModal.style.display = 'none';
        return;
      }
      Notification.requestPermission().then(function (permission) {
        if (promptModal) promptModal.style.display = 'none';
        if (permission === 'granted') {
          registerServiceWorkerAndSubscribe();
          showInAppToast({
            title: '✅ تم تفعيل الإشعارات الفورية',
            message: 'ستصلك التنبيهات فوراً حتى عند إغلاق المتصفح، طالما الجهاز متصل بالإنترنت.',
            type: 'success',
            source: 'admin',
            link: ''
          });
        } else {
          sessionStorage.setItem('mehnaty_push_declined', 'true');
        }
      });
    });
  }

  if (btnLater) {
    btnLater.addEventListener('click', function () {
      if (promptModal) promptModal.style.display = 'none';
      sessionStorage.setItem('mehnaty_push_declined', 'true');
    });
  }

  // ── 5. إشعار داخلي منبثق فور وصول الإشعار ───────────────────────────────
  function showInAppToast(notif) {
    if (!toastContainer) return;

    var iconHtml = '<i class="fa-solid fa-circle-info"></i>';
    var iconClass = 'job';

    if (notif.source === 'application') {
      iconHtml = '<i class="fa-solid fa-circle-check"></i>';
      iconClass = 'application';
    } else if (notif.source === 'seek') {
      iconHtml = '<i class="fa-solid fa-crosshairs"></i>';
      iconClass = 'seek';
    } else if (notif.source === 'admin') {
      iconHtml = '<i class="fa-solid fa-shield-halved"></i>';
      iconClass = 'admin';
    } else {
      iconHtml = '<i class="fa-solid fa-briefcase"></i>';
      iconClass = 'job';
    }

    var toast = document.createElement('div');
    toast.className = 'in-app-toast-card';
    toast.innerHTML =
      '<div class="in-app-toast-icon ' + iconClass + '">' + iconHtml + '</div>' +
      '<div class="in-app-toast-body">' +
        '<div style="display:flex; justify-content:space-between; align-items:flex-start;">' +
          '<h4 class="in-app-toast-title">' + escapeHtml(notif.title || 'إشعار جديد') + '</h4>' +
          '<button type="button" class="in-app-toast-close" aria-label="إغلاق">&times;</button>' +
        '</div>' +
        '<p class="in-app-toast-message">' + escapeHtml(notif.message || '') + '</p>' +
        (notif.link ? '<a href="' + escapeHtml(notif.link) + '" class="in-app-toast-btn">عرض التفاصيل ←</a>' : '') +
      '</div>';

    var closeBtn = toast.querySelector('.in-app-toast-close');
    if (closeBtn) {
      closeBtn.addEventListener('click', function () {
        dismissToast(toast);
      });
    }

    toastContainer.appendChild(toast);
    playNotificationChime();
    setTimeout(function () {
      dismissToast(toast);
    }, 7000);
  }

  function dismissToast(toastEl) {
    if (!toastEl || !toastEl.parentNode) return;
    toastEl.style.opacity = '0';
    toastEl.style.transform = 'translateY(-20px)';
    setTimeout(function () {
      if (toastEl.parentNode) toastEl.parentNode.removeChild(toastEl);
    }, 320);
  }

  // ── 6. تحديث عدادات الإشعارات في الهيدر والفوتر ─────────────────────────
  function updateBadgeCounters(count) {
    var badges = document.querySelectorAll('.notification-badge-count, .bottom-nav-badge');
    badges.forEach(function (b) {
      if (count > 0) {
        b.textContent = count;
        b.style.display = 'inline-block';
      } else {
        b.textContent = '0';
        b.style.display = 'none';
      }
    });
  }

  function showSystemNotification(notif) {
    if (!window.Notification || Notification.permission !== 'granted') return;
    try {
      new Notification(notif.title || 'إشعار جديد', {
        body: notif.message || '',
        icon: '/static/images/mehnaty.jpg',
        badge: '/static/images/mehnaty.jpg',
        dir: 'rtl',
        lang: 'ar',
        tag: 'mehnaty-' + notif.id,
        data: { url: notif.link || '/accounts/notifications/' }
      });
    } catch (e) {}
  }

  // ── 7. الاستعلام اللحظي عن الإشعارات الجديدة ────────────────────────────
  function pollLiveNotifications() {
    if (fetching) return;
    fetching = true;

    fetch('/accounts/api/notifications/live/?since_id=' + lastSeenId, {
      credentials: 'same-origin',
      headers: { 'Accept': 'application/json', 'X-Requested-With': 'XMLHttpRequest' }
    })
      .then(function (res) {
        if (!res.ok) throw new Error('Network error');
        return res.json();
      })
      .then(function (data) {
        if (!data.ok) return;

        updateBadgeCounters(data.unread_count || 0);

        if (!data.new_notifications || !data.new_notifications.length) return;

        var newestId = lastSeenId;
        data.new_notifications.forEach(function (n) {
          if (n.id > lastSeenId) {
            // الإشعار يظهر فوراً داخل المنصة، والـ Service Worker يعرضه خارج المتصفح.
            // إن كان التبويب في الخلفية والاشتراك غير فعّال نعرضه كاحتياطي.
            showInAppToast(n);
            if (document.hidden) showSystemNotification(n);
            if (n.id > newestId) newestId = n.id;
          }
        });
        if (newestId > lastSeenId) {
          lastSeenId = newestId;
          localStorage.setItem('mehnaty_last_notif_id', String(lastSeenId));
        }
      })
      .catch(function () {})
      .finally(function () {
        fetching = false;
      });
  }

  function start() {
    checkPushPermissionPrompt();
    pollLiveNotifications();
    setInterval(pollLiveNotifications, POLL_INTERVAL_MS);

    document.addEventListener('visibilitychange', function () {
      if (document.visibilityState === 'visible') pollLiveNotifications();
    });
    window.addEventListener('focus', pollLiveNotifications);
    document.body && document.body.addEventListener('htmx:afterSwap', pollLiveNotifications);
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', start);
  } else {
    start();
  }
})();
