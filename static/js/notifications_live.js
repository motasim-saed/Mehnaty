/**
 * notifications_live.js — محرك الإشعارات الفورية والداخلية لمنصة مِهنَتي
 * - طلب إذن إشعارات المتصفح (Web Push) عند الدخول
 * - إشعار المستخدم حتى لو كان المتصفح مغلقاً أو في الخلفية (VAPID)
 * - إشعارات داخلية منبثقة (In-App Toasts) مع نغمة تنبيه لطيفة أثناء التصفح
 * - تحديث عداد الإشعارات لحظياً في الهيدر والشريط السفلي
 */
(function () {
  'use strict';

  var lastSeenId = parseInt(localStorage.getItem('mehnaty_last_notif_id') || '0', 10);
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

  // ── 1. تشغيل نغمة تنبيه صوتية ناعمة عبر Web Audio API ─────────────────
  function playNotificationChime() {
    try {
      var AudioContext = window.AudioContext || window.webkitAudioContext;
      if (!AudioContext) return;
      var ctx = new AudioContext();

      var osc = ctx.createOscillator();
      var gain = ctx.createGain();

      osc.type = 'sine';
      osc.frequency.setValueAtTime(784, ctx.currentTime); // نوتة G5
      osc.frequency.exponentialRampToValueAtTime(1046.5, ctx.currentTime + 0.12); // نوتة C6

      gain.gain.setValueAtTime(0.12, ctx.currentTime);
      gain.gain.exponentialRampToValueAtTime(0.001, ctx.currentTime + 0.35);

      osc.connect(gain);
      gain.connect(ctx.destination);

      osc.start();
      osc.stop(ctx.currentTime + 0.36);
    } catch (e) {
      // التجاهل في حال كان الصوت مقيداً من سياسة المتصفح
    }
  }

  // ── 2. فحص وعرض نافذة طلب إذن الإشعارات الفورية ──────────────────────
  function checkPushPermissionPrompt() {
    if (!('Notification' in window)) return;

    var declined = sessionStorage.getItem('mehnaty_push_declined') === 'true';
    if (Notification.permission === 'default' && !declined) {
      // إظهار النافذة بعد ثانية واحدة من تحميل الصفحة ليراها المستخدم بهدوء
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

  // ── 3. تسجيل الـ Service Worker والاشتراك في الـ Push (مع VAPID) ────────
  function registerServiceWorkerAndSubscribe() {
    if (!('serviceWorker' in navigator) || !('PushManager' in window)) return;

    // جلب المفتاح العام من الـ body tag (يُمرر من Django context)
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
        return registration.pushManager.getSubscription()
          .then(function (subscription) {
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
      var csrfToken = (document.querySelector('[name=csrfmiddlewaretoken]') || {}).value;
      if (!csrfToken) {
        var match = document.cookie.match(/csrftoken=([^;]+)/);
        if (match) csrfToken = match[1];
      }

      fetch('/accounts/api/push/subscribe/', {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          'X-CSRFToken': csrfToken || ''
        },
        body: JSON.stringify(raw)
      }).catch(function () {});
    } catch (e) {}
  }

  // ── 4. معالجة نقر أزرار نافذة الإذن ───────────────────────────────────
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
            message: 'ستصلك التنبيهات بأحدث الوظائف المطابقة والردود حتى عند إغلاق المتصفح.',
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

  // ── 5. عرض إشعار داخلي منبثق أثناء التصفح (Floating Toast) ────────────
  function showInAppToast(notif) {
    if (!toastContainer) return;

    var toast = document.createElement('div');
    toast.className = 'in-app-toast-card';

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

    toast.innerHTML =
      '<div class="in-app-toast-icon ' + iconClass + '">' + iconHtml + '</div>' +
      '<div class="in-app-toast-body">' +
        '<div style="display:flex; justify-content:space-between; align-items:flex-start;">' +
          '<h4 class="in-app-toast-title">' + (notif.title || 'إشعار جديد') + '</h4>' +
          '<button type="button" class="in-app-toast-close" aria-label="إغلاق">&times;</button>' +
        '</div>' +
        '<p class="in-app-toast-message">' + (notif.message || '') + '</p>' +
        (notif.link ? '<a href="' + notif.link + '" class="in-app-toast-btn">عرض التفاصيل ←</a>' : '') +
      '</div>';

    var closeBtn = toast.querySelector('.in-app-toast-close');
    if (closeBtn) {
      closeBtn.addEventListener('click', function () {
        dismissToast(toast);
      });
    }

    toastContainer.appendChild(toast);
    playNotificationChime();

    // إغلاق تلقائي بعد 7 ثوانٍ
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

  // ── 6. تحديث عدادات الإشعارات في الهيدر والفوتر ─────────────────────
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

  // ── 7. الاستعلام اللحظي عن الإشعارات الجديدة (Polling every 20s) ──────
  function pollLiveNotifications() {
    var url = '/accounts/api/notifications/live/?since_id=' + lastSeenId;
    fetch(url, {
      headers: { 'Accept': 'application/json' }
    })
      .then(function (res) {
        if (!res.ok) throw new Error('Network error');
        return res.json();
      })
      .then(function (data) {
        if (data.ok) {
          updateBadgeCounters(data.unread_count || 0);

          if (data.new_notifications && data.new_notifications.length > 0) {
            data.new_notifications.forEach(function (n) {
              if (n.id > lastSeenId) {
                lastSeenId = n.id;
                localStorage.setItem('mehnaty_last_notif_id', String(lastSeenId));

                // إذا كان إذن إشعارات المتصفح مفعل، نظهر إشعار نظام (أثناء التصفح)
                if (window.Notification && Notification.permission === 'granted' && document.hidden) {
                  try {
                    new Notification(n.title, {
                      body: n.message,
                      icon: '/static/images/favicon.png',
                      dir: 'rtl'
                    });
                  } catch (e) {}
                }

                // إظهار الإشعار الداخلي التفاعلي
                showInAppToast(n);
              }
            });
          }
        }
      })
      .catch(function () {})
      .finally(function () {
        // الاستعلام مجدداً بعد 20 ثانية
        setTimeout(pollLiveNotifications, 20000);
      });
  }

  // ── بدء التشغيل عند جاهزية الصفحة ───────────────────────────────────
  document.addEventListener('DOMContentLoaded', function () {
    checkPushPermissionPrompt();
    // بدء الاستعلام بعد 5 ثوانٍ من فتح الصفحة
    setTimeout(pollLiveNotifications, 5000);
  });

})();

(function () {
  'use strict';

  var lastSeenId = parseInt(localStorage.getItem('mehnaty_last_notif_id') || '0', 10);
  var promptModal = document.getElementById('pushNotificationPromptModal');
  var btnAllow = document.getElementById('btnEnablePushNotifications');
  var btnLater = document.getElementById('btnDismissPushNotifications');
  var toastContainer = document.getElementById('mehnatyInAppToastContainer');

  // 1. تشغيل نغمة تنبيه صوتية ناعمة عبر Web Audio API
  function playNotificationChime() {
    try {
      var AudioContext = window.AudioContext || window.webkitAudioContext;
      if (!AudioContext) return;
      var ctx = new AudioContext();

      var osc = ctx.createOscillator();
      var gain = ctx.createGain();

      osc.type = 'sine';
      osc.frequency.setValueAtTime(784, ctx.currentTime); // نوتة G5
      osc.frequency.exponentialRampToValueAtTime(1046.5, ctx.currentTime + 0.12); // نوتة C6

      gain.gain.setValueAtTime(0.12, ctx.currentTime);
      gain.gain.exponentialRampToValueAtTime(0.001, ctx.currentTime + 0.35);

      osc.connect(gain);
      gain.connect(ctx.destination);

      osc.start();
      osc.stop(ctx.currentTime + 0.36);
    } catch (e) {
      // التجاهل في حال كان الصوت مقيداً من سياسة المتصفح
    }
  }

  // 2. فحص وعرض نافذة طلب إذن الإشعارات الفورية
  function checkPushPermissionPrompt() {
    if (!('Notification' in window)) return;

    var declined = sessionStorage.getItem('mehnaty_push_declined') === 'true';
    if (Notification.permission === 'default' && !declined) {
      // إظهار النافذة بعد ثانية واحدة من تحميل الصفحة ليراها المستخدم بهدوء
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

  // 3. تسجيل الـ Service Worker والاشتراك في الـ Push
  function registerServiceWorkerAndSubscribe() {
    if (!('serviceWorker' in navigator) || !('PushManager' in window)) return;

    navigator.serviceWorker.register('/sw.js', { scope: '/' })
      .then(function (registration) {
        return registration.pushManager.getSubscription()
          .then(function (subscription) {
            if (subscription) {
              sendSubscriptionToServer(subscription);
              return subscription;
            }
            return registration.pushManager.subscribe({
              userVisibleOnly: true,
              applicationServerKey: null // الاشتراك الافتراضي للمتصفح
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
      var csrfToken = (document.querySelector('[name=csrfmiddlewaretoken]') || {}).value;
      if (!csrfToken) {
        var match = document.cookie.match(/csrftoken=([^;]+)/);
        if (match) csrfToken = match[1];
      }

      fetch('/accounts/api/push/subscribe/', {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          'X-CSRFToken': csrfToken || ''
        },
        body: JSON.stringify(raw)
      }).catch(function () {});
    } catch (e) {}
  }

  // 4. معالجة نقر أزرار نافذة الإذن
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
            message: 'ستصلك التنبيهات بأحدث الوظائف المطابقة والردود حتى عند إغلاق المتصفح.',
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

  // 5. عرض إشعار داخلي منبثق أثناء التصفح (Floating Toast)
  function showInAppToast(notif) {
    if (!toastContainer) return;

    var toast = document.createElement('div');
    toast.className = 'in-app-toast-card';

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

    toast.innerHTML =
      '<div class="in-app-toast-icon ' + iconClass + '">' + iconHtml + '</div>' +
      '<div class="in-app-toast-body">' +
        '<div style="display:flex; justify-content:space-between; align-items:flex-start;">' +
          '<h4 class="in-app-toast-title">' + (notif.title || 'إشعار جديد') + '</h4>' +
          '<button type="button" class="in-app-toast-close" aria-label="إغلاق">&times;</button>' +
        '</div>' +
        '<p class="in-app-toast-message">' + (notif.message || '') + '</p>' +
        (notif.link ? '<a href="' + notif.link + '" class="in-app-toast-btn">عرض التفاصيل ←</a>' : '') +
      '</div>';

    var closeBtn = toast.querySelector('.in-app-toast-close');
    if (closeBtn) {
      closeBtn.addEventListener('click', function () {
        dismissToast(toast);
      });
    }

    toastContainer.appendChild(toast);
    playNotificationChime();

    // إغلاق تلقائي بعد 7 ثوانٍ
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

  // 6. تحديث عدادات الإشعارات في الهيدر والفوتر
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

  // 7. الاستعلام اللحظي عن الإشعارات الجديدة (Polling every 20s)
  function pollLiveNotifications() {
    var url = '/accounts/api/notifications/live/?since_id=' + lastSeenId;
    fetch(url, {
      headers: { 'Accept': 'application/json' }
    })
      .then(function (res) {
        if (!res.ok) throw new Error('Network error');
        return res.json();
      })
      .then(function (data) {
        if (data.ok) {
          updateBadgeCounters(data.unread_count || 0);

          if (data.new_notifications && data.new_notifications.length > 0) {
            data.new_notifications.forEach(function (n) {
              if (n.id > lastSeenId) {
                lastSeenId = n.id;
                localStorage.setItem('mehnaty_last_notif_id', String(lastSeenId));

                // 1. إذا كان إذن إشعارات المتصفح مفعل، نظهر إشعار نظام
                if (window.Notification && Notification.permission === 'granted' && document.hidden) {
                  try {
                    new Notification(n.title, {
                      body: n.message,
                      icon: '/static/images/favicon.png',
                      dir: 'rtl'
                    });
                  } catch (e) {}
                }

                // 2. إظهار الإشعار الداخلي التفاعلي
                showInAppToast(n);
              }
            });
          }
        }
      })
      .catch(function () {})
      .finally(function () {
        // الاستعلام مجدداً بعد 20 ثانية
        setTimeout(pollLiveNotifications, 20000);
      });
  }

  // بدء التشغيل عند جاهزية الصفحة
  document.addEventListener('DOMContentLoaded', function () {
    checkPushPermissionPrompt();
    // بدء الاستعلام بعد 5 ثوانٍ من فتح الصفحة
    setTimeout(pollLiveNotifications, 5000);
  });

})();

