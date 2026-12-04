/**
 * otp_timer.js — مؤقت رمز التحقق (10 دقائق) + مهلة إعادة الإرسال (دقيقة واحدة) + مؤقت القفل الأمني (5، 10، 15 محاولة).
 * الإعدادات تُمرر من القالب عبر data-attributes على #otpTimerRoot:
 * data-remaining="600" data-resend-cooldown="60" data-lockout-remaining="600" data-is-locked="false" data-resends-left="3" data-max-daily="3"
 */
document.addEventListener('DOMContentLoaded', function () {
  var root = document.getElementById('otpTimerRoot');
  if (!root) return;

  var isLocked = root.dataset.isLocked === 'true';
  var lockoutSeconds = parseInt(root.dataset.lockoutRemaining || '0', 10);
  var remainingSeconds = parseInt(root.dataset.remaining || '600', 10);
  var expiryMinutes = parseInt(root.dataset.expiryMinutes || '10', 10);
  var expiryLabel = (expiryMinutes >= 3 && expiryMinutes <= 10)
    ? (expiryMinutes + ' دقائق')
    : (expiryMinutes + ' دقيقة');
  var resendCooldown = parseInt(root.dataset.resendCooldown || '60', 10);
  var resendsLeft = parseInt(root.dataset.resendsLeft || '0', 10);
  var maxDaily = parseInt(root.dataset.maxDaily || '3', 10);

  var timerEl = document.getElementById('countdownTimer');
  var lockoutTimerEl = document.getElementById('lockoutTimer');
  var resendBtn = document.getElementById('resendBtn');
  var resendBtnText = document.getElementById('resendBtnText');
  var timerContainer = document.getElementById('timerContainer');
  var manualRefreshBtn = document.getElementById('manualRefreshBtn');

  if (manualRefreshBtn) {
    manualRefreshBtn.addEventListener('click', function () {
      manualRefreshBtn.disabled = true;
      manualRefreshBtn.innerHTML = '<i class="fa-solid fa-spinner fa-spin"></i> جارٍ التحديث...';
      window.location.reload();
    });
  }

  function formatTime(sec) {
    if (sec <= 0) return '00:00';
    var h = Math.floor(sec / 3600);
    var m = Math.floor((sec % 3600) / 60);
    var s = sec % 60;
    var sStr = s < 10 ? '0' + s : s;
    if (h > 0) {
      var mStr = m < 10 ? '0' + m : m;
      return (h < 10 ? '0' + h : h) + ':' + mStr + ':' + sStr;
    }
    return (m < 10 ? '0' + m : m) + ':' + sStr;
  }

  // 1. إدارة مؤقت القفل الأمني المؤقت (المستوى 1: 10 دقائق | المستوى 2: ساعة كاملة)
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
        }, 1200);
      }
    }
    updateLockoutTimer();
    var lockoutInterval = setInterval(updateLockoutTimer, 1000);
    return; // لا داعي لتشغيل بقية المؤقتات أثناء القفل
  }

  // 2. فحص أولي لزر إعادة الإرسال: إذا نفدت المحاولات (3 من 3)، يتم تعطيله فوراً وبشكل دائم
  if (resendsLeft <= 0) {
    if (resendBtn) {
      resendBtn.disabled = true;
      resendBtn.setAttribute('disabled', 'disabled');
      resendBtn.setAttribute('aria-disabled', 'true');
      resendBtn.classList.add('is-disabled', 'is-exhausted');
      resendBtn.classList.remove('btn-primary');
      resendBtn.classList.add('btn-outline');
    }
    if (resendBtnText) {
      resendBtnText.innerHTML = '<i class="fa-solid fa-ban" style="margin-left: 4px;"></i> استنفدت محاولات الإرسال (' + maxDaily + '/' + maxDaily + ')';
    }
  }

  // 3. إدارة مؤقت صلاحية الرمز ومؤقت إعادة الإرسال عند توفر محاولات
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
        timerContainer.innerHTML = '<span class="otp-expired-msg"><i class="fa-solid fa-circle-exclamation me-1"></i> انتهت صلاحية الرمز (' + expiryLabel + ') — اطلب رمزاً جديداً:</span>';
      }
    }

    // إدارة زر إعادة الإرسال فقط إذا كان هناك محاولات متبقية
    if (resendsLeft > 0) {
      if (resendCooldown > 0) {
        if (resendBtn) {
          resendBtn.disabled = true;
          resendBtn.setAttribute('disabled', 'disabled');
          resendBtn.classList.add('is-disabled');
          resendBtn.classList.remove('btn-primary');
          resendBtn.classList.add('btn-outline');
        }
        if (resendBtnText) {
          resendBtnText.innerHTML = '<i class="fa-solid fa-clock" style="margin-left: 4px;"></i> إعادة إرسال الرمز (' + formatTime(resendCooldown) + ')';
        }
        resendCooldown--;
      } else {
        if (resendBtn) {
          resendBtn.disabled = false;
          resendBtn.removeAttribute('disabled');
          resendBtn.removeAttribute('aria-disabled');
          resendBtn.classList.remove('is-disabled', 'is-exhausted');
          resendBtn.classList.remove('btn-outline');
          resendBtn.classList.add('btn-primary');
        }
        if (resendBtnText) {
          resendBtnText.innerHTML = '<i class="fa-solid fa-arrows-rotate" style="margin-left: 4px;"></i> إعادة إرسال الرمز (متبقي ' + resendsLeft + ')';
        }
      }
    } else {
      // تثبيت حالة التعطيل لمنع أي ضغط
      if (resendBtn) {
        resendBtn.disabled = true;
        resendBtn.setAttribute('disabled', 'disabled');
        resendBtn.classList.add('is-disabled', 'is-exhausted');
      }
    }

    if (remainingSeconds <= 0 && (resendsLeft <= 0 || resendCooldown <= 0)) {
      clearInterval(timerInterval);
    }
  }

  updateTimers();
  var timerInterval = setInterval(updateTimers, 1000);
});
