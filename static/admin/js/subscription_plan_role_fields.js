(function () {
  "use strict";

  var WORKER_ROLES = ["worker", "professional", "academic"];
  var EMPLOYER_ROLES = ["employer", "shop_owner", "institution"];
  var WORKER_FIELDS = ["job_requests_limit", "direct_seek_limit", "direct_seek_validity_days"];
  var EMPLOYER_FIELDS = [
    "job_posts_limit",
    "applicant_unlocks_limit",
    "job_ad_validity_days",
    "max_job_applicants",
  ];

  function rowFor(name) {
    return document.querySelector(".form-row.field-" + name);
  }

  function toggleRow(name, visible) {
    var row = rowFor(name);
    if (!row) return;
    row.style.display = visible ? "" : "none";
  }

  function toggleEmptyFieldsets() {
    document.querySelectorAll("form fieldset.module").forEach(function (fs) {
      var rows = fs.querySelectorAll(".form-row");
      if (!rows.length) return;
      var hasVisible = false;
      rows.forEach(function (row) {
        if (row.style.display !== "none") hasVisible = true;
      });
      fs.style.display = hasVisible ? "" : "none";
    });
  }

  function applyRoleFields() {
    var select = document.getElementById("id_target_role");
    if (!select) return;
    var role = select.value;
    var showWorker = role === "all" || WORKER_ROLES.indexOf(role) !== -1;
    var showEmployer = role === "all" || EMPLOYER_ROLES.indexOf(role) !== -1;

    WORKER_FIELDS.forEach(function (name) {
      toggleRow(name, showWorker);
    });
    EMPLOYER_FIELDS.forEach(function (name) {
      toggleRow(name, showEmployer);
    });
    toggleEmptyFieldsets();
  }

  document.addEventListener("DOMContentLoaded", function () {
    var select = document.getElementById("id_target_role");
    if (!select) return;
    select.addEventListener("change", applyRoleFields);
    applyRoleFields();
  });
})();
