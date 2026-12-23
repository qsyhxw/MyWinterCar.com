/* Drift Boss Guide Hub — Interactive Navigation, Filters & Calculators */
(function () {
  'use strict';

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
      tierSelect.addEventListener('change', function () {
        applyCars();
      });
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

  /* 3. Coolmath / CrazyGames Level 5 Card Merge Calculator (3^4 = 81 L1 cards) */
  var cardCalc = document.getElementById('card-calculator');
  if (cardCalc) {
    var l1 = document.getElementById('calc-l1');
    var l2 = document.getElementById('calc-l2');
    var l3 = document.getElementById('calc-l3');
    var l4 = document.getElementById('calc-l4');
    var cardOut = document.getElementById('card-calc-output');

    function updateCardCalc() {
      var n1 = Math.max(0, parseInt(l1.value, 10) || 0);
      var n2 = Math.max(0, parseInt(l2.value, 10) || 0);
      var n3 = Math.max(0, parseInt(l3.value, 10) || 0);
      var n4 = Math.max(0, parseInt(l4.value, 10) || 0);
      var totalTarget = 81;
      var currentEquiv = n1 + n2 * 3 + n3 * 9 + n4 * 27;
      var remaining = Math.max(0, totalTarget - currentEquiv);
      var adPacks = Math.ceil(remaining / 10);

      cardOut.textContent = '';
      var p1 = document.createElement('p');
      var strong1 = document.createElement('strong');
      strong1.textContent = remaining === 0
        ? 'Unlock ready: you already hold ' + currentEquiv + ' / 81 Level 1 card equivalents.'
        : 'Still needed: ' + remaining + ' Level 1 cards (' + currentEquiv + ' / 81 collected).';
      p1.appendChild(strong1);

      var p2 = document.createElement('p');
      p2.textContent = remaining === 0
        ? 'Merge triples up to Level 5 in your card garage to unlock the special vehicle.'
        : 'At 1 card per minute chest (assuming matching drops), that takes at least ' + remaining + ' matching chest pulls, or ' + adPacks + ' ad-bonus 10-card packs.';

      cardOut.appendChild(p1);
      cardOut.appendChild(p2);
    }

    [l1, l2, l3, l4].forEach(function (el) {
      if (el) el.addEventListener('input', updateCardCalc);
    });
    updateCardCalc();
  }

  /* 4. Booster & Coin Rush ROI Calculator */
  var roiCalc = document.getElementById('roi-calculator');
  if (roiCalc) {
    var scoreIn = document.getElementById('roi-score');
    var coinsIn = document.getElementById('roi-coins');
    var roiOut = document.getElementById('roi-calc-output');

    function updateRoiCalc() {
      var avgScore = Math.max(0, parseInt(scoreIn.value, 10) || 0);
      var normalCoins = Math.max(0, parseInt(coinsIn.value, 10) || 0);
      /* Source rule: normal spawns 1 coin tile every 4-7 tiles (avg 5.5); Coin Rush sets hasCoin=true on every tile (~4.5x-5.5x density, conservative 4x realized pickup) */
      var estRushCoins = Math.round(normalCoins * 4.0);
      var rushNet = estRushCoins - 75 - normalCoins;
      var doubleScoreOut = avgScore * 2;

      roiOut.textContent = '';
      var p1 = document.createElement('p');
      var s1 = document.createElement('strong');
      s1.textContent = 'Coin Rush (75 coins): ';
      p1.appendChild(s1);
      if (rushNet > 0) {
        p1.appendChild(document.createTextNode('Estimated ~' + estRushCoins + ' coins collected (about +' + rushNet + ' extra net profit vs running unboosted). Worth activating for coin farming.'));
      } else {
        p1.appendChild(document.createTextNode('Estimated ~' + estRushCoins + ' coins collected (' + rushNet + ' net vs running unboosted). Skip Coin Rush until your unboosted runs average at least 26+ coins (~350+ score).'));
      }

      var p2 = document.createElement('p');
      var s2 = document.createElement('strong');
      s2.textContent = 'Double Score (25 coins): ';
      p2.appendChild(s2);
      p2.appendChild(document.createTextNode('Projects ~' + doubleScoreOut + ' points on this run (score only, no extra coins). ' + (avgScore >= 500 ? 'Strong pick for personal-best attempts.' : 'Save coins for the Fire Truck first; activate once you pass 500 base points reliably.')));

      var p3 = document.createElement('p');
      var s3 = document.createElement('strong');
      s3.textContent = 'Car Insurance (50 coins): ';
      p3.appendChild(s3);
      p3.appendChild(document.createTextNode(avgScore >= 400 ? 'Recommended paired with Double Score or Coin Rush to protect deep runs.' : 'Hold off until you consistently survive past early zigzags.'));

      roiOut.appendChild(p1);
      roiOut.appendChild(p2);
      roiOut.appendChild(p3);
    }

    [scoreIn, coinsIn].forEach(function (el) {
      if (el) el.addEventListener('input', updateRoiCalc);
    });
    updateRoiCalc();
  }

  /* 5. Daily Rewards Table Sorter */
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
