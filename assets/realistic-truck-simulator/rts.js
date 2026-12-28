/* Realistic Truck Simulator Guide Hub — Local Interactive Tools (No external calls) */
(function () {
  "use strict";

  function safeSelectValue(selectEl, rawVal) {
    if (!selectEl || !rawVal) return false;
    var val = String(rawVal).trim();
    for (var i = 0; i < selectEl.options.length; i += 1) {
      if (selectEl.options[i].value === val) {
        selectEl.value = val;
        return true;
      }
    }
    return false;
  }

  function setupMobileNav() {
    var toggle = document.querySelector("[data-rts-nav-toggle]");
    var nav = document.getElementById("rts-nav");
    if (!toggle || !nav) return;
    toggle.addEventListener("click", function () {
      var expanded = toggle.getAttribute("aria-expanded") === "true";
      toggle.setAttribute("aria-expanded", expanded ? "false" : "true");
      nav.classList.toggle("is-open", !expanded);
    });
    document.addEventListener("keydown", function (e) {
      if (e.key === "Escape" && nav.classList.contains("is-open")) {
        nav.classList.remove("is-open");
        toggle.setAttribute("aria-expanded", "false");
        toggle.focus();
      }
    });
  }

  function setupCopyButtons() {
    var btns = document.querySelectorAll("[data-copy-text]");
    if (!btns.length) return;

    function fallbackExecCopy(text) {
      var ta = document.createElement("textarea");
      ta.value = text;
      ta.setAttribute("readonly", "");
      ta.style.position = "fixed";
      ta.style.left = "-9999px";
      document.body.appendChild(ta);
      ta.focus();
      ta.select();
      var ok = false;
      try {
        ok = document.execCommand("copy") === true;
      } catch (_err) {
        ok = false;
      }
      document.body.removeChild(ta);
      return ok;
    }

    function selectFallbackTarget(btn) {
      var targetId = btn.getAttribute("data-copy-target");
      if (!targetId) return;
      var el = document.getElementById(targetId);
      if (!el || !window.getSelection) return;
      try {
        var range = document.createRange();
        range.selectNodeContents(el);
        var sel = window.getSelection();
        sel.removeAllRanges();
        sel.addRange(range);
      } catch (_err) {
        // Ignore selection errors in restricted views
      }
    }

    btns.forEach(function (btn) {
      var origLabel = btn.textContent;
      btn.addEventListener("click", function () {
        var text = btn.getAttribute("data-copy-text") || "";
        if (!text) return;

        function finish(ok) {
          if (ok) {
            btn.textContent = "Copied";
          } else {
            selectFallbackTarget(btn);
            btn.textContent = "Copy manually";
          }
          window.setTimeout(function () {
            btn.textContent = origLabel;
          }, 2200);
        }

        if (navigator.clipboard && typeof navigator.clipboard.writeText === "function") {
          try {
            var p = navigator.clipboard.writeText(text);
            if (p && typeof p.then === "function") {
              p.then(
                function () {
                  finish(true);
                },
                function () {
                  finish(fallbackExecCopy(text));
                }
              );
              return;
            }
          } catch (_err) {
            // Fall through to execCommand fallback
          }
        }
        finish(fallbackExecCopy(text));
      });
    });
  }

  function setupGamepassesTool() {
    var root = document.querySelector("[data-rts-pass-tool]");
    if (!root) return;

    var searchEl = document.getElementById("rts-pass-search");
    var catEl = document.getElementById("rts-pass-category");
    var sortEl = document.getElementById("rts-pass-sort");
    var resetBtn = document.getElementById("rts-pass-reset");
    var statusEl = document.getElementById("rts-pass-status");
    var emptyRow = document.getElementById("rts-pass-empty");
    var tbody = document.getElementById("rts-pass-tbody");
    var summaryCountEl = document.getElementById("rts-budget-count");
    var summaryRobuxEl = document.getElementById("rts-budget-robux");
    var summaryNoteEl = document.getElementById("rts-budget-note");
    var clearBudgetBtn = document.getElementById("rts-budget-clear");
    var presetBtns = Array.prototype.slice.call(root.querySelectorAll("[data-preset-slugs]"));
    var rows = Array.prototype.slice.call(tbody.querySelectorAll("tr[data-slug]"));

    var activeSlug = "";

    function rowSearchText(tr) {
      var parts = [];
      for (var i = 0; i < tr.cells.length; i += 1) {
        parts.push((tr.cells[i].textContent || "").trim());
      }
      parts.push(tr.getAttribute("data-slug") || "");
      return parts.join(" ").toLowerCase();
    }

    var defaultEmptyNote =
      (summaryNoteEl && summaryNoteEl.getAttribute("data-empty-note")) ||
      "No Robux passes selected; core deliveries remain playable without purchasing passes.";

    function updateBudgetSummary(customNote) {
      var selectedNames = [];
      var totalRobux = 0;
      rows.forEach(function (tr) {
        var cb = tr.querySelector("input[type='checkbox']");
        if (cb && cb.checked && !cb.disabled) {
          var price = parseInt(tr.getAttribute("data-price") || "0", 10);
          if (!isNaN(price) && price > 0) {
            totalRobux += price;
          }
          selectedNames.push(tr.getAttribute("data-name") || tr.getAttribute("data-slug"));
        }
      });
      if (summaryCountEl) summaryCountEl.textContent = String(selectedNames.length);
      if (summaryRobuxEl) summaryRobuxEl.textContent = totalRobux.toLocaleString("en-US") + " R$";
      if (summaryNoteEl) {
        if (customNote) {
          summaryNoteEl.textContent = customNote;
        } else if (selectedNames.length === 0) {
          summaryNoteEl.textContent = defaultEmptyNote;
        } else {
          summaryNoteEl.textContent = "Selected: " + selectedNames.join(" + ") + ".";
        }
      }
    }

    function sortRows() {
      var mode = sortEl ? sortEl.value : "recommended";
      var sorted = rows.slice().sort(function (a, b) {
        var pa = parseInt(a.getAttribute("data-price") || "0", 10);
        var pb = parseInt(b.getAttribute("data-price") || "0", 10);
        var oa = parseInt(a.getAttribute("data-order") || "0", 10);
        var ob = parseInt(b.getAttribute("data-order") || "0", 10);
        var fa = a.getAttribute("data-for-sale") === "true" ? 1 : 0;
        var fb = b.getAttribute("data-for-sale") === "true" ? 1 : 0;
        if (mode === "price-asc") {
          if (fa !== fb) return fb - fa;
          return pa - pb || oa - ob;
        }
        if (mode === "price-desc") {
          if (fa !== fb) return fb - fa;
          return pb - pa || oa - ob;
        }
        return oa - ob;
      });
      sorted.forEach(function (tr) {
        tbody.appendChild(tr);
      });
      if (emptyRow) tbody.appendChild(emptyRow);
    }

    function applyFilters() {
      sortRows();
      var q = searchEl ? searchEl.value.trim().toLowerCase() : "";
      var cat = catEl ? catEl.value : "all";
      var shown = 0;

      rows.forEach(function (tr) {
        var slug = tr.getAttribute("data-slug") || "";
        var rowCat = tr.getAttribute("data-category") || "";
        var matchSlug = !activeSlug || slug === activeSlug;
        var matchCat = cat === "all" || rowCat === cat;
        var matchText = !q || rowSearchText(tr).indexOf(q) !== -1;
        var visible = matchSlug && matchCat && matchText;
        tr.hidden = !visible;
        tr.classList.toggle("is-highlighted", Boolean(activeSlug && slug === activeSlug && visible));
        if (visible) shown += 1;
      });

      if (emptyRow) emptyRow.hidden = shown > 0;
      if (statusEl) {
        statusEl.textContent = "Showing " + shown + " of " + rows.length + " game passes" + (activeSlug ? " (filtered to " + activeSlug + ")" : "");
      }
    }

    function resetAllFilters() {
      activeSlug = "";
      if (searchEl) searchEl.value = "";
      if (catEl) catEl.value = "all";
      if (sortEl) sortEl.value = "recommended";
      applyFilters();
    }

    function unlockHashTarget() {
      var hash = (window.location.hash || "").replace(/^#/, "");
      if (!hash) return;
      var target = document.getElementById(hash);
      if (target && target.tagName === "TR" && target.hidden) {
        resetAllFilters();
        target.classList.add("is-highlighted");
        target.scrollIntoView({ behavior: "smooth", block: "center" });
      }
    }

    if (searchEl) {
      searchEl.addEventListener("input", function () {
        activeSlug = "";
        applyFilters();
      });
    }
    if (catEl) {
      catEl.addEventListener("change", function () {
        applyFilters();
      });
    }
    if (sortEl) {
      sortEl.addEventListener("change", function () {
        applyFilters();
      });
    }
    if (resetBtn) {
      resetBtn.addEventListener("click", function () {
        resetAllFilters();
      });
    }
    rows.forEach(function (tr) {
      var cb = tr.querySelector("input[type='checkbox']");
      if (cb) {
        cb.addEventListener("change", function () {
          presetBtns.forEach(function (b) {
            b.setAttribute("aria-pressed", "false");
          });
          updateBudgetSummary("");
        });
      }
    });
    presetBtns.forEach(function (btn) {
      btn.addEventListener("click", function () {
        var raw = btn.getAttribute("data-preset-slugs") || "";
        var wanted = raw ? raw.split(",") : [];
        var note = btn.getAttribute("data-preset-note") || "";
        rows.forEach(function (tr) {
          var cb = tr.querySelector("input[type='checkbox']");
          if (cb && !cb.disabled) {
            cb.checked = wanted.indexOf(tr.getAttribute("data-slug") || "") !== -1;
          }
        });
        presetBtns.forEach(function (b) {
          b.setAttribute("aria-pressed", b === btn ? "true" : "false");
        });
        updateBudgetSummary(note);
      });
    });
    if (clearBudgetBtn) {
      clearBudgetBtn.addEventListener("click", function () {
        rows.forEach(function (tr) {
          var cb = tr.querySelector("input[type='checkbox']");
          if (cb && !cb.disabled) cb.checked = false;
        });
        presetBtns.forEach(function (b) {
          b.setAttribute("aria-pressed", "false");
        });
        updateBudgetSummary("");
      });
    }

    // Parse query params safely without CSS selector injection
    var params = new URLSearchParams(window.location.search);
    var pSlug = params.get("pass");
    if (pSlug) {
      var exact = rows.some(function (tr) {
        return tr.getAttribute("data-slug") === pSlug;
      });
      if (exact) {
        activeSlug = pSlug;
      }
    }
    safeSelectValue(catEl, params.get("cat"));
    safeSelectValue(sortEl, params.get("sort"));

    window.addEventListener("hashchange", unlockHashTarget);
    document.addEventListener("click", function (e) {
      var a = e.target && e.target.closest ? e.target.closest('a[href^="#pass-"]') : null;
      if (!a) return;
      var id = a.getAttribute("href").slice(1);
      var target = document.getElementById(id);
      if (target && target.hidden) {
        resetAllFilters();
      }
    });

    applyFilters();
    updateBudgetSummary("");
    unlockHashTarget();
  }

  function setupBadgesTool() {
    var root = document.querySelector("[data-rts-badge-tool]");
    if (!root) return;

    var searchEl = document.getElementById("rts-badge-search");
    var catEl = document.getElementById("rts-badge-category");
    var diffEl = document.getElementById("rts-badge-difficulty");
    var sortEl = document.getElementById("rts-badge-sort");
    var resetBtn = document.getElementById("rts-badge-reset");
    var statusEl = document.getElementById("rts-badge-status");
    var emptyRow = document.getElementById("rts-badge-empty");
    var tbody = document.getElementById("rts-badge-tbody");
    var checkedCountEl = document.getElementById("rts-checked-count");
    var checkedPctEl = document.getElementById("rts-checked-pct");
    var progressFillEl = document.getElementById("rts-progress-fill");
    var nextGoalEl = document.getElementById("rts-next-goal");
    var clearChecksBtn = document.getElementById("rts-checks-clear");
    var rows = Array.prototype.slice.call(tbody.querySelectorAll("tr[data-slug]"));

    var STORAGE_KEY = "rts_badges_checked_v1";
    var activeSlug = "";

    function loadSaved() {
      try {
        var raw = window.localStorage.getItem(STORAGE_KEY);
        var arr = raw ? JSON.parse(raw) : [];
        return Array.isArray(arr) ? arr : [];
      } catch (_err) {
        return [];
      }
    }

    function saveChecked(list) {
      try {
        window.localStorage.setItem(STORAGE_KEY, JSON.stringify(list));
      } catch (_err) {
        // Ignore private browsing storage limits
      }
    }

    function updateProgress() {
      var checked = [];
      var nextUnchecked = null;
      var byOrder = rows.slice().sort(function (a, b) {
        return parseInt(a.getAttribute("data-order") || "0", 10) - parseInt(b.getAttribute("data-order") || "0", 10);
      });
      byOrder.forEach(function (tr) {
        var cb = tr.querySelector("input[type='checkbox']");
        if (cb && cb.checked) {
          checked.push(tr.getAttribute("data-slug"));
        } else if (!nextUnchecked) {
          nextUnchecked = tr.getAttribute("data-name") || tr.getAttribute("data-slug");
        }
      });
      saveChecked(checked);
      var total = rows.length || 1;
      var pct = Math.round((checked.length * 100) / total);
      if (checkedCountEl) checkedCountEl.textContent = checked.length + " / " + rows.length;
      if (checkedPctEl) checkedPctEl.textContent = pct + "%";
      if (progressFillEl) progressFillEl.style.width = pct + "%";
      if (nextGoalEl) {
        nextGoalEl.textContent = nextUnchecked ? "Next suggested target: " + nextUnchecked : "All " + rows.length + " badges checked off.";
      }
    }

    function rowSearchText(tr) {
      var parts = [];
      for (var i = 0; i < tr.cells.length; i += 1) {
        parts.push((tr.cells[i].textContent || "").trim());
      }
      parts.push(tr.getAttribute("data-slug") || "");
      return parts.join(" ").toLowerCase();
    }

    function sortRows() {
      var mode = sortEl ? sortEl.value : "easiest";
      var sorted = rows.slice().sort(function (a, b) {
        var aa = parseInt(a.getAttribute("data-awarded") || "0", 10);
        var ab = parseInt(b.getAttribute("data-awarded") || "0", 10);
        var pa = parseInt(a.getAttribute("data-past-day") || "0", 10);
        var pb = parseInt(b.getAttribute("data-past-day") || "0", 10);
        if (mode === "rarest") return aa - ab;
        if (mode === "momentum") return pb - pa || ab - aa;
        return ab - aa;
      });
      sorted.forEach(function (tr) {
        tbody.appendChild(tr);
      });
      if (emptyRow) tbody.appendChild(emptyRow);
    }

    function applyFilters() {
      sortRows();
      var q = searchEl ? searchEl.value.trim().toLowerCase() : "";
      var cat = catEl ? catEl.value : "all";
      var diff = diffEl ? diffEl.value : "all";
      var shown = 0;

      rows.forEach(function (tr) {
        var slug = tr.getAttribute("data-slug") || "";
        var rowCat = tr.getAttribute("data-category") || "";
        var rowDiff = tr.getAttribute("data-difficulty") || "";
        var matchSlug = !activeSlug || slug === activeSlug;
        var matchCat = cat === "all" || rowCat === cat;
        var matchDiff = diff === "all" || rowDiff === diff;
        var matchText = !q || rowSearchText(tr).indexOf(q) !== -1;
        var visible = matchSlug && matchCat && matchDiff && matchText;
        tr.hidden = !visible;
        tr.classList.toggle("is-highlighted", Boolean(activeSlug && slug === activeSlug && visible));
        if (visible) shown += 1;
      });

      if (emptyRow) emptyRow.hidden = shown > 0;
      if (statusEl) {
        statusEl.textContent = "Showing " + shown + " of " + rows.length + " badges" + (activeSlug ? " (filtered to " + activeSlug + ")" : "");
      }
    }

    function resetAllFilters() {
      activeSlug = "";
      if (searchEl) searchEl.value = "";
      if (catEl) catEl.value = "all";
      if (diffEl) diffEl.value = "all";
      if (sortEl) sortEl.value = "easiest";
      applyFilters();
    }

    function unlockHashTarget() {
      var hash = (window.location.hash || "").replace(/^#/, "");
      if (!hash) return;
      var target = document.getElementById(hash);
      if (target && target.tagName === "TR" && target.hidden) {
        resetAllFilters();
        target.classList.add("is-highlighted");
        target.scrollIntoView({ behavior: "smooth", block: "center" });
      }
    }

    var saved = loadSaved();
    rows.forEach(function (tr) {
      var cb = tr.querySelector("input[type='checkbox']");
      if (cb) {
        cb.checked = saved.indexOf(tr.getAttribute("data-slug") || "") !== -1;
        cb.addEventListener("change", updateProgress);
      }
    });

    if (searchEl) {
      searchEl.addEventListener("input", function () {
        activeSlug = "";
        applyFilters();
      });
    }
    if (catEl) catEl.addEventListener("change", applyFilters);
    if (diffEl) diffEl.addEventListener("change", applyFilters);
    if (sortEl) sortEl.addEventListener("change", applyFilters);
    if (resetBtn) resetBtn.addEventListener("click", resetAllFilters);
    if (clearChecksBtn) {
      clearChecksBtn.addEventListener("click", function () {
        rows.forEach(function (tr) {
          var cb = tr.querySelector("input[type='checkbox']");
          if (cb) cb.checked = false;
        });
        updateProgress();
      });
    }

    var params = new URLSearchParams(window.location.search);
    var bSlug = params.get("badge");
    if (bSlug) {
      var exact = rows.some(function (tr) {
        return tr.getAttribute("data-slug") === bSlug;
      });
      if (exact) {
        activeSlug = bSlug;
      }
    }
    safeSelectValue(catEl, params.get("cat"));
    safeSelectValue(diffEl, params.get("diff"));
    safeSelectValue(sortEl, params.get("sort"));

    window.addEventListener("hashchange", unlockHashTarget);
    document.addEventListener("click", function (e) {
      var a = e.target && e.target.closest ? e.target.closest('a[href^="#badge-"]') : null;
      if (!a) return;
      var id = a.getAttribute("href").slice(1);
      var target = document.getElementById(id);
      if (target && target.hidden) {
        resetAllFilters();
      }
    });

    applyFilters();
    updateProgress();
    unlockHashTarget();
  }

  document.addEventListener("DOMContentLoaded", function () {
    setupMobileNav();
    setupCopyButtons();
    setupGamepassesTool();
    setupBadgesTool();
  });
})();
