/**
 * worker_register.js — منطق تسجيل العامل (مهني / أكاديمي).
 * مستخرج من templates/accounts/register_worker.html
 */
document.addEventListener('DOMContentLoaded', function () {
  function bindPreview(inputId, previewId) {
    var input = document.getElementById(inputId);
    var preview = document.getElementById(previewId);
    if (input && preview) {
      input.setAttribute('accept', 'image/*');
      input.addEventListener('change', function () {
        var f = input.files && input.files[0];
        if (!f) return;
        if (f.size > 5 * 1024 * 1024) {
          alert('حجم الصورة كبير — الحد الأقصى 5MB');
          input.value = '';
          return;
        }
        var url = URL.createObjectURL(f);
        preview.innerHTML = '<img class="js-preview-img-lg" src="' + url + '" alt="معاينة">';
      });
    }
  }
  bindPreview('id_id_image', 'idPreview');
  bindPreview('id_profile_picture', 'profilePreview');

  var cv = document.getElementById('id_cv_file');
  if (cv) {
    cv.setAttribute('accept', '.pdf,.doc,.docx');
    cv.addEventListener('change', function () {
      var f = cv.files && cv.files[0];
      if (f && f.size > 10 * 1024 * 1024) {
        alert('حجم السيرة الذاتية كبير — الحد الأقصى 10MB');
        cv.value = '';
      }
    });
  }

  var selectionOrder = [];
  var profGrid = document.getElementById('professionsGrid');
  if (profGrid) {
    var checkboxes = profGrid.querySelectorAll('input[type="checkbox"]');
    checkboxes.forEach(function (cb) { if (cb.checked) selectionOrder.push(cb); });
    updateBadges();
    updateOtherHint();
    checkboxes.forEach(function (cb) {
      cb.addEventListener('change', function () {
        if (this.checked) {
          if (selectionOrder.length >= 3) {
            this.checked = false;
            alert('يمكنك اختيار 3 مهن كحد أقصى');
            return;
          }
          selectionOrder.push(this);
        } else {
          var idx = selectionOrder.indexOf(this);
          if (idx !== -1) selectionOrder.splice(idx, 1);
        }
        updateBadges();
        updateOtherHint();
      });
    });
    function updateOtherHint() {
      var hint = document.getElementById('otherProfessionHint');
      if (!hint) return;
      var hasOther = selectionOrder.some(function (cb) {
        var chip = cb.closest('.profession-chip');
        var label = chip ? chip.querySelector('.chip-label') : null;
        return label && label.textContent.indexOf('أخر') !== -1;
      });
      hint.classList.toggle('is-hidden', !hasOther);
    }
    function updateBadges() {
      profGrid.querySelectorAll('.profession-chip').forEach(function (chip) {
        var badge = chip.querySelector('.chip-rank-badge');
        var cb = chip.querySelector('input[type="checkbox"]');
        if (cb && cb.checked) chip.classList.add('is-selected');
        else {
          chip.classList.remove('is-selected', 'is-primary');
          if (badge) { badge.classList.add('is-hidden'); badge.textContent = ''; }
        }
      });
      selectionOrder.forEach(function (cb, index) { var chip = cb.closest('.profession-chip');
        if (!chip) return;
        var badge = chip.querySelector('.chip-rank-badge');
        if (!badge) return;
        badge.classList.remove('is-hidden');
        if (index === 0) { chip.classList.add('is-primary'); badge.className = 'chip-rank-badge badge-primary'; badge.textContent = 'الرئيسية'; }
        else if (index === 1) { badge.className = 'chip-rank-badge badge-sec2'; badge.textContent = 'إضافية (2)'; }
        else if (index === 2) { badge.className = 'chip-rank-badge badge-sec3'; badge.textContent = 'إضافية (3)'; }
      });
    }
  }

  /* شبكة التخصصات الأكاديمية — تخصص واحد أو اثنان كحد أقصى */
  var specOrder = [];
  var specsGrid = document.getElementById('specsGrid');
  if (specsGrid) {
    var specBoxes = specsGrid.querySelectorAll('input[type="checkbox"]');
    specBoxes.forEach(function (cb) { if (cb.checked) specOrder.push(cb); });
    updateSpecBadges();
    updateOtherSpecHint();
    specBoxes.forEach(function (cb) {
      cb.addEventListener('change', function () {
        if (this.checked) {
          if (specOrder.length >= 2) {
            this.checked = false;
            alert('يمكنك اختيار تخصصين كحد أقصى');
            return;
          }
          specOrder.push(this);
        } else {
          var idx = specOrder.indexOf(this);
          if (idx !== -1) specOrder.splice(idx, 1);
        }
        updateSpecBadges();
        updateOtherSpecHint();
      });
    });
    function updateOtherSpecHint() {
      var hint = document.getElementById('otherSpecHint');
      if (!hint) return;
      var hasOther = specOrder.some(function (cb) {
        var chip = cb.closest('.profession-chip');
        var label = chip ? chip.querySelector('.chip-label') : null;
        return label && label.textContent.indexOf('آخر') !== -1;
      });
      hint.classList.toggle('is-hidden', !hasOther);
    }
    function updateSpecBadges() {
      specsGrid.querySelectorAll('.profession-chip').forEach(function (chip) {
        var badge = chip.querySelector('.chip-rank-badge');
        var cb = chip.querySelector('input[type="checkbox"]');
        if (cb && cb.checked) chip.classList.add('is-selected');
        else {
          chip.classList.remove('is-selected', 'is-primary');
          if (badge) { badge.classList.add('is-hidden'); badge.textContent = ''; }
        }
      });
      specOrder.forEach(function (cb, index) {
        var chip = cb.closest('.profession-chip');
        if (!chip) return;
        var badge = chip.querySelector('.chip-rank-badge');
        if (!badge) return;
        badge.classList.remove('is-hidden');
        if (index === 0) { chip.classList.add('is-primary'); badge.className = 'chip-rank-badge badge-primary'; badge.textContent = 'الأساسي'; }
        else if (index === 1) { badge.className = 'chip-rank-badge badge-sec2'; badge.textContent = 'ثانٍ (2)'; }
      });
    }
  }
});
