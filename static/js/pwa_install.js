/**
 * pwa_install.js — تسجيل Service Worker دائماً وإدارة بند تثبيت التطبيق في الإعدادات (PWA)
 */
(function () {
  'use strict';

  var deferredPrompt = null;

  // 1. تسجيل Service Worker دائماً عند تحميل الصفحة بلا شرط
  function registerSW() {
    if (!('serviceWorker' in navigator)) return;
    navigator.serviceWorker.register('/sw.js', { scope: '/' }).catch(function (err) {
      console.debug('[PWA] تعذر تسجيل Service Worker:', err);
    });
  }

  if (document.readyState === 'complete') {
    registerSW();
  } else {
    window.addEventListener('load', registerSW);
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

  function updateSettingsInstallItem() {
    var item = document.getElementById('settingsPwaInstallItem');
    if (!item) return;

    var btn = document.getElementById('settingsPwaInstallBtn');
    var iosSteps = document.getElementById('settingsPwaIosSteps');
    var sub = document.getElementById('settingsPwaInstallSub');
    var standalone = isStandaloneMode();
    var ios = isIOSDevice();

    if (standalone) {
      item.hidden = true;
      return;
    }

    if (deferredPrompt) {
      item.hidden = false;
      if (btn) btn.hidden = false;
      if (iosSteps) iosSteps.hidden = true;
      if (sub) sub.hidden = false;
      return;
    }

    if (ios) {
      item.hidden = false;
      if (btn) btn.hidden = true;
      if (iosSteps) iosSteps.hidden = false;
      if (sub) sub.hidden = true;
      return;
    }

    item.hidden = true;
  }

  document.addEventListener('click', function (event) {
    var btn = event.target && event.target.closest ? event.target.closest('#settingsPwaInstallBtn') : null;
    if (!btn) return;
    event.preventDefault();

    if (!deferredPrompt) return;
    var promptEvent = deferredPrompt;
    deferredPrompt = null;
    promptEvent.prompt();
    promptEvent.userChoice
      .then(function () {
        updateSettingsInstallItem();
      })
      .catch(function () {
        updateSettingsInstallItem();
      });
  });

  window.addEventListener('beforeinstallprompt', function (e) {
    e.preventDefault();
    deferredPrompt = e;
    updateSettingsInstallItem();
  });

  window.addEventListener('appinstalled', function () {
    deferredPrompt = null;
    updateSettingsInstallItem();
  });

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', updateSettingsInstallItem);
  } else {
    updateSettingsInstallItem();
  }

  document.addEventListener('htmx:afterSettle', updateSettingsInstallItem);
})();
