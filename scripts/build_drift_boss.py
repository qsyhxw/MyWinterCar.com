"""Deterministic static generator for the Drift Boss GAME_HUB on mywintercar.com.
Standard library only (CI zero-third-party-dependency compliant).
"""
from __future__ import annotations

import hashlib
import html
import json
import re
import struct
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA_PAGES = ROOT / "data" / "drift-boss-pages.json"
DATA_GAME = ROOT / "data" / "drift-boss-data.json"

GA_INLINE_SCRIPT = (
    "window.dataLayer = window.dataLayer || [];\n"
    "      function gtag(){dataLayer.push(arguments);}\n"
    "      gtag('js', new Date());\n"
    "      gtag('config', 'G-G0QRC4NKKP');"
)


def lf_hash(rel_path: str) -> str:
    p = ROOT / rel_path.lstrip("/")
    if not p.is_file():
        raise FileNotFoundError(f"Missing required asset for hashing: {p}")
    raw = p.read_bytes().replace(b"\r\n", b"\n")
    return hashlib.sha256(raw).hexdigest()[:10]


def raw_sha256(rel_path: str) -> str:
    p = ROOT / rel_path.lstrip("/")
    if not p.is_file():
        raise FileNotFoundError(f"Missing required asset for integrity digest: {p}")
    return hashlib.sha256(p.read_bytes()).hexdigest()


def webp_size(rel_path: str) -> tuple[int, int]:
    p = ROOT / rel_path.lstrip("/")
    if not p.is_file():
        raise FileNotFoundError(f"Missing image asset: {p}")
    data = p.read_bytes()
    if data[:4] != b"RIFF" or data[8:12] != b"WEBP":
        raise ValueError(f"Unsupported non-WebP image: {p}")
    chunk = data[12:16]
    if chunk == b"VP8X":
        w = 1 + int.from_bytes(data[24:27], "little")
        h = 1 + int.from_bytes(data[27:30], "little")
        return w, h
    if chunk == b"VP8 ":
        w = struct.unpack("<H", data[26:28])[0] & 0x3FFF
        h = struct.unpack("<H", data[28:30])[0] & 0x3FFF
        return w, h
    if chunk == b"VP8L":
        bits = struct.unpack("<I", data[21:25])[0]
        w = (bits & 0x3FFF) + 1
        h = ((bits >> 14) & 0x3FFF) + 1
        return w, h
    raise ValueError(f"Unknown WebP chunk {chunk!r} in {p}")


def esc(text: object) -> str:
    return html.escape(str(text), quote=True)


def json_script(obj: dict, script_type: str = "application/ld+json", elem_id: str | None = None) -> str:
    raw = json.dumps(obj, ensure_ascii=False, separators=(",", ":")).replace("<", "\\u003c")
    id_attr = f' id="{esc(elem_id)}"' if elem_id else ""
    return f'<script type="{esc(script_type)}"{id_attr}>{raw}</script>'


def write_lf(path: Path, text: str) -> None:
    cleaned = "\n".join(line.rstrip() for line in text.replace("\r\n", "\n").splitlines()) + "\n"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(cleaned.encode("utf-8"))


def write_preserve_eol(path: Path, new_text: str) -> None:
    raw_old = path.read_bytes()
    use_crlf = b"\r\n" in raw_old
    normalized = new_text.replace("\r\n", "\n")
    cleaned = "\n".join(line.rstrip() for line in normalized.splitlines()) + "\n"
    if use_crlf:
        cleaned = cleaned.replace("\n", "\r\n")
    path.write_bytes(cleaned.encode("utf-8"))


def img_tag(src: str, alt: str, *, eager: bool = False, cls: str = "") -> str:
    w, h = webp_size(src)
    attrs = [f'src="{esc(src)}"', f'alt="{esc(alt)}"', f'width="{w}"', f'height="{h}"']
    if cls:
        attrs.append(f'class="{esc(cls)}"')
    attrs.append('loading="eager"' if eager else 'loading="lazy"')
    attrs.append('decoding="async"')
    return "<img " + " ".join(attrs) + ">"


def compute_metrics(game: dict) -> dict:
    cars = game["cars"]
    car_count = len(cars)
    total_car_cost = sum(c["price"] for c in cars)
    starter_grip = cars[0]["grip"]
    best_car = max(cars, key=lambda c: c["grip"])
    grip_gain_pct = round((best_car["grip"] - starter_grip) / starter_grip * 100.0, 1)
    direct_savings = total_car_cost - best_car["price"]
    cs = game["card_system"]
    cards_for_lv5 = cs["copies_per_merge"] ** (cs["unlock_level"] - 1)

    boosters_by_id = {b["id"]: b for b in game["boosters"]}
    boosters_by_key = {b["reward_key"]: b for b in game["boosters"]}

    # Derive every reward slot's coin-equivalent value dynamically from booster prices (single source of truth)
    derived_rewards = []
    cash_total = 0
    for slot in game["daily_rewards"]:
        if slot["type"] == "coins":
            val = slot["qty"]
            cash_total += slot["qty"]
        else:
            val = slot["qty"] * boosters_by_key[slot["type"]]["price"]
        derived_rewards.append({**slot, "coin_value": val})

    daily_total_value = sum(r["coin_value"] for r in derived_rewards)
    daily_avg_value = daily_total_value / len(derived_rewards)
    daily_cash_avg = cash_total / len(derived_rewards)

    return {
        "car_count": car_count,
        "total_car_cost": total_car_cost,
        "starter_grip": starter_grip,
        "best_car": best_car,
        "grip_gain_pct": grip_gain_pct,
        "direct_savings": direct_savings,
        "cards_for_lv5": cards_for_lv5,
        "derived_rewards": derived_rewards,
        "daily_slot_count": len(derived_rewards),
        "daily_total_value": daily_total_value,
        "daily_avg_value": daily_avg_value,
        "daily_cash_avg": daily_cash_avg,
        "track_pattern_count": len(game["track_patterns"]),
        "minigame_count": len(game["minigames"]),
        "platform_count": len(game["platforms"]),
        "boosters": boosters_by_id,
    }


def render_shell(
    page: dict,
    pages_cfg: dict,
    body_html: str,
    *,
    is_hub: bool,
    extra_ld: list[dict],
    asset_hashes: dict[str, str],
    calc_config: dict | None = None,
) -> str:
    origin = pages_cfg["site_origin"].rstrip("/")
    canonical = origin + page["url"]
    og_image = origin + page["og_image"]
    nav_pages = [p for p in pages_cfg["pages"] if p.get("nav")]
    footer_pages = [p for p in pages_cfg["pages"] if p.get("footer")]
    include_ads = not page.get("plain", False)

    nav_links = []
    for np in nav_pages:
        cur = ' aria-current="page"' if np["id"] == page["id"] else ""
        nav_links.append(f'<a href="{esc(np["url"])}"{cur}>{esc(np["nav_label"])}</a>')

    footer_guides = "\n".join(
        f'          <a href="{esc(fp["url"])}">{esc(fp["nav_label"])}</a>'
        for fp in footer_pages
    )
    footer_official = "\n".join(
        f'          <a href="{esc(o["url"])}" target="_blank" rel="noopener noreferrer">{esc(o["label"])}</a>'
        for o in pages_cfg["footer"]["official"]
    )
    latest_links = "\n".join(
        f'          <a href="{esc(fp["url"])}">{esc(fp["nav_label"])} ({esc(fp["updated"])})</a>'
        for fp in footer_pages[1:4]
    )

    css_links = [
        f'<link rel="stylesheet" href="/assets/guide-article-layout.css?v={asset_hashes["layout"]}">',
        f'<link rel="stylesheet" href="/assets/drift-boss/theme.css?v={asset_hashes["theme"]}">',
    ]
    if is_hub:
        css_links.append(f'<link rel="stylesheet" href="/assets/drift-boss/hub.css?v={asset_hashes["hub"]}">')

    ads_block = ""
    if include_ads:
        ads_block = (
            '\n  <script async src="https://pagead2.googlesyndication.com/pagead/js/adsbygoogle.js?client=ca-pub-8830315294299920" '
            'crossorigin="anonymous"></script>'
        )

    ld_blocks = "\n  ".join(json_script(item, "application/ld+json") for item in extra_ld)
    cfg_block = ("\n  " + json_script(calc_config, "application/json", "db-calc-config")) if calc_config else ""
    body_cls = "drift-boss-theme drift-boss-hub" if is_hub else "drift-boss-theme drift-boss-guide"
    main_cls = "db-hub-main" if is_hub else "db-main"

    brand_thumb = img_tag("/assets/drift-boss/cars/car-7-fire-truck.webp", "", eager=True)

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <link rel="icon" href="/favicon.svg" type="image/svg+xml">
  <link rel="icon" href="/favicon.ico" sizes="any">
  <link rel="icon" href="/favicon-32x32.png" type="image/png" sizes="32x32">
  <link rel="icon" href="/favicon-192x192.png" type="image/png" sizes="192x192">
  <link rel="apple-touch-icon" href="/apple-touch-icon.png">
  <title>{esc(page["title"])}</title>
  <meta name="description" content="{esc(page["description"])}">
  <link rel="canonical" href="{esc(canonical)}">
  <meta property="og:type" content="website">
  <meta property="og:title" content="{esc(page["title"])}">
  <meta property="og:description" content="{esc(page["description"])}">
  <meta property="og:url" content="{esc(canonical)}">
  <meta property="og:image" content="{esc(og_image)}">
  <meta name="twitter:card" content="summary_large_image">
  {" ".join(css_links)}
  <script async src="https://www.googletagmanager.com/gtag/js?id=G-G0QRC4NKKP"></script>
  <script>
      {GA_INLINE_SCRIPT}
  </script>{ads_block}
  {ld_blocks}
