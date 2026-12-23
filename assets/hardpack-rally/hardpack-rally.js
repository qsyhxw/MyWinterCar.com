(function () {
  "use strict";

  /* 1. Mobile navigation toggle */
  var menuBtn = document.querySelector("[data-hr-menu-btn]");
  var nav = document.querySelector("[data-hr-nav]");
  if (menuBtn && nav) {
    menuBtn.addEventListener("click", function () {
      var expanded = menuBtn.getAttribute("aria-expanded") === "true";
      menuBtn.setAttribute("aria-expanded", String(!expanded));
      nav.classList.toggle("is-open", !expanded);
    });
    document.addEventListener("keydown", function (ev) {
      if (ev.key === "Escape" && nav.classList.contains("is-open")) {
        nav.classList.remove("is-open");
        menuBtn.setAttribute("aria-expanded", "false");
        menuBtn.focus();
      }
    });
  }

  /* 2. Cars & Career interactive filter + sort + exact ?car=slug deep-link + hash unlock */
  var carFilterRoot = document.querySelector("[data-hr-car-filter]");
  if (carFilterRoot) {
    var driveSelect = carFilterRoot.querySelector("[data-hr-drive]");
    var sortSelect = carFilterRoot.querySelector("[data-hr-car-sort]");
    var searchInput = carFilterRoot.querySelector("[data-hr-car-search]");
    var resetBtn = carFilterRoot.querySelector("[data-hr-car-reset]");
    var statusEl = carFilterRoot.querySelector("[data-hr-car-status]");
    var emptyEl = carFilterRoot.querySelector("[data-hr-car-empty]");
    var tbody = carFilterRoot.querySelector("tbody");
    var rows = Array.prototype.slice.call(carFilterRoot.querySelectorAll("[data-car-row]"));
    var cards = Array.prototype.slice.call(carFilterRoot.querySelectorAll("[data-car-card]"));
    var activeSlug = "";

    function readCarSlugFromQuery() {
      try {
        var params = new URLSearchParams(window.location.search);
        var val = (params.get("car") || "").trim().toLowerCase();
        return /^[a-z0-9-]+$/.test(val) ? val : "";
      } catch (_e) {
        return "";
      }
    }

    function applyCarSort() {
      if (!tbody || !sortSelect) {
        return;
      }
      var mode = sortSelect.value || "chapter-asc";
      rows.sort(function (a, b) {
        var ca = Number(a.getAttribute("data-chapter") || 0);
        var cb = Number(b.getAttribute("data-chapter") || 0);
        var na = (a.getAttribute("data-name") || "").toLowerCase();
        var nb = (b.getAttribute("data-name") || "").toLowerCase();
        if (mode === "chapter-desc") {
          return cb - ca;
        }
        if (mode === "name-asc") {
          return na < nb ? -1 : (na > nb ? 1 : 0);
        }
        return ca - cb;
      });
      rows.forEach(function (r) {
        tbody.appendChild(r);
      });
    }

    function applyCarFilter() {
      applyCarSort();
      var drive = driveSelect ? driveSelect.value : "all";
      var q = searchInput ? searchInput.value.trim().toLowerCase() : "";
      var visible = 0;

      rows.forEach(function (row) {
        var rowSlug = (row.getAttribute("data-slug") || "").toLowerCase();
        var rowDrive = (row.getAttribute("data-drive") || "").toUpperCase();
        var rowText = Array.prototype.map.call(row.querySelectorAll("td, th"), function (c) {
          return (c.textContent || "").trim();
        }).join(" ").toLowerCase();

        var matchDrive = drive === "all" || rowDrive === drive;
        var matchSlug = !activeSlug || rowSlug === activeSlug;
        var matchSearch = !q || rowText.indexOf(q) !== -1;
        var show = matchDrive && matchSlug && matchSearch;
        row.hidden = !show;
        if (show) {
          visible += 1;
        }
      });

      cards.forEach(function (card) {
        var cardSlug = (card.getAttribute("data-slug") || "").toLowerCase();
        var cardDrive = (card.getAttribute("data-drive") || "").toUpperCase();
        var cardText = (card.textContent || "").toLowerCase();
        var show = (drive === "all" || cardDrive === drive) &&
          (!activeSlug || cardSlug === activeSlug) &&
          (!q || cardText.indexOf(q) !== -1);
        card.hidden = !show;
      });

      if (statusEl) {
        var suffix = activeSlug ? " (filtered to slug: " + activeSlug + ")" : "";
        statusEl.textContent = "Showing " + visible + " of " + rows.length + " Hardpack Rally cars" + suffix + ".";
      }
      if (emptyEl) {
        emptyEl.hidden = visible > 0;
      }
    }

    function unlockTargetByHash() {
      var hash = (window.location.hash || "").replace(/^#/, "");
      if (!hash) {
        return;
      }
      var target = document.getElementById(hash);
      if (target && target.hidden) {
        activeSlug = "";
        if (driveSelect) { driveSelect.value = "all"; }
        if (searchInput) { searchInput.value = ""; }
        applyCarFilter();
        target.scrollIntoView({ behavior: "auto", block: "start" });
      }
    }

    activeSlug = readCarSlugFromQuery();
    if (driveSelect) {
      driveSelect.addEventListener("change", applyCarFilter);
    }
    if (sortSelect) {
      sortSelect.addEventListener("change", applyCarFilter);
    }
    if (searchInput) {
      searchInput.addEventListener("input", function () {
        activeSlug = "";
        applyCarFilter();
      });
    }
    if (resetBtn) {
      resetBtn.addEventListener("click", function () {
        activeSlug = "";
        if (driveSelect) { driveSelect.value = "all"; }
        if (sortSelect) { sortSelect.value = "chapter-asc"; }
        if (searchInput) { searchInput.value = ""; }
        applyCarFilter();
      });
    }

    applyCarFilter();
    unlockTargetByHash();
    window.addEventListener("hashchange", unlockTargetByHash);
  }

  /* 3. Controls & Fixes interactive symptom filter */
  var fixRoot = document.querySelector("[data-hr-fix-filter]");
  if (fixRoot) {
    var catSelect = fixRoot.querySelector("[data-hr-fix-cat]");
    var fixSearch = fixRoot.querySelector("[data-hr-fix-search]");
    var fixReset = fixRoot.querySelector("[data-hr-fix-reset]");
    var fixStatus = fixRoot.querySelector("[data-hr-fix-status]");
    var fixEmpty = fixRoot.querySelector("[data-hr-fix-empty]");
    var fixItems = Array.prototype.slice.call(fixRoot.querySelectorAll("[data-fix-item]"));

    function applyFixFilter() {
      var cat = catSelect ? catSelect.value : "all";
      var q = fixSearch ? fixSearch.value.trim().toLowerCase() : "";
      var visible = 0;

      fixItems.forEach(function (el) {
        var elCat = (el.getAttribute("data-fix-cat") || "").toLowerCase();
        var text = (el.textContent || "").toLowerCase();
        var show = (cat === "all" || elCat === cat) && (!q || text.indexOf(q) !== -1);
        el.hidden = !show;
        if (show) {
          visible += 1;
        }
      });

      if (fixStatus) {
        fixStatus.textContent = "Showing " + visible + " of " + fixItems.length + " verified fixes and setup guides.";
      }
      if (fixEmpty) {
        fixEmpty.hidden = visible > 0;
      }
    }

    if (catSelect) { catSelect.addEventListener("change", applyFixFilter); }
    if (fixSearch) { fixSearch.addEventListener("input", applyFixFilter); }
    if (fixReset) {
      fixReset.addEventListener("click", function () {
        if (catSelect) { catSelect.value = "all"; }
        if (fixSearch) { fixSearch.value = ""; }
        applyFixFilter();
      });
    }
    applyFixFilter();
  }

  /* 4. Clipboard copy helper with strict boolean fallback (never falsely reports Copied) */
  function selectElementText(el) {
    if (!el || !window.getSelection) { return; }
    try {
      var range = document.createRange();
      range.selectNodeContents(el);
      var sel = window.getSelection();
      sel.removeAllRanges();
      sel.addRange(range);
    } catch (_e) { /* ignore */ }
  }

  function legacyCopy(text) {
    var ta = document.createElement("textarea");
    ta.value = text;
    ta.setAttribute("readonly", "");
    ta.style.position = "fixed";
    ta.style.left = "-9999px";
    document.body.appendChild(ta);
    ta.select();
    var ok = false;
    try {
      ok = document.execCommand("copy") === true;
    } catch (_e) {
      ok = false;
    }
    document.body.removeChild(ta);
    return ok;
  }

  var copyButtons = document.querySelectorAll("[data-hr-copy]");
  Array.prototype.forEach.call(copyButtons, function (btn) {
    btn.addEventListener("click", function () {
      var text = btn.getAttribute("data-hr-copy") || "";
      var targetId = btn.getAttribute("data-hr-copy-target");
      var targetEl = targetId ? document.getElementById(targetId) : null;
      var origLabel = btn.getAttribute("data-orig-label") || btn.textContent;
      btn.setAttribute("data-orig-label", origLabel);

      function finish(ok) {
        if (ok) {
          btn.textContent = "Copied";
        } else {
          if (targetEl) { selectElementText(targetEl); }
          btn.textContent = "Copy manually";
        }
        window.setTimeout(function () {
          btn.textContent = origLabel;
        }, 2400);
      }

      if (navigator.clipboard && typeof navigator.clipboard.writeText === "function") {
        try {
          var p = navigator.clipboard.writeText(text);
          if (p && typeof p.then === "function") {
            p.then(function () {
              finish(true);
            }, function () {
              finish(legacyCopy(text));
            });
            return;
          }
        } catch (_err) {
          finish(legacyCopy(text));
          return;
        }
      }
      finish(legacyCopy(text));
    });
  });
})();
