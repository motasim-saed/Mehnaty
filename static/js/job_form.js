/**
 * job_form.js — إظهار/إخفاء الفترة الثانية حسب زر "دوام فترتين".
 */
document.addEventListener('DOMContentLoaded', function () {
  var toggle = document.getElementById('id_is_two_shifts');
  var block = document.getElementById('secondShiftBlock');
  function refresh() {
    if (!toggle || !block) return;
    block.classList.toggle('is-hidden', !toggle.checked);
  }
  if (toggle) {
    toggle.addEventListener('change', refresh);
    refresh();
  }
});