</head>
<body class="{body_cls}" data-format="{esc(page["format"])}">
  <a class="skip-link" href="#main-content">Skip to main content</a>
  <header class="db-header">
    <div class="db-header-inner">
      <a class="db-brand" href="{esc(pages_cfg["hub_url"])}">
        <span class="db-brand-badge" aria-hidden="true">{brand_thumb}</span>
        <span class="db-brand-text">
          <span class="db-brand-title">Drift Boss</span>
          <span class="db-brand-sub">Guide &amp; Stats Hub</span>
        </span>
      </a>
      <button type="button" class="db-menu-btn" data-db-menu-btn aria-expanded="false" aria-controls="db-primary-nav">Menu</button>
      <nav id="db-primary-nav" class="db-nav" data-db-nav aria-label="Drift Boss navigation">
        {"".join(nav_links)}
      </nav>
    </div>
  </header>

  <main id="main-content" class="{main_cls}">
{body_html}
  </main>

  <footer class="site-footer" data-reg>
    <div class="footer-grid">
      <div class="footer-brand">
        <p class="footer-brand-name">{esc(pages_cfg["site_name"])}</p>
        <p>{esc(pages_cfg["footer"]["tagline"])}</p>
        <p>{esc(pages_cfg["footer"]["disclaimer"])}</p>
        <p class="footer-version">Checked {esc(pages_cfg["updated"])} · {esc(pages_cfg["version_label"])}</p>
      </div>
      <div class="footer-col">
        <h2>Drift Boss Guides</h2>
{footer_guides}
      </div>
      <div class="footer-col">
        <h2>Latest Updates</h2>
{latest_links}
      </div>
      <div class="footer-col">
        <h2>Official Play Portals</h2>
{footer_official}
      </div>
    </div>
    <div class="footer-info">
      <span>Hosted on {esc(pages_cfg["parent_site_name"])}</span>
      <div class="footer-info-links">
        <a href="/drift-boss/about/">About</a>
        <a href="/drift-boss/contact/">Contact</a>
        <a href="/privacy#drift-boss">Privacy</a>
        <a href="/#more-games">More games</a>
      </div>
    </div>
  </footer>{cfg_block}
  <script defer src="/assets/drift-boss/drift-boss.js?v={asset_hashes["js"]}"></script>
