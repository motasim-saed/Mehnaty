/**
 * pwa_install.js — تسجيل Service Worker دائماً وإدارة زر تثبيت التطبيق (PWA)
 */
(function () {
  'use strict';

  var deferredPrompt = null;
  var guideModalEl = null;

  // 1. تسجيل Service Worker دائماً عند تحميل الصفحة بلا شرط
  if ('serviceWorker' in navigator) {
    window.addEventListener('load', function () {
      navigator.serviceWorker.register('/sw.js', { scope: '/' }).catch(function (err) {
        console.debug('[PWA] تعذر تسجيل Service Worker:', err);
      });
    });
  }

  function isStandaloneMode() {
    return (
      (window.matchMedia && window.matchMedia('(display-mode: standalone)').matches) ||
      window.navigator.standalone === true
    );
  }

  function isIOSDevice() {
    var ua = window.navigator.userAgent || '';
    var iOS = /iphone|ipad|ipod/i.test(ua);
    var iPadOS = navigator.platform === 'MacIntel' && navigator.maxTouchPoints > 1;
    return iOS || iPadOS;
  }

  function updateInstallButtons() {
    var standalone = isStandaloneMode();
    var ios = isIOSDevice();
    var canQuickInstall = !standalone && (Boolean(deferredPrompt) || ios);

    var quickBtns = document.querySelectorAll('[data-pwa-install-quick]');
    quickBtns.forEach(function (btn) {
      btn.hidden = !canQuickInstall;
    });

    var menuBtns = document.querySelectorAll('[data-pwa-install-menu]');
    menuBtns.forEach(function (btn) {
      btn.hidden = standalone;
    });
  }

  function closeGuideModal() {
    if (!guideModalEl) return;
    guideModalEl.classList.remove('is-open');
    guideModalEl.setAttribute('aria-hidden', 'true');
  }

  function openGuideModal(isIOS) {
    if (!guideModalEl) {
      guideModalEl = document.createElement('div');
      guideModalEl.className = 'pwa-guide-modal';
      guideModalEl.setAttribute('role', 'dialog');
      guideModalEl.setAttribute('aria-modal', 'true');
      guideModalEl.setAttribute('aria-hidden', 'true');
      guideModalEl.innerHTML =
        '<div class="pwa-guide-backdrop" data-pwa-guide-close></div>' +
        '<div class="pwa-guide-card">' +
          '<div class="pwa-guide-head">' +
            '<img src="/static/images/icon-192.png" alt="مِهنَتي" class="pwa-guide-icon">' +
            '<div>' +
              '<h3 class="pwa-guide-title">تثبيت تطبيق مِهنَتي</h3>' +
              '<p class="pwa-guide-sub">وصول أسرع من الشاشة الرئيسية وإشعارات فورية</p>' +
            '</div>' +
            '<button type="button" class="pwa-guide-close" data-pwa-guide-close aria-label="إغلاق">&times;</button>' +
          '</div>' +
          '<div class="pwa-guide-body" id="pwaGuideBody"></div>' +
          '<div class="pwa-guide-foot">' +
            '<button type="button" class="btn btn-primary btn-sm" data-pwa-guide-close>فهمت</button>' +
          '</div>' +
        '</div>';
      document.body.appendChild(guideModalEl);

      guideModalEl.addEventListener('click', function (e) {
        if (e.target && e.target.closest('[data-pwa-guide-close]')) {
          closeGuideModal();
        }
      });
      document.addEventListener('keydown', function (e) {
        if (e.key === 'Escape') closeGuideModal();
      });
    }

    var bodyEl = guideModalEl.querySelector('#pwaGuideBody');
    if (bodyEl) {
      if (isIOS) {
        bodyEl.innerHTML =
          '<ol class="pwa-guide-steps">' +
            '<li>افتح المنصة عبر متصفح <strong>Safari</strong>.</li>' +
            '<li>اضغط على زر <strong>المشاركة</strong> <i class="fa-solid fa-arrow-up-from-bracket" aria-hidden="true"></i> في شريط المتصفح.</li>' +
            '<li>اختر <strong>«إضافة إلى الشاشة الرئيسية»</strong> ثم اضغط <strong>إضافة</strong>.</li>' +
          '</ol>';
      } else {
        bodyEl.innerHTML =
          '<ol class="pwa-guide-steps">' +
            '<li>افتح قائمة المتصفح (<strong>⋮</strong>) أو ابحث عن أيقونة التثبيت في شريط العنوان.</li>' +
            '<li>اختر <strong>«تثبيت التطبيق»</strong> أو <strong>«إضافة إلى الشاشة الرئيسية»</strong>.</li>' +
          '</ol>';
      }
    }

    guideModalEl.classList.add('is-open');
    guideModalEl.setAttribute('aria-hidden', 'false');
  }

  function handleInstallClick(event) {
    var trigger = event.target.closest('[data-pwa-install-quick], [data-pwa-install-menu]');
    if (!trigger) return;

    event.preventDefault();

    // إغلاق قائمة الحساب إن كان الزر بداخلها
    var openMenu = trigger.closest('details.user-menu');
    if (openMenu) openMenu.removeAttribute('open');

    if (deferredPrompt) {
      var promptEvent = deferredPrompt;
      deferredPrompt = null;
      promptEvent.prompt();
      promptEvent.userChoice
        .then(function (choiceResult) {
          if (choiceResult && choiceResult.outcome === 'accepted') {
            updateInstallButtons();
          }
        })
        .catch(function () {});
      return;
    }

    openGuideModal(isIOSDevice());
  }

  window.addEventListener('beforeinstallprompt', function (e) {
    e.preventDefault();
    deferredPrompt = e;
    updateInstallButtons();
  });

  window.addEventListener('appinstalled', function () {
    deferredPrompt = null;
    updateInstallButtons();
  });

  document.addEventListener('click', handleInstallClick);

  function init() {
    updateInstallButtons();
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', init);
  } else {
    init();
  }

  document.addEventListener('htmx:afterSettle', updateInstallButtons);
})();

