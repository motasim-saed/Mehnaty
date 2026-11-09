/**
 * otp_timer.js — مؤقت رمز التحقق + تفعيل زر إعادة الإرسال.
 * الإعدادات تُمرر من القالب عبر data-attributes على #otpTimerRoot:
 * data-remaining="180" data-resends-left="3"
 * مستخرج من templates/accounts/verify_otp.html
 */
document.addEventListener('DOMContentLoaded', function () {
  var root = document.getElementById('otpTimerRoot');
  var remainingSeconds = root ? parseInt(root.dataset.remaining || '180', 10) : 180;
  var resendsLeft = root ? parseInt(root.dataset.resendsLeft || '3', 10) : 3;

  var timerEl = document.getElementById('countdownTimer');
  var resendBtn = document.getElementById('resendBtn');
  var resendBtnText = document.getElementById('resendBtnText');
  var timerContainer = document.getElementById('timerContainer');

  function formatTime(sec) {
    var m = Math.floor(sec / 60);
    var s = sec % 60;
    return (m < 10 ? '0' + m : m) +':'+ (s < 10 ? '0' + s : s);
  }

  function updateTimer() {
    if (remainingSeconds > 0) {
      if (timerEl) timerEl.textContent = formatTime(remainingSeconds);
      if (resendBtn) {
        resendBtn.disabled = true;
        resendBtn.classList.add('is-disabled');
      }
      if (resendBtnText) {
        resendBtnText.textContent = 'إعادة إرسال الرمز بعد ('+ formatTime(remainingSeconds) +')';
      }
      remainingSeconds--;
    } else {
      if (timerEl) timerEl.textContent = '00:00';
      if (timerEl) timerEl.classList.add('is-expired');
      if (timerContainer) {
        timerContainer.innerHTML = '<span class="otp-expired-msg"> انتهت صلاحية الرمز (3 دقائق) — اطلب رمزاً جديداً:</span>';
      }
      if (resendBtn && resendsLeft > 0) {
        resendBtn.disabled = false;
        resendBtn.classList.remove('is-disabled');
        resendBtn.classList.remove('btn-outline');
        resendBtn.classList.add('btn-primary');
      }
      if (resendBtnText) resendBtnText.textContent = 'إعادة إرسال ↻';
      clearInterval(timerInterval);
    }
  }

  var codeInput = document.getElementById('id_code');
  var codeError = document.getElementById('codeError');
  if (codeInput) {
    codeInput.addEventListener('input', function () {
      if (codeInput.classList.contains('is-invalid')) {
        codeInput.classList.remove('is-invalid');
      }
      if (codeError) {
        codeError.style.display = 'none';
      }
    });
  }

  updateTimer();
  var timerInterval = setInterval(updateTimer, 1000);
});