</body>
</html>
"""


def render_breadcrumb(page: dict, pages_cfg: dict) -> tuple[str, dict]:
    origin = pages_cfg["site_origin"].rstrip("/")
    html_bc = (
        '<nav class="db-breadcrumb" aria-label="Breadcrumb">'
        f'<a href="{esc(pages_cfg["hub_url"])}">Drift Boss Hub</a>'
        '<span aria-hidden="true">/</span>'
        f'<span aria-current="page">{esc(page["nav_label"] if page.get("nav_label") else page["h1"])}</span>'
        "</nav>"
    )
    ld = {
        "@context": "https://schema.org",
        "@type": "BreadcrumbList",
        "itemListElement": [
            {"@type": "ListItem", "position": 1, "name": "Drift Boss Hub", "item": origin + pages_cfg["hub_url"]},
            {"@type": "ListItem", "position": 2, "name": page["h1"], "item": origin + page["url"]},
        ],
    }
    return html_bc, ld


def render_related(page: dict, pages_cfg: dict) -> str:
    by_id = {p["id"]: p for p in pages_cfg["pages"]}
    cards = []
    for rid in page.get("related", []):
        rp = by_id[rid]
        title = rp.get("card_title") or rp["h1"]
        blurb = rp.get("card_blurb") or rp["description"]
        cards.append(
            f'<a class="db-related-card" href="{esc(rp["url"])}">'
            f'<strong>{esc(title)}</strong>'
            f'<span>{esc(blurb)}</span>'
            "</a>"
        )
    return (
        '<section class="db-related" aria-labelledby="related-heading">'
        '<h2 id="related-heading">Related Drift Boss Guides</h2>'
        f'<div class="db-related-grid">{"".join(cards)}</div>'
        "</section>"
    )


def build_hub(page: dict, pages_cfg: dict, game: dict, m: dict, asset_hashes: dict[str, str]) -> str:
    cars = game["cars"]
    best = m["best_car"]
    b_ds = m["boosters"]["double-score"]
    b_ci = m["boosters"]["car-insurance"]
    b_cr = m["boosters"]["coin-rush"]

    garage_chips = []
    for c in cars:
        cls = "db-car-chip is-best" if c["slug"] == best["slug"] else "db-car-chip"
        short_name = c["name"].replace(" (Standard)", "").replace("Yellow ", "")
        garage_chips.append(
            f'<a class="{cls}" href="/drift-boss/cars/?car={esc(c["slug"])}#car-table">'
            f'{img_tag(c["image"], "", eager=True)}'
            '<span class="db-car-chip-meta">'
            f'<span class="db-car-chip-name">{esc(short_name)}</span>'
            f'<span class="db-car-chip-stat">{c["price"]}c · {c["grip"]:.3f}</span>'
            "</span></a>"
        )

    featured_cards = []
    compact_cards = []
    for p in sorted([x for x in pages_cfg["pages"] if x.get("card")], key=lambda x: x["card_order"]):
        is_photo = "/cars/" in p["card_icon"]
        icon_cls = "db-entry-icon is-photo" if is_photo else "db-entry-icon"
        card_cls = "db-entry-card is-featured" if p.get("card_featured") else "db-entry-card"
        card_html = (
            f'<a class="{card_cls}" href="{esc(p["url"])}">'
            f'<span class="{icon_cls}" aria-hidden="true">{img_tag(p["card_icon"], "", eager=True)}</span>'
            '<span class="db-entry-body">'
            f'<span class="db-entry-title">{esc(p["card_title"])}</span>'
            f'<span class="db-entry-blurb">{esc(p["card_blurb"])}</span>'
            "</span></a>"
        )
        if p.get("card_featured"):
            featured_cards.append(card_html)
        else:
            compact_cards.append(card_html)

    for extra in pages_cfg["hub_extra_cards"]:
        compact_cards.append(
            f'<a class="db-entry-card" href="{esc(extra["url"])}">'
            f'<span class="db-entry-icon" aria-hidden="true">{img_tag(extra["icon"], "", eager=False)}</span>'
            '<span class="db-entry-body">'
            f'<span class="db-entry-title">{esc(extra["title"])}</span>'
            f'<span class="db-entry-blurb">{esc(extra["blurb"])}</span>'
            "</span></a>"
        )

    platform_rows = []
    for idx, plat in enumerate(game["platforms"]):
        if idx < 3:
            name_cell = f'<a href="{esc(plat["url"])}" target="_blank" rel="noopener noreferrer">{esc(plat["name"])}</a>'
        else:
            name_cell = esc(plat["name"])
        platform_rows.append(
            "<tr>"
            f"<td><strong>{name_cell}</strong></td>"
            f"<td>{esc(plat['edition'])}</td>"
            f"<td>{esc(plat['cars_system'])}</td>"
            f"<td>{esc(plat['minigames'])}</td>"
            f"<td>{esc(plat['save_sync'])}</td>"
            f"<td>{esc(plat['best_for'])}</td>"
            "</tr>"
        )

    faq_items_html = []
    faq_ld_entities = []
    for item in game["hub_faq"]:
        faq_items_html.append(
            '<details class="db-faq-item" open>'
            f'<summary>{esc(item["q"])}</summary>'
            f'<p>{esc(item["a"])}</p>'
            "</details>"
        )
        faq_ld_entities.append(
            {
                "@type": "Question",
                "name": item["q"],
                "acceptedAnswer": {"@type": "Answer", "text": item["a"]},
            }
        )

    upd26 = game["update_2026"]
    upd_cards_html = []
    for feat in upd26["features"]:
        upd_cards_html.append(
            '<div class="db-card">'
            f'<h3>{esc(feat["title"])}</h3>'
            f'<p>{esc(feat["detail"])}</p>'
            f'<p><a href="{esc(feat["link_url"])}">{esc(feat["link_label"])} &rarr;</a></p>'
            "</div>"
        )
    timeline_rows = []
    for row in upd26["timeline"]:
        timeline_rows.append(
            "<tr>"
            f'<td><strong>{esc(row["period"])}</strong></td>'
            f'<td>{esc(row["portal"])}</td>'
            f'<td>{esc(row["milestone"])}</td>'
            "</tr>"
        )

    updates_html = []
    for p in [x for x in pages_cfg["pages"] if x.get("card")]:
        updates_html.append(
            f'<li><span class="db-update-date">{esc(p["updated"])}</span>'
            f'<a href="{esc(p["url"])}"><strong>{esc(p["card_title"])}</strong></a>'
            f'<span>{esc(p["card_blurb"])}</span></li>'
        )

    body = f"""    <section class="db-hero-band">
      <div class="db-hero-inner">
        <div class="db-hero-copy">
          <div class="db-hero-kicker">
            <span class="db-hero-tag">Unofficial Hub</span>
            <span class="db-hero-status">Web &amp; Mobile · Free HTML5 · Updated {esc(pages_cfg["updated"])}</span>
          </div>
          <h1>{esc(page["h1"])}</h1>
          <p class="db-hero-lead">Verified classic client numbers and portal differences for MarketJS&rsquo;s one-button drifter: all {m["car_count"]} car grip values, booster break-even math, {m["track_pattern_count"]} endless track patterns, and Poki vs Coolmath vs CrazyGames builds.</p>
          <div class="db-stat-strip db-preview" aria-label="Key Drift Boss data snapshot">
            <div class="db-stat-box">
              <span class="k">Best Classic Car</span>
              <span class="v">{esc(best["name"])} ({best["grip"]:.3f})</span>
            </div>
            <div class="db-stat-box">
              <span class="k">Booster Prices</span>
              <span class="v">{b_ds["price"]} / {b_ci["price"]} / {b_cr["price"]}c</span>
            </div>
            <div class="db-stat-box">
              <span class="k">Speed Cap</span>
              <span class="v">{game["speed_scaling"]["max_factor"]:.1f}x at Diff {game["speed_scaling"]["cap_difficulty"]}</span>
            </div>
          </div>
          <div class="db-hero-actions">
            <a class="db-hero-cta" href="/drift-boss/cars/">Compare All {m["car_count"]} Cars</a>
            <a class="db-hero-cta-alt" href="/drift-boss/boosters-and-coins/#roi-calculator">Booster ROI Tool</a>
          </div>
        </div>
        <div class="db-hero-visual">
          {img_tag("/assets/drift-boss/frames/drift-zigzag-track.webp", "Fire Truck staying centered on the striped Drift Boss track after clearing a 90-degree zigzag bend", eager=True)}
          <div class="db-hero-caption">
            <span>Fire Truck ({best["price"]}c · +{m["grip_gain_pct"]}% grip)</span>
            <span>All cars share {best["speed"]} base speed</span>
          </div>
        </div>
      </div>
    </section>

    <section class="db-garage-band" aria-labelledby="garage-strip-title">
      <div class="db-garage-shell">
        <div class="db-garage-head">
          <p id="garage-strip-title" class="db-garage-title">Classic {m["car_count"]}-Car Garage Snapshot (Click Any Car to Filter Full Stats)</p>
          <a class="db-garage-link" href="/drift-boss/cars/#car-table">Open full {m["car_count"]}-car table &rarr;</a>
        </div>
        <div class="db-garage-grid">
          {"".join(garage_chips)}
        </div>
      </div>
    </section>

    <section class="db-section" data-hub-entries aria-labelledby="hub-guides-title">
      <h2 id="hub-guides-title">Core Guides &amp; Tools</h2>
      <div class="db-entries-featured">
        {"".join(featured_cards)}
      </div>
      <div class="db-entries-compact">
        {"".join(compact_cards)}
      </div>
    </section>

    <section id="update-2026" class="db-section" aria-labelledby="update-2026-title">
      <h2 id="update-2026-title">Drift Boss 2026 Update &amp; Release Timeline</h2>
      <div class="db-answer">
        <p class="db-answer-label">{esc(upd26["headline"])}</p>
        <p>{esc(upd26["summary"])}</p>
      </div>
      <div class="db-card-grid">
        {"".join(upd_cards_html)}
      </div>
      <p class="db-scroll-hint">Scroll table horizontally to compare all columns.</p>
      <div class="db-table-wrap">
        <table class="db-table">
          <thead>
            <tr>
              <th>Date</th>
              <th>Portal / Build</th>
              <th>Verified Release or Update Milestone</th>
            </tr>
          </thead>
          <tbody>
            {"".join(timeline_rows)}
          </tbody>
        </table>
      </div>
    </section>

    <section id="platforms" class="db-section" aria-labelledby="platforms-title">
      <h2 id="platforms-title">Poki vs CrazyGames vs Coolmath Games vs Math Playground</h2>
      <p>Players often see conflicting advice about cards, chests, and minigames because Drift Boss hosts different feature builds across major web portals. Use this table to pick the host that matches what each portal documents:</p>
      <p class="db-scroll-hint">Scroll table horizontally to compare all columns.</p>
      <div class="db-table-wrap">
        <table class="db-table">
          <thead>
            <tr>
              <th>Platform</th>
              <th>Hosted Edition</th>
              <th>Cars &amp; Unlock System</th>
              <th>Daily Minigames</th>
              <th>Save Behavior</th>
              <th>Best For</th>
            </tr>
          </thead>
          <tbody>
            {"".join(platform_rows)}
          </tbody>
        </table>
      </div>
    </section>

    <section class="db-section" aria-labelledby="updates-title">
      <h2 id="updates-title">Latest Drift Boss Guides</h2>
      <ul class="db-updates-list">
        {"".join(updates_html)}
      </ul>
    </section>

    <section class="db-section" aria-labelledby="about-game-title">
      <h2 id="about-game-title">How Drift Boss Works</h2>
      <p>Created by MarketJS in HTML5, Drift Boss moves your car forward automatically along a floating, guardrail-free zigzag platform. Hold the Spacebar, left mouse button, or touchscreen to drift right; release to steer left. In the classic client, survival after the start gate adds {game["speed_scaling"]["score_per_sec_base"]} points per second ({game["speed_scaling"]["score_per_sec_double"]} with Double Score), while coins along the track fund higher-grip cars and single-run boosters.</p>
    </section>

    <section id="faq" class="db-section" aria-labelledby="faq-title">
      <h2 id="faq-title">Drift Boss FAQ</h2>
      <div class="db-faq-list">
        {"".join(faq_items_html)}
      </div>
    </section>"""

    ld = [{"@context": "https://schema.org", "@type": "FAQPage", "mainEntity": faq_ld_entities}]
    return render_shell(page, pages_cfg, body, is_hub=True, extra_ld=ld, asset_hashes=asset_hashes)


def build_cars(page: dict, pages_cfg: dict, game: dict, m: dict, asset_hashes: dict[str, str]) -> str:
    bc_html, bc_ld = render_breadcrumb(page, pages_cfg)
    cars = game["cars"]
    best = m["best_car"]
    starter_grip = m["starter_grip"]
    cs = game["card_system"]

    rows = []
    for c in cars:
        gain = (c["grip"] - starter_grip) / starter_grip * 100.0
        gain_str = "Baseline" if c["index"] == 0 else f"+{gain:.1f}%"
        pct_bar = int(round((c["grip"] - 0.030) / (0.058 - 0.030) * 100))
        tier_badge = "db-pill-gold" if c["tier"] == "Best" else ("db-pill-lime" if c["tier"] == "High" else "db-pill-dark")
        rows.append(
            f'<tr id="car-{esc(c["slug"])}" data-slug="{esc(c["slug"])}" data-tier="{esc(c["tier"])}" data-price="{c["price"]}" data-grip="{c["grip"]:.3f}">'
            '<td><div class="db-entity-cell">'
            f'<span class="db-thumb-slot">{img_tag(c["image"], "", eager=(c["index"] >= 6))}</span>'
            f'<div><strong>{esc(c["name"])}</strong><br><span style="font-size:0.8rem;color:#4b5563;">{esc(c["mesh_id"])}</span></div>'
            "</div></td>"
            f'<td class="db-num">{c["price"]}</td>'
            f'<td class="db-num">{c["speed"]}</td>'
            f'<td class="db-num">{c["grip"]:.3f}<span class="db-grip-bar" aria-hidden="true"><span class="db-grip-fill" style="width:{pct_bar}%"></span></span></td>'
            f'<td class="db-num">{gain_str}</td>'
            f'<td><span class="db-pill {tier_badge}">{esc(c["tier"])}</span></td>'
            f'<td>{esc(c["notes"])}</td>'
            "</tr>"
        )

    body = f"""    {bc_html}
    <h1>{esc(page["h1"])}</h1>
    <p class="db-meta-line">
      <span>{esc(pages_cfg["site_name"])} · Updated {esc(page["updated"])}</span>
      <span class="db-pill db-pill-gold">{m["car_count"]} Classic Cars · {m["total_car_cost"]:,} Total Coins</span>
      <span class="db-pill db-pill-lime">Best Pick: {esc(best["name"])} ({best["price"]}c)</span>
    </p>

    <div class="db-answer">
      <p class="db-answer-label">Quick Verdict</p>
      <p><strong>Skip every mid-tier car and buy the {esc(best["name"])} ({best["price"]} coins) first.</strong> All {m["car_count"]} classic vehicles share the exact same base speed ({best["speed"]}), while tire friction climbs stepwise per vehicle from {starter_grip:.3f} on the starter Green Car to {best["grip"]:.3f} on the {esc(best["name"])} (+{m["grip_gain_pct"]}% grip). Going straight to {best["price"]} coins saves {m["direct_savings"]:,} coins compared to buying the entire garage ({m["total_car_cost"]:,} coins).</p>
    </div>

    <nav class="db-toc" aria-label="On this page">
      <a href="#car-table">All {m["car_count"]} Cars Table</a>
      <a href="#upgrade-route">Fastest Unlock Order</a>
      <a href="#myth-check">Speed &amp; Fake Name Clarifications</a>
      <a href="#card-calculator">Coolmath Level 5 Card Calculator</a>
    </nav>

    <section aria-labelledby="cars-db-title">
      <h2 id="cars-db-title">All {m["car_count"]} Classic Drift Boss Cars (Verified Client Stats)</h2>
      <div class="db-controls">
        <div class="db-field">
          <label for="car-search">Search vehicle or note</label>
          <input id="car-search" type="search" placeholder="e.g. Fire Truck, Taxi, 0.055">
        </div>
        <div class="db-field">
          <label for="car-tier">Filter recommendation</label>
          <select id="car-tier">
            <option value="all">All tiers ({m["car_count"]})</option>
            <option value="Best">Best pick</option>
            <option value="High">High grip</option>
            <option value="Mid">Mid tier</option>
            <option value="Skip">Skip / Early</option>
            <option value="Starter">Starter</option>
          </select>
        </div>
        <div class="db-field">
          <label for="car-sort">Sort by</label>
          <select id="car-sort">
            <option value="grip-desc">Tire Grip: Highest first</option>
            <option value="price-asc">Price: Lowest first</option>
            <option value="price-desc">Price: Highest first</option>
            <option value="grip-asc">Tire Grip: Lowest first</option>
          </select>
        </div>
        <button id="car-reset" type="button" class="db-btn db-btn-secondary">Reset</button>
      </div>
      <p id="car-count" class="db-count-bar" aria-live="polite">Showing {m["car_count"]} of {m["car_count"]} classic vehicles.</p>
      <p class="db-scroll-hint">Scroll table horizontally to compare all columns.</p>
      <div class="db-table-wrap">
        <table id="car-table" class="db-table">
          <thead>
            <tr>
              <th>Vehicle</th>
              <th>Cost (Coins)</th>
              <th>Base Speed</th>
              <th>Tire Grip (Friction)</th>
              <th>Grip vs Starter</th>
              <th>Priority</th>
              <th>Handling &amp; Unlock Note</th>
            </tr>
          </thead>
          <tbody>
            {"".join(rows)}
            <tr id="car-empty-row" hidden>
              <td colspan="7">No vehicles match your filter. Click Reset to view all {m["car_count"]} classic Drift Boss cars.</td>
            </tr>
          </tbody>
        </table>
      </div>
    </section>

    <section id="upgrade-route" class="db-prose" aria-labelledby="route-title">
      <h2 id="route-title">Fastest Unlock Route (Save {m["direct_savings"]:,} Coins)</h2>
      <p>The classic garage does not require sequential unlocking—you can purchase the {esc(best["name"])} immediately as soon as your balance reaches {best["price"]} coins. Intermediate cars raise friction by only +0.002 to +0.003 per tier while draining coins needed for boosters.</p>
      <ol>
        <li><strong>0 to 500 coins:</strong> Drive the starter Green Car, claim sequential Daily Rewards, and spin Spin-to-Win wheels (each spin averages {m["daily_avg_value"]:.2f} coins in shop value, including {m["daily_cash_avg"]:.2f} direct coins).</li>
        <li><strong>At 500 coins:</strong> Buy the <strong>{esc(best["name"])}</strong> directly for maximum {best["grip"]:.3f} friction.</li>
        <li><strong>After 500 coins:</strong> Invest surplus coins into <a href="/drift-boss/boosters-and-coins/">Car Insurance and Coin Rush</a> rather than cosmetic mid-tier cars, unless you want to collect all {m["car_count"]} vehicles ({m["total_car_cost"]:,} coins total).</li>
      </ol>
      <figure class="db-figure">
        {img_tag("/assets/drift-boss/frames/garage-firetruck-hero.webp", "Fire Truck displayed on the striped track in the Drift Boss classic v3 garage menu preview")}
        <figcaption>Garage preview capture of the Fire Truck (500 coins in the classic shop, 0.055 friction, identical 30 base speed).</figcaption>
      </figure>
    </section>

    <section id="myth-check" class="db-prose" aria-labelledby="myth-title">
      <h2 id="myth-title">Speed Myths &amp; Fake Car Lists Clarified</h2>
      <div class="db-card-grid">
        <div class="db-card">
          <h3>Is the Fire Truck slower than the Police Car?</h3>
          <p>No. Every single vehicle in the classic client sets both default speed and max speed to <strong>30</strong>. The Fire Truck only looks heavier because its boxy red 3D mesh fills more of the lane; mechanically it runs at identical speed with higher cornering traction.</p>
        </div>
        <div class="db-card">
          <h3>Why do some guides list &ldquo;Thunder Muscle&rdquo; or &ldquo;Ice Racer&rdquo;?</h3>
          <p>Names like <em>Thunder Muscle</em>, <em>Ice Racer</em>, <em>Night Cab</em>, and <em>Rookie</em> do not exist in the official MarketJS classic garage. The authentic {m["car_count"]} coin-shop vehicles are Standard, Pickup, Taxi, Police Car, Blue Van, Ice Cream Truck, Ambulance, and Fire Truck.</p>
        </div>
      </div>
    </section>

    <section id="card-calculator" class="db-prose" aria-labelledby="card-calc-title">
      <h2 id="card-calc-title">How to Get Cards &amp; Level 5 Special Cars (Coolmath Games)</h2>
      <p>Added in the <strong>Coolmath Games April 2026 Update</strong> (listing last updated Dec 14, 2026), additional specialty cars unlock through treasure chests and card merges. Open a free chest every {cs["chest_cooldown_minutes"]} minute for a Level 1 card, or watch an ad on Coolmath for {cs["ad_bonus_cards"]} cards at once. When you see a number badge on the <strong>6-square merge button</strong>, combine {cs["copies_per_merge"]} identical cards of the same car and level to upgrade one tier—reaching Level {cs["unlock_level"]} requires exactly <strong>{cs["copies_per_merge"]}<sup>{cs["unlock_level"] - 1}</sup> = {m["cards_for_lv5"]} Level 1 cards</strong>. See the <a href="/drift-boss/#update-2026">Drift Boss 2026 update breakdown</a> to check which portals include the card system.</p>

      <div class="db-calc-panel">
        <h3>Level {cs["unlock_level"]} Card Merge Progress Calculator</h3>
        <div class="db-calc-grid">
          <div class="db-field">
            <label for="calc-l1">Level 1 Cards (1x)</label>
            <input id="calc-l1" type="number" min="0" max="{m["cards_for_lv5"]}" value="6">
          </div>
          <div class="db-field">
            <label for="calc-l2">Level 2 Cards ({cs["copies_per_merge"]}x)</label>
            <input id="calc-l2" type="number" min="0" max="{m["cards_for_lv5"] // cs["copies_per_merge"]}" value="2">
          </div>
          <div class="db-field">
            <label for="calc-l3">Level 3 Cards ({cs["copies_per_merge"] ** 2}x)</label>
            <input id="calc-l3" type="number" min="0" max="{m["cards_for_lv5"] // (cs["copies_per_merge"] ** 2)}" value="1">
          </div>
          <div class="db-field">
            <label for="calc-l4">Level 4 Cards ({cs["copies_per_merge"] ** 3}x)</label>
            <input id="calc-l4" type="number" min="0" max="{cs["copies_per_merge"]}" value="0">
          </div>
        </div>
        <div id="card-calc-output" class="db-calc-out" aria-live="polite">
          <p><strong>Still needed: 60 Level 1 cards (21 / {m["cards_for_lv5"]} collected).</strong></p>
        </div>
      </div>
    </section>

    {render_related(page, pages_cfg)}"""

    calc_cfg = {"card_system": cs}
    return render_shell(page, pages_cfg, body, is_hub=False, extra_ld=[bc_ld], asset_hashes=asset_hashes, calc_config=calc_cfg)


def build_boosters(page: dict, pages_cfg: dict, game: dict, m: dict, asset_hashes: dict[str, str]) -> str:
    bc_html, bc_ld = render_breadcrumb(page, pages_cfg)
    b_ds = m["boosters"]["double-score"]
    b_ci = m["boosters"]["car-insurance"]
    b_cr = m["boosters"]["coin-rush"]

    booster_rows = []
    for b in game["boosters"]:
        booster_rows.append(
            "<tr>"
            '<td><div class="db-entity-cell">'
            f'<span class="db-icon-slot">{img_tag(b["icon"], "", eager=True)}</span>'
            f'<strong>{esc(b["name"])}</strong>'
            "</div></td>"
            f'<td class="db-num">{b["price"]} coins</td>'
            f'<td class="db-num">{b["starting_free"]} free</td>'
            f'<td>{esc(b["effect"])}</td>'
            f'<td>{esc(b["best_for"])}</td>'
            "</tr>"
        )

    daily_rows = []
    for r in m["derived_rewards"]:
        daily_rows.append(
            f'<tr data-slot="{r["slot"]}" data-value="{r["coin_value"]}">'
            f'<td class="db-num">Day / Slot {r["slot"]}</td>'
            f'<td><strong>{esc(r["reward"])}</strong></td>'
            f'<td class="db-num">{r["coin_value"]} coins</td>'
            f'<td>Day {r["slot"]} in 8-day cycle</td>'
            '<td class="db-num">12.5% (1/8)</td>'
            "</tr>"
        )

    mini_rows = []
    for mg in game["minigames"]:
        mini_rows.append(
            "<tr>"
            f'<td><strong>{esc(mg["name"])}</strong></td>'
            f'<td>{esc(mg["platforms"])}</td>'
            f'<td>{esc(mg["mechanic"])}</td>'
            f'<td>{esc(mg["reward_role"])}</td>'
            "</tr>"
        )

    body = f"""    {bc_html}
    <h1>{esc(page["h1"])}</h1>
    <p class="db-meta-line">
      <span>{esc(pages_cfg["site_name"])} · Updated {esc(page["updated"])}</span>
      <span class="db-pill db-pill-gold">Prices: {b_ds["price"]} / {b_ci["price"]} / {b_cr["price"]} Coins</span>
      <span class="db-pill db-pill-lime">8-Slot Avg Value: {m["daily_avg_value"]:.2f}c</span>
    </p>

    <div class="db-answer">
      <p class="db-answer-label">Best Booster Loadouts</p>
      <p>Every classic save starts with <strong>1 free copy of each booster</strong>. After unlocking the <a href="/drift-boss/cars/">Fire Truck (500 coins)</a>, use <strong>Double Score ({b_ds["price"]}c) + Car Insurance ({b_ci["price"]}c)</strong> for high-score runs. For coin farming, only buy <strong>Coin Rush ({b_cr["price"]}c)</strong>—or pair it with Car Insurance ({b_cr["price"] + b_ci["price"]}c total)—when your extra coins collected reliably exceed the upfront cost (use the calculator below).</p>
    </div>

    <nav class="db-toc" aria-label="On this page">
      <a href="#booster-table">All 3 Boosters</a>
      <a href="#roi-calculator">Coin Rush Calculator</a>
      <a href="#car-insurance">How Car Insurance Works</a>
      <a href="#daily-rewards">Daily Cycle vs Spin-to-Win</a>
      <a href="#minigames">4 Daily Minigames</a>
    </nav>

    <section id="booster-table" aria-labelledby="boosters-title">
      <h2 id="boosters-title">All 3 Drift Boss Boosters &amp; Exact Mechanics</h2>
      <p class="db-scroll-hint">Scroll table horizontally to compare all columns.</p>
      <div class="db-table-wrap">
        <table class="db-table">
          <thead>
            <tr>
              <th>Booster</th>
              <th>Shop Price</th>
              <th>Starter Stock</th>
              <th>Exact Classic Client Mechanic</th>
              <th>When to Equip</th>
            </tr>
          </thead>
          <tbody>
            {"".join(booster_rows)}
          </tbody>
        </table>
      </div>
      <figure class="db-figure">
        {img_tag("/assets/drift-boss/frames/boosters-select-ui.webp", "Drift Boss Select Boosters popup displaying Double Score for 25 coins, Car Insurance for 50 coins, and Coin Rush for 75 coins", eager=True)}
        <figcaption>Classic v3 Select Boosters menu preview showing shop prices ({b_ds["price"]} / {b_ci["price"]} / {b_cr["price"]} coins) and starter stock of 1 each.</figcaption>
      </figure>
    </section>

    <section id="roi-calculator" aria-labelledby="roi-title">
      <h2 id="roi-title">Booster &amp; Coin Rush Break-Even Calculator</h2>
      <p>Normally, coin flags trigger every 4–7 tiles with random and ramp branches. <strong>Coin Rush marks every newly generated tile with <code>hasCoin=true</code></strong>; whenever three consecutive tiles align on the same axis, 3 coins spawn along that line. Because realized pickup depends on track RNG and survival, adjust your unboosted coins, expected multiplier estimate, and whether you pair Car Insurance ({b_cr["price"] + b_ci["price"]}c total):</p>
      <div class="db-calc-panel">
        <div class="db-calc-grid">
          <div class="db-field">
            <label for="roi-score">Average unboosted score</label>
            <input id="roi-score" type="number" min="0" max="{game["roi_defaults"]["max_score"]}" step="25" value="450">
          </div>
          <div class="db-field">
            <label for="roi-coins">Average unboosted coins / run</label>
            <input id="roi-coins" type="number" min="0" max="{game["roi_defaults"]["max_coins"]}" step="5" value="40">
          </div>
          <div class="db-field">
            <label for="roi-mult">Estimated Coin Rush pickup multiplier</label>
            <select id="roi-mult">
              <option value="2.5">2.5x (Conservative)</option>
              <option value="3.0" selected>3.0x (Moderate estimate)</option>
              <option value="4.0">4.0x (Aggressive straightaway luck)</option>
            </select>
          </div>
          <div class="db-field">
            <label for="roi-pair">Booster loadout cost</label>
            <select id="roi-pair">
              <option value="rush-only">Coin Rush only ({b_cr["price"]}c)</option>
              <option value="rush-insurance">Coin Rush + Car Insurance ({b_cr["price"] + b_ci["price"]}c)</option>
            </select>
          </div>
        </div>
        <div id="roi-calc-output" class="db-calc-out" aria-live="polite">
          <p><strong>Coin Rush only ({b_cr["price"]}c):</strong> Enter your run averages above to estimate break-even coins.</p>
        </div>
      </div>
    </section>

    <section id="car-insurance" class="db-prose" aria-labelledby="insurance-title">
      <h2 id="insurance-title">How Car Insurance Respawns Work</h2>
      <p>Car Insurance ({b_ci["price"]} coins) is a single-use safety net consumed automatically when your vehicle drops more than 20 vertical units below the active track platform. The classic client locates the nearest safe flat platform (<code>PLATFORM_FLAT</code>) contacted earlier in the run, places your car 3 units above that tile, and runs a <strong>2-second countdown</strong> before handing input back (if no qualifying safe flat tile exists, the client falls into an edge-case flat-tile fallback path that does not guarantee a clean respawn).</p>
      <ul>
        <li><strong>Check exit direction during the 2-second countdown:</strong> The respawn aligns your nose toward the next connected tile. Avoid holding Spacebar blindly until you see whether the upcoming bend turns left or right.</li>
        <li><strong>One trigger per run:</strong> Even if you hold multiple Car Insurance charges in your stock, only one charge can be activated per run.</li>
      </ul>
    </section>

    <section id="daily-rewards" aria-labelledby="daily-title">
      <h2 id="daily-title">Daily Rewards Cycle vs Spin-to-Win Prize Table</h2>
      <p>Both systems draw from the same {m["daily_slot_count"]}-reward table (total shop value <strong>{m["daily_total_value"]:,} coins</strong>), averaging <strong>{m["daily_avg_value"]:.2f} coins/day</strong> across a complete 8-day Daily Rewards cycle and <strong>{m["daily_avg_value"]:.2f} coins expected</strong> per Spin-to-Win roll (<strong>{m["daily_cash_avg"]:.2f}</strong> direct coins in both), but their award rules differ in the classic client:</p>
      <ul>
        <li><strong>Daily Rewards (Sequential 8-Day Cycle):</strong> Claims advance in fixed order via <code>dayCount % 8</code> (the popup displays {game["daily_visible_boxes"]} visible day boxes at a time). Returning across all 8 days guarantees every prize once.</li>
        <li><strong>Spin-to-Win (Random Wheel):</strong> Triggers every <strong>{game["spin_trigger_kos"]} crashes</strong> in the classic client and picks one of the {m["daily_slot_count"]} slots uniformly at random (<strong>12.5% / 1 in 8</strong> per spin).</li>
      </ul>
      <div class="db-controls" style="grid-template-columns:minmax(0,1fr) auto;">
        <div class="db-field">
          <label for="daily-sort">Sort reward slots</label>
          <select id="daily-sort" data-sort="daily-rewards">
            <option value="value-desc">Shop Value: Highest first</option>
            <option value="slot-asc">Cycle Order (Slots 1–8)</option>
            <option value="value-asc">Shop Value: Lowest first</option>
          </select>
        </div>
        <p id="daily-count" class="db-count-bar" aria-live="polite" style="margin:0;">Showing all {m["daily_slot_count"]} reward slots.</p>
      </div>
      <p class="db-scroll-hint">Scroll table horizontally to compare all columns.</p>
      <div class="db-table-wrap">
        <table id="daily-table" class="db-table">
          <thead>
            <tr>
              <th>Slot</th>
              <th>Reward Granted</th>
              <th>Shop Coin Value</th>
              <th>Daily Rewards Order</th>
              <th>Spin-to-Win Odds</th>
            </tr>
          </thead>
          <tbody>
            {"".join(daily_rows)}
          </tbody>
        </table>
      </div>
    </section>

    <section id="minigames" aria-labelledby="minigames-title">
      <h2 id="minigames-title">Extra Coins via {m["minigame_count"]} Daily Minigames (Coolmath &amp; CrazyGames)</h2>
      <p>Introduced in the expanded portal builds (documented under Coolmath Games&rsquo; <strong>April 2026 Update</strong> and CrazyGames&rsquo; Feb 13, 2026 build), open the menu in the <strong>upper-right corner on Coolmath Games</strong> or the <strong>right sidebar on CrazyGames</strong> each day to clear {m["minigame_count"]} quick bonus puzzles for extra rewards (see the <a href="/drift-boss/#update-2026">2026 update overview</a> for platform availability):</p>
      <div class="db-table-wrap">
        <table class="db-table">
          <thead>
            <tr>
              <th>Minigame</th>
              <th>Available On</th>
              <th>How It Plays</th>
              <th>Farming Role</th>
            </tr>
          </thead>
          <tbody>
            {"".join(mini_rows)}
          </tbody>
        </table>
      </div>
    </section>

    {render_related(page, pages_cfg)}"""

    calc_cfg = {
        "booster_prices": {
            "double-score": b_ds["price"],
            "car-insurance": b_ci["price"],
            "coin-rush": b_cr["price"],
        },
        "roi_defaults": {
            **game["roi_defaults"],
            "double_score_mult": game["speed_scaling"]["score_per_sec_double"] / game["speed_scaling"]["score_per_sec_base"],
        },
    }
    return render_shell(page, pages_cfg, body, is_hub=False, extra_ld=[bc_ld], asset_hashes=asset_hashes, calc_config=calc_cfg)


def build_tips(page: dict, pages_cfg: dict, game: dict, m: dict, asset_hashes: dict[str, str]) -> str:
    bc_html, bc_ld = render_breadcrumb(page, pages_cfg)
    ss = game["speed_scaling"]
    ms = game["map_system"]
    best = m["best_car"]

    map_specs = [
        (
            "Map Selector & Map Codes",
            "None (1 endless procedural track)" if not ms["selectable_maps"] else "Selectable maps",
            "Every official portal (Poki, Coolmath Games, CrazyGames, Math Playground) runs one endless floating road with no stage picker or map codes.",
        ),
        (
            "Visual Track Themes (skinPattern)",
            f'{ms["skin_theme_count"]} themes, cycling every {ms["segments_per_skin_switch"]} segments',
            f'Track surface textures swap automatically after every {ms["segments_per_skin_switch"]} generated modules (indices 0–{ms["skin_theme_count"] - 1}; tutorial locks to skin #{ms["tutorial_skin_index"]}). Cosmetic only—speed and grip stay identical.',
        ),
        (
            "Full vs Narrow Tile Width",
            f'{ms["full_tile_width"]:.1f} units full / {ms["narrow_tile_width"]:.1f} units narrow ({ms["tile_spacing"]:.2f} spacing)',
            "HalfLine and HalfZigZag modules cut playable road width exactly in half, leaving zero margin for late turn-ins.",
        ),
        (
            "Start Runway & Lookahead Spawning",
            f'{ms["starting_flat_tiles"]} flat start tiles + {ms["lookahead_distance"]}-unit (~{ms["lookahead_tiles_approx"]}-tile) lookahead',
            f'The classic client pre-builds {ms["starting_flat_tiles"]} straight tiles plus 2 segments at launch, then appends new modules continuously whenever your car closes within {ms["lookahead_distance"]} units of the track edge.',
        ),
        (
            "Late-Run Pattern Pool Shift",
            f'Diff {ms["high_diff_floor_start"]}–{ms["high_diff_floor_cap"]} raises minimum ID to #{ms["high_diff_floor_min_id"]} (locks #{ms["high_diff_floor_min_id"]}–#{m["track_pattern_count"] - 1})',
            f'Past difficulty {ms["high_diff_floor_cap"]}, easy modules (#0 FlatLine, #1 ZigZag, #2 SmallBumpLine) drop out of the random pool while speed caps at {ss["max_factor"]:.1f}x.',
        ),
    ]

    map_rows = []
    for feat, val, imp in map_specs:
        map_rows.append(
            "<tr>"
            f"<td><strong>{esc(feat)}</strong></td>"
            f"<td>{esc(val)}</td>"
            f"<td>{esc(imp)}</td>"
            "</tr>"
        )

    pattern_rows = []
    for tp in game["track_patterns"]:
        pattern_rows.append(
            "<tr>"
            f'<td class="db-num">#{tp["id"]}</td>'
            f'<td><strong>{esc(tp["code"])}</strong></td>'
            f'<td class="db-num">Diff {tp["unlock_diff"]}+</td>'
            f'<td>{esc(tp["width"])}</td>'
            f'<td>{esc(tp["hazard"])}</td>'
            f'<td>{esc(tp["strategy"])}</td>'
            "</tr>"
        )

    body = f"""    {bc_html}
    <h1>{esc(page["h1"])}</h1>
    <p class="db-meta-line">
      <span>{esc(pages_cfg["site_name"])} · Updated {esc(page["updated"])}</span>
      <span class="db-pill db-pill-dark">{m["track_pattern_count"]} Track Patterns</span>
      <span class="db-pill db-pill-lime">Physics Cap: {ss["max_factor"]:.1f}x (Diff {ss["cap_difficulty"]})</span>
    </p>

    <div class="db-answer">
      <p class="db-answer-label">6 Core Rules to Break 1,000+ Points</p>
      <ol>
        <li><strong>Press half a car length early</strong> to counter drift inertia before each bend.</li>
        <li><strong>Read two corners ahead</strong> as a tap/hold rhythm instead of staring at the hood.</li>
        <li><strong>Center-tap on straightaways</strong> before narrow HalfLine bridges.</li>
        <li><strong>Steer mid-air off ramps</strong> to align your wheels before landing.</li>
        <li><strong>Skip outer-edge bait coins</strong>; classic survival pays {ss["score_per_sec_base"]} pts/sec ({ss["score_per_sec_double"]} with Double Score).</li>
        <li><strong>Buy the {esc(best["name"])} ({best["price"]}c) first</strong> for {best["grip"]:.3f} grip (+{m["grip_gain_pct"]}%).</li>
      </ol>
    </div>

    <nav class="db-toc" aria-label="On this page">
      <a href="#map-and-track">Map System &amp; {ms["skin_theme_count"]} Themes</a>
      <a href="#speed-cap">Physics Time Scaling</a>
      <a href="#track-patterns">All {m["track_pattern_count"]} Track Patterns</a>
      <a href="#controls-setup">Desktop vs Mobile Setup</a>
    </nav>

    <section id="map-and-track" class="db-prose" aria-labelledby="map-title">
      <h2 id="map-title">Drift Boss Map System: Are There Different Maps?</h2>
      <p><strong>No&mdash;there is no map selector, stage menu, or map code in official Drift Boss.</strong> Whether you play on Poki, Coolmath Games, CrazyGames, or Math Playground, every run takes place on a single endless procedurally generated track suspended over an open backdrop. Third-party sites labeled <em>Drift Boss Levels</em> are unofficial stage-based spin-offs rather than official MarketJS maps.</p>
      <p>What players often mistake for changing maps is the classic client&rsquo;s built-in visual rotation: the track automatically cycles through <strong>{ms["skin_theme_count"]} cosmetic road themes</strong> every <strong>{ms["segments_per_skin_switch"]} generated segments</strong> (purely visual&mdash;it cannot be switched manually and does not change speed or tire grip) while narrowing lane geometry and shifting the random pattern pool at higher difficulty:</p>
      <p class="db-scroll-hint">Scroll table horizontally to compare all columns.</p>
      <div class="db-table-wrap">
        <table class="db-table">
          <thead>
            <tr>
              <th>Map Parameter</th>
              <th>Classic Client Rule</th>
              <th>How It Affects Your Run</th>
            </tr>
          </thead>
          <tbody>
            {"".join(map_rows)}
          </tbody>
        </table>
      </div>
    </section>

    <section id="speed-cap" class="db-prose" aria-labelledby="speed-title">
      <h2 id="speed-title">Physics Time Scaling &amp; Endless Track Truth</h2>
      <p>There is <strong>no final level or finish line</strong> in Drift Boss. In the classic client, every run starts at a physics time factor of <strong>{ss["start_factor"]:.1f}x</strong> and increases by <strong>+{ss["step_per_difficulty"]:.2f}x</strong> every {ss["segments_per_step"]} generated track modules. Once difficulty reaches level <strong>{ss["cap_difficulty"]}</strong>, the physics time factor locks permanently at <strong>{ss["max_factor"]:.1f}x</strong> (about 1.43x starting tempo).</p>
      <p>Because acceleration stops once difficulty hits {ss["cap_difficulty"]}, deep runs become a pure consistency test—your corner timing cadence stays fixed for the rest of the session.</p>
      <figure class="db-figure">
        {img_tag("/assets/drift-boss/frames/drift-start-line.webp", "Fire Truck crossing the Drift Boss start gate with Car Insurance icon displayed at the bottom", eager=True)}
        <figcaption>Classic gameplay capture at the start gate where timed scoring begins (+10 pts/sec base, +20 pts/sec with Double Score).</figcaption>
      </figure>
    </section>

    <section id="track-patterns" aria-labelledby="patterns-title">
      <h2 id="patterns-title">All {m["track_pattern_count"]} Procedural Track Patterns &amp; How to Clear Them</h2>
      <p>As difficulty climbs from 0 to 9, the track generator unlocks {m["track_pattern_count"]} distinct geometry modules. Above difficulty 9, the minimum random floor rises up to pattern #3, making narrower and split modules appear more frequently:</p>
      <p class="db-scroll-hint">Scroll table horizontally to compare all columns.</p>
      <div class="db-table-wrap">
        <table class="db-table">
          <thead>
            <tr>
              <th>ID</th>
              <th>Module</th>
              <th>Unlocks At</th>
              <th>Lane Width</th>
              <th>Hazard</th>
              <th>Recommended Counter</th>
            </tr>
          </thead>
          <tbody>
            {"".join(pattern_rows)}
          </tbody>
        </table>
      </div>
      <figure class="db-figure">
        {img_tag("/assets/drift-boss/frames/drift-zigzag-track.webp", "Fire Truck centered cleanly on the striped Drift Boss track after clearing consecutive 90-degree zigzag bends")}
        <figcaption>Clean corner line: releasing early keeps the Fire Truck centered inside the lane through consecutive 90-degree bends.</figcaption>
      </figure>
      <figure class="db-figure">
        {img_tag("/assets/drift-boss/frames/drift-corner-action.webp", "Fire Truck sliding off the outer edge of a right-hand corner due to holding the drift input too long")}
        <figcaption>Common mistake: holding the button a fraction of a second too late sends the chassis past the outer track edge into the void.</figcaption>
      </figure>
    </section>

    <section id="controls-setup" class="db-prose" aria-labelledby="controls-title">
      <h2 id="controls-title">Best Control Setup: Desktop Spacebar vs Mobile Portrait</h2>
      <div class="db-card-grid">
        <div class="db-card">
          <h3>Desktop: Prefer Spacebar Over Mouse</h3>
          <p>Both Left-Click and Spacebar trigger the exact same right-turn input, but Spacebar avoids accidental cursor drift outside the game canvas during rapid ZigZag taps.</p>
        </div>
        <div class="db-card">
          <h3>Mobile &amp; Tablet: Play in Portrait Mode</h3>
          <p>Holding your phone vertically shows more vertical road ahead of the car than landscape orientation, giving extra frames to spot HalfZigZag and Ramp modules early.</p>
        </div>
      </div>
    </section>

    {render_related(page, pages_cfg)}"""

    return render_shell(page, pages_cfg, body, is_hub=False, extra_ld=[bc_ld], asset_hashes=asset_hashes)


def build_records(page: dict, pages_cfg: dict, game: dict, m: dict, asset_hashes: dict[str, str]) -> str:
    bc_html, bc_ld = render_breadcrumb(page, pages_cfg)

    body = f"""    {bc_html}
    <h1>{esc(page["h1"])}</h1>
    <p class="db-meta-line">
      <span>{esc(pages_cfg["site_name"])} · Updated {esc(page["updated"])}</span>
      <span class="db-pill db-pill-dark">No Official Global Leaderboard</span>
      <span class="db-pill db-pill-lime">Audio &amp; Lag Fixes Included</span>
    </p>

    <div class="db-answer">
      <p class="db-answer-label">Quick Fixes for Common Drift Boss Issues</p>
      <ol>
        <li><strong>No sound:</strong> Open main menu <em>Settings</em> (gear icon) and raise Music/SFX sliders.</li>
        <li><strong>Lag or stutter:</strong> Enable hardware acceleration; classic builds auto-reduce effects if entry FPS averages under <strong>40 FPS</strong> (or stays under <strong>57 FPS</strong> once already reduced).</li>
        <li><strong>Spacebar stuck:</strong> Click once inside the game canvas to refocus keyboard input.</li>
        <li><strong>Lost progress:</strong> Browser wipes clear local saves; sign into CrazyGames for account progress saving.</li>
      </ol>
    </div>

    <nav class="db-toc" aria-label="On this page">
      <a href="#troubleshooting-table">Symptom &amp; Fix Table</a>
      <a href="#world-record">World Record Context</a>
      <a href="#glitches">Glitches &amp; Infinite Score Myths</a>
    </nav>

    <section id="troubleshooting-table" aria-labelledby="fix-table-title">
      <h2 id="fix-table-title">Drift Boss Troubleshooting Matrix</h2>
      <p class="db-scroll-hint">Scroll table horizontally to compare all columns.</p>
      <div class="db-table-wrap">
        <table class="db-table">
          <thead>
            <tr>
              <th>Symptom</th>
              <th>Likely Cause</th>
              <th>Verified Fix</th>
            </tr>
          </thead>
          <tbody>
            <tr>
              <td><strong>No audio / muted SFX</strong></td>
              <td>In-game SFX or Music slider dragged to zero, or browser autoplay policy blocked audio before first click.</td>
              <td>Open main menu <strong>Settings</strong> (gear icon), drag both sliders right, and tap once inside the canvas.</td>
            </tr>
            <tr>
              <td><strong>Stuttering / input delay</strong></td>
              <td>Software WebGL rendering or low frame rate when starting a run.</td>
              <td>Turn on hardware acceleration in Chrome/Edge. On run start, the classic client samples average FPS and enables low-effect mode below <strong>40 FPS</strong> (requiring <strong>57+ FPS</strong> to restore full effects).</td>
            </tr>
            <tr>
              <td><strong>Missing cards or minigames</strong></td>
              <td>Playing a classic 8-car build (such as Math Playground v3 or Poki) instead of an expanded portal build.</td>
              <td>Play on Coolmath Games for both the 4 daily minigames and Level 5 card chests, or CrazyGames for the 4 bonus minigames.</td>
            </tr>
            <tr>
              <td><strong>High score reset after restart</strong></td>
              <td>Incognito mode, school Chromebook profile wipe, or cleared browser cookies/localStorage.</td>
              <td>Use a persistent browser profile or sign into a CrazyGames account to save your high score and coin balance.</td>
            </tr>
          </tbody>
        </table>
      </div>
      <figure class="db-figure">
        {img_tag("/assets/drift-boss/frames/settings-audio-ui.webp", "Drift Boss Settings menu showing separate sliders for background music and sound effects", eager=True)}
        <figcaption>Classic v3 Settings popup accessed from the main menu gear button—adjust Music (top) and SFX (bottom) independently.</figcaption>
      </figure>
    </section>

    <section id="world-record" class="db-prose" aria-labelledby="wr-title">
      <h2 id="wr-title">Drift Boss World Record Status</h2>
      <p>MarketJS does <strong>not operate an official global leaderboard</strong> for Drift Boss (explicitly confirmed in Poki&rsquo;s FAQ). Because portals host slightly different builds and independent scoreboards, all high-score figures below are <strong>community-reported benchmarks</strong> rather than developer-certified world records:</p>
      <div class="db-table-wrap">
        <table class="db-table">
          <thead>
            <tr>
              <th>Category</th>
              <th>Community-Reported Benchmark</th>
              <th>Source &amp; Evidence Scope</th>
              <th>Comparison Caveat</th>
            </tr>
          </thead>
          <tbody>
            <tr>
              <td><strong>Documented Full YouTube Run</strong></td>
              <td class="db-num">63,257 points</td>
              <td>53:17 full-length YouTube upload by <a href="https://www.youtube.com/watch?v=NUk6XrjF2bM" target="_blank" rel="noopener noreferrer">Vampyro111 on YouTube</a> (community-reported)</td>
              <td>Recorded on a browser portal run; verify booster rules (Double Score / Car Insurance) and portal edition before comparing against unboosted classic runs.</td>
            </tr>
            <tr>
              <td><strong>Portal-Specific Leaderboards</strong></td>
              <td>Varies by host</td>
              <td>Independent host scoreboards (such as Lagged)</td>
              <td>Not synced across Poki, CrazyGames, Coolmath Games, or Math Playground; compare scores within the same host and booster ruleset.</td>
            </tr>
          </tbody>
        </table>
      </div>
    </section>

    <section id="glitches" class="db-prose" aria-labelledby="glitches-title">
      <h2 id="glitches-title">Glitches, Flying Bugs &amp; &ldquo;Infinite Score&rdquo; Reality</h2>
      <p>Searches for <em>drift boss infinite score glitch</em> and <em>flying glitch</em> mainly reference older browser bugs or local console edits rather than reliable gameplay techniques:</p>
      <ul>
        <li><strong>Older ledge &amp; pause glitches:</strong> Viral browser glitches vary by portal build and are widely patched in newer v3 builds, or freeze the game camera before registering a normal end-of-run score screen.</li>
        <li><strong>DevTools / storage edits:</strong> Videos demonstrating &ldquo;infinite coins&rdquo; modify local browser variables in DevTools rather than using an in-game mechanic; competitive community challenges separate edited or glitched runs from clean play.</li>
        <li><strong>No secret promo codes:</strong> Neither classic nor expanded builds contain a promo code screen. To earn coins cleanly, combine <a href="/drift-boss/boosters-and-coins/#daily-rewards">Daily Rewards &amp; Spin-to-Win</a> with <a href="/drift-boss/boosters-and-coins/#roi-calculator">Coin Rush</a> after buying the <a href="/drift-boss/cars/">Fire Truck</a>.</li>
      </ul>
    </section>

    {render_related(page, pages_cfg)}"""

    return render_shell(page, pages_cfg, body, is_hub=False, extra_ld=[bc_ld], asset_hashes=asset_hashes)


def build_about(page: dict, pages_cfg: dict, game: dict, m: dict, asset_hashes: dict[str, str]) -> str:
    bc_html, bc_ld = render_breadcrumb(page, pages_cfg)
    body = f"""    {bc_html}
    <h1>{esc(page["h1"])}</h1>
    <p class="db-meta-line">
      <span>{esc(pages_cfg["site_name"])} · Updated {esc(page["updated"])}</span>
      <span class="db-pill db-pill-dark">Independent Fan Section</span>
    </p>
    <div class="db-prose">
      <p><strong>Drift Boss Guide Hub</strong> is an independent, unofficial fan guide section hosted on {esc(pages_cfg["parent_site_name"])}. We are not affiliated with, endorsed by, or connected to MarketJS, Poki, CrazyGames, Coolmath Games, or Math Playground.</p>

      <h2>What This Section Covers</h2>
      <ul>
        <li><strong>Platform Comparison:</strong> Feature differences documented across Poki, CrazyGames, Coolmath Games, and Math Playground builds.</li>
        <li><strong>Vehicles &amp; Cards:</strong> Exact shop costs, base speed, tire friction values for all {m["car_count"]} classic cars, plus Coolmath Level 5 card merge math ({m["cards_for_lv5"]} Level 1 cards).</li>
        <li><strong>Boosters &amp; Economy:</strong> Double Score, Car Insurance, Coin Rush mechanics, break-even estimator, the {m["daily_slot_count"]}-reward Daily cycle and Spin-to-Win random wheel, and {m["minigame_count"]} daily minigames.</li>
        <li><strong>Track Strategy &amp; Troubleshooting:</strong> Physics time scaling cap, all {m["track_pattern_count"]} procedural track modules, community endurance record context, and browser audio/FPS fixes.</li>
      </ul>

      <h2>How Data Is Verified</h2>
      <p>Vehicle friction values, booster prices, reward slot tables, and physics scaling caps are verified against the publicly served classic v3 HTML5 client build alongside official portal pages on Coolmath Games, CrazyGames, Poki, and MarketJS. All in-game screenshots and vehicle thumbnails on this section are captured directly from the live browser build. Last full check: <strong>{esc(pages_cfg["updated"])}</strong> ({esc(pages_cfg["version_label"])}).</p>

      <h2>Corrections &amp; Updates</h2>
      <p>If a web portal updates its Drift Boss build, changes booster costs, or adds new vehicles, send the platform URL and details via our <a href="/drift-boss/contact/">Drift Boss Contact page</a>.</p>
    </div>"""
    return render_shell(page, pages_cfg, body, is_hub=False, extra_ld=[bc_ld], asset_hashes=asset_hashes)


def build_contact(page: dict, pages_cfg: dict, game: dict, m: dict, asset_hashes: dict[str, str]) -> str:
    bc_html, bc_ld = render_breadcrumb(page, pages_cfg)
    email = pages_cfg["contact_email"]
    body = f"""    {bc_html}
    <h1>{esc(page["h1"])}</h1>
    <p class="db-meta-line">
      <span>{esc(pages_cfg["site_name"])} · Updated {esc(page["updated"])}</span>
      <span class="db-pill db-pill-dark">Editorial Feedback</span>
    </p>
    <div class="db-prose">
      <p>Use the email address below to report outdated Drift Boss stats, portal build changes, or broken page elements on the Drift Boss Guide Hub hosted on {esc(pages_cfg["parent_site_name"])}.</p>

      <h2>Direct Email</h2>
      <p>Email: <a href="mailto:{esc(email)}?subject=%5BDrift%20Boss%20Guide%20Hub%5D%20Feedback">{esc(email)}</a></p>

      <h2>Helpful Details to Include</h2>
      <ul>
        <li>The exact page URL on <code>mywintercar.com/drift-boss/</code>.</li>
        <li>Which portal you played on (Poki, CrazyGames, Coolmath Games, or Math Playground) and whether you used desktop or mobile.</li>
        <li>The updated car price, card count, booster price, or bug detail you noticed.</li>
      </ul>

      <h2>Privacy Notice</h2>
      <p>Do not send passwords or personal account credentials. For full domain privacy disclosures covering analytics, advertising on content pages, and email handling, see the <a href="/privacy#drift-boss">site privacy policy (Drift Boss section)</a>.</p>
    </div>"""
    return render_shell(page, pages_cfg, body, is_hub=False, extra_ld=[bc_ld], asset_hashes=asset_hashes)


def update_privacy_html(pages_cfg: dict) -> bool:
    p = ROOT / "privacy.html"
    raw_old = p.read_bytes()
    txt = raw_old.decode("utf-8")
    section_html = (
        '<section id="drift-boss" class="content-section">'
        "<h2>Drift Boss Guide Hub Section</h2>"
        "<p>Pages under <code>/drift-boss/</code> follow this domain&rsquo;s analytics and advertising policy. "
        "Content guides under <code>/drift-boss/</code> include Google Analytics (G-G0QRC4NKKP) and Google AdSense (ca-pub-8830315294299920); "
        "the section&rsquo;s <code>/drift-boss/about/</code> and <code>/drift-boss/contact/</code> pages exclude advertising loaders. "
        "Interactive vehicle filters and coin calculators run locally in your browser via <code>/assets/drift-boss/drift-boss.js</code> and do not transmit calculator inputs to any server. "
        "External play links (Poki, CrazyGames, Coolmath Games) are governed by each platform&rsquo;s own privacy policy.</p>"
        "</section>"
    )
    pattern = re.compile(r'<section id="drift-boss" class="content-section">.*?</section>', re.S)
    if pattern.search(txt):
        new_txt, n = pattern.subn(section_html, txt, count=1)
        if n != 1:
            raise RuntimeError("Failed to replace existing #drift-boss section in privacy.html")
    else:
        marker = "</main>"
        if marker not in txt:
            raise RuntimeError("Missing </main> marker in privacy.html")
        new_txt = txt.replace(marker, section_html + marker, 1)
    write_preserve_eol(p, new_txt)
    return p.read_bytes() != raw_old


def update_home_more_games(pages_cfg: dict, m: dict) -> bool:
    from more_games_sync import upsert_more_game

    idx_path = ROOT / "index.html"
    raw_old = idx_path.read_bytes()
    upsert_more_game(
        ROOT,
        {
            "id": "drift-boss",
            "href": "/drift-boss/",
            "image": "/assets/drift-boss/frames/drift-zigzag-track.webp",
            "alt": "Fire Truck staying centered on the striped Drift Boss zigzag track",
            "title": "Drift Boss Guide Hub",
            "summary": (
                f"Verified grip stats for all {m['car_count']} cars, booster break-even tool, "
                f"{m['track_pattern_count']} track patterns, and Poki vs Coolmath vs CrazyGames builds."
            ),
            "cta": "Open Drift Boss Hub",
        },
    )
    return idx_path.read_bytes() != raw_old


def update_sitemap(pages_cfg: dict, *, home_changed: bool = False, privacy_changed: bool = False) -> None:
    p = ROOT / "sitemap.xml"
    tree = ET.parse(p)
    root = tree.getroot()
    ns = "{http://www.sitemaps.org/schemas/sitemap/0.9}"
    existing = []
    seen = set()
    for url_el in root.findall(f"{ns}url"):
        loc = (url_el.findtext(f"{ns}loc") or "").strip()
        lastmod = (url_el.findtext(f"{ns}lastmod") or "").strip()
        changefreq = (url_el.findtext(f"{ns}changefreq") or "weekly").strip()
        priority = (url_el.findtext(f"{ns}priority") or "0.8").strip()
        if not loc or loc in seen:
            continue
        seen.add(loc)
        existing.append({"loc": loc, "lastmod": lastmod, "changefreq": changefreq, "priority": priority})

    origin = pages_cfg["site_origin"].rstrip("/")
    new_entries = []
    for pg in pages_cfg["pages"]:
        loc = origin + pg["url"]
        prio = "0.9" if pg["id"] == "hub" else ("0.5" if pg.get("plain") else "0.8")
        freq = "monthly" if pg.get("plain") else "weekly"
        new_entries.append({"loc": loc, "lastmod": pg["updated"], "changefreq": freq, "priority": prio})

    new_locs = {e["loc"] for e in new_entries}
    first_idx = None
    kept = []
    for item in existing:
        if item["loc"].startswith(origin + "/drift-boss/") or item["loc"] in new_locs:
            if first_idx is None:
                first_idx = len(kept)
            continue
        if item["loc"] == origin + "/" and home_changed and item["lastmod"] < pages_cfg["updated"]:
            item["lastmod"] = pages_cfg["updated"]
        if item["loc"] == origin + "/privacy" and privacy_changed and item["lastmod"] < pages_cfg["updated"]:
            item["lastmod"] = pages_cfg["updated"]
        kept.append(item)

    if first_idx is None:
        kept.extend(new_entries)
    else:
        kept[first_idx:first_idx] = new_entries

    lines = ['<?xml version="1.0" encoding="UTF-8"?>', '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">', ""]
    for u in kept:
        lines.append("  <url>")
        lines.append(f"    <loc>{u['loc']}</loc>")
        lines.append(f"    <lastmod>{u['lastmod']}</lastmod>")
        lines.append(f"    <changefreq>{u['changefreq']}</changefreq>")
        lines.append(f"    <priority>{u['priority']}</priority>")
        lines.append("  </url>")
    lines.append("")
    lines.append("</urlset>")
    write_preserve_eol(p, "\n".join(lines))


def preserve_order_replace(lst: list[str], prefix: str, new_items: list[str]) -> list[str]:
    existing = [item for item in lst if item.startswith(prefix)]
    if set(existing) == set(new_items) and len(existing) == len(new_items):
        return list(lst)
    first_idx = None
    kept = []
    for item in lst:
        if item.startswith(prefix):
            if first_idx is None:
                first_idx = len(kept)
            continue
        kept.append(item)
    if first_idx is None:
        kept.extend(new_items)
    else:
        kept[first_idx:first_idx] = new_items
    return kept


def update_integrations(pages_cfg: dict, js_hash: str, js_full_sha: str) -> None:
    p = ROOT / "config" / "integrations.json"
    cfg = json.loads(p.read_text(encoding="utf-8-sig"))
    before_dump = json.dumps(cfg, indent=2, ensure_ascii=False)
    all_files = [pg["file"] for pg in pages_cfg["pages"]]
    content_files = [pg["file"] for pg in pages_cfg["pages"] if not pg.get("plain")]
    trust_files = [pg["file"] for pg in pages_cfg["pages"] if pg.get("plain")]
    prefix = "drift-boss/"

    for item in cfg["integrations"]:
        iid = item["id"]
        if iid in ("script-1", "script-2"):
            if "**/*.html" not in item["include"]:
                item["include"] = preserve_order_replace(item["include"], prefix, all_files)
        elif iid == "script-3":
            if "**/*.html" not in item["include"]:
                item["include"] = preserve_order_replace(item["include"], prefix, content_files)
            item["exclude"] = preserve_order_replace(item["exclude"], prefix, trust_files)

    ui_rule = {
        "id": "drift-boss-ui",
        "enabled": True,
        "include": all_files,
        "exclude": [],
        "authorization": "2026-12-23 /yanjiu Drift Boss GAME_HUB local UI script (mobile nav toggle, car filter, card & booster calculators); full 64-hex file_sha256 verified.",
        "checks": [
            {
                "tag": "script",
                "location": "body",
                "count": 1,
                "attrs": {"src": f"/assets/drift-boss/drift-boss.js?v={js_hash}"},
                "boolean_attrs": ["defer"],
                "file_sha256": js_full_sha,
            }
        ],
    }

    existing_ui = [i for i, it in enumerate(cfg["integrations"]) if it["id"] == "drift-boss-ui"]
    if existing_ui:
        if set(cfg["integrations"][existing_ui[0]].get("include", [])) == set(all_files):
            ui_rule["include"] = list(cfg["integrations"][existing_ui[0]]["include"])
        cfg["integrations"][existing_ui[0]] = ui_rule
    else:
        cfg["integrations"].append(ui_rule)

    after_dump = json.dumps(cfg, indent=2, ensure_ascii=False)
    if after_dump != before_dump:
        write_preserve_eol(p, after_dump)


def verify_outputs(pages_cfg: dict, game: dict, m: dict) -> None:
    """Section-level consistency checks (no Python assert; raise explicit RuntimeError)."""
    cars_html = (ROOT / "drift-boss" / "cars" / "index.html").read_text(encoding="utf-8")
    if f"All {m['car_count']} Classic Drift Boss Cars" not in cars_html:
        raise RuntimeError("Cars page H2 count mismatch")
    if f"{m['total_car_cost']:,}" not in cars_html or f"{m['direct_savings']:,}" not in cars_html:
        raise RuntimeError("Cars page coin totals missing")
    if f"= {m['cards_for_lv5']} Level 1 cards" not in cars_html:
        raise RuntimeError("Cars page Level 5 card formula mismatch")
    if 'id="db-calc-config"' not in cars_html:
        raise RuntimeError("Cars page missing embedded calculator config")

    boosters_html = (ROOT / "drift-boss" / "boosters-and-coins" / "index.html").read_text(encoding="utf-8")
    if f"{m['daily_avg_value']:.2f}" not in boosters_html or f"{m['daily_cash_avg']:.2f}" not in boosters_html:
        raise RuntimeError("Boosters page derived reward averages mismatch")
    if 'id="db-calc-config"' not in boosters_html:
        raise RuntimeError("Boosters page missing embedded calculator config")

    hub_html = (ROOT / "drift-boss" / "index.html").read_text(encoding="utf-8")
    if 'id="faq"' not in hub_html or "FAQPage" not in hub_html:
        raise RuntimeError("Hub page missing visible #faq or FAQPage JSON-LD")
    if 'id="update-2026"' not in hub_html or "April 2026 Update" not in hub_html:
        raise RuntimeError("Hub page missing #update-2026 section or April 2026 Update details")
    if hub_html.count('<details class="db-faq-item"') != len(game["hub_faq"]):
        raise RuntimeError("Hub FAQ count mismatch against drift-boss-data.json")
    if "6-square merge button" not in cars_html or "/drift-boss/#update-2026" not in cars_html:
        raise RuntimeError("Cars page missing April 2026 6-square merge note or #update-2026 link")
    if "upper-right corner on Coolmath Games" not in boosters_html or "/drift-boss/#update-2026" not in boosters_html:
        raise RuntimeError("Boosters page missing minigame UI location or #update-2026 link")
    if "/assets/drift-boss/frames/drift-zigzag-track.webp" not in hub_html:
        raise RuntimeError("Hub hero image must use on-track drift-zigzag-track.webp")
    if "change the map" not in hub_html:
        raise RuntimeError("Hub FAQ missing Drift Boss map/maps direct answer")

    tips_html = (ROOT / "drift-boss" / "tips-and-high-score" / "index.html").read_text(encoding="utf-8")
    ms = game["map_system"]
    if 'id="map-and-track"' not in tips_html:
        raise RuntimeError("Tips page missing #map-and-track section")
    if f'{ms["skin_theme_count"]} cosmetic road themes' not in tips_html or f'{ms["segments_per_skin_switch"]} generated segments' not in tips_html:
        raise RuntimeError("Tips page missing derived map_system skin rotation metrics")
    if f'{ms["narrow_tile_width"]:.1f} units narrow' not in tips_html:
        raise RuntimeError("Tips page missing derived narrow tile width spec")

    for pg in pages_cfg["pages"]:
        fp = ROOT / pg["file"]
        raw = fp.read_bytes()
        if b"\r\n" in raw:
            raise RuntimeError(f"CRLF leaked into generated HTML: {fp}")
        if pg.get("plain") and "adsbygoogle.js" in raw.decode("utf-8"):
            raise RuntimeError(f"AdSense leaked into trust page: {fp}")


def main() -> int:
    pages_cfg = json.loads(DATA_PAGES.read_text(encoding="utf-8"))
    game = json.loads(DATA_GAME.read_text(encoding="utf-8"))
    m = compute_metrics(game)

    asset_hashes = {
        "layout": lf_hash("/assets/guide-article-layout.css"),
        "theme": lf_hash("/assets/drift-boss/theme.css"),
        "hub": lf_hash("/assets/drift-boss/hub.css"),
        "js": lf_hash("/assets/drift-boss/drift-boss.js"),
    }
    js_full_sha = raw_sha256("/assets/drift-boss/drift-boss.js")

    builders = {
        "hub": build_hub,
        "cars": build_cars,
        "boosters": build_boosters,
        "tips": build_tips,
        "records": build_records,
        "about": build_about,
        "contact": build_contact,
    }

    for pg in pages_cfg["pages"]:
        fn = builders[pg["id"]]
        html_out = fn(pg, pages_cfg, game, m, asset_hashes)
        write_lf(ROOT / pg["file"], html_out)

    privacy_changed = update_privacy_html(pages_cfg)
    home_changed = update_home_more_games(pages_cfg, m)
    update_sitemap(pages_cfg, home_changed=home_changed, privacy_changed=privacy_changed)
    update_integrations(pages_cfg, asset_hashes["js"], js_full_sha)
    verify_outputs(pages_cfg, game, m)
    print(f"Built {len(pages_cfg['pages'])} Drift Boss pages + synced privacy, index More Games, sitemap, and integrations.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
