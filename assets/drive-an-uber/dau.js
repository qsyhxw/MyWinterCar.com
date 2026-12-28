/* Drive An Uber GAME_HUB interactive client script (zero external network calls) */
(function () {
  "use strict";

  function initMobileNav() {
    var btn = document.getElementById("dau-menu-btn");
    var nav = document.getElementById("dau-primary-nav");
    if (!btn || !nav) return;

    function setOpen(open) {
      nav.classList.toggle("is-open", open);
      btn.setAttribute("aria-expanded", open ? "true" : "false");
    }

    btn.addEventListener("click", function () {
      setOpen(!nav.classList.contains("is-open"));
    });

    document.addEventListener("keydown", function (ev) {
      if (ev.key === "Escape" && nav.classList.contains("is-open")) {
        setOpen(false);
        btn.focus();
      }
    });
  }

  function fallbackCopy(text) {
    var ta = document.createElement("textarea");
    ta.value = text;
    ta.setAttribute("readonly", "");
    ta.style.position = "fixed";
    ta.style.left = "-9999px";
    document.body.appendChild(ta);
    ta.select();
    ta.setSelectionRange(0, ta.value.length);
    var ok = false;
    try {
      ok = document.execCommand("copy") === true;
    } catch (e) {
      ok = false;
    }
    document.body.removeChild(ta);
    return ok;
  }

  function selectCodeTarget(btn) {
    var targetId = btn.getAttribute("data-copy-target");
    if (!targetId) return;
    var el = document.getElementById(targetId);
    if (!el || !window.getSelection || !document.createRange) return;
    try {
      var range = document.createRange();
      range.selectNodeContents(el);
      var sel = window.getSelection();
      sel.removeAllRanges();
      sel.addRange(range);
    } catch (e) {
      /* ignore selection errors */
    }
  }

  function initCopyButtons() {
    var btns = document.querySelectorAll("[data-copy-text]");
    if (!btns.length) return;

    btns.forEach(function (btn) {
      var defaultLabel = btn.textContent;
      btn.addEventListener("click", function () {
        var text = btn.getAttribute("data-copy-text") || "";
        if (!text) return;

        function markResult(success) {
          if (success) {
            btn.textContent = "Copied";
          } else {
            selectCodeTarget(btn);
            btn.textContent = "Copy manually";
          }
          window.setTimeout(function () {
            btn.textContent = defaultLabel;
          }, 2400);
        }

        if (navigator.clipboard && typeof navigator.clipboard.writeText === "function") {
          try {
            var p = navigator.clipboard.writeText(text);
            if (p && typeof p.then === "function") {
              p.then(
                function () { markResult(true); },
                function () { markResult(fallbackCopy(text)); }
              );
              return;
            }
            markResult(true);
            return;
          } catch (e) {
            markResult(fallbackCopy(text));
            return;
          }
        }
        markResult(fallbackCopy(text));
      });
    });
  }

  function selectSafeOption(selectEl, rawVal) {
    if (!selectEl || !rawVal) return false;
    var opts = selectEl.options;
    for (var i = 0; i < opts.length; i += 1) {
      if (opts[i].value === rawVal) {
        selectEl.value = rawVal;
        return true;
      }
    }
    return false;
  }

  function initGamePassDatabase() {
    var table = document.getElementById("dau-pass-table");
    if (!table) return;

    var tbody = table.querySelector("tbody");
    var rows = Array.prototype.slice.call(tbody.querySelectorAll("tr[data-slug]"));
    var emptyRow = document.getElementById("dau-pass-empty");
    var searchInput = document.getElementById("dau-pass-search");
    var catSelect = document.getElementById("dau-pass-cat");
    var sortSelect = document.getElementById("dau-pass-sort");
    var resetBtn = document.getElementById("dau-pass-reset");
    var statusEl = document.getElementById("dau-pass-status");

    var exactSlug = "";

    function rowSearchText(tr) {
      var cells = tr.querySelectorAll("td");
      var parts = [];
      for (var i = 0; i < cells.length; i += 1) {
        parts.push((cells[i].textContent || "").trim());
      }
      return parts.join(" ").toLowerCase();
    }

    function applyFilterAndSort() {
      var q = (searchInput ? searchInput.value : "").trim().toLowerCase();
      var cat = catSelect ? catSelect.value : "all";
      var sortKey = sortSelect ? sortSelect.value : "recommended";

      var sorted = rows.slice().sort(function (a, b) {
        if (sortKey === "price-asc") {
          var pa = parseInt(a.getAttribute("data-price-sort") || "999999", 10);
          var pb = parseInt(b.getAttribute("data-price-sort") || "999999", 10);
          return pa - pb;
        }
        if (sortKey === "price-desc") {
          var da = parseInt(a.getAttribute("data-price-desc") || "-1", 10);
          var db = parseInt(b.getAttribute("data-price-desc") || "-1", 10);
          return db - da;
        }
        if (sortKey === "newest") {
          var na = a.getAttribute("data-created") || "";
          var nb = b.getAttribute("data-created") || "";
          if (nb !== na) return nb.localeCompare(na);
        }
        var oa = parseInt(a.getAttribute("data-order") || "0", 10);
        var ob = parseInt(b.getAttribute("data-order") || "0", 10);
        return oa - ob;
      });

      sorted.forEach(function (tr) {
        tbody.appendChild(tr);
      });
      if (emptyRow) {
        tbody.appendChild(emptyRow);
      }

      var visible = 0;
      sorted.forEach(function (tr) {
        var slug = tr.getAttribute("data-slug") || "";
        var rowCat = tr.getAttribute("data-cat") || "";
        var catMatch = cat === "all" || rowCat === cat;
        var textMatch = !q || rowSearchText(tr).indexOf(q) !== -1;
        var slugMatch = !exactSlug || slug === exactSlug;

        var show = catMatch && textMatch && slugMatch;
        tr.hidden = !show;
        tr.classList.toggle("is-highlighted", Boolean(exactSlug && slug === exactSlug && show));
        if (show) visible += 1;
      });

      if (emptyRow) {
        emptyRow.hidden = visible > 0;
      }
      if (statusEl) {
        if (exactSlug && visible === 1) {
          statusEl.textContent = "Showing 1 matched pass (deep link filter active). Use Reset to show all " + rows.length + " passes.";
        } else {
          statusEl.textContent = "Showing " + visible + " of " + rows.length + " game passes";
        }
      }
    }

    function unlockAnchor(hash) {
      if (!hash || hash.indexOf("#pass-") !== 0) return;
      var target = document.getElementById(hash.slice(1));
      if (!target || target.tagName !== "TR") return;
      if (target.hidden) {
        exactSlug = "";
        if (searchInput) searchInput.value = "";
        if (catSelect) catSelect.value = "all";
        applyFilterAndSort();
      }
      rows.forEach(function (r) { r.classList.remove("is-highlighted"); });
      target.classList.add("is-highlighted");
      target.scrollIntoView({ behavior: "smooth", block: "center" });
    }

    var params = new URLSearchParams(window.location.search);
    var urlCat = params.get("cat");
    var urlPass = params.get("pass");
    if (urlCat) {
      selectSafeOption(catSelect, urlCat);
    }
    if (urlPass) {
      var found = rows.some(function (r) { return r.getAttribute("data-slug") === urlPass; });
      if (found) {
        exactSlug = urlPass;
      } else if (searchInput) {
        searchInput.value = urlPass;
      }
    }

    if (searchInput) {
      searchInput.addEventListener("input", function () {
        exactSlug = "";
        applyFilterAndSort();
      });
    }
    if (catSelect) {
      catSelect.addEventListener("change", applyFilterAndSort);
    }
    if (sortSelect) {
      sortSelect.addEventListener("change", applyFilterAndSort);
    }
    if (resetBtn) {
      resetBtn.addEventListener("click", function () {
        exactSlug = "";
        if (searchInput) searchInput.value = "";
        if (catSelect) catSelect.value = "all";
        if (sortSelect) sortSelect.value = "recommended";
        rows.forEach(function (r) { r.classList.remove("is-highlighted"); });
        applyFilterAndSort();
      });
    }

    document.querySelectorAll('a[href^="#pass-"]').forEach(function (link) {
      link.addEventListener("click", function () {
        var h = link.getAttribute("href");
        window.setTimeout(function () { unlockAnchor(h); }, 0);
      });
    });

    window.addEventListener("hashchange", function () {
      unlockAnchor(window.location.hash);
    });

    applyFilterAndSort();
    if (window.location.hash) {
      unlockAnchor(window.location.hash);
    }
  }

  function initBundlePlanner() {
    var dataNode = document.getElementById("dau-planner-data");
    var plannerEl = document.getElementById("bundle-planner");
    if (!dataNode || !plannerEl) return;

    var payload;
    try {
      payload = JSON.parse(dataNode.textContent || "{}");
    } catch (e) {
      return;
    }

    var passesBySlug = {};
    (payload.passes || []).forEach(function (p) {
      passesBySlug[p.slug] = p;
    });

    var ownedBoxes = Array.prototype.slice.call(plannerEl.querySelectorAll('input[data-role="owned"]'));
    var planBoxes = Array.prototype.slice.call(plannerEl.querySelectorAll('input[data-role="plan"]'));
    var presetBtns = Array.prototype.slice.call(plannerEl.querySelectorAll("[data-preset-slugs]"));
    var clearBtn = document.getElementById("dau-planner-clear");

    var totalRobuxEl = document.getElementById("dau-plan-robux");
    var totalCashEl = document.getElementById("dau-plan-cash");
    var totalCountEl = document.getElementById("dau-plan-count");
    var alertBox = document.getElementById("dau-plan-alert");
    var okBox = document.getElementById("dau-plan-ok");

    function updatePlanner() {
      var ownedSet = {};
      ownedBoxes.forEach(function (cb) {
        if (cb.checked) ownedSet[cb.value] = true;
      });

      var planSlugs = [];
      var planSet = {};
      planBoxes.forEach(function (cb) {
        if (cb.checked) {
          planSlugs.push(cb.value);
          planSet[cb.value] = true;
        }
      });

      var totalRobux = 0;
      var totalCash = 0;
      var warnings = [];

      planSlugs.forEach(function (slug) {
        var p = passesBySlug[slug];
        if (!p) return;
        totalRobux += Number(p.price_robux || 0);
        totalCash += Number(p.cash_grant || 0);

        if (ownedSet[slug]) {
          warnings.push("You already marked " + p.name + " as owned — remove it from your shopping plan.");
        }

        var inc = p.includes_slugs || [];
        inc.forEach(function (childSlug) {
          var child = passesBySlug[childSlug];
          if (!child) return;
          if (ownedSet[childSlug]) {
            warnings.push(
              p.name + " (" + p.price_robux + " R$) overlaps " + child.name + " (" + child.price_robux + " R$), which you already own — Drive An Uber bundles do not stack or refund owned items."
            );
          }
          if (planSet[childSlug]) {
            warnings.push(
              "Do not buy both " + p.name + " and " + child.name + " together — " + p.name + " already includes that unlock and items do not stack."
            );
          }
        });
      });

      if (totalRobuxEl) totalRobuxEl.textContent = totalRobux.toLocaleString("en-US") + " R$";
      if (totalCashEl) totalCashEl.textContent = "$" + totalCash.toLocaleString("en-US");
      if (totalCountEl) totalCountEl.textContent = String(planSlugs.length);

      if (warnings.length > 0) {
        if (alertBox) {
          alertBox.hidden = false;
          alertBox.textContent = "Overlap warning: " + warnings.join(" ");
        }
        if (okBox) okBox.hidden = true;
      } else {
        if (alertBox) alertBox.hidden = true;
        if (okBox) {
          okBox.hidden = false;
          if (planSlugs.length === 0) {
            okBox.textContent = "Pick a preset above or check passes under Planned Purchases to calculate exact Robux cost and check for bundle overlap traps.";
          } else {
            okBox.textContent = "Clean plan: 0 duplicate or non-stacking bundle overlaps detected across " + planSlugs.length + " selected pass(es).";
          }
        }
      }
    }

    ownedBoxes.forEach(function (cb) { cb.addEventListener("change", updatePlanner); });
    planBoxes.forEach(function (cb) {
      cb.addEventListener("change", function () {
        presetBtns.forEach(function (b) { b.classList.remove("is-active"); });
        updatePlanner();
      });
    });

    presetBtns.forEach(function (btn) {
      btn.addEventListener("click", function () {
        var raw = (btn.getAttribute("data-preset-slugs") || "").split(",").filter(Boolean);
        var set = {};
        raw.forEach(function (s) { set[s] = true; });
        planBoxes.forEach(function (cb) {
          cb.checked = Boolean(set[cb.value]);
        });
        presetBtns.forEach(function (b) { b.classList.toggle("is-active", b === btn); });
        updatePlanner();
      });
    });

    if (clearBtn) {
      clearBtn.addEventListener("click", function () {
        ownedBoxes.forEach(function (cb) { cb.checked = false; });
        planBoxes.forEach(function (cb) { cb.checked = false; });
        presetBtns.forEach(function (b) { b.classList.remove("is-active"); });
        updatePlanner();
      });
    }

    updatePlanner();
  }

  document.addEventListener("DOMContentLoaded", function () {
    initMobileNav();
    initCopyButtons();
    initGamePassDatabase();
    initBundlePlanner();
  });
})();
