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
})();
