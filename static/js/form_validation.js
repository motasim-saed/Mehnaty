/**
 * form_validation.js
 * ------------------
 * تحقق فوري من نماذج إنشاء الحساب (عامل / محل / مؤسسة) قبل الإرسال:
 * - يمنع إرسال النموذج إذا كانت هناك حقول إلزامية ناقصة.
 * - يعرض رسالة خطأ عربية بجوار الحقل.
 * - يمرّر الصفحة تلقائياً إلى أول خطأ ويضع المؤشر عليه.
 * - لا يعيد تعيين النموذج أبداً، فتبقى كل البيانات المدخلة محفوظة.
 * - عند عودة أخطاء من الخادم يمرّر الصفحة إلى أول خطأ أيضاً.
 */
(function () {
  'use strict';

  var FORM_SELECTOR = '#workerRegisterForm, #shopRegisterForm, #institutionRegisterForm';
  var currentYear = new Date().getFullYear();

  var MSG = {
    required: 'هذا الحقل مطلوب.',
    select: 'يرجى الاختيار من القائمة.',
    radio: 'يرجى اختيار أحد الخيارات.',
    checkboxes: 'يرجى اختيار خيار واحد على الأقل.',
    file: 'يرجى رفع الملف المطلوب.',
    image: 'الملف يجب أن يكون صورة (JPG / PNG / WEBP).',
    imageSize: 'حجم الصورة كبير — الحد الأقصى 5MB.',
    cvType: 'السيرة الذاتية يجب أن تكون PDF أو Word.',
    cvSize: 'حجم السيرة الذاتية كبير — الحد الأقصى 10MB.',
    phone: 'رقم الهاتف غير صحيح — أدخل 7 إلى 15 رقماً.',
    nationalId: 'رقم البطاقة غير صحيح — أدخل أرقاماً فقط (6 إلى 20 رقماً).',
    age: 'العمر يجب أن يكون بين 15 و 100.',
    experience: 'سنوات الخبرة يجب أن تكون بين 0 و 60.',
    university: 'يرجى إدخال اسم الجامعة.',
    graduationYear: 'سنة التخرج مطلوبة — أو حدد خيار «مازلت أدرس».',
    graduationRange: 'سنة التخرج يجب أن تكون بين 1960 و ' + currentYear + '.',
    locationShop: 'يرجى تحديد موقع المحل على الخريطة أو كتابة العنوان الوصفي.',
    locationInstitution: 'يرجى تحديد موقع المؤسسة على الخريطة أو كتابة العنوان الوصفي.',
    maxProfessions: 'يمكنك اختيار 3 مهن كحد أقصى.',
    maxSpecializations: 'يمكنك اختيار تخصصين كحد أقصى.',
    specializationsCollege: 'التخصصات المختارة لا تنتمي إلى الكلية المحددة.',
    typeMismatch: 'القيمة المدخلة غير صحيحة.',
    pattern: 'القيمة المدخلة غير صحيحة.',
    invalidValue: 'القيمة المدخلة غير صحيحة.'
  };

  var ARABIC_DIGITS = '٠١٢٣٤٥٦٧٨٩';
  var PERSIAN_DIGITS = '۰۱۲۳۴۵۶۷۸۹';

  function normalizeDigits(value) {
    return String(value || '').replace(/[٠-٩۰-۹]/g, function (digit) {
      var index = ARABIC_DIGITS.indexOf(digit);
      if (index === -1) index = PERSIAN_DIGITS.indexOf(digit);
      return index === -1 ? digit : String(index);
    });
  }

  function normalizePhone(value) {
    return normalizeDigits(value).replace(/[\s\-()]/g, '');
  }

  function getContainer(el) {
    if (!el || !el.closest) return null;

    var group = el.closest('.form-group, .upload-field-item');
    if (group) return group;

    var section = el.closest('#professionsSection, #specsSection');
    if (section) return section;

    var grid = el.closest('.professions-checkbox-grid, .selection-grid');
    if (grid) return grid.parentElement || grid;

    return el.parentElement;
  }

  function isImageInput(el) {
    return ['id_image', 'profile_picture', 'shop_image', 'institution_image'].indexOf(el.name) !== -1;
  }

  function isRequiredCheckboxGroup(name) {
    return name === 'professions' || name === 'specializations';
  }

  function isMultiCheckboxGroup(name, elements) {
    var count = 0;
    for (var i = 0; i < elements.length; i++) {
      if (elements[i].name === name && elements[i].type === 'checkbox') count++;
    }
    return count > 1;
  }

  function hasLocation(form) {
    var lat = form.querySelector('#id_latitude');
    var lng = form.querySelector('#id_longitude');
    if (lat && lng && lat.value.trim() !== '' && lng.value.trim() !== '') return true;

    var link = form.querySelector('#id_maps_link');
    if (link && link.value.trim()) {
      var match = link.value.match(/(-?\d+\.\d{3,})[,\s/]+(-?\d+\.\d{3,})/);
      if (match) {
        var latNum = parseFloat(match[1]);
        var lngNum = parseFloat(match[2]);
        if (latNum >= -90 && latNum <= 90 && lngNum >= -180 && lngNum <= 180) return true;
      }
    }
    return false;
  }

  function nativeMessage(el) {
    var v = el.validity || {};
    if (v.valueMissing) {
      if (el.tagName === 'SELECT') return MSG.select;
      if (el.type === 'radio') return MSG.radio;
      if (el.type === 'file') return MSG.file;
      if (el.type === 'checkbox') return MSG.checkboxes;
      return MSG.required;
    }
    if (v.typeMismatch) return MSG.typeMismatch;
    if (v.patternMismatch) return MSG.pattern;
    if (v.tooShort) return 'الحد الأدنى لعدد الأحرف هو ' + el.minLength + '.';
    if (v.tooLong) return 'الحد الأقصى لعدد الأحرف هو ' + el.maxLength + '.';
    if (v.rangeUnderflow) return 'القيمة يجب ألا تقل عن ' + el.min + '.';
    if (v.rangeOverflow) return 'القيمة يجب ألا تزيد عن ' + el.max + '.';
    if (v.stepMismatch || v.badInput) return MSG.invalidValue;
    return MSG.invalidValue;
  }

  function addIssue(issues, field, message, elements) {
    if (!field) return;
    issues.push({
      field: field,
      message: message,
      elements: elements && elements.length ? elements : [field]
    });
  }

  function collectIssues(form) {
    var issues = [];
    var elements = Array.prototype.slice.call(form.querySelectorAll('input, select, textarea'));
    var seen = {};

    elements.forEach(function (el) {
      var name = el.name || '';
      var type = (el.type || '').toLowerCase();

      if (!name || el.disabled || type === 'hidden') return;

      if (type === 'radio') {
        var radioKey = 'r:' + name;
        if (seen[radioKey]) return;
        seen[radioKey] = true;

        var radios = elements.filter(function (x) { return x.name === name && x.type === 'radio'; });
        var radioRequired = name === 'gender' || radios.some(function (r) { return r.required; });
        var radioChecked = radios.some(function (r) { return r.checked; });

        if (radioRequired && !radioChecked) addIssue(issues, radios[0], MSG.radio, radios);
        return;
      }

      if (type === 'checkbox') {
        if (!isMultiCheckboxGroup(name, elements)) return;

        var checkboxKey = 'c:' + name;
        if (seen[checkboxKey]) return;
        seen[checkboxKey] = true;

        var boxes = elements.filter(function (x) { return x.name === name && x.type === 'checkbox'; });
        var checkedBoxes = boxes.filter(function (b) { return b.checked; });
        var groupRequired = isRequiredCheckboxGroup(name) || boxes.some(function (b) { return b.required; });

        if (groupRequired && checkedBoxes.length === 0) {
          addIssue(issues, boxes[0], MSG.checkboxes, boxes);
        } else if (name === 'professions' && checkedBoxes.length > 3) {
          addIssue(issues, boxes[0], MSG.maxProfessions, boxes);
        } else if (name === 'specializations') {
          if (checkedBoxes.length > 2) {
            addIssue(issues, boxes[0], MSG.maxSpecializations, boxes);
          } else {
            var collegeSelect = form.querySelector('select[name="college"]');
            if (collegeSelect && collegeSelect.value) {
              var hasMismatch = checkedBoxes.some(function (box) {
                var chip = box.closest('.spec-chip');
                var chipCollege = chip ? chip.getAttribute('data-college') : '';
                return chipCollege && chipCollege !== collegeSelect.value;
              });
              if (hasMismatch) addIssue(issues, boxes[0], MSG.specializationsCollege, boxes);
            }
          }
        }
        return;
      }

      if (type === 'file') {
        var files = el.files;
        var hasFile = files && files.length > 0;

        if (el.required && !hasFile) {
          addIssue(issues, el, MSG.file);
          return;
        }

        if (hasFile) {
          var file = files[0];
          var imageField = isImageInput(el);

          if (imageField && file.type && file.type.indexOf('image/') !== 0) {
            addIssue(issues, el, MSG.image);
            return;
          }
          if (imageField && file.size > 5 * 1024 * 1024) {
            addIssue(issues, el, MSG.imageSize);
            return;
          }
          if (el.name === 'cv_file') {
            var fileName = (file.name || '').toLowerCase();
            if (!/\.(pdf|doc|docx)$/.test(fileName)) {
              addIssue(issues, el, MSG.cvType);
              return;
            }
            if (file.size > 10 * 1024 * 1024) {
              addIssue(issues, el, MSG.cvSize);
              return;
            }
          }
        }
        return;
      }

      var value = (el.value || '').trim();

      if (name === 'phone' || name === 'whatsapp' || name === 'referrer_phone') {
        if (el.required && !value) {
          addIssue(issues, el, MSG.required);
          return;
        }
        if (value && !/^\+?\d{7,15}$/.test(normalizePhone(value))) {
          addIssue(issues, el, MSG.phone);
          return;
        }
        return;
      }

      if (name === 'national_id') {
        if (el.required && !value) {
          addIssue(issues, el, MSG.required);
          return;
        }
        if (value && !/^\d{6,20}$/.test(normalizePhone(value))) {
          addIssue(issues, el, MSG.nationalId);
          return;
        }
        return;
      }

      if (name === 'age' && value) {
        var age = parseInt(normalizeDigits(value), 10);
        if (isNaN(age) || age < 15 || age > 100) {
          addIssue(issues, el, MSG.age);
          return;
        }
        return;
      }

      if (name === 'experience_years') {
        if (el.required && !value) {
          addIssue(issues, el, MSG.required);
          return;
        }
        if (value) {
          var experience = parseInt(normalizeDigits(value), 10);
          if (isNaN(experience) || experience < 0 || experience > 60) {
            addIssue(issues, el, MSG.experience);
            return;
          }
        }
        return;
      }

      if (name === 'university') {
        if (el.required && !value) {
          addIssue(issues, el, MSG.required);
          return;
        }
        if (value && value.length < 2) {
          addIssue(issues, el, MSG.university);
          return;
        }
        return;
      }

      if (name === 'graduation_year') {
        var studying = form.querySelector('input[name="is_studying"]');
        if (studying && studying.checked) return;

        if (!value) {
          addIssue(issues, el, MSG.graduationYear);
          return;
        }
        var year = parseInt(normalizeDigits(value), 10);
        if (isNaN(year) || year < 1960 || year > currentYear) {
          addIssue(issues, el, MSG.graduationRange);
          return;
        }
        return;
      }

      var textLike = type === 'text' || type === 'tel' || type === 'email' ||
        type === 'url' || type === 'password' || type === 'number' || el.tagName === 'TEXTAREA';

      if (el.required && textLike && !value) {
        addIssue(issues, el, MSG.required);
        return;
      }

      if (!el.validity.valid) {
        addIssue(issues, el, nativeMessage(el));
      }
    });

    if (form.id === 'shopRegisterForm' || form.id === 'institutionRegisterForm') {
      var address = form.querySelector('#id_address');
      var hasAddress = address && address.value.trim() !== '';

      if (!hasLocation(form) && !hasAddress) {
        addIssue(
          issues,
          address || form.querySelector('#id_maps_link'),
          form.id === 'shopRegisterForm' ? MSG.locationShop : MSG.locationInstitution
        );
      }
    }

    return issues;
  }

  function markInvalid(el) {
    if (!el) return;
    el.classList.add('is-invalid');
    el.setAttribute('aria-invalid', 'true');

    var box = el.closest('.upload-id-box');
    if (box) box.classList.add('is-invalid-box');

    var chip = el.closest('.select-option-card, .profession-chip');
    if (chip) chip.classList.add('is-invalid-chip');
  }

  function clearElementState(el) {
    if (!el) return;
    el.classList.remove('is-invalid');
    el.removeAttribute('aria-invalid');

    var box = el.closest('.upload-id-box');
    if (box) box.classList.remove('is-invalid-box');

    var chip = el.closest('.select-option-card, .profession-chip');
    if (chip) chip.classList.remove('is-invalid-chip');
  }

  function showIssue(issue) {
    var container = getContainer(issue.field);
    if (!container) return;

    var hasFieldGroup = issue.field.closest('.form-group, .upload-field-item');
    var isGroup = issue.elements.length > 1;

    if (!isGroup && !hasFieldGroup) {
      var sibling = issue.field.nextElementSibling;
      while (sibling && (sibling.classList.contains('js-validation-error') || sibling.classList.contains('field-error'))) {
        var next = sibling.nextElementSibling;
        sibling.remove();
        sibling = next;
      }
    } else {
      container.classList.add('has-validation-error');
      Array.prototype.forEach.call(container.querySelectorAll('.js-validation-error, .field-error'), function (old) {
        old.remove();
      });
    }

    issue.elements.forEach(markInvalid);

    var error = document.createElement('div');
    error.className = 'field-error js-validation-error has-validation-error';
    error.setAttribute('role', 'alert');
    error.textContent = issue.message;

    if (!isGroup && !hasFieldGroup) {
      issue.field.insertAdjacentElement('afterend', error);
    } else {
      container.appendChild(error);
    }

    issue.errorEl = error;
  }

  function clearClientIssues(form) {
    Array.prototype.forEach.call(form.querySelectorAll('.js-validation-error'), function (el) {
      el.remove();
    });

    Array.prototype.forEach.call(
      form.querySelectorAll('.is-invalid, .is-invalid-box, .is-invalid-chip, .has-validation-error'),
      function (el) {
        el.classList.remove('is-invalid', 'is-invalid-box', 'is-invalid-chip', 'has-validation-error');
      }
    );

    Array.prototype.forEach.call(form.querySelectorAll('[aria-invalid="true"]'), function (el) {
      el.removeAttribute('aria-invalid');
    });
  }

  function focusWithoutScroll(el) {
    if (!el || typeof el.focus !== 'function') return;
    try {
      el.focus({ preventScroll: true });
    } catch (e) {
      try { el.focus(); } catch (ignore) { /* تجاهل */ }
    }
  }

  function scrollToFirstIssue(issues) {
    if (!issues.length) return;

    var first = issues[0];
    var container = getContainer(first.field) || first.field;
    var scrollTarget = first.errorEl || container;
    if (!scrollTarget) return;

    container.classList.add('has-validation-error');

    if (typeof scrollTarget.scrollIntoView === 'function') {
      scrollTarget.scrollIntoView({ behavior: 'smooth', block: 'center' });
    }

    var focusTarget = first.field;
    if (focusTarget && ['radio', 'checkbox', 'file', 'hidden'].indexOf(focusTarget.type) !== -1) {
      focusTarget = null;
    }

    setTimeout(function () {
      focusWithoutScroll(focusTarget);
    }, 350);
  }

  function handleFieldChange(e) {
    var form = e.currentTarget;
    var el = e.target;
    if (!el || !el.name) return;

    var name = el.name;
    Array.prototype.forEach.call(form.elements, function (item) {
      if (item.name === name) clearElementState(item);
    });

    var fieldGroup = el.closest('.form-group, .upload-field-item');
    var groupSection = el.closest('#professionsSection, #specsSection');
    var scope = fieldGroup || groupSection;

    if (scope) {
      scope.classList.remove('has-validation-error');
      Array.prototype.forEach.call(scope.querySelectorAll('.js-validation-error, .field-error'), function (old) {
        old.remove();
      });
    } else {
      var sibling = el.nextElementSibling;
      while (sibling && (sibling.classList.contains('js-validation-error') || sibling.classList.contains('field-error'))) {
        var next = sibling.nextElementSibling;
        sibling.remove();
        sibling = next;
      }
    }

    if (name === 'is_studying') {
      var gradYear = form.querySelector('input[name="graduation_year"]');
      if (gradYear) {
        clearElementState(gradYear);
        var gradContainer = getContainer(gradYear);
        if (gradContainer) {
          gradContainer.classList.remove('has-validation-error');
          Array.prototype.forEach.call(
            gradContainer.querySelectorAll('.js-validation-error, .field-error'),
            function (old) { old.remove(); }
          );
        }
      }
    }
  }

  function handleSubmit(e) {
    var form = e.currentTarget;
    var issues = collectIssues(form);

    if (issues.length) {
      e.preventDefault();
      e.stopPropagation();

      if (typeof window.hideGlobalLoader === 'function') {
        window.hideGlobalLoader();
      }

      clearClientIssues(form);
      issues.forEach(showIssue);
      scrollToFirstIssue(issues);

      form.dataset.submitting = 'false';
      return;
    }

    clearClientIssues(form);

    if (typeof window.mehnatyHandleRegisterChannelChoice === 'function') {
      if (window.mehnatyHandleRegisterChannelChoice(form)) {
        e.preventDefault();
        e.stopPropagation();
        if (typeof window.hideGlobalLoader === 'function') {
          window.hideGlobalLoader();
        }
        form.dataset.submitting = 'false';
        return;
      }
    }
  }

  function bindForm(form) {
    if (!form || form.dataset.validationBound === '1') return;

    form.dataset.validationBound = '1';
    form.setAttribute('novalidate', 'novalidate');
    form.addEventListener('submit', handleSubmit);
    form.addEventListener('input', handleFieldChange);
    form.addEventListener('change', handleFieldChange);
  }

  function scrollToServerError() {
    var forms = document.querySelectorAll(FORM_SELECTOR);

    for (var i = 0; i < forms.length; i++) {
      var form = forms[i];
      var error = form.querySelector('.field-error, .alert-error');
      if (!error) continue;

      var container = error.closest('.form-group, .upload-field-item, .form-section') || error;
      error.classList.add('has-validation-error');

      if (typeof error.scrollIntoView === 'function') {
        error.scrollIntoView({ behavior: 'smooth', block: 'center' });
      }

      var focusable = container.querySelector(
        'input:not([type="hidden"]):not([disabled]), select:not([disabled]), textarea:not([disabled])'
      );
      setTimeout(function () {
        focusWithoutScroll(focusable);
      }, 400);

      return;
    }

    var globalAlert = document.querySelector('main .alert-error');
    if (globalAlert && typeof globalAlert.scrollIntoView === 'function') {
      globalAlert.scrollIntoView({ behavior: 'smooth', block: 'center' });
    }
  }

  function init() {
    Array.prototype.forEach.call(document.querySelectorAll(FORM_SELECTOR), bindForm);
    setTimeout(scrollToServerError, 120);
  }

  if (window.__mehnatyFormValidationLoaded) {
    if (typeof window.__mehnatyFormValidationInit === 'function') {
      window.__mehnatyFormValidationInit();
    }
    return;
  }

  window.__mehnatyFormValidationLoaded = true;
  window.__mehnatyFormValidationInit = init;

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', init);
  } else {
    init();
  }

  document.addEventListener('htmx:afterSwap', function () {
    setTimeout(init, 60);
  });
})();
