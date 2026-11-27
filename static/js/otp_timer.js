/**
 * otp_timer.js — مؤقت رمز التحقق (10 دقائق) + مهلة إعادة الإرسال (دقيقة واحدة) + مؤقت القفل الأمني.
 * الإعدادات تُمرر من القالب عبر data-attributes على #otpTimerRoot:
 * data-remaining="600" data-resend-cooldown="60" data-lockout-remaining="600" data-is-locked="false"
 */
document.addEventListener('DOMContentLoaded', function () {
  var root = document.getElementById('otpTimerRoot');
  if (!root) return;

  var isLocked = root.dataset.isLocked === 'true';
  var lockoutSeconds = parseInt(root.dataset.lockoutRemaining || '0', 10);
  var remainingSeconds = parseInt(root.dataset.remaining || '600', 10);
  var resendCooldown = parseInt(root.dataset.resendCooldown || '60', 10);
  var resendsLeft = parseInt(root.dataset.resendsLeft || '3', 10);

  var timerEl = document.getElementById('countdownTimer');
  var lockoutTimerEl = document.getElementById('lockoutTimer');
  var resendBtn = document.getElementById('resendBtn');
  var resendBtnText = document.getElementById('resendBtnText');
  var timerContainer = document.getElementById('timerContainer');

  function formatTime(sec) {
    var m = Math.floor(sec / 60);
    var s = sec % 60;
    return (m < 10 ? '0' + m : m) + ':' + (s < 10 ? '0' + s : s);
  }

  // 1. إدارة مؤقت القفل الأمني المؤقت (10 دقائق أو ساعة)
  if (isLocked && lockoutSeconds > 0) {
    function updateLockoutTimer() {
      if (lockoutSeconds > 0) {
        if (lockoutTimerEl) lockoutTimerEl.textContent = formatTime(lockoutSeconds);
        lockoutSeconds--;
      } else {
        if (lockoutTimerEl) lockoutTimerEl.textContent = '00:00';
        clearInterval(lockoutInterval);
        // تحديث الصفحة تلقائياً لفك القفل وإتاحة الإدخال فور انتهاء المهلة
        setTimeout(function () {
          window.location.reload();
        }, 1000);
      }
    }
    updateLockoutTimer();
    var lockoutInterval = setInterval(updateLockoutTimer, 1000);
    return; // لا داعي لتشغيل بقية المؤقتات أثناء القفل
  }

  // 2. إدارة مؤقت صلاحية الرمز ومؤقت إعادة الإرسال
  function updateTimers() {
    // تحديث مؤقت صلاحية الرمز الكلي (10 دقائق)
    if (remainingSeconds > 0) {
      if (timerEl) timerEl.textContent = formatTime(remainingSeconds);
      remainingSeconds--;
    } else {
      if (timerEl) {
        timerEl.textContent = '00:00';
        timerEl.classList.add('is-expired');
      }
      if (timerContainer) {
        timerContainer.innerHTML = '<span class="otp-expired-msg">انتهت صلاحية الرمز (10 دقائق) — اطلب رمزاً جديداً:</span>';
      }
    }

    // تحديث مؤقت مهلة إعادة الإرسال (دقيقة واحدة = 60 ثانية)
    if (resendCooldown > 0) {
      if (resendBtn) {
        resendBtn.disabled = true;
        resendBtn.classList.add('is-disabled');
        resendBtn.classList.remove('btn-primary');
        resendBtn.classList.add('btn-outline');
      }
      if (resendBtnText) {
        resendBtnText.textContent = 'إعادة إرسال الرمز (' + formatTime(resendCooldown) + ')';
      }
      resendCooldown--;
    } else {
      if (resendBtn && resendsLeft > 0) {
        resendBtn.disabled = false;
        resendBtn.classList.remove('is-disabled');
        resendBtn.classList.remove('btn-outline');
        resendBtn.classList.add('btn-primary');
      }
      if (resendBtnText) {
        if (resendsLeft > 0) {
          resendBtnText.textContent = 'إعادة إرسال ↻';
        } else {
          resendBtnText.textContent = 'استنفدت المحاولات اليوم';
        }
      }
    }

    if (remainingSeconds <= 0 && resendCooldown <= 0) {
      clearInterval(timerInterval);
    }
  }

  updateTimers();
  var timerInterval = setInterval(updateTimers, 1000);
});
