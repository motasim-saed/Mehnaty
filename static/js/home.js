/**
 * home.js — عدادات الإحصائيات في الصفحة الرئيسية.
 * مستخرج من templates/home.html
 */
document.addEventListener('DOMContentLoaded', function () {
  function animateCount(el, target, duration) {
    var startTime = null;
    function step(ts) {
      if (!startTime) startTime = ts;
      var p = Math.min((ts - startTime) / duration, 1);
      var ease = 1 - Math.pow(1 - p, 3);
      el.textContent = Math.floor(ease * target).toLocaleString('ar-SA');
      if (p < 1) requestAnimationFrame(step);
    }
    requestAnimationFrame(step);
  }

  function runAll() {
    document.querySelectorAll('.lp-stat-num[data-target]').forEach(function (el) {
      animateCount(el, parseInt(el.dataset.target, 10) || 0, 1500);
    });
  }

  var fired = false;
  var strip = document.querySelector('.lp-stats-section');
  if (strip && 'IntersectionObserver' in window) {
    var obs = new IntersectionObserver(function (entries) {
      entries.forEach(function (e) {
        if (e.isIntersecting && !fired) {
          fired = true;
          runAll();
        }
      });
    }, { threshold: 0.15 });
    obs.observe(strip);
  } else if (strip) {
    document.querySelectorAll('.lp-stat-num[data-target]').forEach(function (el) {
      el.textContent = (parseInt(el.dataset.target, 10) || 0).toLocaleString('ar-SA');
    });
  }
});
