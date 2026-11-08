/**
 * password_toggle.js — زر إظهار/إخفاء عام لأي حقل كلمة سر.
 * يعمل عبر class="pwd-toggle-btn" + data-target="id_input"
 * متوافق مع التحميل العادي والتنقل عبر HTMX
 */
(function () {
  function handlePasswordToggle(e) {
    var btn = e.target.closest('.pwd-toggle-btn');
    if (!btn) return;

    e.preventDefault();
    var targetId = btn.getAttribute('data-target') || 'id_password';
    var input = document.getElementById(targetId);
    if (!input) return;

    var icon = btn.querySelector('i');
    if (input.type === 'password') {
      input.type = 'text';
      btn.setAttribute('title', 'إخفاء كلمة السر');
      if (icon) {
        icon.classList.remove('fa-eye');
        icon.classList.add('fa-eye-slash');
      }
    } else {
      input.type = 'password';
      btn.setAttribute('title', 'إظهار كلمة السر');
      if (icon) {
        icon.classList.remove('fa-eye-slash');
        icon.classList.add('fa-eye');
      }
    }
  }

  if (!window._pwdToggleBound) {
    window._pwdToggleBound = true;
    document.addEventListener('click', handlePasswordToggle);
  }
})();
