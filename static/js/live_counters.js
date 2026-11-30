(function () {
  "use strict";

  var POLL_INTERVAL_MS = 30000;
  var FETCHING = false;

  function getBanner() {
    return document.querySelector("[data-live-counters-url]");
  }

  function formatRemaining(counter) {
    if (!counter) return "0";
    if (counter.unlimited) return "∞";
    if (counter.remaining === null || counter.remaining === undefined) return "0";
    return String(counter.remaining);
  }

  function updateCounterElements(counters) {
    if (!Array.isArray(counters)) return;
    counters.forEach(function (counter) {
      var values = document.querySelectorAll('[data-counter-value="' + counter.key + '"]');
      values.forEach(function (el) {
        el.textContent = formatRemaining(counter);
      });

      var boxes = document.querySelectorAll('[data-counter-key="' + counter.key + '"]');
      boxes.forEach(function (box) {
        if (counter.label) box.setAttribute("title", counter.label);
      });
    });
  }

  function updateMetaFields(data) {
    var planEls = document.querySelectorAll('[data-live-field="plan_name"]');
    if (data.plan_name) {
      planEls.forEach(function (el) { el.textContent = data.plan_name; });
    }

    var daysEls = document.querySelectorAll('[data-live-field="remaining_days"]');
    if (data.is_active === false) {
      daysEls.forEach(function (el) {
        el.textContent = "انتهت صلاحية باقتك — اشترك للمتابعة";
      });
    } else if (typeof data.remaining_days === "number" && data.remaining_days > 0) {
      daysEls.forEach(function (el) {
        el.textContent = "⏳ متبقي " + data.remaining_days + " يوم";
      });
    } else if (data.state === "subscribed") {
      daysEls.forEach(function (el) {
        el.textContent = "✓ باقة نشطة";
      });
    } else if (data.state === "free_mode") {
      daysEls.forEach(function (el) {
        el.textContent = "✓ كل الخدمات مجانية";
      });
    }
  }

  function refresh() {
    if (document.hidden) return;
    var banner = getBanner();
    if (!banner || FETCHING) return;
    var url = banner.getAttribute("data-live-counters-url");
    if (!url) return;

    FETCHING = true;
    var request = window.mehnatyFetch ? window.mehnatyFetch(url, {
      method: "GET",
      credentials: "same-origin",
      headers: { "Accept": "application/json", "X-Requested-With": "XMLHttpRequest" }
    }, { silentTimeout: true }) : fetch(url, {
      method: "GET",
      credentials: "same-origin",
      headers: { "Accept": "application/json", "X-Requested-With": "XMLHttpRequest" }
    });

    request
      .then(function (res) {
        if (!res.ok) throw new Error("bad response");
        return res.json();
      })
      .then(function (data) {
        if (!data || !data.ok) return;
        updateMetaFields(data);
        updateCounterElements(data.counters);
      })
      .catch(function () {
        /* تجاهل أخطاء الشبكة المؤقتة — سيُعاد المحاولة تلقائياً */
      })
      .finally(function () {
        FETCHING = false;
      });
  }

  var refreshSoon = window.mehnatyDebounce ? window.mehnatyDebounce(refresh, 600) : refresh;

  document.addEventListener("DOMContentLoaded", function () {
    refresh();
    window.setInterval(refresh, POLL_INTERVAL_MS);
  });

  document.addEventListener("visibilitychange", function () {
    if (document.visibilityState === "visible") refreshSoon();
  });

  window.addEventListener("focus", refreshSoon);

  document.body && document.body.addEventListener("htmx:afterSwap", refreshSoon);
})();
