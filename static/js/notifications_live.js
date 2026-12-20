/**
 * notifications_live.js — محرك الإشعارات الفورية والداخلية لمنصة مِهنَتي
 * - طلب إذن إشعارات المتصفح (Web Push) عند الدخول.
 * - اشتراك VAPID حقيقي يوصل الإشعار خارج المتصفح طالما يوجد اتصال بالإنترنت.
 * - إشعارات داخلية منبثقة (In-App Toasts) فور وصول أي إشعار أثناء التصفح.
 * - تحديث عداد الإشعارات في الهيدر والفوتر لحظياً.
 */
(function () {
  'use strict';

  var POLL_INTERVAL_MS = 10000;
  var lastSeenId = parseInt(localStorage.getItem('mehnaty_last_notif_id') || '0', 10);
  var fetching = false;
  var lastSubSyncAt = 0;

  var promptModal = document.getElementById('pushNotificationPromptModal');
  var btnAllow = document.getElementById('btnEnablePushNotifications');
  var btnLater = document.getElementById('btnDismissPushNotifications');
  var toastContainer = document.getElementById('mehnatyInAppToastContainer');

  var pushCard = document.getElementById('pushSettingsCard');
  var btnPushToggle = document.getElementById('btnPushToggle');
  var pushStatusBadge = document.getElementById('pushStatusBadge');
  var pushStatusIcon = document.getElementById('pushStatusIcon');
  var pushStatusText = document.getElementById('pushStatusText');
  var pushDevicesNote = document.getElementById('pushDevicesNote');
  var pushCancelReason = document.getElementById('pushCancelReason');
  var btnPushToggleIcon = document.getElementById('btnPushToggleIcon');
  var btnPushToggleText = document.getElementById('btnPushToggleText');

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
  function registerServiceWorker() {
    if (!('serviceWorker' in navigator)) {
      return Promise.resolve(null);
    }
    return navigator.serviceWorker.register('/sw.js', { scope: '/' }).catch(function (err) {
      console.debug('[Push] تعذر تسجيل Service Worker:', err);
      return null;
    });
  }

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

  function getCsrfToken() {
    return window.mehnatyGetCsrfToken ? window.mehnatyGetCsrfToken() : '';
  }

  // ── 3. تسجيل الـ Service Worker والاشتراك في الـ Push (VAPID) ────────────
  function registerServiceWorkerAndSubscribe() {
    if (!('serviceWorker' in navigator) || !('PushManager' in window)) {
      return Promise.resolve(null);
    }

    var vapidPublicKey = document.body
      ? document.body.dataset.vapidPublicKey || ''
      : '';
    var applicationServerKey = urlBase64ToUint8Array(vapidPublicKey);

    if (!applicationServerKey) {
      console.debug('[Push] VAPID public key غير متوفر — تم تخطي الاشتراك.');
      return Promise.resolve(null);
    }

    return navigator.serviceWorker.register('/sw.js', { scope: '/' })
      .then(function (registration) {
        return registration.pushManager.getSubscription().then(function (subscription) {
          if (subscription) {
            return sendSubscriptionToServer(subscription).then(function () {
              return subscription;
            });
          }
          return registration.pushManager.subscribe({
            userVisibleOnly: true,
            applicationServerKey: applicationServerKey
          }).then(function (newSub) {
            return sendSubscriptionToServer(newSub).then(function () {
              return newSub;
            });
          });
        });
      })
      .catch(function (err) {
        console.debug('[Push] تعذر تفعيل اشتراك المتصفح:', err);
        return null;
      });
  }

  function sendSubscriptionToServer(subscription) {
    if (!subscription) return Promise.resolve(false);
    try {
      var raw = subscription.toJSON();
      if (!raw.keys || !raw.keys.p256dh || !raw.keys.auth) return Promise.resolve(false);

      var request = window.mehnatyFetch ? window.mehnatyFetch('/accounts/api/push/subscribe/', {
        method: 'POST',
        credentials: 'same-origin',
        headers: {
          'Content-Type': 'application/json',
          'X-CSRFToken': getCsrfToken()
        },
        body: JSON.stringify(raw)
      }, { silentTimeout: true }) : fetch('/accounts/api/push/subscribe/', {
        method: 'POST',
        credentials: 'same-origin',
        headers: {
          'Content-Type': 'application/json',
          'X-CSRFToken': getCsrfToken()
        },
        body: JSON.stringify(raw)
      });

      return request.then(function (res) {
        if (res.ok) lastSubSyncAt = Date.now();
        return res.ok;
      }).catch(function () {
        return false;
      });
    } catch (e) {
      return Promise.resolve(false);
    }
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
          registerServiceWorkerAndSubscribe().then(function () {
            clearCancelReason();
            refreshPushStatus();
          });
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

  // ── 4ب. بطاقة حالة الاشتراك: تفعيل / إلغاء وحذف بيانات الجهاز ────────────
  var CANCEL_REASONS = {
    manual: 'نوع الإلغاء: إلغاء يدوي منك — تم حذف بيانات جهازك وإيقاف الإشعارات خارج المتصفح.',
    permission_denied: 'نوع الإلغاء: رفض إذن الإشعارات في المتصفح — الإشعارات خارج المتصفح غير مفعّلة.',
    expired: 'نوع الإلغاء: انتهاء صلاحية الاشتراك — تم حذف بيانات الجهاز تلقائياً.',
    failed: 'نوع الإلغاء: تعذّر تفعيل الاشتراك — يرجى المحاولة مرة أخرى.',
    unsupported: 'نوع الإلغاء: هذا المتصفح لا يدعم الإشعارات خارج المتصفح.'
  };

  function showCancelReason(reason, skipStore) {
    if (!pushCancelReason || !CANCEL_REASONS[reason]) return;
    pushCancelReason.textContent = CANCEL_REASONS[reason];
    pushCancelReason.hidden = false;
    if (!skipStore) localStorage.setItem('mehnaty_push_cancel_reason', reason);
  }

  function clearCancelReason() {
    if (pushCancelReason) {
      pushCancelReason.textContent = '';
      pushCancelReason.hidden = true;
    }
    localStorage.removeItem('mehnaty_push_cancel_reason');
  }

  function renderPushCard(subscribed, devicesCount) {
    if (!pushCard) return;
    pushCard.dataset.subscribed = subscribed ? '1' : '0';
    pushCard.classList.toggle('is-off', !subscribed);

    if (pushStatusBadge) {
      pushStatusBadge.classList.toggle('is-on', subscribed);
      pushStatusBadge.classList.toggle('is-off', !subscribed);
    }
    if (pushStatusIcon) {
      pushStatusIcon.className = 'fa-solid ' + (subscribed ? 'fa-circle-check' : 'fa-circle-xmark');
    }
    if (pushStatusText) {
      pushStatusText.textContent = subscribed ? 'مشترك حالياً' : 'غير مشترك حالياً';
    }
    if (pushDevicesNote) {
      pushDevicesNote.textContent = subscribed
        ? devicesCount + ' جهاز مسجّل باسمك'
        : 'لا توجد أجهزة مسجّلة';
    }
    if (btnPushToggle) {
      btnPushToggle.classList.toggle('is-disable', subscribed);
      btnPushToggle.classList.toggle('is-enable', !subscribed);
      btnPushToggle.setAttribute('aria-pressed', subscribed ? 'true' : 'false');
    }
    if (btnPushToggleIcon) {
      btnPushToggleIcon.className = 'fa-solid ' + (subscribed ? 'fa-bell-slash' : 'fa-bell');
    }
    if (btnPushToggleText) {
      btnPushToggleText.textContent = subscribed ? 'إلغاء الاشتراك' : 'تفعيل الإشعارات';
    }
  }

  function postUnsubscribe(endpoints, silent) {
    var url = pushCard && pushCard.dataset.unsubscribeUrl
      ? pushCard.dataset.unsubscribeUrl
      : '/accounts/api/push/unsubscribe/';
    var options = {
      method: 'POST',
      credentials: 'same-origin',
      headers: {
        'Content-Type': 'application/json',
        'Accept': 'application/json',
        'X-CSRFToken': getCsrfToken()
      },
      body: JSON.stringify({ endpoints: endpoints || [] })
    };
    var request = window.mehnatyFetch
      ? window.mehnatyFetch(url, options, { silentTimeout: !!silent })
      : fetch(url, options);
    return request.then(function (res) {
      return res.ok;
    }).catch(function () {
      return false;
    });
  }

  function refreshPushStatus(keepReason) {
    if (!pushCard) return Promise.resolve();
    var statusUrl = pushCard.dataset.statusUrl || '/accounts/api/push/status/';

    var statusOptions = {
      credentials: 'same-origin',
      headers: { 'Accept': 'application/json' }
    };
    var statusRequest = window.mehnatyFetch
      ? window.mehnatyFetch(statusUrl, statusOptions, { silentTimeout: true })
      : fetch(statusUrl, statusOptions);

    return statusRequest
      .then(function (res) {
        if (!res.ok) throw new Error('network error');
        return res.json();
      })
      .then(function (data) {
        var serverSubscribed = !!data.subscribed;
        var devicesCount = data.devices_count || 0;

        if (!('serviceWorker' in navigator) || !('PushManager' in window)) {
          renderPushCard(serverSubscribed, devicesCount);
          return;
        }

        return navigator.serviceWorker.getRegistration()
          .then(function (registration) {
            if (!registration || !registration.pushManager) return null;
            return registration.pushManager.getSubscription();
          })
          .then(function (subscription) {
            var clientSubscribed = !!subscription;

            if (clientSubscribed && !serverSubscribed) {
              if (Date.now() - lastSubSyncAt < 30000) {
                renderPushCard(true, Math.max(devicesCount, 1));
                clearCancelReason();
                return;
              }
              return sendSubscriptionToServer(subscription).then(function (ok) {
                if (ok) {
                  renderPushCard(true, Math.max(devicesCount, 1));
                  clearCancelReason();
                } else {
                  renderPushCard(false, devicesCount);
                }
              });
            }

            if (!clientSubscribed && serverSubscribed) {
              return postUnsubscribe([], true).then(function () {
                if (!keepReason) showCancelReason('expired');
                renderPushCard(false, 0);
              });
            }

            if (serverSubscribed && clientSubscribed && !keepReason) {
              clearCancelReason();
            }
            renderPushCard(serverSubscribed && clientSubscribed, devicesCount);
          });
      })
      .catch(function () {
        // نُبقي على الحالة المرسلة من الخادم إن تعذّر تحديثها.
      });
  }

  function enablePushFromCard() {
    if (!('Notification' in window) || !('serviceWorker' in navigator) || !('PushManager' in window)) {
      showCancelReason('unsupported');
      renderPushCard(false, 0);
      return Promise.resolve();
    }
    if (Notification.permission === 'denied') {
      showCancelReason('permission_denied');
      renderPushCard(false, 0);
      return Promise.resolve();
    }

    var askPermission = Notification.permission === 'granted'
      ? Promise.resolve(true)
      : Notification.requestPermission().then(function (permission) {
          return permission === 'granted';
        });

    return askPermission
      .then(function (granted) {
        if (!granted) {
          showCancelReason('permission_denied');
          return refreshPushStatus(true);
        }
        sessionStorage.removeItem('mehnaty_push_declined');
        return registerServiceWorkerAndSubscribe().then(function (subscription) {
          if (!subscription) {
            showCancelReason('failed');
            return;
          }
          clearCancelReason();
          return refreshPushStatus();
        });
      })
      .catch(function () {
        showCancelReason('failed');
      });
  }

  function disablePushFromCard() {
    var tasks = [];

    if ('serviceWorker' in navigator && 'PushManager' in window) {
      tasks.push(navigator.serviceWorker.getRegistration()
        .then(function (registration) {
          if (!registration || !registration.pushManager) return null;
          return registration.pushManager.getSubscription();
        })
        .then(function (subscription) {
          if (!subscription) return null;
          return subscription.unsubscribe().then(function () {
            return subscription.endpoint;
          });
        })
        .catch(function () {
          return null;
        }));
    }

    return Promise.all(tasks).then(function (results) {
      var endpoints = results.filter(Boolean);
      return postUnsubscribe(endpoints).then(function () {
        showCancelReason('manual');
        return refreshPushStatus(true);
      });
    });
  }

  function initPushSettings() {
    if (!pushCard) return;

    var savedReason = localStorage.getItem('mehnaty_push_cancel_reason');
    if (savedReason) showCancelReason(savedReason, true);

    if (btnPushToggle) {
      btnPushToggle.addEventListener('click', function () {
        if (btnPushToggle.disabled) return;
        btnPushToggle.disabled = true;
        var action = pushCard.dataset.subscribed === '1'
          ? disablePushFromCard()
          : enablePushFromCard();
        Promise.resolve(action).then(function () {
          btnPushToggle.disabled = false;
        }).catch(function () {
          btnPushToggle.disabled = false;
        });
      });
    }

    refreshPushStatus();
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
    if (document.hidden || fetching) return;
    fetching = true;

    var pollUrl = '/accounts/api/notifications/live/?since_id=' + lastSeenId;
    var pollOptions = {
      credentials: 'same-origin',
      headers: { 'Accept': 'application/json', 'X-Requested-With': 'XMLHttpRequest' }
    };
    var pollRequest = window.mehnatyFetch
      ? window.mehnatyFetch(pollUrl, pollOptions, { silentTimeout: true })
      : fetch(pollUrl, pollOptions);

    pollRequest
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
    var refreshSoon = window.mehnatyDebounce
      ? window.mehnatyDebounce(pollLiveNotifications, 600)
      : pollLiveNotifications;

    initPushSettings();
    registerServiceWorker();
    checkPushPermissionPrompt();
    pollLiveNotifications();
    setInterval(pollLiveNotifications, POLL_INTERVAL_MS);

    document.addEventListener('visibilitychange', function () {
      if (document.visibilityState === 'visible') refreshSoon();
    });
    window.addEventListener('focus', refreshSoon);
    document.body && document.body.addEventListener('htmx:afterSwap', refreshSoon);
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', start);
  } else {
    start();
  }
})();
