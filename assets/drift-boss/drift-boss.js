/* Drift Boss Guide Hub — Interactive Navigation, Filters & Calculators */
(function () {
  'use strict';

  function parseStrictNonNegInt(raw, maxVal) {
    var trimmed = String(raw == null ? '' : raw).trim();
    if (!trimmed) return { valid: true, value: 0 };
    if (!/^\d+$/.test(trimmed)) return { valid: false, value: null };
    var num = Number(trimmed);
    if (!Number.isSafeInteger(num) || num < 0) return { valid: false, value: null };
    if (typeof maxVal === 'number' && num > maxVal) return { valid: false, value: null };
    return { valid: true, value: num };
  }

  function readCalcConfig() {
    var el = document.getElementById('db-calc-config');
    if (!el) return {};
    try {
      return JSON.parse(el.textContent || '{}');
    } catch (_err) {
      return {};
    }
  }

  var calcCfg = readCalcConfig();

  /* 1. Mobile Navigation Toggle */
  var menuBtn = document.querySelector('[data-db-menu-btn]');
  var navEl = document.querySelector('[data-db-nav]');
  if (menuBtn && navEl) {
    menuBtn.addEventListener('click', function () {
      var expanded = menuBtn.getAttribute('aria-expanded') === 'true';
      menuBtn.setAttribute('aria-expanded', expanded ? 'false' : 'true');
      navEl.classList.toggle('is-open', !expanded);
    });
    document.addEventListener('keydown', function (ev) {
      if (ev.key === 'Escape' && navEl.classList.contains('is-open')) {
        menuBtn.setAttribute('aria-expanded', 'false');
        navEl.classList.remove('is-open');
        menuBtn.focus();
      }
    });
  }

  /* 2. Cars Table Filter, Sort & ?car=<slug> Deep-Link Support */
  var carTable = document.getElementById('car-table');
  if (carTable) {
    var tbody = carTable.querySelector('tbody');
    var searchInput = document.getElementById('car-search');
    var tierSelect = document.getElementById('car-tier');
    var sortSelect = document.getElementById('car-sort');
    var resetBtn = document.getElementById('car-reset');
    var countEl = document.getElementById('car-count');
    var emptyRow = document.getElementById('car-empty-row');
    var rows = Array.prototype.slice.call(tbody.querySelectorAll('tr[data-slug]'));
    var activeSlug = '';

    var params = new URLSearchParams(window.location.search);
    var initSlug = (params.get('car') || '').trim().toLowerCase();
    if (initSlug && rows.some(function (r) { return r.getAttribute('data-slug') === initSlug; })) {
      activeSlug = initSlug;
    }

    function applyCars() {
      var q = searchInput ? searchInput.value.trim().toLowerCase() : '';
      var tier = tierSelect ? tierSelect.value : 'all';
      var sortBy = sortSelect ? sortSelect.value : 'grip-desc';

      rows.sort(function (a, b) {
        var pa = Number(a.getAttribute('data-price'));
        var pb = Number(b.getAttribute('data-price'));
        var ga = Number(a.getAttribute('data-grip'));
        var gb = Number(b.getAttribute('data-grip'));
        if (sortBy === 'price-asc') return pa - pb;
        if (sortBy === 'price-desc') return pb - pa;
        if (sortBy === 'grip-asc') return ga - gb;
        return gb - ga;
      });

      var visible = 0;
      rows.forEach(function (row) {
        tbody.appendChild(row);
        var slug = row.getAttribute('data-slug');
        var rowTier = row.getAttribute('data-tier');
        var cells = Array.prototype.slice.call(row.querySelectorAll('td')).map(function (td) {
          return (td.textContent || '').trim();
        }).join(' ').toLowerCase();

        var matchSlug = !activeSlug || slug === activeSlug;
        var matchTier = tier === 'all' || rowTier === tier;
        var matchQuery = !q || cells.indexOf(q) !== -1;

        var show = matchSlug && matchTier && matchQuery;
        row.hidden = !show;
        row.classList.toggle('is-highlighted', Boolean(activeSlug && slug === activeSlug && show));
        if (show) visible += 1;
      });

      if (emptyRow) {
        tbody.appendChild(emptyRow);
        emptyRow.hidden = visible > 0;
      }
      if (countEl) {
        if (activeSlug && visible === 1) {
          countEl.textContent = 'Showing 1 selected vehicle (deep-link filter active). Click Reset to view all ' + rows.length + ' cars.';
        } else {
          countEl.textContent = 'Showing ' + visible + ' of ' + rows.length + ' classic vehicles.';
        }
      }
    }

    if (searchInput) {
      searchInput.addEventListener('input', function () {
        activeSlug = '';
        applyCars();
      });
    }
    if (tierSelect) {
      tierSelect.addEventListener('change', applyCars);
    }
    if (sortSelect) {
      sortSelect.addEventListener('change', applyCars);
    }
    if (resetBtn) {
      resetBtn.addEventListener('click', function () {
        activeSlug = '';
        if (searchInput) searchInput.value = '';
        if (tierSelect) tierSelect.value = 'all';
        if (sortSelect) sortSelect.value = 'grip-desc';
        applyCars();
      });
    }
    applyCars();
  }

  /* 3. Coolmath Level 5 Card Merge Calculator (parameters sourced from page JSON config) */
  var cardCalc = document.getElementById('card-calculator');
  if (cardCalc && calcCfg.card_system) {
    var cs = calcCfg.card_system;
    var mergeN = Number(cs.copies_per_merge);
    var unlockLv = Number(cs.unlock_level);
    var adBonus = Number(cs.ad_bonus_cards);
    var totalTarget = Math.pow(mergeN, unlockLv - 1);
    var w2 = mergeN;
    var w3 = mergeN * mergeN;
    var w4 = mergeN * mergeN * mergeN;

    var l1 = document.getElementById('calc-l1');
    var l2 = document.getElementById('calc-l2');
    var l3 = document.getElementById('calc-l3');
    var l4 = document.getElementById('calc-l4');
    var cardOut = document.getElementById('card-calc-output');

    function updateCardCalc() {
      var pL1 = parseStrictNonNegInt(l1 ? l1.value : 0, totalTarget);
      var pL2 = parseStrictNonNegInt(l2 ? l2.value : 0, Math.ceil(totalTarget / w2));
      var pL3 = parseStrictNonNegInt(l3 ? l3.value : 0, Math.ceil(totalTarget / w3));
      var pL4 = parseStrictNonNegInt(l4 ? l4.value : 0, Math.ceil(totalTarget / w4));
      cardOut.textContent = '';
      if (!pL1.valid || !pL2.valid || !pL3.valid || !pL4.valid) {
        var pe = document.createElement('p');
        var se = document.createElement('strong');
        se.textContent = 'Enter whole non-negative integers within each level cap (decimals are not valid card counts).';
        pe.appendChild(se);
        cardOut.appendChild(pe);
        return;
      }
      var n1 = pL1.value, n2 = pL2.value, n3 = pL3.value, n4 = pL4.value;
      var currentEquiv = n1 + n2 * w2 + n3 * w3 + n4 * w4;
      var remaining = Math.max(0, totalTarget - currentEquiv);
      var adPacksMin = Math.ceil(remaining / adBonus);

      var p1 = document.createElement('p');
      var strong1 = document.createElement('strong');
      strong1.textContent = remaining === 0
        ? 'Unlock ready: you already hold ' + currentEquiv + ' / ' + totalTarget + ' Level 1 card equivalents.'
        : 'Still needed: ' + remaining + ' Level 1 cards (' + currentEquiv + ' / ' + totalTarget + ' collected).';
      p1.appendChild(strong1);

      var p2 = document.createElement('p');
      p2.textContent = remaining === 0
        ? 'Merge triples up to Level ' + unlockLv + ' in your Coolmath card garage to unlock the vehicle.'
        : 'Theoretical minimum (assuming every drop matches the target car): ' + remaining + ' minute-chest pulls, or ' + adPacksMin + ' ad-bonus ' + adBonus + '-card packs. Random pool drops increase actual pulls required.';

      cardOut.appendChild(p1);
      cardOut.appendChild(p2);
    }

    [l1, l2, l3, l4].forEach(function (el) {
      if (el) el.addEventListener('input', updateCardCalc);
    });
    updateCardCalc();
  }

  /* 4. Booster & Coin Rush Break-Even Calculator (all parameters sourced from page JSON config) */
  var roiCalc = document.getElementById('roi-calculator');
  if (roiCalc && calcCfg.booster_prices && calcCfg.roi_defaults) {
    var pDS = Number(calcCfg.booster_prices['double-score']);
    var pCI = Number(calcCfg.booster_prices['car-insurance']);
    var pCR = Number(calcCfg.booster_prices['coin-rush']);
    var rd = calcCfg.roi_defaults;
    var defaultMult = Number(rd.default_mult);
    var maxScore = Number(rd.max_score);
    var maxCoins = Number(rd.max_coins);
    var dsMult = Number(rd.double_score_mult);

    var scoreIn = document.getElementById('roi-score');
    var coinsIn = document.getElementById('roi-coins');
    var multSel = document.getElementById('roi-mult');
    var pairSel = document.getElementById('roi-pair');
    var roiOut = document.getElementById('roi-calc-output');

    function findRoundedThreshold(cost, mult, strictPositive) {
      var n = Math.max(0, Math.floor(cost / (mult - 1)) - 2);
      while (n <= maxCoins) {
        var extra = Math.round(n * mult) - n;
        if (strictPositive ? (extra > cost) : (extra >= cost)) return n;
        n += 1;
      }
      return maxCoins;
    }

    function updateRoiCalc() {
      var pScore = parseStrictNonNegInt(scoreIn ? scoreIn.value : 0, maxScore);
      var pCoins = parseStrictNonNegInt(coinsIn ? coinsIn.value : 0, maxCoins);
      roiOut.textContent = '';
      if (!pScore.valid || !pCoins.valid) {
        var pe = document.createElement('p');
        var se = document.createElement('strong');
        se.textContent = 'Enter whole non-negative integers (score 0–' + maxScore + ', coins 0–' + maxCoins + ').';
        pe.appendChild(se);
        roiOut.appendChild(pe);
        return;
      }
      var avgScore = pScore.value;
      var normalCoins = pCoins.value;
      var mult = Number(multSel ? multSel.value : defaultMult);
      if (!Number.isFinite(mult) || mult <= 1) mult = defaultMult;
      var pairMode = pairSel ? pairSel.value : 'rush-only';
      var bundleCost = pairMode === 'rush-insurance' ? (pCR + pCI) : pCR;
      var bundleLabel = pairMode === 'rush-insurance'
        ? 'Coin Rush (' + pCR + 'c) + Car Insurance (' + pCI + 'c) = ' + bundleCost + 'c total'
        : 'Coin Rush only (' + pCR + 'c)';

      var estTotalCoins = Math.round(normalCoins * mult);
      var extraCoins = estTotalCoins - normalCoins;
      var netVsUnboosted = extraCoins - bundleCost;
      var breakEvenNormal = findRoundedThreshold(bundleCost, mult, false);
      var profitNormal = findRoundedThreshold(bundleCost, mult, true);
      var doubleScoreOut = avgScore * dsMult;

      var p1 = document.createElement('p');
      var s1 = document.createElement('strong');
      s1.textContent = bundleLabel + ': ';
      p1.appendChild(s1);
      if (netVsUnboosted > 0) {
        p1.appendChild(document.createTextNode('At ' + mult.toFixed(1) + 'x pickup, estimated ' + estTotalCoins + ' total coins (+' + extraCoins + ' extra vs unboosted, +' + netVsUnboosted + ' net profit after ' + bundleCost + 'c cost). Break-even starts at ' + breakEvenNormal + ' unboosted coins; net profit starts at ' + profitNormal + '.'));
      } else if (netVsUnboosted === 0) {
        p1.appendChild(document.createTextNode('At ' + mult.toFixed(1) + 'x pickup, estimated ' + estTotalCoins + ' total coins (+' + extraCoins + ' extra vs unboosted, 0 net — exact break-even at ' + breakEvenNormal + ' unboosted coins; net profit starts at ' + profitNormal + ').'));
      } else {
        p1.appendChild(document.createTextNode('At ' + mult.toFixed(1) + 'x pickup, estimated ' + estTotalCoins + ' total coins (+' + extraCoins + ' extra vs unboosted, ' + netVsUnboosted + ' net after ' + bundleCost + 'c cost). Break-even starts at ' + breakEvenNormal + ' unboosted coins; net profit starts at ' + profitNormal + '.'));
      }

      var p2 = document.createElement('p');
      var s2 = document.createElement('strong');
      s2.textContent = 'Double Score (' + pDS + 'c): ';
      p2.appendChild(s2);
      p2.appendChild(document.createTextNode('Projects ' + doubleScoreOut + ' points from a ' + avgScore + '-point base run (' + dsMult + 'x score only, 0 extra coins). Score does not affect Coin Rush coin profit.'));

      roiOut.appendChild(p1);
      roiOut.appendChild(p2);
    }

    [scoreIn, coinsIn, multSel, pairSel].forEach(function (el) {
      if (el) {
        el.addEventListener('input', updateRoiCalc);
        el.addEventListener('change', updateRoiCalc);
      }
    });
    updateRoiCalc();
  }

  /* 5. Daily & Spin Rewards Table Sorter */
  var dailyTable = document.getElementById('daily-table');
  var dailySort = document.getElementById('daily-sort');
  if (dailyTable && dailySort) {
    var dBody = dailyTable.querySelector('tbody');
    var dRows = Array.prototype.slice.call(dBody.querySelectorAll('tr[data-slot]'));
    function applyDailySort() {
      var mode = dailySort.value || 'value-desc';
      dRows.sort(function (a, b) {
        var sa = Number(a.getAttribute('data-slot'));
        var sb = Number(b.getAttribute('data-slot'));
        var va = Number(a.getAttribute('data-value'));
        var vb = Number(b.getAttribute('data-value'));
        if (mode === 'slot-asc') return sa - sb;
        if (mode === 'value-asc') return va - vb || sa - sb;
        return vb - va || sa - sb;
      });
      dRows.forEach(function (r) { dBody.appendChild(r); });
    }
    dailySort.addEventListener('change', applyDailySort);
    applyDailySort();
  }
})();
