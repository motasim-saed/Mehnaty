/**
 * password_toggle.js — زر إظهار/إخفاء عام لأي حقل كلمة سر.
 * يعمل عبر class="pwd-toggle-btn" + data-target="id_input"
 * مستخرج من templates/accounts/set_password.html
 */
document.addEventListener('DOMContentLoaded', function () {
  document.querySelectorAll('.pwd-toggle-btn').forEach(function (btn) {
    btn.addEventListener('click', function () {
      var targetId = this.getAttribute('data-target');
      var input = document.getElementById(targetId);
      if (input) {
        if (input.type === 'password') {
          input.type = 'text';
          this.innerHTML = '<i class="fa-solid fa-eye-slash"></i>';
        } else {
          input.type = 'password';
          this.innerHTML = '<i class="fa-solid fa-eye"></i>';
        }
      }
    });
  });
});
