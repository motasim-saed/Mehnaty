/**
 * base.js
 * ------
 * منطق القالب الأساسي: السنة، ScrollSpy، Prefetch الفوري.
 * مستخرج من templates/base.html — لا يوجد أي HTML/CSS هنا.
 */
(function () {
  var y = document.getElementById('year');
  if (y) y.textContent = new Date().getFullYear();

  // ========================================================
  // طبقة الطلبات الموحدة: مهلة قصوى 25 ثانية لكل طلب
  // ========================================================
  var REQUEST_TIMEOUT_MS = 35000;
  var CSRF_COOKIE_NAME = 'mehnaty_csrftoken';

  window.mehnatyRequestTimeout = REQUEST_TIMEOUT_MS;

  window.mehnatyGetCsrfToken = function () {
    var input = document.querySelector('[name=csrfmiddlewaretoken]');
    if (input && input.value) return input.value;
    var match = document.cookie.match(new RegExp('(?:^|;\\s*)' + CSRF_COOKIE_NAME + '=([^;]+)'));
    if (!match) match = document.cookie.match(/(?:^|;\s*)csrftoken=([^;]+)/);
    return match ? decodeURIComponent(match[1]) : '';
  };

  window.mehnatyDebounce = function (fn, wait) {
    var timer = null;
    return function () {
      var ctx = this;
      var args = arguments;
      if (timer) clearTimeout(timer);
      timer = setTimeout(function () {
        timer = null;
        fn.apply(ctx, args);
      }, wait || 300);
    };
  };

  window.mehnatyToast = function (message, type, key) {
    if (!message) return;
    var container = document.getElementById('toastContainer');
    if (!container) {
      container = document.createElement('div');
      container.id = 'toastContainer';
      container.className = 'toast-container';
      container.setAttribute('role', 'alert');
      container.setAttribute('aria-live', 'polite');
      document.body.appendChild(container);
    }
    if (key && container.querySelector('[data-toast-key="' + key + '"]')) return;

    var kind = type || 'error';
    var icon = kind === 'success' ? 'fa-circle-check'
      : kind === 'warning' ? 'fa-triangle-exclamation'
      : kind === 'info' ? 'fa-circle-info' : 'fa-circle-xmark';

    var toast = document.createElement('div');
    toast.className = 'toast-item toast-' + kind;
    if (key) toast.setAttribute('data-toast-key', key);
    toast.innerHTML =
      '<span class="toast-icon"><i class="fa-solid ' + icon + '"></i></span>' +
      '<span class="toast-msg"></span>' +
      '<button class="toast-close" type="button" aria-label="إغلاق">&times;</button>';
    toast.querySelector('.toast-msg').textContent = message;
    container.appendChild(toast);

    requestAnimationFrame(function () { toast.classList.add('toast-show'); });
    var dismiss = function () {
      toast.classList.add('toast-hide');
      setTimeout(function () {
        if (toast.parentNode) toast.parentNode.removeChild(toast);
      }, 400);
    };
    toast.querySelector('.toast-close').addEventListener('click', dismiss);
    setTimeout(dismiss, 7000);
  };

  window.mehnatyNotifyTimeout = function () {
    window.mehnatyToast(
      'استغرق الطلب أكثر من 35 ثانية، تم إيقاف الانتظار. حاول مرة أخرى أو تحقق من اتصالك بالإنترنت.',
      'warning',
      'request-timeout'
    );
  };

  window.mehnatyFetch = function (url, options, settings) {
    options = options || {};
    settings = settings || {};
    var timeout = settings.timeout || REQUEST_TIMEOUT_MS;
    var controller = ('AbortController' in window) ? new AbortController() : null;
    var timedOut = false;
    var timer = null;

    var headers = Object.assign({}, options.headers || {});
    if (settings.csrf) {
      var token = window.mehnatyGetCsrfToken();
      if (token) headers['X-CSRFToken'] = token;
    }
    var init = Object.assign({}, options, { headers: headers });
    if (controller) init.signal = controller.signal;

    return new Promise(function (resolve, reject) {
      if (controller) {
        timer = setTimeout(function () {
          timedOut = true;
          controller.abort();
          if (!settings.silentTimeout) window.mehnatyNotifyTimeout();
          if (typeof settings.onTimeout === 'function') settings.onTimeout();
        }, timeout);
      }

      fetch(url, init)
        .then(function (res) { resolve(res); })
        .catch(function (err) {
          if (timedOut) {
            var timeoutError = new Error('Request timeout');
            timeoutError.name = 'TimeoutError';
            reject(timeoutError);
          } else {
            reject(err);
          }
        })
        .finally(function () {
          if (timer) clearTimeout(timer);
        });
    });
  };

  // تفعيل التمييز التلقائي للقسم النشط أثناء التمرير
  var sectionDefs = [
    { id: 'lp-hero', el: document.getElementById('lp-hero') },
    { id: 'about-platform', el: document.getElementById('about-platform') },
    { id: 'how-it-works', el: document.getElementById('how-it-works') },
    { id: 'about-us', el: document.getElementById('about-us') },
    { id: 'contact-us', el: document.getElementById('contact-us') }
  ];
  var validSections = sectionDefs.filter(function (s) { return s.el !== null; });

  if (validSections.length > 0) {
    var navItems = document.querySelectorAll('[data-nav-section]');
    function updateScrollSpy() {
      var scrollY = window.pageYOffset || document.documentElement.scrollTop;
      var windowHeight = window.innerHeight;
      var docHeight = document.documentElement.scrollHeight;
      var activeId = validSections[0].id;

      if (windowHeight + scrollY >= docHeight - 70) {
        activeId = validSections[validSections.length - 1].id;
      } else {
        var offset = 140;
        for (var i = 0; i < validSections.length; i++) {
          var top = validSections[i].el.getBoundingClientRect().top + scrollY;
          if (scrollY >= top - offset) {
            activeId = validSections[i].id;
          }
        }
      }

      navItems.forEach(function (item) {
        if (item.getAttribute('data-nav-section') === activeId) {
          item.classList.add('active');
        } else {
          item.classList.remove('active');
        }
      });
    }

    var ticking = false;
    window.addEventListener('scroll', function () {
      if (!ticking) {
        window.requestAnimationFrame(function () {
          updateScrollSpy();
          ticking = false;
        });
        ticking = true;
      }
    }, { passive: true });

    updateScrollSpy();
  }

  // Prefetch خفيف: يعمل فقط خارج وضع HTMX وبالصفحة الظاهرة لتجنب الطلبات المزدوجة
  var prefetched = new Set();
  function prefetch(url) {
    if (!url || prefetched.has(url) || url.startsWith('#') || url.startsWith('javascript:')) return;
    prefetched.add(url);
    var link = document.createElement('link');
    link.rel = 'prefetch';
    link.href = url;
    document.head.appendChild(link);
  }

  document.addEventListener('mouseover', function (e) {
    if (document.hidden) return;
    if (document.body && document.body.hasAttribute('hx-boost')) return;
    var a = e.target.closest('a');
    if (a && a.origin === window.location.origin && !a.hash && !a.hasAttribute('download')) {
      prefetch(a.href);
    }
  }, { passive: true });

  // ========================================================
  // شارة وشاشة الانتظار الشاملة وتجميد الشاشة (Global Loading Overlay)
  // ========================================================
  var overlay = document.getElementById('global-loading-overlay');
  var overlayTitle = document.getElementById('global-loading-title');
  var overlayDesc = document.getElementById('global-loading-desc');
  var loaderTimer = null;
  var activeSubmitForm = null;

  window.showGlobalLoader = function (customTitle, customDesc, form) {
    if (!overlay) overlay = document.getElementById('global-loading-overlay');
    if (!overlay) return;
    if (customTitle && overlayTitle) overlayTitle.textContent = customTitle;
    if (customDesc && overlayDesc) overlayDesc.textContent = customDesc;
    overlay.classList.add('active');
    overlay.setAttribute('aria-hidden', 'false');
    document.body.style.overflow = 'hidden';

    if (loaderTimer) clearTimeout(loaderTimer);
    if (form) activeSubmitForm = form;
    loaderTimer = setTimeout(function () {
      var timedOutForm = activeSubmitForm;
      var hasFiles = false;
      if (timedOutForm && timedOutForm.enctype === 'multipart/form-data') {
        var fileInputs = timedOutForm.querySelectorAll('input[type="file"]');
        hasFiles = Array.prototype.some.call(fileInputs, function (inp) {
          return inp.files && inp.files.length > 0;
        });
      }

      // النماذج النصية العادية (بدون رفع ملفات) لا نوقفها عبر window.stop() حتى لا يُلغى التحويل والإنترنت بطيء
      if (timedOutForm && !hasFiles) {
        if (overlayDesc) {
          overlayDesc.textContent = 'الاتصال بالإنترنت بطيء، جاري إتمام الطلب... يرجى الانتظار قليلاً';
        }
        return;
      }

      window.hideGlobalLoader();
      window.mehnatyNotifyTimeout();
      if (timedOutForm && typeof window.stop === 'function') {
        var boosted = document.body && document.body.hasAttribute('hx-boost')
          && timedOutForm.getAttribute('hx-boost') !== 'false';
        if (!boosted) window.stop();
      }
    }, REQUEST_TIMEOUT_MS);
  };

  window.hideGlobalLoader = function () {
    if (loaderTimer) {
      clearTimeout(loaderTimer);
      loaderTimer = null;
    }
    if (activeSubmitForm) {
      activeSubmitForm.dataset.submitting = 'false';
      activeSubmitForm = null;
    }
    if (!overlay) overlay = document.getElementById('global-loading-overlay');
    if (!overlay) return;
    overlay.classList.remove('active');
    overlay.setAttribute('aria-hidden', 'true');
    document.body.style.overflow = '';
  };

  // إخفاء مؤشر الانتظار فوراً إذا عاد المستخدم عبر زر الرجوع (Back Button / bfcache)
  window.addEventListener('pageshow', function () {
    window.hideGlobalLoader();
  });

  // تفعيل شاشة الانتظار تلقائياً عند إرسال أي نموذج في الموقع
  document.addEventListener('submit', function (e) {
    var form = e.target;
    if (!form || form.tagName !== 'FORM') return;

    // استثناء النماذج التي تم وسمها بعدم الإظهار
    if (form.hasAttribute('data-no-loader')) return;

    // إذا كان هناك تحقق HTML5 والحقول غير مكتملة، دع المتصفح ينبه المستخدم أولاً
    if (typeof form.checkValidity === 'function' && !form.checkValidity()) {
      return;
    }

    // منع الإرسال المزدوج
    if (form.dataset.submitting === 'true') {
      e.preventDefault();
      return;
    }
    form.dataset.submitting = 'true';

    // استنتاج عنوان الانتظار الذكي حسب نوع العملية
    var action = (form.getAttribute('action') || window.location.pathname || '').toLowerCase();
    var formId = (form.id || '').toLowerCase();
    var submitBtn = form.querySelector('button[type="submit"], input[type="submit"]');
    var btnText = submitBtn ? (submitBtn.innerText || submitBtn.value || '').trim() : '';

    var title = 'جاري المعالجة...';
    var desc = 'يرجى الانتظار، لا تغلق الصفحة حتى تكتمل العملية';

    if (action.includes('logout') || formId.includes('logout') || btnText.includes('خروج')) {
      title = 'جاري تسجيل الخروج...';
      desc = 'يتم الآن إنهاء الجلسة وتسجيل خروجك بأمان';
    } else if (action.includes('register') || formId.includes('register') || btnText.includes('إنشاء حساب') || btnText.includes('تسجيل جديد')) {
      title = 'جاري إنشاء الحساب...';
      desc = 'يتم الآن حفظ بياناتك وتجهيز حسابك في قاعدة البيانات';
    } else if (action.includes('login') || formId.includes('login') || btnText.includes('تسجيل الدخول') || btnText.includes('دخول')) {
      title = 'جاري تسجيل الدخول...';
      desc = 'يتم التحقق من بياناتك وتسجيل دخولك إلى المنصة';
    } else if (action.includes('password') || btnText.includes('كلمة المرور')) {
      title = 'جاري تحديث كلمة المرور...';
      desc = 'يتم الآن حفظ وتشفير كلمة المرور بأمان';
    } else if (action.includes('delete') || btnText.includes('حذف') || btnText.includes('إلغاء')) {
      title = 'جاري تنفيذ الطلب...';
      desc = 'يتم الآن حذف البيانات وتحديث السجلات في قاعدة البيانات';
    } else if (action.includes('create') || btnText.includes('نشر')) {
      title = 'جاري نشر البيانات...';
      desc = 'يتم حفظ البيانات ونشرها على المنصة';
    } else if (action.includes('apply') || btnText.includes('تقديم')) {
      title = 'جاري إرسال طلب التقديم...';
      desc = 'يتم الآن إرسال طلبك إلى صاحب العمل';
    } else if (action.includes('seek') || btnText.includes('طلب')) {
      title = 'جاري إرسال الطلب...';
      desc = 'يتم الآن توجيه طلبك ومشاركته';
    } else if (action.includes('edit') || btnText.includes('حفظ')) {
      title = 'جاري حفظ التعديلات...';
      desc = 'يتم الآن تحديث وحفظ البيانات المدخلة';
    } else if (btnText.includes('تأكيد') || btnText.includes('إرسال')) {
      title = 'جاري إرسال البيانات...';
      desc = 'يرجى الانتظار حتى اكتمال الإرسال';
    }

    // إذا كان النموذج يرفع صور أو ملفات (Multipart)
    if (form.enctype === 'multipart/form-data') {
      var fileInputs = form.querySelectorAll('input[type="file"]');
      var hasFiles = Array.prototype.some.call(fileInputs, function (inp) {
        return inp.files && inp.files.length > 0;
      });
      if (hasFiles) {
        desc = 'يتم الآن رفع الملفات والصور ومعالجة الطلب، يرجى الانتظار...';
      }
    }

    window.showGlobalLoader(title, desc, form);
  });

  // دعم تفعيل شارة الانتظار لأي زر أو رابط يحمل السمة data-loader
  document.addEventListener('click', function (e) {
    var trigger = e.target.closest('[data-loader]');
    if (trigger && !trigger.closest('form')) {
      var customTitle = trigger.getAttribute('data-loader') || 'جاري المعالجة...';
      window.showGlobalLoader(customTitle);
    }
  });

  // ========================================================
  // تكامل HTMX مع رمز الحماية CSRF ومؤشرات التحميل
  // ========================================================
  document.addEventListener('htmx:configRequest', function (evt) {
    // نأخذ الرمز من النموذج الذي يُرسل فعلاً أولاً (قد توجد عدة نماذج في الصفحة)
    var elt = evt.detail && evt.detail.elt;
    var form = elt && elt.closest ? elt.closest('form') : null;
    var tokenInput = form
      ? form.querySelector('[name=csrfmiddlewaretoken]')
      : document.querySelector('[name=csrfmiddlewaretoken]');
    var token = tokenInput ? tokenInput.value : '';
    if (!token) token = window.mehnatyGetCsrfToken();
    if (token) {
      evt.detail.headers['X-CSRFToken'] = token;
    }
  });

  document.addEventListener('htmx:afterSwap', function (evt) {
    window.hideGlobalLoader();
    if (evt.detail && evt.detail.target === document.body) {
      window.scrollTo({ top: 0, behavior: 'instant' });
    }
  });

  document.addEventListener('htmx:responseError', function () {
    window.hideGlobalLoader();
  });
  if (window.htmx && window.htmx.config) {
    window.htmx.config.timeout = REQUEST_TIMEOUT_MS;
  }
  document.addEventListener('htmx:sendError', function () {
    window.hideGlobalLoader();
  });
  document.addEventListener('htmx:timeout', function () {
    window.hideGlobalLoader();
    window.mehnatyNotifyTimeout();
  });

  // ========================================================
  // إغلاق القائمة المنسدلة للمستخدم تلقائياً عند النقر في أي مكان بالشاشة أو زر Escape
  // ========================================================
  function closeUserMenus(e) {
    var openMenus = document.querySelectorAll('details.user-menu[open]');
    if (!openMenus.length) return;

    openMenus.forEach(function (menu) {
      // إذا كان النقر على زر summary نفسه فلا نتدخل ليعمل الطي/الفتح التلقائي
      var summary = menu.querySelector('summary');
      if (summary && summary.contains(e.target)) {
        return;
      }
      // إغلاق القائمة فقط عند النقر خارجها (الروابط داخلها تنتقل ثم تُغلق تلقائياً)
      var clickedOutside = !menu.contains(e.target);
      if (clickedOutside) {
        menu.removeAttribute('open');
      }
    });
  }

  document.addEventListener('click', closeUserMenus);
  document.addEventListener('touchstart', closeUserMenus, { passive: true });

  document.addEventListener('keydown', function (e) {
    if (e.key === 'Escape' || e.key === 'Esc') {
      var openMenus = document.querySelectorAll('details.user-menu[open]');
      openMenus.forEach(function (menu) {
        menu.removeAttribute('open');
      });
    }
  });

  // ========================================================
  // نظام الثيم (الافتراضي حسب الجهاز + تبديل فوري بضغطة واحدة)
  // ========================================================
  var THEME_KEY = 'mehnaty-theme';
  var darkQuery = window.matchMedia ? window.matchMedia('(prefers-color-scheme: dark)') : null;

  function applyTheme(theme, persist) {
    var root = document.documentElement;
    root.setAttribute('data-theme', theme);
    var meta = document.querySelector('meta[name="theme-color"]');
    if (meta) meta.setAttribute('content', theme === 'dark' ? '#0b1120' : '#1d4ed8');
    document.querySelectorAll('[data-theme-toggle]').forEach(function (btn) {
      btn.setAttribute('aria-pressed', theme === 'dark' ? 'true' : 'false');
      btn.setAttribute('title', theme === 'dark' ? 'التبديل إلى الوضع النهاري' : 'التبديل إلى الوضع الليلي');
    });
    if (persist) {
      try { localStorage.setItem(THEME_KEY, theme); } catch (e) {}
    }
  }

  document.addEventListener('click', function (e) {
    var btn = e.target && e.target.closest ? e.target.closest('[data-theme-toggle]') : null;
    if (!btn) return;
    var current = document.documentElement.getAttribute('data-theme') || 'light';
    applyTheme(current === 'dark' ? 'light' : 'dark', true);
  });

  if (darkQuery && darkQuery.addEventListener) {
    darkQuery.addEventListener('change', function (e) {
      var saved = null;
      try { saved = localStorage.getItem(THEME_KEY); } catch (err) {}
      if (saved !== 'dark' && saved !== 'light') {
        applyTheme(e.matches ? 'dark' : 'light', false);
      }
    });
  }

  document.addEventListener('htmx:afterSwap', function () {
    applyTheme(document.documentElement.getAttribute('data-theme') || 'light', false);
    initCityPickers();
  });

  applyTheme(document.documentElement.getAttribute('data-theme') || 'light', false);

  // ========================================================
  // قائمة اختيار المدينة المخصصة (نصف الشاشة + دعم الثيم الفاتح والغامق)
  // ========================================================
  var activeCitySelect = null;

  function ensureCityPickerSheet() {
    var sheet = document.getElementById('cityPickerSheet');
    if (sheet) return sheet;
    sheet = document.createElement('div');
    sheet.id = 'cityPickerSheet';
    sheet.className = 'city-picker-sheet';
    sheet.hidden = true;
    sheet.setAttribute('aria-hidden', 'true');
    sheet.setAttribute('role', 'dialog');
    sheet.setAttribute('aria-modal', 'true');
    sheet.innerHTML =
      '<div class="city-picker-backdrop" data-city-picker-close></div>' +
      '<div class="city-picker-panel">' +
        '<div class="city-picker-handle" aria-hidden="true"></div>' +
        '<div class="city-picker-head">' +
          '<h3 class="city-picker-title">📍 اختر المدينة</h3>' +
          '<button type="button" class="city-picker-close" data-city-picker-close aria-label="إغلاق">×</button>' +
        '</div>' +
        '<div class="city-picker-list" id="cityPickerList"></div>' +
      '</div>';
    document.body.appendChild(sheet);
    return sheet;
  }

  function closeCityPicker() {
    var sheet = document.getElementById('cityPickerSheet');
    if (!sheet) return;
    sheet.classList.remove('is-open');
    sheet.setAttribute('aria-hidden', 'true');
    sheet.hidden = true;
    document.body.style.overflow = '';
    activeCitySelect = null;
  }

  function openCityPicker(selectEl) {
    if (!selectEl) return;
    var sheet = ensureCityPickerSheet();
    var list = sheet.querySelector('#cityPickerList');
    var titleEl = sheet.querySelector('.city-picker-title');
    var oldFooter = sheet.querySelector('.city-picker-footer');
    if (oldFooter) oldFooter.remove();
    if (!list) return;
    if (titleEl) {
      titleEl.textContent = selectEl.getAttribute('data-picker-title') || '📍 اختر المدينة';
    }
    activeCitySelect = selectEl;
    list.innerHTML = '';

    Array.prototype.forEach.call(selectEl.options, function (opt) {
      if (opt.hidden) return;
      if (opt.disabled && !opt.value) return;
      var btn = document.createElement('button');
      btn.type = 'button';
      btn.className = 'city-picker-option' + (opt.selected ? ' is-selected' : '');
      var labelSpan = document.createElement('span');
      labelSpan.textContent = opt.textContent.trim();
      var radioSpan = document.createElement('span');
      radioSpan.className = 'city-picker-radio';
      radioSpan.setAttribute('aria-hidden', 'true');
      btn.appendChild(labelSpan);
      btn.appendChild(radioSpan);

      btn.addEventListener('click', function () {
        var changed = selectEl.value !== opt.value;
        selectEl.value = opt.value;
        var trigger = selectEl.nextElementSibling;
        if (trigger && trigger.classList.contains('city-picker-trigger')) {
          var txt = trigger.querySelector('.city-picker-trigger-text');
          if (txt) txt.textContent = opt.textContent.trim();
        }
        closeCityPicker();
        if (changed) {
          selectEl.dispatchEvent(new Event('change', { bubbles: true }));
        }
      });
      list.appendChild(btn);
    });

    sheet.hidden = false;
    sheet.setAttribute('aria-hidden', 'false');
    document.body.style.overflow = 'hidden';
    requestAnimationFrame(function () {
      sheet.classList.add('is-open');
      var selBtn = list.querySelector('.city-picker-option.is-selected');
      if (selBtn) selBtn.scrollIntoView({ block: 'nearest' });
    });
  }

  window.openMultiSheetPicker = function (cfg) {
    if (!cfg || !cfg.items) return;
    var sheet = ensureCityPickerSheet();
    var list = sheet.querySelector('#cityPickerList');
    var titleEl = sheet.querySelector('.city-picker-title');
    var panel = sheet.querySelector('.city-picker-panel');
    var oldFooter = sheet.querySelector('.city-picker-footer');
    if (oldFooter) oldFooter.remove();
    if (!list || !panel) return;
    if (titleEl) titleEl.textContent = cfg.title || 'اختر العناصر';
    activeCitySelect = null;
    list.innerHTML = '';

    var metaEl = null;
    function updateMeta() {
      if (!metaEl) return;
      var count = cfg.items.filter(function (it) { return it.checkbox.checked; }).length;
      metaEl.textContent = cfg.max
        ? 'المحدد: ' + count + ' / ' + cfg.max
        : 'المحدد: ' + count;
    }

    if (!cfg.items.length) {
      var emptyDiv = document.createElement('div');
      emptyDiv.style.cssText = 'padding:1.25rem;text-align:center;color:var(--slate-500);font-weight:600;';
      emptyDiv.textContent = cfg.emptyText || 'لا توجد خيارات متاحة حالياً.';
      list.appendChild(emptyDiv);
    } else {
      cfg.items.forEach(function (it) {
        var btn = document.createElement('button');
        btn.type = 'button';
        btn.className = 'city-picker-option' + (it.checkbox.checked ? ' is-selected' : '');
        var labelSpan = document.createElement('span');
        labelSpan.textContent = it.label;
        var checkSpan = document.createElement('span');
        checkSpan.className = 'city-picker-check';
        checkSpan.innerHTML = '<i class="fa-solid fa-check"></i>';
        checkSpan.setAttribute('aria-hidden', 'true');
        btn.appendChild(labelSpan);
        btn.appendChild(checkSpan);

        btn.addEventListener('click', function () {
          it.checkbox.checked = !it.checkbox.checked;
          it.checkbox.dispatchEvent(new Event('change', { bubbles: true }));
          btn.classList.toggle('is-selected', it.checkbox.checked);
          updateMeta();
          if (typeof cfg.onChange === 'function') cfg.onChange();
        });
        list.appendChild(btn);
      });
    }

    var footer = document.createElement('div');
    footer.className = 'city-picker-footer';
    metaEl = document.createElement('span');
    metaEl.className = 'city-picker-footer-meta';
    var doneBtn = document.createElement('button');
    doneBtn.type = 'button';
    doneBtn.className = 'city-picker-done-btn';
    doneBtn.textContent = 'تم';
    doneBtn.addEventListener('click', closeCityPicker);
    footer.appendChild(metaEl);
    footer.appendChild(doneBtn);
    panel.appendChild(footer);
    updateMeta();

    sheet.hidden = false;
    sheet.setAttribute('aria-hidden', 'false');
    document.body.style.overflow = 'hidden';
    requestAnimationFrame(function () {
      sheet.classList.add('is-open');
    });
  };

  function initCityPickers() {
    document.querySelectorAll('select[data-city-picker]:not([data-cp-ready])').forEach(function (sel) {
      sel.setAttribute('data-cp-ready', '1');
      var selectedOpt = sel.options[sel.selectedIndex] || sel.options[0];
      var btn = document.createElement('button');
      btn.type = 'button';
      btn.className = 'city-picker-trigger';
      if (sel.classList.contains('custom-search-input')) {
        btn.classList.add('custom-search-input');
      } else if (sel.classList.contains('admin-search-input')) {
        btn.classList.add('admin-search-input');
      }
      if (sel.getAttribute('data-picker-full') === '1') {
        btn.classList.add('picker-trigger-full');
      }
      if (sel.style.maxWidth) btn.style.maxWidth = sel.style.maxWidth;
      if (sel.style.minWidth) btn.style.minWidth = sel.style.minWidth;

      var textSpan = document.createElement('span');
      textSpan.className = 'city-picker-trigger-text';
      textSpan.textContent = selectedOpt ? selectedOpt.textContent.trim() : 'اختر...';

      var caret = document.createElement('span');
      caret.className = 'city-picker-trigger-caret';
      caret.innerHTML = '<i class="fa-solid fa-chevron-down"></i>';

      btn.appendChild(textSpan);
      btn.appendChild(caret);

      btn.addEventListener('click', function () {
        openCityPicker(sel);
      });

      sel.style.display = 'none';
      sel.parentNode.insertBefore(btn, sel.nextSibling);
    });
  }

  window.initCityPickers = initCityPickers;
  initCityPickers();

  // قائمة الحساب العلوية (Bottom Sheet)
  function setAccountSheetOpen(open) {
    var sheet = document.getElementById('accountBottomSheet');
    if (!sheet) return;
    if (open) {
      sheet.hidden = false;
      requestAnimationFrame(function () {
        sheet.classList.add('is-open');
      });
      sheet.setAttribute('aria-hidden', 'false');
    } else {
      sheet.classList.remove('is-open');
      sheet.setAttribute('aria-hidden', 'true');
      sheet.hidden = true;
    }
    document.querySelectorAll('[data-account-sheet-open]').forEach(function (btn) {
      btn.setAttribute('aria-expanded', open ? 'true' : 'false');
    });
  }

  document.addEventListener('click', function (e) {
    if (!e.target || !e.target.closest) return;
    if (e.target.closest('[data-city-picker-close]')) {
      closeCityPicker();
      return;
    }
    if (e.target.closest('[data-account-sheet-open]')) {
      e.preventDefault();
      var sheet = document.getElementById('accountBottomSheet');
      var isOpen = sheet && sheet.classList.contains('is-open');
      setAccountSheetOpen(!isOpen);
      return;
    }
    if (e.target.closest('[data-account-sheet-close]')) {
      setAccountSheetOpen(false);
    }
  });

  document.addEventListener('keydown', function (e) {
    if (e.key === 'Escape') {
      closeCityPicker();
      setAccountSheetOpen(false);
    }
  });
})();

