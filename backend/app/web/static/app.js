// LeadGuard UI behaviour. External file only: the CSP forbids inline scripts.
(function () {
  "use strict";

  function onReady(fn) {
    if (document.readyState === "loading") {
      document.addEventListener("DOMContentLoaded", fn);
    } else {
      fn();
    }
  }

  onReady(function () {
    // Mobile sidebar.
    var toggle = document.getElementById("menu-toggle");
    var sidebar = document.getElementById("sidebar");
    if (toggle && sidebar) {
      toggle.addEventListener("click", function () {
        var open = sidebar.classList.toggle("is-open");
        toggle.setAttribute("aria-expanded", open ? "true" : "false");
      });
      document.addEventListener("click", function (event) {
        if (
          sidebar.classList.contains("is-open") &&
          !sidebar.contains(event.target) &&
          event.target !== toggle
        ) {
          sidebar.classList.remove("is-open");
          toggle.setAttribute("aria-expanded", "false");
        }
      });
      document.addEventListener("keydown", function (event) {
        if (event.key === "Escape") {
          sidebar.classList.remove("is-open");
          toggle.setAttribute("aria-expanded", "false");
        }
      });
    }

    // Confirmation for destructive form submissions.
    document.querySelectorAll("form[data-confirm]").forEach(function (form) {
      form.addEventListener("submit", function (event) {
        var message = form.getAttribute("data-confirm") || "Подтвердить действие?";
        if (!window.confirm(message)) {
          event.preventDefault();
        }
      });
    });

    // Copy-to-clipboard buttons (secrets are shown once).
    document.querySelectorAll("[data-copy-target]").forEach(function (button) {
      button.addEventListener("click", function () {
        var input = document.getElementById(button.getAttribute("data-copy-target"));
        if (!input) return;
        var value = input.value || input.textContent || "";
        var done = function () {
          var original = button.textContent;
          button.textContent = "Скопировано";
          window.setTimeout(function () {
            button.textContent = original;
          }, 1600);
        };
        if (navigator.clipboard && window.isSecureContext) {
          navigator.clipboard.writeText(value).then(done).catch(function () {
            input.select();
          });
        } else {
          input.select();
          try {
            document.execCommand("copy");
            done();
          } catch (error) {
            // Selection is left for manual copying.
          }
        }
      });
    });

    // Auto-submit selects used as lightweight filters.
    document.querySelectorAll("select.js-auto-submit").forEach(function (select) {
      select.addEventListener("change", function () {
        var form = select.form;
        if (form) form.submit();
      });
    });
  });
})();
