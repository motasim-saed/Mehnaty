/**
 * base.js
 * ------
 * منطق القالب الأساسي: السنة، ScrollSpy، Prefetch الفوري.
 * مستخرج من templates/base.html — لا يوجد أي HTML/CSS هنا.
 */
(function () {
  var y = document.getElementById('year');
  if (y) y.textContent = new Date().getFullYear();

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

  // تسريع فوري للتنقل بين الصفحات (Prefetch)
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
    var a = e.target.closest('a');
    if (a && a.origin === window.location.origin && !a.hasAttribute('download')) {
      prefetch(a.href);
    }
  }, { passive: true });

  document.addEventListener('touchstart', function (e) {
    var a = e.target.closest('a');
    if (a && a.origin === window.location.origin && !a.hasAttribute('download')) {
      prefetch(a.href);
    }
  }, { passive: true });

  // ========================================================
  // شارة وشاشة الانتظار الشاملة وتجميد الشاشة (Global Loading Overlay)
  // ========================================================
  var overlay = document.getElementById('global-loading-overlay');
  var overlayTitle = document.getElementById('global-loading-title');
  var overlayDesc = document.getElementById('global-loading-desc');

  window.showGlobalLoader = function (customTitle, customDesc) {
    if (!overlay) overlay = document.getElementById('global-loading-overlay');
    if (!overlay) return;
    if (customTitle && overlayTitle) overlayTitle.textContent = customTitle;
    if (customDesc && overlayDesc) overlayDesc.textContent = customDesc;
    overlay.classList.add('active');
    overlay.setAttribute('aria-hidden', 'false');
    document.body.style.overflow = 'hidden';
  };

  window.hideGlobalLoader = function () {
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

    window.showGlobalLoader(title, desc);

    // حماية في حال تأخر الاستجابة أو انقطاع الاتصال لإعادة تفعيل الإرسال
    setTimeout(function () {
      form.dataset.submitting = 'false';
    }, 45000);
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
    if (!token) {
      var match = document.cookie.match(/csrftoken=([^;]+)/);
      if (match) token = match[1];
    }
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
  if (window.htmx && window.htmx.config) { window.htmx.config.timeout = 0; }
  document.addEventListener('htmx:sendError', function () {
    window.hideGlobalLoader();
  });
  document.addEventListener('htmx:timeout', function () {
    window.hideGlobalLoader();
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
})();

