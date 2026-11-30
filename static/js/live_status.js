(function () {
  "use strict";

  var TICK_MS = 1000;
  var POLL_MS = 30000;
  var FETCHING = false;

  function formatCountdown(ms) {
    var total = Math.floor(ms / 1000);
    var days = Math.floor(total / 86400);
    var hours = Math.floor((total % 86400) / 3600);
    var mins = Math.floor((total % 3600) / 60);
    var secs = total % 60;
    if (days > 0) {
      return days + " يوم و " + hours + " ساعة";
    }
    if (hours > 0) {
      return hours + " ساعة و " + mins + " دقيقة";
    }
    return mins + " دقيقة و " + secs + " ثانية";
  }

  function tickCountdowns() {
    var now = Date.now();
    document.querySelectorAll("[data-expires-at]").forEach(function (el) {
      var iso = el.getAttribute("data-expires-at");
      if (!iso) return;
      var ts = Date.parse(iso);
      if (isNaN(ts)) return;
      var ms = ts - now;
      if (ms <= 0) {
        el.textContent = el.getAttribute("data-expired-text") || "انتهت الصلاحية";
        el.classList.add("is-expired");
        return;
      }
      var prefix = el.getAttribute("data-countdown-prefix") || "⏳ ينتهي بعد ";
      el.textContent = prefix + formatCountdown(ms);
      el.classList.remove("is-expired");
    });
  }

  function collectJobIds() {
    var ids = [];
    document.querySelectorAll("[data-live-job]").forEach(function (el) {
      var id = el.getAttribute("data-job-id");
      if (id && ids.indexOf(id) === -1) ids.push(id);
    });
    return ids;
  }

  function updateJobCards(jobs) {
    if (!jobs) return;
    document.querySelectorAll("[data-live-job]").forEach(function (card) {
      var id = card.getAttribute("data-job-id");
      var info = jobs[id];
      if (!info) return;

      var apps = card.querySelector("[data-live-applicants]");
      if (apps) apps.textContent = info.applications_count;

      var slots = card.querySelector("[data-live-slots]");
      if (slots) {
        slots.textContent = (info.remaining_slots === null || info.remaining_slots === undefined)
          ? "∞"
          : info.remaining_slots;
      }

      var status = card.querySelector("[data-live-status]");
      if (status) status.textContent = info.status_display;

      var exp = card.querySelector("[data-expires-at]");
      if (exp) {
        if (info.expires_at) {
          exp.setAttribute("data-expires-at", info.expires_at);
        } else {
          exp.removeAttribute("data-expires-at");
          exp.textContent = "";
        }
      }
    });
  }

  function refreshJobStatus() {
    if (document.hidden) return;
    var ids = collectJobIds();
    if (!ids.length || FETCHING) return;
    var url = document.body && document.body.getAttribute("data-live-status-url");
    if (!url) return;

    FETCHING = true;
    var requestUrl = url + "?ids=" + encodeURIComponent(ids.join(","));
    var requestOptions = {
      method: "GET",
      credentials: "same-origin",
      headers: { "Accept": "application/json", "X-Requested-With": "XMLHttpRequest" }
    };
    var request = window.mehnatyFetch
      ? window.mehnatyFetch(requestUrl, requestOptions, { silentTimeout: true })
      : fetch(requestUrl, requestOptions);

    request
      .then(function (res) {
        if (!res.ok) throw new Error("bad response");
        return res.json();
      })
      .then(function (data) {
        if (data && data.ok) updateJobCards(data.jobs || {});
      })
      .catch(function () {
        /* تجاهل أخطاء الشبكة المؤقتة */
      })
      .finally(function () {
        FETCHING = false;
      });
  }

  var refreshSoon = window.mehnatyDebounce
    ? window.mehnatyDebounce(refreshJobStatus, 600)
    : refreshJobStatus;

  document.addEventListener("DOMContentLoaded", function () {
    tickCountdowns();
    window.setInterval(tickCountdowns, TICK_MS);
    refreshJobStatus();
    window.setInterval(refreshJobStatus, POLL_MS);
  });

  document.addEventListener("visibilitychange", function () {
    if (document.visibilityState === "visible") {
      tickCountdowns();
      refreshSoon();
    }
  });

  window.addEventListener("focus", function () {
    tickCountdowns();
    refreshSoon();
  });

  document.body && document.body.addEventListener("htmx:afterSwap", function () {
    tickCountdowns();
    refreshSoon();
  });
})();
