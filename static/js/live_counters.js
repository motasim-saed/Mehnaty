(function () {
  "use strict";

  var POLL_INTERVAL_MS = 30000;
  var FETCHING = false;

  function getBanner() {
    return document.querySelector("[data-live-counters-url]");
  }

  function formatRemaining(counter, isStatusCard, isActive, state) {
    if (!isActive && state !== "free_mode") return "0";
    if (!counter) return "0";
    if (counter.unlimited) return isStatusCard ? "غير محدود ∞" : "∞";
    if (counter.remaining === null || counter.remaining === undefined) return "0";
    return String(counter.remaining);
  }

  function updateCounterElements(counters, isActive, state) {
    if (!Array.isArray(counters)) return;
    var expired = (isActive === false && state !== "free_mode");
    counters.forEach(function (counter) {
      var values = document.querySelectorAll('[data-counter-value="' + counter.key + '"]');
      values.forEach(function (el) {
        var isStatusCard = !!el.closest(".user-sub-status-card");
        el.textContent = formatRemaining(counter, isStatusCard, isActive !== false, state);
      });

      var limitEls = document.querySelectorAll('[data-counter-limit="' + counter.key + '"]');
      limitEls.forEach(function (el) {
        el.style.display = expired ? "none" : "";
      });

      var boxes = document.querySelectorAll('[data-counter-key="' + counter.key + '"]');
      boxes.forEach(function (box) {
        if (counter.label) box.setAttribute("title", counter.label);
      });
    });
  }

  function updateMetaFields(data) {
    var banner = document.querySelector(".user-sub-unified-banner");
    if (banner) {
      banner.setAttribute("data-subscription-state", data.is_active ? (data.state || "free") : "free");
    }

    var bannerIconEls = document.querySelectorAll('[data-live-field="banner_icon"]');
    if (data.is_active === false) {
      bannerIconEls.forEach(function (el) { el.textContent = "⚠️"; });
    } else if (data.state === "subscribed") {
      bannerIconEls.forEach(function (el) { el.textContent = "⭐"; });
    } else if (data.state === "trial") {
      bannerIconEls.forEach(function (el) { el.textContent = "🎁"; });
    } else if (data.state === "free_mode") {
      bannerIconEls.forEach(function (el) { el.textContent = "🌐"; });
    }

    var bannerLinkEls = document.querySelectorAll('[data-live-field="banner_link"]');
    bannerLinkEls.forEach(function (el) {
      el.textContent = (data.is_active === false || data.state === "free") ? "اشترك الآن ←" : "إدارة الاشتراك ←";
    });

    var planEls = document.querySelectorAll('[data-live-field="plan_name"]');
    if (data.is_active === false) {
      planEls.forEach(function (el) { el.textContent = "ليس لديك باقة اشتراك"; });
    } else if (data.plan_name) {
      planEls.forEach(function (el) { el.textContent = data.plan_name; });
    }

    var shortDaysEls = document.querySelectorAll('[data-live-field="remaining_days_short"]');
    if (data.is_active === false) {
      shortDaysEls.forEach(function (el) {
        el.textContent = "منتهية";
        el.style.display = "";
      });
    } else if (typeof data.remaining_days === "number" && data.remaining_days > 0) {
      shortDaysEls.forEach(function (el) {
        el.textContent = "متبقي " + data.remaining_days + " يوم";
        el.style.display = "";
      });
    } else {
      shortDaysEls.forEach(function (el) {
        el.style.display = "none";
      });
    }

    var daysEls = document.querySelectorAll('[data-live-field="remaining_days"]');
    if (data.is_active === false) {
      daysEls.forEach(function (el) {
        el.textContent = "انتهت صلاحية باقتك — اشترك للمتابعة";
      });
    } else if (data.state === "free_mode") {
      daysEls.forEach(function (el) {
        if (data.expires_at_display) {
          el.textContent = " الوضع المجاني ينتهي في " + data.expires_at_display +
            (data.remaining_days > 0 ? " — متبقي " + data.remaining_days + " يوم" : "");
        } else {
          el.textContent = "✓ كل الخدمات مجانية";
        }
      });
    } else if (typeof data.remaining_days === "number" && data.remaining_days > 0) {
      daysEls.forEach(function (el) {
        el.textContent = "⏳ متبقي " + data.remaining_days + " يوم" +
          (data.expires_at_display ? " (حتى " + data.expires_at_display + ")" : "");
      });
    } else if (data.state === "subscribed") {
      daysEls.forEach(function (el) {
        el.textContent = "✓ باقة نشطة";
      });
    } else if (data.state === "trial") {
      daysEls.forEach(function (el) {
        el.textContent = "باقة تجريبية فعالة";
      });
    }

    if (data.is_active === false) {
      document.querySelectorAll('[data-live-field="status_icon"]').forEach(function (el) {
        el.textContent = "⚠️";
      });
      document.querySelectorAll('[data-live-field="status_badge"]').forEach(function (el) {
        el.textContent = "ليس لديك باقة اشتراك";
        el.className = "badge-tier-tag badge-tier-free";
        el.style.background = "#fee2e2";
        el.style.color = "#991b1b";
        el.style.border = "1px solid #fca5a5";
      });
      document.querySelectorAll('[data-live-field="status_subtitle"]').forEach(function (el) {
        el.textContent = "انتهت صلاحية اشتراكك — يرجى تفعيل إحدى الباقات للاستفادة من خدمات المنصة.";
        el.style.color = "#b91c1c";
        el.style.fontWeight = "700";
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
        updateCounterElements(data.counters, data.is_active, data.state);
      })
      .catch(function () {
        /* تجاهل أخطاء الشبكة المؤقتة — سيُعاد المحاولة تلقائياً */
      })
      .finally(function () {
        FETCHING = false;
      });
  }

  var refreshSoon = window.mehnatyDebounce ? window.mehnatyDebounce(refresh, 600) : refresh;

  var BANNER_STORAGE_KEY = "mehnaty_sub_banner_open";

  function applyBannerState(expanded) {
    var banner = document.getElementById("userSubBanner");
    if (!banner) return;
    banner.classList.toggle("is-expanded", !!expanded);
    var btn = banner.querySelector(".user-sub-banner-toggle");
    if (btn) btn.setAttribute("aria-expanded", expanded ? "true" : "false");
  }

  function restoreBannerState() {
    var saved = false;
    try { saved = localStorage.getItem(BANNER_STORAGE_KEY) === "1"; } catch (e) {}
    applyBannerState(saved);
  }

  document.addEventListener("click", function (ev) {
    var toggle = ev.target.closest && ev.target.closest(".user-sub-banner-toggle");
    if (!toggle) return;
    var banner = toggle.closest(".user-sub-unified-banner");
    if (!banner) return;
    var nextExpanded = !banner.classList.contains("is-expanded");
    applyBannerState(nextExpanded);
    try { localStorage.setItem(BANNER_STORAGE_KEY, nextExpanded ? "1" : "0"); } catch (e) {}
  });

  document.addEventListener("DOMContentLoaded", function () {
    restoreBannerState();
    refresh();
    window.setInterval(refresh, POLL_INTERVAL_MS);
  });

  document.addEventListener("visibilitychange", function () {
    if (document.visibilityState === "visible") refreshSoon();
  });

  window.addEventListener("focus", refreshSoon);

  document.body && document.body.addEventListener("htmx:afterSwap", function () {
    restoreBannerState();
    refreshSoon();
  });
})();
