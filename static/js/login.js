/**
 * login.js — إظهار/إخفاء كلمة السر في صفحة الدخول.
 * مستخرج من templates/accounts/login.html
 */
document.addEventListener('DOMContentLoaded', function () {
  var pwdInput = document.getElementById('id_password');
  var toggleBtn = document.getElementById('togglePassword');
  if (pwdInput && toggleBtn) {
    toggleBtn.addEventListener('click', function () {
      if (pwdInput.type === 'password') {
        pwdInput.type = 'text';
        toggleBtn.innerHTML = '<i class="fa-solid fa-eye-slash"></i>';
      } else {
        pwdInput.type = 'password';
        toggleBtn.innerHTML = '<i class="fa-solid fa-eye"></i>';
      }
    });
  }
});
