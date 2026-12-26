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
  var PUSH_STATE_KEY = 'mehnaty_push_state';

  function readCachedPushState() {
    try {
      var raw = localStorage.getItem(PUSH_STATE_KEY);
      if (!raw) return null;
      var data = JSON.parse(raw);
      if (!data || typeof data !== 'object') return null;
      return { subscribed: !!data.subscribed, devices: data.devices || 0 };
    } catch (e) {
      return null;
    }
  }

  function writeCachedPushState(subscribed, devicesCount) {
    try {
      localStorage.setItem(PUSH_STATE_KEY, JSON.stringify({
        subscribed: !!subscribed,
        devices: devicesCount || 0
      }));
    } catch (e) {}
  }

  function getPushEls() {
    return {
      toastContainer: document.getElementById('mehnatyInAppToastContainer'),
      pushCard: document.getElementById('pushSettingsCard'),
      btnPushToggle: document.getElementById('btnPushToggle'),
      pushStatusBadge: document.getElementById('pushStatusBadge'),
      pushStatusIcon: document.getElementById('pushStatusIcon'),
      pushStatusText: document.getElementById('pushStatusText'),
      pushDevicesNote: document.getElementById('pushDevicesNote'),
      pushCancelReason: document.getElementById('pushCancelReason'),
      pushDeniedHelp: document.getElementById('pushDeniedHelp'),
      btnPushToggleIcon: document.getElementById('btnPushToggleIcon'),
      btnPushToggleText: document.getElementById('btnPushToggleText')
    };
  }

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

  function syncExistingPushSubscription() {
    if (!('serviceWorker' in navigator) || !('PushManager' in window)) {
      return Promise.resolve(null);
    }
    return navigator.serviceWorker.getRegistration()
      .then(function (registration) {
        if (!registration || !registration.pushManager) return null;
        return registration.pushManager.getSubscription();
      })
      .then(function (subscription) {
        if (!subscription) return null;
        return sendSubscriptionToServer(subscription).then(function () {
          return subscription;
        });
      })
      .catch(function () {
        return null;
      });
  }

  function checkPushPermissionPrompt() {
    if (!('Notification' in window)) return;
    if (Notification.permission === 'granted') {
      syncExistingPushSubscription();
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

  // ── 4. بطاقة حالة الاشتراك في الإعدادات: تفعيل / إيقاف وحذف بيانات الجهاز ─
  var CANCEL_REASONS = {
    manual: 'تم إيقاف الإشعارات وحذف بيانات جهازك من الخادم.',
    permission_denied: 'تم رفض إذن الإشعارات في المتصفح — الإشعارات غير مفعّلة.',
    expired: 'انتهت صلاحية الاشتراك — تم حذف بيانات الجهاز تلقائياً.',
    failed: 'تعذّر تفعيل الاشتراك — يرجى المحاولة مرة أخرى.',
    unsupported: 'هذا المتصفح لا يدعم الإشعارات خارج المتصفح.'
  };

  function showCancelReason(reason, skipStore) {
    var els = getPushEls();
    if (!els.pushCancelReason || !CANCEL_REASONS[reason]) return;
    els.pushCancelReason.textContent = CANCEL_REASONS[reason];
    els.pushCancelReason.hidden = false;
    if (!skipStore) localStorage.setItem('mehnaty_push_cancel_reason', reason);
  }

  function clearCancelReason() {
    var els = getPushEls();
    if (els.pushCancelReason) {
      els.pushCancelReason.textContent = '';
      els.pushCancelReason.hidden = true;
    }
    localStorage.removeItem('mehnaty_push_cancel_reason');
  }

  function renderPushCard(subscribed, devicesCount) {
    var els = getPushEls();
    if (!els.pushCard) return;

    var permission = ('Notification' in window) ? Notification.permission : 'default';
    var isDenied = permission === 'denied';
    var isActive = !isDenied && permission === 'granted' && !!subscribed;

    writeCachedPushState(isActive, devicesCount);
    els.pushCard.dataset.subscribed = isActive ? '1' : '0';
    els.pushCard.classList.toggle('is-off', !isActive);

    if (els.pushStatusBadge) {
      els.pushStatusBadge.classList.toggle('is-on', isActive);
      els.pushStatusBadge.classList.toggle('is-off', !isActive);
      els.pushStatusBadge.classList.toggle('is-denied', isDenied);
    }
    if (els.pushStatusIcon) {
      els.pushStatusIcon.className = 'fa-solid ' + (isActive ? 'fa-circle-check' : (isDenied ? 'fa-ban' : 'fa-circle-xmark'));
    }
    if (els.pushStatusText) {
      if (isDenied) {
        els.pushStatusText.textContent = 'مقفلة من إعدادات المتصفح';
      } else if (isActive) {
        els.pushStatusText.textContent = 'مفعّلة';
      } else {
        els.pushStatusText.textContent = 'غير مفعّلة';
      }
    }
    if (els.pushDevicesNote) {
      if (isDenied) {
        els.pushDevicesNote.textContent = 'الإذن مرفوض في هذا المتصفح';
      } else {
        els.pushDevicesNote.textContent = isActive
          ? (devicesCount || 1) + ' جهاز مسجّل باسمك'
          : 'استقبل تنبيهات الوظائف والطلبات فوراً';
      }
    }
    if (els.pushDeniedHelp) {
      els.pushDeniedHelp.hidden = !isDenied;
    }
    if (els.btnPushToggle) {
      els.btnPushToggle.hidden = isDenied;
      els.btnPushToggle.classList.toggle('is-disable', isActive);
      els.btnPushToggle.classList.toggle('is-enable', !isActive);
      els.btnPushToggle.classList.toggle('btn-outline', isActive);
      els.btnPushToggle.classList.toggle('btn-primary', !isActive);
      els.btnPushToggle.setAttribute('aria-pressed', isActive ? 'true' : 'false');
    }
    if (els.btnPushToggleIcon) {
      els.btnPushToggleIcon.className = 'fa-solid ' + (isActive ? 'fa-bell-slash' : 'fa-bell');
    }
    if (els.btnPushToggleText) {
      els.btnPushToggleText.textContent = isActive ? 'إيقاف' : 'تفعيل';
    }
  }

  function postUnsubscribe(endpoints, silent) {
    var els = getPushEls();
    var url = els.pushCard && els.pushCard.dataset.unsubscribeUrl
      ? els.pushCard.dataset.unsubscribeUrl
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
    var els = getPushEls();
    if (!els.pushCard) return Promise.resolve();
    var statusUrl = els.pushCard.dataset.statusUrl || '/accounts/api/push/status/';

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

  function refreshPushNotice() {
    var notice = document.getElementById('pushNotifNotice');
    if (!notice) return;

    if (!('Notification' in window) || !('serviceWorker' in navigator) || !('PushManager' in window)) {
      notice.hidden = true;
      return;
    }

    if (Notification.permission !== 'granted') {
      notice.hidden = false;
      return;
    }

    var cached = readCachedPushState();
    if (cached && cached.subscribed) {
      notice.hidden = true;
    }

    navigator.serviceWorker.getRegistration()
      .then(function (registration) {
        if (!registration || !registration.pushManager) return null;
        return registration.pushManager.getSubscription();
      })
      .then(function (subscription) {
        notice.hidden = !!subscription;
        if (subscription) {
          writeCachedPushState(true, cached ? cached.devices : 1);
        }
      })
      .catch(function () {
        notice.hidden = false;
      });
  }

  function initPushSettings() {
    var els = getPushEls();
    if (!els.pushCard) return;

    var cached = readCachedPushState();
    if (cached && cached.subscribed && ('Notification' in window) && Notification.permission === 'granted') {
      renderPushCard(true, cached.devices);
    }

    var savedReason = localStorage.getItem('mehnaty_push_cancel_reason');
    if (savedReason) showCancelReason(savedReason, true);

    if (els.btnPushToggle && !els.btnPushToggle.dataset.boundPush) {
      els.btnPushToggle.dataset.boundPush = '1';
      els.btnPushToggle.addEventListener('click', function () {
        var current = getPushEls();
        if (!current.btnPushToggle || current.btnPushToggle.disabled) return;
        current.btnPushToggle.disabled = true;
        var action = current.pushCard && current.pushCard.dataset.subscribed === '1'
          ? disablePushFromCard()
          : enablePushFromCard();
        Promise.resolve(action).then(function () {
          var latest = getPushEls();
          if (latest.btnPushToggle) latest.btnPushToggle.disabled = false;
        }).catch(function () {
          var latest = getPushEls();
          if (latest.btnPushToggle) latest.btnPushToggle.disabled = false;
        });
      });
    }

    refreshPushStatus();
  }

  function initHomePushHint() {
    var hint = document.getElementById('homePushHint');
    if (!hint) return;

    if (localStorage.getItem('mehnaty_home_push_hint_dismissed') === '1') {
      hint.hidden = true;
      return;
    }

    var dismissBtn = document.getElementById('homePushHintDismiss');
    if (dismissBtn && !dismissBtn.dataset.boundDismiss) {
      dismissBtn.dataset.boundDismiss = '1';
      dismissBtn.addEventListener('click', function () {
        hint.hidden = true;
        localStorage.setItem('mehnaty_home_push_hint_dismissed', '1');
      });
    }

    if (!('Notification' in window) || !('serviceWorker' in navigator) || !('PushManager' in window)) {
      hint.hidden = true;
      return;
    }

    if (Notification.permission === 'granted') {
      navigator.serviceWorker.getRegistration()
        .then(function (reg) {
          return reg && reg.pushManager ? reg.pushManager.getSubscription() : null;
        })
        .then(function (sub) {
          hint.hidden = !!sub;
        })
        .catch(function () {
          hint.hidden = false;
        });
    } else {
      hint.hidden = false;
    }
  }

  // ── 5. إشعار داخلي منبثق فور وصول الإشعار ───────────────────────────────
  function showInAppToast(notif) {
    var toastContainer = document.getElementById('mehnatyInAppToastContainer');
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
        icon: '/static/images/icon-192.png',
        badge: '/static/images/badge-96.png',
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

  function initPushPromptModal() {
    const modal = document.getElementById('pushNotificationPromptModal');
    const allowBtn = document.getElementById('btnEnablePushNotifications');
    const laterBtn = document.getElementById('btnDismissPushNotifications');
    if (!modal || !allowBtn || !laterBtn) return;
    if (!('Notification' in window) || !('serviceWorker' in navigator) || !('PushManager' in window)) return;
    if (Notification.permission === 'denied') return;

    const DISMISS_KEY = 'mehnaty_push_prompt_dismissed';
    if (localStorage.getItem(DISMISS_KEY)) return;

    const hide = () => {
      modal.style.display = 'none';
      modal.setAttribute('aria-hidden', 'true');
    };
    const show = () => {
      modal.style.display = 'flex';
      modal.setAttribute('aria-hidden', 'false');
      const hint = document.getElementById('homePushHint');
      if (hint) hint.style.display = 'none';
    };

    navigator.serviceWorker.ready
      .then((reg) => reg.pushManager.getSubscription())
      .then((sub) => {
        if (Notification.permission === 'granted' && sub) return;
        show();
      })
      .catch(show);

    allowBtn.addEventListener('click', async () => {
      hide();
      const permission = await Notification.requestPermission();
      if (permission === 'granted') {
        localStorage.removeItem(DISMISS_KEY);
        registerServiceWorkerAndSubscribe();
      } else {
        localStorage.setItem(DISMISS_KEY, '1');
      }
    });

    laterBtn.addEventListener('click', () => {
      localStorage.setItem(DISMISS_KEY, '1');
      hide();
    });
  }

  function start() {
    var refreshSoon = window.mehnatyDebounce
      ? window.mehnatyDebounce(pollLiveNotifications, 600)
      : pollLiveNotifications;

    initPushSettings();
    refreshPushNotice();
    initHomePushHint();
    initPushPromptModal();
    registerServiceWorker();
    checkPushPermissionPrompt();
    pollLiveNotifications();
    setInterval(pollLiveNotifications, POLL_INTERVAL_MS);

    document.addEventListener('visibilitychange', function () {
      if (document.visibilityState === 'visible') refreshSoon();
    });
    window.addEventListener('focus', refreshSoon);
    document.body && document.body.addEventListener('htmx:afterSwap', refreshSoon);
    document.body && document.body.addEventListener('htmx:afterSettle', function () {
      initPushSettings();
      refreshPushNotice();
      initHomePushHint();
    });
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', start);
  } else {
    start();
  }
})();
