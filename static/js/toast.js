/**
 * toast.js — إظهار/إخفاء رسائل التنبيه.
 * مستخرج من templates/partials/messages.html
 * ملاحظة: لا يستخدم onclick — الربط يتم عبر addEventListener.
 */
(function () {
  function initToasts() {
    var toasts = document.querySelectorAll('.toast-item');
    toasts.forEach(function (t, i) {
      setTimeout(function () { t.classList.add('toast-show'); }, 100 + i * 150);
      setTimeout(function () { t.classList.add('toast-hide'); }, 5500 + i * 150);
      setTimeout(function () { if (t.parentNode) t.remove(); }, 6200 + i * 150);

      var closeBtn = t.querySelector('.toast-close');
      if (closeBtn) {
        closeBtn.addEventListener('click', function () {
          t.classList.add('toast-hide');
          setTimeout(function () { if (t.parentNode) t.remove(); }, 400);
        });
      }
    });
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', initToasts);
  } else {
    initToasts();
  }
})();
