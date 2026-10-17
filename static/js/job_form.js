/**
 * job_form.js — إظهار/إخفاء الفترة الثانية + قسم التدريس حسب نوع الوظيفة.
 * قسم التدريس يظهر فقط عندما تكون الوظيفة المختارة تدريسية (معلم/محاضر).
 */
document.addEventListener('DOMContentLoaded', function () {
  var toggle = document.getElementById('id_is_two_shifts');
  var block = document.getElementById('secondShiftBlock');
  function refreshShifts() {
    if (!toggle || !block) return;
    block.classList.toggle('is-hidden', !toggle.checked);
  }
  if (toggle) {
    toggle.addEventListener('change', refreshShifts);
    refreshShifts();
  }

  var roleSelect = document.getElementById('id_activity_role');
  var teachingBlock = document.getElementById('teachingBlock');
  // شاشة المؤسسة بزرّي (موظفين/معلمين): الظهور يحدده السيرفر — لا تتدخل
  var teachingLocked = !!(teachingBlock && !teachingBlock.classList.contains('is-hidden'));
  var teachingMap = {};
  try {
    var raw = document.getElementById('teaching-map');
    teachingMap = raw ? JSON.parse(raw.textContent) : {};
  } catch (e) { teachingMap = {}; }
  function refreshTeaching() {
    if (!roleSelect || !teachingBlock || teachingLocked) return;
    var isTeaching = !!teachingMap[String(roleSelect.value)];
    teachingBlock.classList.toggle('is-hidden', !isTeaching);
  }
  if (roleSelect) {
    roleSelect.addEventListener('change', refreshTeaching);
    refreshTeaching();
  }
});
