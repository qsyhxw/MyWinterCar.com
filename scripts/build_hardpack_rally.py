"""Deterministic static generator for the Hardpack Rally GAME_HUB on mywintercar.com.
Standard library only (CI zero-third-party-dependency compliant).
"""
from __future__ import annotations

import argparse
import copy
import hashlib
import html
import json
import re
import struct
import sys
import tempfile
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import more_games_sync  # noqa: E402

DATA_PAGES = ROOT / "data" / "hardpack-rally-pages.json"
DATA_GAME = ROOT / "data" / "hardpack-rally-data.json"

GA_INLINE_SCRIPT = (
    "window.dataLayer = window.dataLayer || [];\n"
    "      function gtag(){dataLayer.push(arguments);}\n"
    "      gtag('js', new Date());\n"
    "      gtag('config', 'G-G0QRC4NKKP');"
)


def lf_hash(root: Path, rel_path: str) -> str:
    p = root / rel_path.lstrip("/")
    if not p.is_file():
        raise FileNotFoundError(f"Missing required asset for hashing: {p}")
    raw = p.read_bytes().replace(b"\r\n", b"\n")
    return hashlib.sha256(raw).hexdigest()[:10]


def raw_sha256(root: Path, rel_path: str) -> str:
    p = root / rel_path.lstrip("/")
    if not p.is_file():
        raise FileNotFoundError(f"Missing required asset for integrity digest: {p}")
    return hashlib.sha256(p.read_bytes()).hexdigest()


def webp_size(root: Path, rel_path: str) -> tuple[int, int]:
    p = root / rel_path.lstrip("/")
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


def json_script(obj: dict, script_type: str = "application/ld+json") -> str:
    raw = json.dumps(obj, ensure_ascii=False, separators=(",", ":")).replace("<", "\\u003c")
    return f'<script type="{esc(script_type)}">{raw}</script>'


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


def img_tag(root: Path, src: str, alt: str, *, eager: bool = False, cls: str = "") -> str:
    w, h = webp_size(root, src)
    attrs = [f'src="{esc(src)}"', f'alt="{esc(alt)}"', f'width="{w}"', f'height="{h}"']
    if cls:
        attrs.append(f'class="{esc(cls)}"')
    attrs.append('loading="eager"' if eager else 'loading="lazy"')
    attrs.append('decoding="async"')
    return "<img " + " ".join(attrs) + ">"


def compute_metrics(game: dict) -> dict:
    cars = game["cars"]
    car_count = len(cars)
    awd_count = sum(1 for c in cars if c["drivetrain"].upper() == "AWD")
    rwd_count = sum(1 for c in cars if c["drivetrain"].upper() == "RWD")
    total_liveries = sum(int(c["liveries"]) for c in cars)
    stages_to_unlock_all = sum(int(c["unlock_stages_required"]) for c in cars)
    fix_count = len(game["fixes"])
    platform_count = len(game["platforms"])
    mp_mode_count = len(game["multiplayer_modes"])
    return {
        "car_count": car_count,
        "awd_count": awd_count,
        "rwd_count": rwd_count,
        "total_liveries": total_liveries,
        "stages_to_unlock_all": stages_to_unlock_all,
        "fix_count": fix_count,
        "platform_count": platform_count,
        "mp_mode_count": mp_mode_count,
    }


def faq_ld_from_items(items: list[dict]) -> dict:
    return {
        "@context": "https://schema.org",
        "@type": "FAQPage",
        "mainEntity": [
            {
                "@type": "Question",
                "name": it["q"],
                "acceptedAnswer": {"@type": "Answer", "text": it["a"]},
            }
            for it in items
        ],
    }


def render_faq_section(items: list[dict], heading: str = "Frequently Asked Questions") -> str:
    blocks = []
    for it in items:
        blocks.append(
            '        <article class="hr-faq-item">\n'
            f'          <h3>{esc(it["q"])}</h3>\n'
            f'          <p>{esc(it["a"])}</p>\n'
            "        </article>"
        )
    return (
        '      <section id="faq" class="hr-section">\n'
        f"        <h2>{esc(heading)}</h2>\n"
        '        <div class="hr-faq-list">\n'
        + "\n".join(blocks)
        + "\n        </div>\n"
        "      </section>"
    )


def fmt_tpl(text: str, game: dict, m: dict) -> str:
    return text.format(
        car_count=m["car_count"],
        awd_count=m["awd_count"],
        rwd_count=m["rwd_count"],
        total_liveries=m["total_liveries"],
        stages_to_unlock_all=m["stages_to_unlock_all"],
        stages_per_car=game["stages_to_unlock_next_car"],
        fix_count=m["fix_count"],
        platform_count=m["platform_count"],
        mp_mode_count=m["mp_mode_count"],
    )


def unlock_chain_text(game: dict) -> str:
    cars = game["cars"]
    if len(cars) < 2:
        return cars[0]["name"] if cars else ""
    pairs = [f"{cars[i]['name']} unlocks {cars[i + 1]['name']}" for i in range(len(cars) - 1)]
    if len(pairs) == 1:
        return pairs[0]
    return ", ".join(pairs[:-1]) + ", and " + pairs[-1]


def build_hub_faq(game: dict, m: dict) -> list[dict]:
    us_price = game["pricing"]["regions"][0]
    demo = game["demo_summary"]
    chain = unlock_chain_text(game)
    return [
        {
            "q": "Is Hardpack Rally on Android, iOS, PS5, or Nintendo Switch?",
            "a": "No. Hardpack Rally is only available on Steam for Windows, Mac (macOS 13+), and Steam Deck (native Linux). There is no official Android APK, mobile game app, or console version; phones and tablets only connect over Wi-Fi as a browser-based Phone Co-Driver.",
        },
        {
            "q": f"How do you unlock all {m['car_count']} cars in Hardpack Rally?",
            "a": (
                f"In Career mode, clear {game['stages_to_unlock_next_car']} stages in your current car to pull the tarp off the next one: {chain}. "
                f"Since v2026.12.21, finishing a stage once clears it, and all {m['car_count']} cars are unlocked from the start in Endless Road, Single Stage, and Steam Workshop."
            ),
        },
        {
            "q": "How do you fix Windows crashes or stuttering after the December 2026 updates?",
            "a": "Open OPTIONS > DISPLAY > RENDERER to switch between VULKAN and DIRECTX 12 (v2026.12.24 also auto-switches to DirectX 12 once after a driver crash). For frame hitching, set OPTIONS > DISPLAY > DRAWING to MAIN THREAD and restart, or add --render-thread safe in Steam Launch Options.",
        },
        {
            "q": "Why does steering feel different after the December 2026 updates?",
            "a": "Patch v2026.12.21 enabled CENTER SMOOTHING at MEDIUM by default under OPTIONS > DRIVING for controllers and keyboards (set it to OFF for pre-patch response, or LOW). Patch v2026.12.23 also added RETURN SMOOTHING (OFF by default) for smoother keyboard wheel return.",
        },
        {
            "q": "Does Hardpack Rally use AI voices or AI-generated content?",
            "a": "Early demo builds used temporary AI placeholder voice callouts. The Early Access release uses human voice actor Bob Baker for pace notes, and the Steam store page carries no AI content disclosure as of December 25, 2026.",
        },
        {
            "q": "Does Hardpack Rally have a free demo and how much is the full game?",
            "a": (
                f"Yes, the free Steam demo (AppID {game['demo_appid']}) lets you try {demo['stages_per_car_preview']} career stages in each of the {m['car_count']} cars, "
                f"one ranked World Rally stage ({demo['ranked_stage']}), plus Endless Road and Single Stage in the {demo['free_mode_car']}. "
                f"The full Early Access game is {us_price['regular']} USD with a {game['pricing']['discount_percent']}% launch discount ({us_price['launch_sale']}) running until {game['pricing']['discount_end_date']}."
            ),
        },
    ]


def render_shell(
    root: Path,
    page: dict,
    pages_cfg: dict,
    game: dict,
    m: dict,
    body_html: str,
    *,
    is_hub: bool,
    extra_ld: list[dict],
    asset_hashes: dict[str, str],
    description_override: str | None = None,
) -> str:
    origin = pages_cfg["site_origin"].rstrip("/")
    canonical = origin + page["url"]
    og_image = origin + page["og_image"]
    desc = description_override or fmt_tpl(page["description"], game, m)
    nav_pages = [p for p in pages_cfg["pages"] if p.get("nav")]
    footer_pages = [p for p in pages_cfg["pages"] if p.get("footer")]
    by_id = {p["id"]: p for p in pages_cfg["pages"]}
    include_ads = not page.get("plain", False)

    nav_links = []
    for np in nav_pages:
        cur = ' aria-current="page"' if np["id"] == page["id"] else ""
        nav_links.append(f'<a href="{esc(np["url"])}"{cur}>{esc(np["nav_label"])}</a>')

    footer_guides = "\n".join(
        f'          <a href="{esc(fp["url"])}">{esc(fp["nav_label"])}</a>'
        for fp in footer_pages
    )
    latest_links = "\n".join(
        f'          <a href="{esc(by_id[u["page_id"]]["url"])}">{esc(fmt_tpl(u["label"], game, m))} ({esc(u["date"])})</a>'
        for u in pages_cfg["latest_updates"]
    )
    footer_official = "\n".join(
        f'          <a href="{esc(o["url"])}" target="_blank" rel="noopener noreferrer">{esc(o["label"])}</a>'
        for o in pages_cfg["footer"]["official"]
    )

    css_links = [
        f'<link rel="stylesheet" href="/assets/guide-article-layout.css?v={asset_hashes["layout"]}">',
        f'<link rel="stylesheet" href="/assets/hardpack-rally/theme.css?v={asset_hashes["theme"]}">',
    ]
    if is_hub:
        css_links.append(f'<link rel="stylesheet" href="/assets/hardpack-rally/hub.css?v={asset_hashes["hub"]}">')

    ads_block = ""
    if include_ads:
        ads_block = (
            '\n  <script async src="https://pagead2.googlesyndication.com/pagead/js/adsbygoogle.js?client=ca-pub-8830315294299920" '
            'crossorigin="anonymous"></script>'
        )

    ld_blocks = "\n  ".join(json_script(item, "application/ld+json") for item in extra_ld)
    body_cls = "hardpack-rally-theme hardpack-rally-hub" if is_hub else "hardpack-rally-theme hardpack-rally-guide"
    main_cls = "hr-hub-main" if is_hub else "hr-main"
    brand_thumb = img_tag(root, "/assets/hardpack-rally/cars/car-dimmer.webp", "", eager=True)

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
  <meta name="description" content="{esc(desc)}">
  <link rel="canonical" href="{esc(canonical)}">
  <meta property="og:type" content="website">
  <meta property="og:title" content="{esc(page["title"])}">
  <meta property="og:description" content="{esc(desc)}">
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
  <header class="hr-header">
    <div class="hr-header-inner">
      <a class="hr-brand" href="{esc(pages_cfg["hub_url"])}">
        <span class="hr-brand-badge" aria-hidden="true">{brand_thumb}</span>
        <span class="hr-brand-text">
          <span class="hr-brand-title">Hardpack Rally</span>
          <span class="hr-brand-sub">Roadbook &amp; Patch Hub</span>
        </span>
      </a>
      <button type="button" class="hr-menu-btn" data-hr-menu-btn aria-expanded="false" aria-controls="hr-primary-nav">Menu</button>
      <nav id="hr-primary-nav" class="hr-nav" data-hr-nav aria-label="Hardpack Rally navigation">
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
        <h2>Hardpack Rally Guides</h2>
{footer_guides}
      </div>
      <div class="footer-col">
        <h2>Latest Updates</h2>
{latest_links}
      </div>
      <div class="footer-col">
        <h2>Official Links</h2>
{footer_official}
      </div>
    </div>
    <div class="footer-info">
      <span>Hosted on {esc(pages_cfg["parent_site_name"])}</span>
      <div class="footer-info-links">
        <a href="/hardpack-rally/about/">About</a>
        <a href="/hardpack-rally/contact/">Contact</a>
        <a href="/privacy#hardpack-rally">Privacy</a>
        <a href="/#more-games">More games</a>
      </div>
    </div>
  </footer>
  <script defer src="/assets/hardpack-rally/hardpack-rally.js?v={asset_hashes["js"]}"></script>
</body>
</html>
"""


def render_breadcrumb(page: dict, pages_cfg: dict) -> tuple[str, dict]:
    origin = pages_cfg["site_origin"].rstrip("/")
    label = page.get("nav_label") or page["h1"]
    bc_html = (
        '    <nav class="hr-breadcrumb" aria-label="Breadcrumb">'
        f'<a href="{esc(pages_cfg["hub_url"])}">Hardpack Rally Hub</a>'
        '<span aria-hidden="true">/</span>'
        f'<span aria-current="page">{esc(label)}</span>'
        "</nav>"
    )
    ld = {
        "@context": "https://schema.org",
        "@type": "BreadcrumbList",
        "itemListElement": [
            {"@type": "ListItem", "position": 1, "name": "Hardpack Rally Hub", "item": origin + pages_cfg["hub_url"]},
            {"@type": "ListItem", "position": 2, "name": page["h1"], "item": origin + page["url"]},
        ],
    }
    return bc_html, ld


def render_related(page: dict, pages_cfg: dict, game: dict, m: dict) -> str:
    by_id = {p["id"]: p for p in pages_cfg["pages"]}
    cards = []
    for rid in page.get("related", []):
        rp = by_id[rid]
        title = fmt_tpl(rp.get("card_title") or rp["h1"], game, m)
        blurb = fmt_tpl(rp.get("card_blurb") or rp["description"], game, m)
        cards.append(
            f'          <a class="hr-related-card" href="{esc(rp["url"])}">'
            f'<strong>{esc(title)}</strong>'
            f'<span>{esc(blurb)}</span>'
            "</a>"
        )
    return (
        '      <section class="hr-related" aria-label="Related Hardpack Rally guides">\n'
        "        <h2>Next Hardpack Rally Guides</h2>\n"
        '        <div class="hr-related-grid">\n'
        + "\n".join(cards)
        + "\n        </div>\n"
        "      </section>"
    )


def build_hub(root: Path, page: dict, pages_cfg: dict, game: dict, m: dict, hashes: dict[str, str]) -> str:
    by_id = {p["id"]: p for p in pages_cfg["pages"]}
    hero_img = img_tag(
        root,
        "/assets/hardpack-rally/promo/hero-dusk.webp",
        "Ivory Dimmer 1990cc drifting along a dusk pine gravel road in Hardpack Rally",
        eager=True,
        cls="hr-hero-bg",
    )

    garage_tiles = []
    for c in game["cars"]:
        cimg = img_tag(root, c["image"], f"{c['name']} studio model in Hardpack Rally", eager=True)
        unlock_short = "Starter Car" if c["unlock_stages_required"] == 0 else f"Clear {c['unlock_stages_required']} Stages"
        garage_tiles.append(
            f'          <a class="hr-car-tile" href="/hardpack-rally/cars-and-career/?car={esc(c["slug"])}#profile-{esc(c["slug"])}">\n'
            f'            <div class="hr-car-tile-img">{cimg}</div>\n'
            '            <div class="hr-car-tile-body">\n'
            f'              <div class="hr-car-tile-top"><span>CH 0{c["chapter"]}</span><span>{esc(c["drivetrain"])}</span></div>\n'
            f'              <strong class="hr-car-tile-name">{esc(c["name"])}</strong>\n'
            f'              <span class="hr-car-tile-meta">{esc(unlock_short)} · {c["liveries"]} liveries</span>\n'
            "            </div>\n"
            "          </a>"
        )

    featured_ids = [("Stage 01 · Garage", "cars"), ("Stage 02 · Patch Fixes", "controls")]
    featured_cards = []
    for kicker, pid in featured_ids:
        rp = by_id[pid]
        timg = img_tag(root, rp["thumb"], "", eager=True)
        featured_cards.append(
            f'          <a class="hr-entry-big" href="{esc(rp["url"])}">\n'
            f'            <div class="hr-entry-big-media">{timg}</div>\n'
            '            <div class="hr-entry-big-body">\n'
            f'              <span class="hr-entry-kicker">{esc(kicker)}</span>\n'
            f'              <h3>{esc(fmt_tpl(rp["card_title"], game, m))}</h3>\n'
            f'              <p>{esc(fmt_tpl(rp["card_blurb"], game, m))}</p>\n'
            "            </div>\n"
            "          </a>"
        )

    compact_specs = [
        ("Stage 03 · Platforms", by_id["platforms"]["url"], by_id["platforms"]["thumb"], fmt_tpl(by_id["platforms"]["card_title"], game, m), fmt_tpl(by_id["platforms"]["card_blurb"], game, m)),
        ("Stage 04 · Co-Op", by_id["multiplayer"]["url"], by_id["multiplayer"]["thumb"], fmt_tpl(by_id["multiplayer"]["card_title"], game, m), fmt_tpl(by_id["multiplayer"]["card_blurb"], game, m)),
        ("Stage 05 · Editor", by_id["studio"]["url"], by_id["studio"]["thumb"], fmt_tpl(by_id["studio"]["card_title"], game, m), fmt_tpl(by_id["studio"]["card_blurb"], game, m)),
        (
            "Stage 06 · Leaderboards",
            "/hardpack-rally/stage-studio-and-workshop/#world-rally-endless",
            "/assets/hardpack-rally/promo/thumb-night.webp",
            "World Rally & Endless Road",
            "Two-week 12-stage World Rally rounds, checkpoint rules, and Endless Road 24/48/96-minute day cycles.",
        ),
    ]
    compact_cards = []
    for kicker, url, thumb, title, blurb in compact_specs:
        timg = img_tag(root, thumb, "", eager=False)
        compact_cards.append(
            f'          <a class="hr-entry-small" href="{esc(url)}">\n'
            f'            <div class="hr-entry-small-media">{timg}</div>\n'
            '            <div class="hr-entry-small-body">\n'
            f'              <span class="hr-entry-kicker">{esc(kicker)}</span>\n'
            f'              <h3>{esc(title)}</h3>\n'
            f'              <p>{esc(blurb)}</p>\n'
            "            </div>\n"
            "          </a>"
        )

    plat_rows = []
    for pl in game["platforms"]:
        plat_rows.append(
            "              <tr>\n"
            f'                <td><strong>{esc(pl["platform"])}</strong></td>\n'
            f'                <td>{esc(pl["status"])}</td>\n'
            f'                <td>{esc(pl["online_and_splitscreen"])}</td>\n'
            f'                <td>{esc(pl["wheel_support"])}</td>\n'
            "              </tr>"
        )

    updates_cards = []
    for u in pages_cfg["latest_updates"]:
        rp = by_id[u["page_id"]]
        updates_cards.append(
            f'          <a class="hr-update-card" href="{esc(rp["url"])}">\n'
            f'            <span class="hr-update-meta">{esc(u["date"])} · {esc(u["patch"])}</span>\n'
            f'            <strong class="hr-update-title">{esc(fmt_tpl(u["label"], game, m))}</strong>\n'
            "          </a>"
        )

    hub_faq = build_hub_faq(game, m)
    faq_html = render_faq_section(hub_faq, "Hardpack Rally Quick FAQ")
    faq_ld = faq_ld_from_items(hub_faq)

    body_html = f"""    <section class="hr-hero">
      {hero_img}
      <div class="hr-hero-inner">
        <div>
          <div class="hr-hero-kicker">
            <span class="hr-hero-tag">Unofficial Guide Hub</span>
            <span class="hr-hero-status">Steam EA · {esc(game["latest_patch"])} · Updated {esc(game["checked_date"])}</span>
          </div>
          <h1>{esc(page["h1"])}</h1>
          <p class="hr-hero-lead">Direct answers for Hardpack Rally on Windows, Mac, and Steam Deck: compare all {m["car_count"]} career cars ({m["total_liveries"]} liveries), fix December 2026 Windows stuttering and steering feel, and set up Phone Co-Driver or Stage Studio maps.</p>
          <div class="hr-hero-actions">
            <a class="hr-btn hr-btn-gold" href="/hardpack-rally/cars-and-career/">Compare All {m["car_count"]} Cars</a>
            <a class="hr-btn hr-btn-pine" href="/hardpack-rally/controls-and-fixes/">Fix Stutter &amp; Steering</a>
            <a class="hr-btn hr-btn-ghost" href="https://store.steampowered.com/app/5337420/Hardpack_Rally/" target="_blank" rel="noopener noreferrer">Steam Store Page</a>
          </div>
        </div>
        <aside class="hr-dispatch" aria-label="Patch {esc(game["latest_patch"])} quick facts">
          <p class="hr-dispatch-title">Stage Dispatch · {esc(game["latest_patch"])}</p>
          <ul class="hr-dispatch-list">
            <li><span class="hr-dispatch-k">Career Scope</span><span class="hr-dispatch-v">{game["career_stages"]} Stages / {game["career_rallies"]} Rallies</span></li>
            <li><span class="hr-dispatch-k">Renderer / Fix</span><span class="hr-dispatch-v">VULKAN or DX12 · MAIN THREAD</span></li>
            <li><span class="hr-dispatch-k">Start Audio</span><span class="hr-dispatch-v">Dog / Crowd / Countdown Mute</span></li>
            <li><span class="hr-dispatch-k">Fog &amp; Studio</span><span class="hr-dispatch-v">Rarer Fog (1/5) · REAL LAND</span></li>
            <li><span class="hr-dispatch-k">Launch Price</span><span class="hr-dispatch-v">{esc(game["pricing"]["regions"][0]["launch_sale"])} (-{game["pricing"]["discount_percent"]}% to Dec 30)</span></li>
          </ul>
        </aside>
      </div>
    </section>
    <div class="hr-checkered" aria-hidden="true"></div>

    <div class="hr-container">
      <section class="hr-garage-strip" aria-label="All {m["car_count"]} Hardpack Rally cars" data-hub-entries>
        <div class="hr-garage-grid">
{chr(10).join(garage_tiles)}
        </div>
      </section>

      <nav class="hr-hub-jumps" aria-label="Quick section jump">
        <a href="#roadbook-guides">All Guides</a>
        <a href="#platform-snapshot">Platforms</a>
        <a href="/hardpack-rally/cars-and-career/">{m["car_count"]} Cars</a>
        <a href="/hardpack-rally/controls-and-fixes/">Fixes</a>
        <a href="#latest-updates">Patch Notes</a>
        <a href="#faq">FAQ</a>
      </nav>

      <section id="roadbook-guides" class="hr-hub-section" data-hub-entries>
        <div class="hr-hub-head">
          <h2>Roadbook Guides &amp; Core Tools</h2>
          <p>{m["car_count"]} cars, {m["fix_count"]} verified hardware fixes, {m["platform_count"]} platform rows, and {m["mp_mode_count"]} co-op modes updated for {esc(game["latest_patch"])}.</p>
        </div>
        <div class="hr-entries-featured">
{chr(10).join(featured_cards)}
        </div>
        <div class="hr-entries-compact">
{chr(10).join(compact_cards)}
        </div>
      </section>

      <section id="platform-snapshot" class="hr-hub-section">
        <div class="hr-hub-head">
          <h2>Platform &amp; Feature Snapshot</h2>
          <p>Check Windows, Steam Deck, Mac, mobile, and console limits before downloading.</p>
        </div>
        <div class="hr-table-wrap">
          <table class="hr-table">
            <thead>
              <tr>
                <th>Platform</th>
                <th>Availability</th>
                <th>Online &amp; Split-Screen</th>
                <th>Steering Wheel</th>
              </tr>
            </thead>
            <tbody>
{chr(10).join(plat_rows)}
            </tbody>
          </table>
        </div>
        <p>Need full system requirements, Steam Cloud sync boundaries, or what is inside the <a href="https://store.steampowered.com/app/5499620/" target="_blank" rel="noopener noreferrer">free Steam Demo</a>? Open the <a href="/hardpack-rally/platforms-and-demo/">Platforms, Price &amp; Free Demo Guide</a>.</p>
      </section>

      <section id="latest-updates" class="hr-hub-section">
        <div class="hr-hub-head">
          <h2>Latest Updates ({esc(game["latest_patch"])})</h2>
          <p>Synced with the December 16–24 Early Access patches from Andre Gomes (rarer/lighter fog banks, start-line audio toggles, DX12 renderer fallback, wheelbase fix, and Stage Studio REAL LAND).</p>
        </div>
        <div class="hr-updates-grid">
{chr(10).join(updates_cards)}
        </div>
      </section>

      <section class="hr-hub-section">
        <div class="hr-hub-head">
          <h2>About Hardpack Rally</h2>
          <p>Solo-built arcade rally racing focused on sliding rhythm and stage times.</p>
        </div>
        <div class="hr-prose">
          <p>Developed by solo creator {esc(game["developer"])} and published by {esc(game["publisher"])}, Hardpack Rally launched into {esc(game["lifecycle"])} on {esc(game["release_date"])}. You start outside a barn with keys to Vern&rsquo;s rear-wheel-drive Dimmer 1990cc and progress across {game["career_stages"]} stages in {game["career_rallies"]} rallies spanning woodland, mountain passes, desert canyons, snow roads, and coastal tarmac. There are no ads and no in-game purchases.</p>
        </div>
      </section>

{faq_html}
    </div>"""

    return render_shell(
        root,
        page,
        pages_cfg,
        game,
        m,
        body_html,
        is_hub=True,
        extra_ld=[faq_ld],
        asset_hashes=hashes,
        description_override=f"Hardpack Rally hub ({game['latest_patch']}): all {m['car_count']} cars ({m['total_liveries']} liveries), {m['fix_count']} stutter and wheel fixes, PC/Mac/Deck matrix, and Co-Driver.",
    )


def build_cars(root: Path, page: dict, pages_cfg: dict, game: dict, m: dict, hashes: dict[str, str]) -> str:
    bc_html, bc_ld = render_breadcrumb(page, pages_cfg)
    rows = []
    cards = []
    for c in game["cars"]:
        icon = img_tag(root, c["image"], "", eager=True)
        full_img = img_tag(root, c["image"], f"{c['name']} studio render in Hardpack Rally", eager=False)
        req_str = "Starter (0)" if c["unlock_stages_required"] == 0 else f"{c['unlock_stages_required']} cleared stages"
        rows.append(
            f'            <tr data-car-row data-slug="{esc(c["slug"])}" data-drive="{esc(c["drivetrain"])}" data-chapter="{c["chapter"]}" data-name="{esc(c["name"])}">\n'
            f'              <td><div class="hr-cell-car">{icon}<a href="#profile-{esc(c["slug"])}">{esc(c["name"])}</a></div></td>\n'
            f'              <td>{esc(c["chapter_label"])}</td>\n'
            f'              <td><strong>{esc(c["drivetrain"])}</strong></td>\n'
            f'              <td>{esc(req_str)}</td>\n'
            f'              <td>{c["liveries"]}</td>\n'
            f'              <td>{esc(c["environment"])}</td>\n'
            "            </tr>"
        )
        cards.append(
            f'        <article id="profile-{esc(c["slug"])}" class="hr-card" data-car-card data-slug="{esc(c["slug"])}" data-drive="{esc(c["drivetrain"])}">\n'
            '          <div class="hr-card-head">\n'
            f'            <h3>{esc(c["name"])}</h3>\n'
            f'            <span class="hr-pill hr-pill-pine">{esc(c["chapter_label"])} · {esc(c["drivetrain"])}</span>\n'
            "          </div>\n"
            f'          <div class="hr-car-card-media">{full_img}</div>\n'
            f'          <p><strong>Class:</strong> {esc(c["body_class"])} ({c["liveries"]} liveries)</p>\n'
            f'          <p><strong>Unlock:</strong> {esc(c["unlock_rule"])}</p>\n'
            f'          <p><strong>Handling:</strong> {esc(c["handling_profile"])}</p>\n'
            f'          <p><strong>Patch {esc(game["latest_patch"])}:</strong> {esc(c["patch_20_note"])}</p>\n'
            f'          <p><strong>Best for:</strong> {esc(c["best_for"])}</p>\n'
            "        </article>"
        )

    fig_montara_sprint = img_tag(
        root,
        "/assets/hardpack-rally/frames/montara-burnt-woods-sprint.webp",
        "Montara 92 AWD running at 184 km/h in 6th gear across a dry woodland stage with Gate 2 of 6 clock and minimap ahead",
    )
    fig_montara_corner = img_tag(
        root,
        "/assets/hardpack-rally/frames/montara-autumn-corner.webp",
        "Montara 92 holding an 81 km/h 4th-gear slide through an autumn mountain bend in Hardpack Rally",
    )

    chain = unlock_chain_text(game)
    faq_items = [
        {
            "q": f"How many stages do you need to unlock all {m['car_count']} cars in Career mode?",
            "a": f"You need {m['stages_to_unlock_all']} cleared career stages in total ({game['stages_to_unlock_next_car']} per locked car): {chain}.",
        },
        {
            "q": f"Can you drive all {m['car_count']} cars without finishing the Career first?",
            "a": f"Yes. Since the December 18, 2026 update, all {m['car_count']} cars are unlocked immediately in The Endless Road, Single Stage, and Steam Workshop maps.",
        },
        {
            "q": "How many runs does it take to clear a Career stage now?",
            "a": "Since Patch v2026.12.21, finishing a stage once clears it instead of requiring two runs. Career targets (VERN and VERN'S BEST) were re-tuned in v2026.12.20, and the December 23 road-physics reset preserved all cleared stages and car unlocks while asking you to re-set personal best times.",
        },
    ]
    faq_ld = faq_ld_from_items(faq_items)
    related_html = render_related(page, pages_cfg, game, m)

    desc = (
        f"Compare all {m['car_count']} Hardpack Rally cars ({m['total_liveries']} liveries, {m['rwd_count']} RWD / {m['awd_count']} AWD), "
        f"{game['stages_to_unlock_next_car']}-stage unlock order, and how to drive every car immediately."
    )

    body_html = f"""{bc_html}
    <h1>{esc(page["h1"])}</h1>
    <p class="hr-meta-line">
      <span>Hardpack Rally Guide Hub · Updated {esc(page["updated"])} · Patch {esc(game["latest_patch"])}</span>
      <span class="hr-pill hr-pill-pine">{m["car_count"]} Cars · {m["total_liveries"]} Liveries</span>
    </p>

    <div class="hr-answer">
      <p class="hr-answer-kicker">Quick Unlock Answer</p>
      <p>Hardpack Rally features <strong>{m["car_count"]} cars</strong> across {game["career_chapters"]} chapters ({m["rwd_count"]} RWD starter + {m["awd_count"]} AWD unlocks, {m["total_liveries"]} total liveries). In Career mode, clearing <strong>{game["stages_to_unlock_next_car"]} stages</strong> in your current car pulls the tarp off the next one ({m["stages_to_unlock_all"]} cleared stages to unlock all {m["car_count"]}). Want to test every car right now? Jump into <strong>The Endless Road</strong>, <strong>Single Stage</strong>, or any <strong>Steam Workshop</strong> map where all {m["car_count"]} cars are open from minute one.</p>
    </div>

    <section class="hr-section" data-hr-car-filter>
      <h2>Filter All {m["car_count"]} Hardpack Rally Cars</h2>
      <div class="hr-controls-bar">
        <div class="hr-field">
          <label for="hr-drive-select">Drivetrain</label>
          <select id="hr-drive-select" data-hr-drive>
            <option value="all">All Drivetrains ({m["car_count"]})</option>
            <option value="RWD">RWD Only ({m["rwd_count"]})</option>
            <option value="AWD">AWD Only ({m["awd_count"]})</option>
          </select>
        </div>
        <div class="hr-field">
          <label for="hr-car-sort">Sort Order</label>
          <select id="hr-car-sort" data-hr-car-sort>
            <option value="chapter-asc">Unlock Order (Ch 1 to 4)</option>
            <option value="chapter-desc">Reverse Order (Ch 4 to 1)</option>
            <option value="name-asc">Name (A to Z)</option>
          </select>
        </div>
        <div class="hr-field">
          <label for="hr-car-search">Search Car, Chapter, or Surface</label>
          <input id="hr-car-search" type="search" placeholder="e.g. Montara, snow, desert, turbo..." data-hr-car-search>
        </div>
        <button type="button" class="hr-btn hr-btn-ghost" data-hr-car-reset>Reset</button>
      </div>
      <p class="hr-count-status" aria-live="polite" data-hr-car-status>Showing {m["car_count"]} of {m["car_count"]} Hardpack Rally cars.</p>
      <div class="hr-table-wrap">
        <table class="hr-table">
          <thead>
            <tr>
              <th>Car</th>
              <th>Chapter</th>
              <th>Drivetrain</th>
              <th>Career Unlock</th>
              <th>Liveries</th>
              <th>Primary Environments</th>
            </tr>
          </thead>
          <tbody>
{chr(10).join(rows)}
          </tbody>
        </table>
      </div>
      <p class="hr-empty-note" data-hr-car-empty hidden>No cars match that filter. Click Reset to show all {m["car_count"]} cars.</p>

      <h2 id="car-profiles">Detailed Profiles &amp; Patch {esc(game["latest_patch"])} Handling</h2>
      <div class="hr-grid-2">
{chr(10).join(cards)}
      </div>
    </section>

    <section id="career-progression" class="hr-section hr-prose">
      <h2>Career Progression &amp; Vern&rsquo;s Times Explained</h2>
      <p>Career mode spans {game["career_stages"]} stages across {game["career_rallies"]} rallies. Vern is the retired rally driver who lends you each car from his barn, and every stage displays two benchmark targets recalibrated across all chapters in v2026.12.20 from real fast-player runs: <strong>VERN</strong> (the fair baseline target) and <strong>VERN&rsquo;S BEST</strong> (the tougher chase time).</p>
      <ol>
        <li><strong>One finish clears a stage (v2026.12.21):</strong> The December 21 update removed the old two-run requirement. Crossing the finish line once marks the stage cleared and advances your {game["stages_to_unlock_next_car"]}-stage tarp counter without taking away prior unlocks.</li>
        <li><strong>Career best times reset notice (v2026.12.23):</strong> After the December 23 road hitbox and mud-puddle physics update, existing career best times display <code>COURSE OR CAR UPDATED — DRIVE AGAIN TO SET A TIME</code>. All cleared stages, uncovered car tarps, and Vern&rsquo;s target times remain intact.</li>
        <li><strong>Immediate all-car test access:</strong> If you want to practice a later car before clearing {m["stages_to_unlock_all"]} career stages, open <strong>The Endless Road</strong>, <strong>Single Stage</strong>, or any <strong>Steam Workshop</strong> map where all {m["car_count"]} cars are selectable right away.</li>
        <li><strong>Off-track vs missed checkpoints:</strong> Running wide into a field or cutting grass does not void your time or add penalty seconds. However, bypassing a road checkpoint triggers <code>CHECKPOINT MISSED</code> and invalidates the run.</li>
        <li><strong>Safe Career Reset:</strong> If you want to replay from the barn without losing leaderboards, use <code>OPTIONS &gt; RESET CAREER</code> on the title screen. It preserves controls, graphics settings, World Rally records, replays, Stage Studio maps, and all {game["steam_achievements"]} Steam achievements.</li>
      </ol>
      <figure class="hr-figure">
        {fig_montara_sprint}
      </figure>
    </section>

    <section id="driving-tips" class="hr-section hr-prose">
      <h2>Driving Rhythm &amp; Customization ({m["total_liveries"]} Liveries)</h2>
      <p>Hardpack Rally rewards committing to slides early rather than tapping steering side to side. Brake before turn-in, hold the steering angle through the apex, and let engine braking settle the nose on throttle lift. If steering feels muted after the December 21 patch, adjust <code>CENTER SMOOTHING</code> in our <a href="/hardpack-rally/controls-and-fixes/">Controls &amp; Stutter Fix Guide</a>.</p>
      <ul>
        <li><strong>{m["total_liveries"]} Liveries ({game["liveries_per_car"]} per car):</strong> Switch between club stripes, landscape paint jobs, and wild patterns without microtransactions.</li>
        <li><strong>Custom Plate &amp; Wheels:</strong> Set your own race number, wheel color, and custom driver name on the license plate. Since v2026.12.20, cockpit view immediately reflects your chosen car paint on all {m["car_count"]} vehicles.</li>
      </ul>
      <figure class="hr-figure">
        {fig_montara_corner}
      </figure>
    </section>

{render_faq_section(faq_items, "Cars & Career FAQ")}
{related_html}"""

    return render_shell(
        root,
        page,
        pages_cfg,
        game,
        m,
        body_html,
        is_hub=False,
        extra_ld=[bc_ld, faq_ld],
        asset_hashes=hashes,
        description_override=desc,
    )


def build_controls(root: Path, page: dict, pages_cfg: dict, game: dict, m: dict, hashes: dict[str, str]) -> str:
    bc_html, bc_ld = render_breadcrumb(page, pages_cfg)

    fix_cards = []
    for fx in game["fixes"]:
        step_lis = "\n".join(f"            <li>{esc(s)}</li>" for s in fx["steps"])
        lo_line = f'          <p><strong>Steam Launch Option:</strong> <code>{esc(fx["launch_option"])}</code></p>\n' if fx["launch_option"] else ""
        fix_cards.append(
            f'        <article class="hr-card" data-fix-item data-fix-cat="{esc(fx["category"])}">\n'
            '          <div class="hr-card-head">\n'
            f'            <h3>{esc(fx["symptom"])}</h3>\n'
            f'            <span class="hr-pill hr-pill-clay">{esc(fx["category_label"])}</span>\n'
            "          </div>\n"
            f'          <p><strong>Applies to:</strong> {esc(fx["platform"])} · <strong>Patch:</strong> {esc(fx["patch"])}</p>\n'
            f'          <p><strong>Menu Path:</strong> <code>{esc(fx["menu_path"])}</code></p>\n'
            f"{lo_line}"
            "          <ol>\n"
            f"{step_lis}\n"
            "          </ol>\n"
            "        </article>"
        )

    fig_hud = img_tag(
        root,
        "/assets/hardpack-rally/frames/hud-steer-throttle-dusk.webp",
        "Dusk stage run at 146 km/h in 5th gear showing the bottom-left steer, throttle, and brake input bars alongside handbrake and clutch indicators",
    )
    fig_gravel = img_tag(
        root,
        "/assets/hardpack-rally/frames/dimmer-gravel-split-hud.webp",
        "Dimmer 1990cc sliding at 101 mph in 5th gear on gravel with steer, throttle, and brake meters plus live split delta",
    )

    faq_items = [
        {
            "q": "Does switching DRAWING to MAIN THREAD lower visual quality?",
            "a": "No. MAIN THREAD only changes how frames are scheduled on Windows CPUs to eliminate separate-thread stuttering. Graphics quality, draw distance, and physics remain unchanged."
        },
        {
            "q": "How do I switch between Vulkan and DirectX 12 or mute start-line sounds?",
            "a": "Since Patch v2026.12.24, open OPTIONS > DISPLAY > RENDERER on Windows to choose VULKAN or DIRECTX 12 (the game also auto-falls back to DirectX 12 once after a graphics driver crash). To mute start-line ambience or voice, open OPTIONS > AUDIO and toggle START LINE DOG, START LINE CROWD, or COUNTDOWN VOICE (ON, BEEPS ONLY, or OFF)."
        },
        {
            "q": "How do I get the old steering feel back after the December updates?",
            "a": "Go to OPTIONS > DRIVING > CENTER SMOOTHING and change it from the v2026.12.21 default MEDIUM to OFF (or try LOW). Keyboard players can also test RETURN SMOOTHING under OPTIONS > DRIVING (added in v2026.12.23, OFF by default)."
        },
        {
            "q": "Can I use a steering wheel on Steam Deck or Linux?",
            "a": "Not in the native Linux build yet. Open Hardpack Rally in Steam > Properties > Compatibility, force Proton to run the Windows version, and then use SET UP WHEEL inside OPTIONS > CONTROLS."
        },
    ]
    faq_ld = faq_ld_from_items(faq_items)
    related_html = render_related(page, pages_cfg, game, m)

    desc = (
        f"Hardpack Rally {game['latest_patch']} fixes ({m['fix_count']} verified issues): stop Windows stutter with MAIN THREAD, tune Center Smoothing, and bind wheels."
    )

    body_html = f"""{bc_html}
    <h1>{esc(page["h1"])}</h1>
    <p class="hr-meta-line">
      <span>Hardpack Rally Guide Hub · Updated {esc(page["updated"])} · Patch {esc(game["latest_patch"])}</span>
      <span class="hr-pill hr-pill-clay">{m["fix_count"]} Verified Fixes</span>
    </p>

    <div class="hr-answer">
      <p class="hr-answer-kicker">Fastest Fixes ({esc(game["latest_patch"])})</p>
      <ol>
        <li><strong>Windows GPU crash / Vulkan issues:</strong> Open <code>OPTIONS &gt; DISPLAY &gt; RENDERER</code> and choose <code>DIRECTX 12</code> (auto-falls back once after a driver crash in v2026.12.24).</li>
        <li><strong>Windows stutter:</strong> Set <code>OPTIONS &gt; DISPLAY &gt; DRAWING</code> to <code>MAIN THREAD</code> and restart (or paste <code>--render-thread safe</code> in Steam Launch Options).</li>
        <li><strong>Steering &amp; start-line audio:</strong> Set <code>OPTIONS &gt; DRIVING &gt; CENTER SMOOTHING</code> to <code>OFF</code> / <code>LOW</code>, and mute <code>START LINE DOG</code>, <code>START LINE CROWD</code>, or <code>COUNTDOWN VOICE</code> under <code>OPTIONS &gt; AUDIO</code>.</li>
      </ol>
    </div>

    <section id="diagnostic-tool" class="hr-section" data-hr-fix-filter>
      <h2>Interactive Symptom &amp; Hardware Fix Finder ({m["fix_count"]} Fixes)</h2>
      <div class="hr-cmd-box">
        <div>
          <strong>Steam Launch Option (Windows Stutter Fallback):</strong><br>
          <code id="hr-launch-flag">--render-thread safe</code>
        </div>
        <button type="button" class="hr-btn hr-btn-gold" data-hr-copy="--render-thread safe" data-hr-copy-target="hr-launch-flag">Copy Launch Flag</button>
      </div>
      <nav class="hr-toc" aria-label="On this page">
        <a href="#diagnostic-tool">Symptom Finder</a>
        <a href="#steering-setup">Steering &amp; Center Smoothing</a>
        <a href="#wheel-shifter">Wheels, Pedals &amp; Proton</a>
        <a href="#controller-mouse">Gamepad &amp; Mouse Steering</a>
        <a href="#performance-tuning">Display &amp; Frame Pacing</a>
        <a href="#faq">FAQ</a>
      </nav>
      <div class="hr-controls-bar">
        <div class="hr-field">
          <label for="hr-fix-cat">Issue Category</label>
          <select id="hr-fix-cat" data-hr-fix-cat>
            <option value="all">All Categories ({m["fix_count"]})</option>
            <option value="stutter">Windows Stutter &amp; Launch</option>
            <option value="steering">Steering Feel &amp; Center Smoothing</option>
            <option value="wheel">Steering Wheels, Handbrake &amp; H-Shifter</option>
            <option value="linux">Linux &amp; Steam Deck Wheels</option>
            <option value="controller">Gamepads &amp; Button Prompts</option>
            <option value="mouse">Mouse Steering &amp; Gyro Look</option>
          </select>
        </div>
        <div class="hr-field">
          <label for="hr-fix-search">Filter by Device or Keyword</label>
          <input id="hr-fix-search" type="search" placeholder="e.g. PXN, GameSir, Proton, stutter, H-shifter..." data-hr-fix-search>
        </div>
        <button type="button" class="hr-btn hr-btn-ghost" data-hr-fix-reset>Reset</button>
      </div>
      <p class="hr-count-status" aria-live="polite" data-hr-fix-status>Showing {m["fix_count"]} of {m["fix_count"]} verified fixes and setup guides.</p>
      <div class="hr-grid-2">
{chr(10).join(fix_cards)}
      </div>
      <p class="hr-empty-note" data-hr-fix-empty hidden>No matching fix found. Click Reset to display all {m["fix_count"]} fixes.</p>
    </section>

    <section id="steering-setup" class="hr-section hr-prose">
      <h2>Steering Rework &amp; Center Smoothing ({esc(game["latest_patch"])})</h2>
      <p>Patch v2026.12.20 rebuilt steering on all {m["car_count"]} cars for smoother lock-to-lock sweeps and quicker turn-in on the Dimmer, Montara, and Atlas without altering grip or top speed. Patch v2026.12.21 introduced <code>CENTER SMOOTHING</code> under <code>OPTIONS &gt; DRIVING</code> (default <code>MEDIUM</code>), and v2026.12.23 added <code>RETURN SMOOTHING</code> (default <code>OFF</code>) so released keyboard steering keys ease back to straight.</p>
      <div class="hr-table-wrap">
        <table class="hr-table">
          <thead>
            <tr>
              <th>Center Smoothing Level</th>
              <th>Steering Behavior</th>
              <th>Recommended For</th>
            </tr>
          </thead>
          <tbody>
            <tr><td><strong>OFF</strong></td><td>Immediate 1:1 input from center with zero ramp delay.</td><td>Players who preferred Dec 16–20 launch handling or fast counter-steering.</td></tr>
            <tr><td><strong>LOW</strong></td><td>Subtle calm zone around straight ahead, quick ramp to full lock.</td><td>Xbox / DualSense pads on fast tarmac and coastal Hayai stages.</td></tr>
            <tr><td><strong>MEDIUM (Default)</strong></td><td>Balanced calm center for minor straight-line corrections.</td><td>Most keyboard and casual controller players.</td></tr>
            <tr><td><strong>HIGH</strong></td><td>Strongest initial smoothing near center before building lock.</td><td>Keyboard tap drivers who find narrow gravel roads twitchy.</td></tr>
          </tbody>
        </table>
      </div>
      <figure class="hr-figure">
        {fig_hud}
      </figure>
    </section>

    <section id="wheel-shifter" class="hr-section hr-prose">
      <h2>Steering Wheels, USB Handbrakes, H-Shifters &amp; Linux Proton</h2>
      <ul>
        <li><strong>Mixed USB rigs (Windows):</strong> Separate USB pedal sets and handbrakes work alongside your wheelbase. Pulling a handbrake no longer scrolls menu rows, and idle pedals on a second controller no longer pull steering left when switching back to a gamepad.</li>
        <li><strong>Controller-mode wheels (PXN V9 and similar):</strong> Put the wheel in <code>PC/XInput</code> mode first, then open <code>OPTIONS &gt; CONTROLS &gt; SET UP WHEEL</code>. Wheel D-pads navigate menus directly.</li>
        <li><strong>Swapped wheelbase fix (v2026.12.24):</strong> If a wheel stopped driving after switching wheelbases, update to v2026.12.24 and re-run <code>OPTIONS &gt; CONTROLS &gt; SET UP WHEEL</code>.</li>
        <li><strong>Manual H-Pattern Shifters:</strong> Bind each gear individually under <code>OPTIONS &gt; CONTROLS &gt; WHEEL &amp; PEDALS &gt; BUTTONS &gt; H-PATTERN SHIFTER</code> (v2026.12.18.4 / 12.21).</li>
        <li><strong>Linux &amp; Steam Deck workaround:</strong> Native Linux wheel bindings are still in development—force <strong>Proton</strong> in Steam game properties to run the Windows build. Desktop Linux also gained <code>OPTIONS &gt; DISPLAY &gt; DRAWING</code> in v2026.12.23, and Steam Deck fixed the first-time grass-contact hitch.</li>
      </ul>
    </section>

    <section id="controller-mouse" class="hr-section hr-prose">
      <h2>Controllers, Right-Stick Shifting &amp; Mouse Steering</h2>
      <ul>
        <li><strong>Button Icons:</strong> Use <code>OPTIONS &gt; CONTROLS &gt; BUTTON PICTURES</code> to pick <code>AUTO</code>, <code>XBOX</code>, <code>PLAYSTATION</code>, or <code>BOTH</code>.</li>
        <li><strong>Right-Stick Gearbox Binding:</strong> Under <code>GAMEPAD BINDINGS</code>, the right stick is split into horizontal, vertical, and click inputs so you can map sequential upshift/downshift to right-stick up and down.</li>
        <li><strong>Mouse Steering &amp; Steam Input Gyro:</strong> Enable <code>MOUSE STEERING</code> under <code>OPTIONS &gt; CONTROLS</code> with <code>LINEAR 1:1</code> or <code>CURVED</code> mode, deadzone, and optional left/right mouse buttons for throttle and brake. Enable <code>MOUSE LOOK</code> if you use Steam Input gyro mapped as mouse; moving the right stick re-centers a held view (v2026.12.23).</li>
      </ul>
      <figure class="hr-figure">
        {fig_gravel}
      </figure>
    </section>

    <section id="performance-tuning" class="hr-section hr-prose">
      <h2>Display, DirectX 12 Renderer &amp; Start-Line Audio Switches ({esc(game["latest_patch"])})</h2>
      <p>On Windows, Patch <code>v2026.12.24</code> added <code>OPTIONS &gt; DISPLAY &gt; RENDERER</code> so you can choose <code>VULKAN</code> or <code>DIRECTX 12</code> manually; if a graphics driver crash stops the game, the next launch automatically moves to DirectX 12 once. If frame pacing still dips after switching <code>DRAWING</code> to <code>MAIN THREAD</code> (also available on desktop Linux since v2026.12.23), drop <code>DRAW DISTANCE</code> to <code>100%</code> and lower <code>FOLIAGE DISTANCE</code>. Graphics, controls, and gearbox preferences stay per machine even with Steam Cloud enabled.</p>
      <ul>
        <li><strong>Start-Line Audio Toggles (v2026.12.24):</strong> Under <code>OPTIONS &gt; AUDIO</code>, toggle <code>START LINE DOG</code> (<code>ON</code>/<code>OFF</code>), <code>START LINE CROWD</code> (<code>ON</code>/<code>OFF</code>), and <code>COUNTDOWN VOICE</code> (<code>ON</code>, <code>BEEPS ONLY</code>, or <code>OFF</code>). Visual countdown numbers still appear and the clock always starts at <code>GO</code>.</li>
        <li><strong>Countdown Length (v2026.12.23):</strong> Under <code>OPTIONS &gt; DRIVING &gt; COUNTDOWN</code>, shorten launches to <code>3-2-1-GO</code>, <code>2-1-GO</code>, <code>1-GO</code>, or instant <code>GO</code>.</li>
      </ul>
      <p>Still seeing crashes or hardware conflicts? Click <code>OPTIONS &gt; DISPLAY &gt; COPY PERFORMANCE REPORT</code> and paste the Frame pacing readout into the <a href="https://steamcommunity.com/app/5337420/discussions/" target="_blank" rel="noopener noreferrer">official Hardpack Rally Steam Discussions</a> or use in-game <code>SEND FEEDBACK</code> on the Dev Notes screen.</p>
    </section>

{render_faq_section(faq_items, "Controls & Stutter Fix FAQ")}
{related_html}"""

    return render_shell(
        root,
        page,
        pages_cfg,
        game,
        m,
        body_html,
        is_hub=False,
        extra_ld=[bc_ld, faq_ld],
        asset_hashes=hashes,
        description_override=desc,
    )


def build_platforms(root: Path, page: dict, pages_cfg: dict, game: dict, m: dict, hashes: dict[str, str]) -> str:
    bc_html, bc_ld = render_breadcrumb(page, pages_cfg)

    plat_rows = []
    for pl in game["platforms"]:
        plat_rows.append(
            "            <tr>\n"
            f'              <td><strong>{esc(pl["platform"])}</strong></td>\n'
            f'              <td>{esc(pl["status"])}</td>\n'
            f'              <td>{esc(pl["career_and_modes"])}</td>\n'
            f'              <td>{esc(pl["online_and_splitscreen"])}</td>\n'
            f'              <td>{esc(pl["wheel_support"])}</td>\n'
            f'              <td>{esc(pl["notes"])}</td>\n'
            "            </tr>"
        )

    price_rows = []
    for pr in game["pricing"]["regions"]:
        price_rows.append(
            "            <tr>\n"
            f'              <td><strong>{esc(pr["region"])}</strong></td>\n'
            f'              <td>{esc(pr["regular"])}</td>\n'
            f'              <td><strong>{esc(pr["launch_sale"])}</strong> (-{game["pricing"]["discount_percent"]}%)</td>\n'
            f'              <td>Ends {esc(game["pricing"]["discount_end_date"])}</td>\n'
            "            </tr>"
        )

    fig_store = img_tag(
        root,
        "/assets/hardpack-rally/store-ui/steam-purchase-demo.webp",
        "English Steam store panel for Hardpack Rally showing the free Demo download button and the 20 percent launch discount through December 30",
        eager=True,
    )
    fig_sysreq = img_tag(
        root,
        "/assets/hardpack-rally/store-ui/steam-sysreq.webp",
        "English Steam System Requirements panel for Hardpack Rally listing Windows 10 64-bit, 8 GB RAM, Vulkan GPU, and 1 GB storage",
    )

    faq_items = [
        {
            "q": "Is there a real Hardpack Rally Android APK or mobile version?",
            "a": "No. Hardpack Rally is not released on Android or iOS, and there is no official APK. Phones and tablets only act as a browser-based Phone Co-Driver over local Wi-Fi alongside a Steam PC copy."
        },
        {
            "q": "Is Hardpack Rally coming to PS5, PS4, Xbox, or Nintendo Switch?",
            "a": "No console version has been released or given a date as of December 25, 2026. The Early Access build targets Steam on Windows, Mac, and Steam Deck, though DualSense and DualShock controllers work natively on PC."
        },
        {
            "q": "Can Mac players join Online Races or Split-Screen?",
            "a": "Not yet. The official Steam Mac listing specifies that Online Race and Split-Screen currently run on Windows and Steam Deck only, while Mac includes the full single-player career, World Rally, Endless Road, Stage Studio, and Steam Cloud saves."
        },
    ]
    faq_ld = faq_ld_from_items(faq_items)
    related_html = render_related(page, pages_cfg, game, m)

    desc = (
        f"Hardpack Rally platforms ({m['platform_count']} checked {game['checked_date']}): Windows, Mac, Steam Deck, Android/APK & console status, free demo, and price."
    )

    body_html = f"""{bc_html}
    <h1>{esc(page["h1"])}</h1>
    <p class="hr-meta-line">
      <span>Hardpack Rally Guide Hub · Updated {esc(page["updated"])} · Patch {esc(game["latest_patch"])}</span>
      <span class="hr-pill hr-pill-pine">Steam Only · No APK / Console</span>
    </p>

    <div class="hr-answer">
      <p class="hr-answer-kicker">Platform Verdict (Checked {esc(game["checked_date"])})</p>
      <p><strong>Hardpack Rally is exclusive to Steam</strong> on <strong>Windows</strong>, <strong>Mac (Apple Silicon &amp; Intel)</strong>, and <strong>Steam Deck / Linux</strong>. There is <strong>no official Android APK, iOS app, PS5, PS4, Xbox, or Nintendo Switch release</strong>. Before buying, you can install the free Steam Demo (AppID <code>{game["demo_appid"]}</code>) to test all {m["car_count"]} cars.</p>
    </div>

    <div id="platform-matrix" class="hr-table-wrap">
      <table class="hr-table">
        <thead>
          <tr>
            <th>Platform</th>
            <th>Status</th>
            <th>Modes Included</th>
            <th>Online &amp; Split-Screen</th>
            <th>Steering Wheel</th>
            <th>Key Notes</th>
          </tr>
        </thead>
        <tbody>
{chr(10).join(plat_rows)}
        </tbody>
      </table>
    </div>

    <section class="hr-section">
      <h2>Steam Store &amp; Demo Verification ({m["platform_count"]} Platforms)</h2>
      <figure class="hr-figure">
        {fig_store}
      </figure>
    </section>

    <section id="free-demo" class="hr-section hr-prose">
      <h2>Free Steam Demo vs Full Early Access Game</h2>
      <p>The free demo stays live alongside the Early Access build and already includes the v2026.12.21 steering rework, <code>CENTER SMOOTHING</code>, controller fixes, and draw-distance improvements.</p>
      <ul>
        <li><strong>Free Demo (<a href="https://store.steampowered.com/app/5499620/" target="_blank" rel="noopener noreferrer">Steam AppID 5499620</a>):</strong> Two career stages in each of the {m["car_count"]} cars (updated with v2026.12.21 one-finish career progression), one ranked World Rally stage for the Dimmer (<em>Koivula Road</em>), plus Endless Road and Single Stage locked to the Dimmer.</li>
        <li><strong>Full Game (<a href="https://store.steampowered.com/app/5337420/Hardpack_Rally/" target="_blank" rel="noopener noreferrer">Steam AppID 5337420</a>):</strong> Full {game["career_stages"]}-stage / {game["career_rallies"]}-rally career, all {m["car_count"]} cars across Endless Road, Single Stage, and Workshop, Stage Studio track editor, 12-stage World Rally rounds, Online Race, Split-Screen, Online &amp; Phone Co-Driver, {m["total_liveries"]} liveries, and {game["steam_achievements"]} Steam achievements.</li>
      </ul>
      <p><strong>Android / Mobile clarification:</strong> Any website offering a &ldquo;Hardpack Rally APK&rdquo; or mobile installer is unofficial. The only mobile feature is <a href="/hardpack-rally/multiplayer-and-codriver/">Phone Co-Driver</a>, which runs inside a regular phone browser on the same Wi-Fi with zero downloads.</p>
    </section>

    <section id="pricing-and-cloud" class="hr-section">
      <h2>Regional Pricing &amp; Steam Cloud Sync</h2>
      <div class="hr-table-wrap">
        <table class="hr-table">
          <thead>
            <tr>
              <th>Store Region</th>
              <th>Standard Price</th>
              <th>Launch Sale Price</th>
              <th>Offer Window</th>
            </tr>
          </thead>
          <tbody>
{chr(10).join(price_rows)}
          </tbody>
        </table>
      </div>
      <div class="hr-prose">
        <p><strong>Zero ads and zero in-game purchases:</strong> Every livery, car, and Stage Studio tool is included in the base purchase. Current interface and audio language is <strong>English only</strong>.</p>
        <p><strong>Steam Cloud sync rules (v2026.12.18+):</strong> Your career unlocks, personal bests, ghosts, Stage Studio tracks, and general settings sync automatically between Windows PC, Steam Deck, and Mac. <strong>Graphics, Controls, and Gearbox stay local per device</strong> so handheld and desktop configs never overwrite each other.</p>
      </div>
    </section>

    <section id="system-requirements" class="hr-section">
      <h2>Minimum &amp; Recommended Requirements (1 GB Storage)</h2>
      <div class="hr-table-wrap">
        <table class="hr-table">
          <thead>
            <tr>
              <th>OS / Device</th>
              <th>Minimum Spec</th>
              <th>Recommended / Notes</th>
            </tr>
          </thead>
          <tbody>
            <tr>
              <td><strong>Windows 10 / 11 64-bit</strong></td>
              <td>i5-4460 or Ryzen 3 1200 · 8 GB RAM · GTX 1050 Ti or RX 560 (4 GB VRAM, Vulkan) · 1 GB space</td>
              <td>6-core CPU (i5-8400 / Ryzen 5 2600) · 8 GB RAM · GTX 1660 or RX 580 for 1080p at 60 fps on FULL. Since v2026.12.24, switch <code>OPTIONS &gt; DISPLAY &gt; RENDERER</code> between Vulkan and DirectX 12 (auto-fallback after driver crashes).</td>
            </tr>
            <tr>
              <td><strong>macOS 13 Ventura+</strong></td>
              <td>Apple M1 or 6-core Intel i5 · 8 GB RAM · M1 integrated GPU or Radeon Pro 5500M (4 GB) · 1 GB space</td>
              <td>Supports Apple Silicon and Intel Macs. Apple Pro, Max, and Ultra chips default to longer draw distance; the macOS Dock stays hidden while driving (v2026.12.23) and stage restart uses D-pad Left.</td>
            </tr>
            <tr>
              <td><strong>Steam Deck / Linux 64-bit</strong></td>
              <td>SteamOS 3 (Steam Deck) or 64-bit Linux · 4 GB RAM · Vulkan GPU · 1 GB space</td>
              <td>Officially tested on Steam Deck (grass-contact hitch fixed in v2026.12.23; desktop Linux has <code>DRAWING</code> toggle). For steering wheels, switch Steam Compatibility to Proton (<a href="/hardpack-rally/controls-and-fixes/">setup steps</a>).</td>
            </tr>
          </tbody>
        </table>
      </div>
      <figure class="hr-figure">
        {fig_sysreq}
      </figure>
    </section>

{render_faq_section(faq_items, "Platforms & Demo FAQ")}
{related_html}"""

    return render_shell(
        root,
        page,
        pages_cfg,
        game,
        m,
        body_html,
        is_hub=False,
        extra_ld=[bc_ld, faq_ld],
        asset_hashes=hashes,
        description_override=desc,
    )


def build_multiplayer(root: Path, page: dict, pages_cfg: dict, game: dict, m: dict, hashes: dict[str, str]) -> str:
    bc_html, bc_ld = render_breadcrumb(page, pages_cfg)

    mode_rows = []
    for mp in game["multiplayer_modes"]:
        mode_rows.append(
            "            <tr>\n"
            f'              <td><strong>{esc(mp["mode"])}</strong></td>\n'
            f'              <td>{esc(mp["copies_needed"])}</td>\n'
            f'              <td>{esc(mp["platforms"])}</td>\n'
            f'              <td>{esc(mp["how_to_start"])}</td>\n'
            f'              <td>{esc(mp["key_details"])}</td>\n'
            "            </tr>"
        )

    fig_pn4 = img_tag(
        root,
        "/assets/hardpack-rally/frames/pacenote-left4-callout.webp",
        "Dimmer 1990cc approaching a bend with the Hardpack Rally visual pace note card calling Left 4 Now at top center",
        eager=True,
    )
    fig_pn2 = img_tag(
        root,
        "/assets/hardpack-rally/frames/pacenote-left2-woods.webp",
        "Dimmer 1990cc entering pine woods with the visual pace note card warning Left 2 Now",
    )
    fig_start = img_tag(
        root,
        "/assets/hardpack-rally/frames/world-rally-start-gantry.webp",
        "Dimmer 1990cc lined up under the START gantry countdown showing stage gate counter and rival target time",
    )

    faq_items = [
        {
            "q": "Where is the Phone Co-Driver menu in Hardpack Rally?",
            "a": "It is not on the main title screen. Load into a stage first, open the Pause Menu, and click Play Together to reveal the QR code and direct browser link."
        },
        {
            "q": "Does Phone Co-Driver include built-in phone voice chat?",
            "a": "No. Phone Co-Driver streams the live stage map and pace notes to a phone, tablet, or second PC browser on your Wi-Fi. Your co-driver calls out turns in person, over an external voice app, or by tapping a note to play Vern's in-game voice."
        },
        {
            "q": "Why did my Online Race say NOT CONNECTED or fail to show an invite?",
            "a": "Update to Patch v2026.12.18.3 or later, which fixed the false NOT CONNECTED error. When accepting an Online Race invite from a Steam friend, open Steam Overlay (Shift+Tab) or Steam Chat to click Join."
        },
    ]
    faq_ld = faq_ld_from_items(faq_items)
    related_html = render_related(page, pages_cfg, game, m)

    body_html = f"""{bc_html}
    <h1>{esc(page["h1"])}</h1>
    <p class="hr-meta-line">
      <span>Hardpack Rally Guide Hub · Updated {esc(page["updated"])} · Patch {esc(game["latest_patch"])}</span>
      <span class="hr-pill hr-pill-pine">{m["mp_mode_count"]} Co-Op &amp; PvP Modes</span>
    </p>

    <div class="hr-answer">
      <p class="hr-answer-kicker">Start Phone Co-Driver in 4 Steps</p>
      <ol>
        <li>Load any rally stage on your PC (the QR menu is inside a stage, not the title screen).</li>
        <li>Open the <strong>Pause Menu</strong> and click <strong>Play Together</strong>.</li>
        <li>Scan the QR code on a phone, tablet, or browser on the <strong>same Wi-Fi</strong> (no app needed).</li>
        <li>Tap <strong>CALLS</strong> to show <strong>4, 6, or 8</strong> pace notes at once, or tap a note for Vern&rsquo;s voice.</li>
      </ol>
    </div>

    <section id="mode-comparison" class="hr-section">
      <h2>All {m["mp_mode_count"]} Multiplayer &amp; Co-Driver Modes Compared</h2>
      <nav class="hr-toc" aria-label="On this page">
        <a href="#mode-comparison">All {m["mp_mode_count"]} Modes</a>
        <a href="#phone-codriver">Phone Co-Driver Fixes</a>
        <a href="#online-codriver">Online Co-Driver</a>
        <a href="#online-race-split">Online Race &amp; Split-Screen</a>
        <a href="#faq">FAQ</a>
      </nav>
      <div class="hr-table-wrap">
        <table class="hr-table">
          <thead>
            <tr>
              <th>Mode</th>
              <th>Copies Needed</th>
              <th>Supported Platforms</th>
              <th>How to Launch</th>
              <th>Key Features</th>
            </tr>
          </thead>
          <tbody>
{chr(10).join(mode_rows)}
          </tbody>
        </table>
      </div>
      <figure class="hr-figure">
        {fig_pn4}
      </figure>
    </section>

    <section id="phone-codriver" class="hr-section hr-prose">
      <h2>Phone Co-Driver Tips &amp; QR Browser Warning Fix</h2>
      <p>Phone Co-Driver turns a couch partner into an active navigator without buying another copy of the game. You can also turn off automatic on-screen pace notes under <code>OPTIONS &gt; CALLOUTS &gt; VISUAL CALLOUTS</code> (steps between <code>ON</code>, <code>MINIMAP</code>, and <code>OFF</code>) so you rely strictly on your human co-driver.</p>
      <ul>
        <li><strong>New official address — rescan your QR code (v2026.12.23):</strong> Phone Co-Driver moved to <code>codriver.hardpackrally.com</code>. If you bookmarked an older URL or previously saw a mobile browser warning, rescan the new QR code inside <code>Pause &gt; Play Together</code>.</li>
        <li><strong>Active-corner priority &amp; Wi-Fi sync:</strong> Since v2026.12.23, the top card on your phone tracks the corner just starting at your <code>CALLOUT TIMING</code> and stays pinned until you clear its tightest point, backed by v2026.12.21 Wi-Fi stutter recovery.</li>
        <li><strong>Works on laptops too:</strong> Because the companion is a lightweight web page, a friend can open the same link on a laptop or tablet if a phone screen feels too small.</li>
      </ul>
      <figure class="hr-figure">
        {fig_pn2}
      </figure>
    </section>

    <section id="online-codriver" class="hr-section hr-prose">
      <h2>Online Co-Driver (Steam Passenger Seat)</h2>
      <p>When both players are on Windows PCs with Hardpack Rally on Steam, Online Co-Driver puts your friend physically inside the passenger seat. They can look around the cabin, raise the stage map to read upcoming hairpins, and call turns over Steam voice chat while you focus on keeping the car on line.</p>
    </section>

    <section id="online-race-split" class="hr-section hr-prose">
      <h2>Online Race, Friend Codes &amp; Local Split-Screen</h2>
      <ul>
        <li><strong>In-game friend codes:</strong> Open the Online Race <code>INVITE A FRIEND</code> screen to send or accept Steam friend requests directly with a controller—no need to alt-tab out of Big Picture or Steam Deck mode.</li>
        <li><strong>Accepting invites cleanly:</strong> Accept incoming invites through the Steam Overlay (<code>Shift+Tab</code>) or Steam Chat. Since v2026.12.20, the first race pre-loads during the loading screen to prevent start-line hitches, opponent movement interpolates smoothly on slower connections, and both drivers see their live ping.</li>
        <li><strong>Head starts, car swaps &amp; cleaner stage picker:</strong> Online Race and Split-Screen let you give one driver a head start or swap vehicles for instant rematches. On Split-Screen, each player keeps their assigned controller and car when hitting <code>ANOTHER ROAD</code>, and v2026.12.24 redesigned <code>CHOOSE A STAGE</code> for clear contrast over any road background.</li>
        <li><strong>Mac limitation:</strong> Online Race and Split-Screen are currently available on Windows and Steam Deck only. Check the <a href="/hardpack-rally/platforms-and-demo/">Platforms &amp; Demo Guide</a> for full cross-OS boundaries, or verify updates on the <a href="https://store.steampowered.com/app/5337420/Hardpack_Rally/" target="_blank" rel="noopener noreferrer">official Steam store page</a>.</li>
      </ul>
      <figure class="hr-figure">
        {fig_start}
      </figure>
    </section>

{render_faq_section(faq_items, "Co-Driver & Multiplayer FAQ")}
{related_html}"""

    return render_shell(
        root,
        page,
        pages_cfg,
        game,
        m,
        body_html,
        is_hub=False,
        extra_ld=[bc_ld, faq_ld],
        asset_hashes=hashes,
    )


def build_studio(root: Path, page: dict, pages_cfg: dict, game: dict, m: dict, hashes: dict[str, str]) -> str:
    bc_html, bc_ld = render_breadcrumb(page, pages_cfg)

    fig_twin = img_tag(
        root,
        "/assets/hardpack-rally/frames/workshop-twin-summit-bend.webp",
        "Custom Workshop dusk rally stage bend showing Gate 1 of 24 clock, 85 km/h in 3rd gear, and live steer, throttle, and brake HUD bars",
        eager=True,
    )
    fig_pine = img_tag(
        root,
        "/assets/hardpack-rally/frames/workshop-pine-straight.webp",
        "Workshop pine forest straightaway at 120 km/h in 4th gear showing Gate 6 of 24 and lined roadside trees",
    )
    fig_start = img_tag(
        root,
        "/assets/hardpack-rally/frames/world-rally-start-gantry.webp",
        "Dimmer 1990cc waiting under the START gantry with World Rally leaderboard rank and next rival split time",
    )

    faq_items = [
        {
            "q": "Does Hardpack Rally support mods or Steam Workshop tracks?",
            "a": "Yes for custom stages, circuits, and custom in-stage billboards via Steam Workshop. Every shared Workshop map gets its own Steam leaderboard, rival ghosts, and a Load Reverse option with a separate reverse leaderboard."
        },
        {
            "q": "How do you hide other players' custom billboard images on Workshop maps?",
            "a": "Open OPTIONS > DISPLAY > WORKSHOP PICTURES and toggle it off. Your own billboards still save inside your stage files and sync through Steam Cloud."
        },
        {
            "q": "How long does each World Rally round last?",
            "a": f"Since Patch v2026.12.20, World Rally runs in two-week rounds of 12 stages (three stages for each of the {m['car_count']} cars). Boards reset on December 23 for the road-hitbox and mud-puddle update while Round 2 keeps its 12 stages through Sunday, January 3, 2027.",
        },
    ]
    faq_ld = faq_ld_from_items(faq_items)
    related_html = render_related(page, pages_cfg, game, m)

    body_html = f"""{bc_html}
    <h1>{esc(page["h1"])}</h1>
    <p class="hr-meta-line">
      <span>Hardpack Rally Guide Hub · Updated {esc(page["updated"])} · Patch {esc(game["latest_patch"])}</span>
      <span class="hr-pill hr-pill-pine">Stage Studio · Workshop · World Rally</span>
    </p>

    <div class="hr-answer">
      <p class="hr-answer-kicker">Stage Studio Quick Workflow (Mouse + Keyboard)</p>
      <ol>
        <li>Open <strong>Stage Studio</strong> (or <strong>CREATE &amp; SHARE</strong>): start from scratch, import elevation data with <strong>REAL LAND (BETA)</strong>, or trace a road map with <strong>FROM A PICTURE (BETA)</strong>.</li>
        <li>Set <code>MAP SIZE</code> or <strong>DRAFT</strong> for fast redraws, click <strong>LOCK THE LAND</strong> to keep hills frozen while moving the road, and narrow hairpins down to <strong>3 m</strong>.</li>
        <li>Paint gravel, tarmac, <code>SAND</code>, or <code>SNOW</code>, toggle <code>FOG BANKS</code> (<code>ON</code>/<code>OFF</code>), set <code>STARTING CAR</code> and <code>MAKER&rsquo;S NOTE</code>, then run <strong>STAGE CHECK</strong>.</li>
        <li>Click the top <strong>SHARE ON STEAM WORKSHOP</strong> button to publish with a leaderboard and <code>LOAD REVERSE</code> support.</li>
      </ol>
    </div>

    <section id="stage-studio-tools" class="hr-section">
      <h2>Stage Studio Key Tools &amp; Shortcuts ({esc(game["latest_patch"])})</h2>
      <nav class="hr-toc" aria-label="On this page">
        <a href="#stage-studio-tools">Stage Studio Tools</a>
        <a href="#steam-workshop">Workshop &amp; Load Reverse</a>
        <a href="#world-rally-endless">World Rally &amp; Endless Road</a>
        <a href="#replay-drone">Replay Drone</a>
        <a href="#faq">FAQ</a>
      </nav>
      <div class="hr-table-wrap">
        <table class="hr-table">
          <thead>
            <tr>
              <th>Tool / Setting</th>
              <th>Where to Find It</th>
              <th>What It Does</th>
            </tr>
          </thead>
          <tbody>
            <tr><td><strong>REAL LAND (BETA)</strong></td><td><code>NEW STAGE</code> &amp; <code>CREATE &amp; SHARE</code></td><td>Import elevation files (<code>GeoTIFF</code>, <code>ESRI ASCII grid</code>, or <code>SRTM .hgt</code>), drag the selection square onto your terrain (supports <code>HUGE 10 x 10 km</code> or <code>UNLIMITED</code> in v2026.12.24), and build a road following real topography.</td></tr>
            <tr><td><strong>FROM A PICTURE (BETA)</strong></td><td><code>NEW STAGE</code></td><td>Convert a <code>PNG</code> or <code>JPEG</code> road or circuit diagram into a drivable stage or circuit (the source image is not stored).</td></tr>
            <tr><td><strong>LOCK THE LAND &amp; WILD</strong></td><td><code>LAND</code> step / road dots</td><td>Keeps hills in place while you move, stretch, or shorten the road (v2026.12.23); <code>WILD</code> road dots reach <strong>250 m</strong> up or down and <code>FALL OFF</code> controls terrain follow.</td></tr>
            <tr><td><strong>MAP SIZE, DRAFT &amp; STAGE CHECK</strong></td><td>Editor toolbar</td><td><code>MAP SIZE</code> bounds terrain to rebuild in seconds; partial edits only rebuild moved areas; brush tools cover <code>SELECT</code>, <code>ERASE</code>, and <code>PAINT</code>; <code>STAGE CHECK</code> warns on tall cliffs.</td></tr>
            <tr><td><strong>WIDTH / STRETCH / WHOLE ROAD</strong></td><td>Road editor panel</td><td>Narrow roads down to <strong>3 m</strong> (v2026.12.23); paint <code>SAND</code> or <code>SNOW</code> per stretch or across the entire road (works on every circuit lap).</td></tr>
            <tr><td><strong>FOG BANKS &amp; PUDDLES</strong></td><td><code>WEATHER</code> panel</td><td>Toggle <code>FOG BANKS</code> simply <code>ON</code> or <code>OFF</code> (v2026.12.24—rarer and lighter, max two per stage) and toggle standing water <code>PUDDLES</code>.</td></tr>
            <tr><td><strong>STARTING CAR, MAKER&rsquo;S NOTE &amp; BILLBOARD</strong></td><td>Stage info &amp; <code>PROPS</code></td><td>Assign a default starting car and driver note (v2026.12.23), embed local photos on billboards, rotate props with mouse wheel (<code>Shift</code> for big steps), and search sliders via <code>FIND A SETTING</code>.</td></tr>
          </tbody>
        </table>
      </div>
      <figure class="hr-figure">
        {fig_twin}
      </figure>
    </section>

    <section id="steam-workshop" class="hr-section hr-prose">
      <h2>Steam Workshop Maps, Rival Ghosts &amp; Load Reverse</h2>
      <p>Hardpack Rally handles community &ldquo;mods&rdquo; natively through Steam Workshop tracks—no manual folder unpacking required. All {m["car_count"]} career cars are available immediately on every Workshop track.</p>
      <ul>
        <li><strong>First-run rival ghost:</strong> Even on your very first attempt on a Workshop map, a rival ghost (the next fastest time above yours on that map&rsquo;s Steam board) races alongside you.</li>
        <li><strong>LOAD REVERSE (v2026.12.21):</strong> Flip any Workshop stage to drive from finish back to start, complete with its own separate Steam leaderboard and reverse rival ghosts.</li>
        <li><strong>Instant leaderboard access:</strong> Click <code>STEAM BOARD</code> from the Pause or Results screen without leaving the stage, or open <code>BOARD</code> next to your creations in <code>MY STAGES</code>.</li>
        <li><strong>Custom billboard privacy filter:</strong> Prefer clean tracks without player-uploaded images? Disable <code>OPTIONS &gt; DISPLAY &gt; WORKSHOP PICTURES</code>.</li>
      </ul>
      <figure class="hr-figure">
        {fig_pine}
      </figure>
    </section>

    <section id="world-rally-endless" class="hr-section hr-prose">
      <h2>World Rally Leaderboards &amp; The Endless Road</h2>
      <p><strong>World Rally (Server-Verified Competition):</strong> Since v2026.12.20, World Rally runs in <strong>two-week rounds of 12 stages</strong> (three stages per car). Every submitted time is re-driven by the game&rsquo;s server before ranking on the <a href="https://hardpackrally.com/rankings/" target="_blank" rel="noopener noreferrer">official Hardpack Rally World Rankings</a>, backed by 48 anti-cut gates across 13 stages. On <strong>December 23, 2026</strong>, World Rally boards were reset alongside fairer rock/spectator/canopy hitboxes, tactile roadside stones, wet-gravel <strong>mud puddles</strong> (which briefly slow the car and trim grip), and <strong>fog banks</strong> (tuned in v2026.12.24 to appear on roughly one stage in five, at most two per stage, with clearer visibility). Round 2 keeps its 12 stages through Sunday, January 3, 2027.</p>
      <p><strong>The Endless Road &amp; Single Stage (<code>ROAD SETTINGS</code>):</strong> Built for relaxed cruising with no timer and no finish line, Endless Road generates roads dynamically down to <strong>3 m</strong> width and lets you save a <strong>Road Seed</strong> (<code>LOAD STAGE</code> sits first, with the rest inside <code>ROAD SETTINGS</code>). Both modes share unified weather and lighting controls:</p>
      <ul>
        <li><strong>Time of Day &amp; Day Cycle:</strong> Pick <code>DAWN</code>, <code>MIDDAY</code>, <code>SUNSET</code>, or <code>NIGHT</code>, or turn on <code>DAY CYCLE</code> for a full 24-minute loop (extendable to <strong>48</strong> or <strong>96 minutes</strong> via <code>DAY LENGTH</code>, with dusk moon fade-in since v2026.12.23).</li>
        <li><strong>Weather &amp; Fog Banks:</strong> Choose <code>CLEAR</code>, <code>CLOUDY</code>, <code>FOG</code>, <code>RAIN</code> (slippery surfaces plus mud puddles on wet dirt/gravel), or <code>AFTER RAIN</code>—plus <code>SNOW</code> on winter stages.</li>
        <li><strong>Endless Road Leaderboards &amp; Gate Achievements:</strong> <code>WORLD&rsquo;S LONGEST DRIVES</code> separates tabs for <code>FLOWING</code>, <code>CLASSIC</code>, <code>TIGHT</code>, and <code>CUSTOM</code> (with 22 gate achievements added in v2026.12.23 bringing the total to {game["steam_achievements"]} Steam achievements, and smooth performance past thousands of gates).</li>
      </ul>
      <figure class="hr-figure">
        {fig_start}
      </figure>
    </section>

    <section id="replay-drone" class="hr-section hr-prose">
      <h2>Replay Free Camera &amp; Drone Shortcuts</h2>
      <p>Every finished run can be scrubbed in Replay mode with number keys switching camera angles, and v2026.12.23 added <code>RESTART STAGE</code> directly on the replay menu to jump straight back to the start line. Press <strong><code>P</code> (PAUSED FLIGHT)</strong> to pause mid-jump while continuing to fly the replay drone for photos, toggle <code>DRONE SOUND</code> to mute motor noise, adjust <code>TOP SPEED</code> up to 200 mph (with <code>THROTTLE MID</code> and <code>EXPO</code> for FPV radios), and press <code>B / Circle</code> on a controller to exit drone control back to the replay bar.</p>
    </section>

{render_faq_section(faq_items, "Stage Studio & Modes FAQ")}
{related_html}"""

    return render_shell(
        root,
        page,
        pages_cfg,
        game,
        m,
        body_html,
        is_hub=False,
        extra_ld=[bc_ld, faq_ld],
        asset_hashes=hashes,
    )


def build_about(root: Path, page: dict, pages_cfg: dict, game: dict, m: dict, hashes: dict[str, str]) -> str:
    bc_html, bc_ld = render_breadcrumb(page, pages_cfg)
    body_html = f"""{bc_html}
    <h1>{esc(page["h1"])}</h1>
    <p class="hr-meta-line">
      <span>Hardpack Rally Guide Hub · Updated {esc(page["updated"])}</span>
      <span class="hr-pill hr-pill-pine">Unofficial Fan Resource</span>
    </p>
    <div class="hr-prose">
      <p>The Hardpack Rally Guide Hub is an independent, unofficial reference hosted on <strong>mywintercar.com</strong>. It is not affiliated with, endorsed by, or sponsored by {esc(game["developer"])} or {esc(game["publisher"])}.</p>

      <h2>What This Hub Covers</h2>
      <p>This section maintains structured data and step-by-step guides for the Steam Early Access release of Hardpack Rally (currently verified through Patch <strong>{esc(game["latest_patch"])}</strong> on <strong>{esc(game["checked_date"])}</strong>):</p>
      <ul>
        <li><strong>Cars &amp; Career:</strong> All {m["car_count"]} vehicles ({m["total_liveries"]} liveries), 12-stage unlock thresholds, Vern&rsquo;s times, and immediate free-mode access.</li>
        <li><strong>Controls &amp; Fixes:</strong> {m["fix_count"]} documented Windows stuttering, Center Smoothing, steering wheel, H-shifter, mouse steering, and Linux Proton solutions.</li>
        <li><strong>Platforms &amp; Demo:</strong> Verified Windows, Mac, and Steam Deck specs, regional pricing, Steam Cloud scope, and free Steam Demo contents.</li>
        <li><strong>Co-Driver &amp; Stage Studio:</strong> Phone Co-Driver QR workflow, Online Race invites, Stage Studio shortcuts, Steam Workshop reverse boards, and World Rally schedules.</li>
      </ul>

      <h2>Verification &amp; Update Standard</h2>
      <p>Facts in this hub are cross-checked against official Steam store listings, developer patch announcements, the official Hardpack Rally press kit and rankings pages, and captured gameplay HUD frames. Because Hardpack Rally is in active Early Access, page numbers and patch labels are generated from a single structured data file and reviewed when new Steam updates publish.</p>

      <h2>Corrections &amp; Contact</h2>
      <p>Spotted an outdated patch note, changed menu path, or newly added Linux wheel feature? Reach out through our <a href="/hardpack-rally/contact/">Hardpack Rally Contact page</a>. For site-wide analytics and advertising disclosures, review the <a href="/privacy#hardpack-rally">mywintercar.com Privacy Policy (Hardpack Rally section)</a>.</p>
    </div>"""
    return render_shell(root, page, pages_cfg, game, m, body_html, is_hub=False, extra_ld=[bc_ld], asset_hashes=hashes)


def build_contact(root: Path, page: dict, pages_cfg: dict, game: dict, m: dict, hashes: dict[str, str]) -> str:
    bc_html, bc_ld = render_breadcrumb(page, pages_cfg)
    email = pages_cfg["contact_email"]
    body_html = f"""{bc_html}
    <h1>{esc(page["h1"])}</h1>
    <p class="hr-meta-line">
      <span>Hardpack Rally Guide Hub · Updated {esc(page["updated"])}</span>
      <span class="hr-pill hr-pill-pine">Editorial Feedback</span>
    </p>
    <div class="hr-prose">
      <p>Use the email address below to report outdated Hardpack Rally patch steps, newly added Linux or Mac features, or broken links on the Hardpack Rally Guide Hub hosted at mywintercar.com.</p>

      <h2>Direct Email</h2>
      <p>Email: <a href="mailto:{esc(email)}?subject=%5BHardpack%20Rally%20Guide%20Hub%5D%20Feedback">{esc(email)}</a></p>

      <h2>Helpful Details to Include</h2>
      <ul>
        <li>The exact URL under <code>mywintercar.com/hardpack-rally/</code>.</li>
        <li>Your platform (Windows, Mac, or Steam Deck / Linux) and the current Hardpack Rally patch version.</li>
        <li>The updated menu path, launch option, car stat, or Stage Studio detail that changed.</li>
      </ul>

      <h2>Official Game Bug Reports</h2>
      <p>For in-game crashes or feature requests meant for the developer, use the in-game <code>SEND FEEDBACK</code> button on the Dev Notes screen or post in the official Steam Discussions for AppID <code>{game["steam_appid"]}</code>. Do not email passwords or Steam account credentials. Review the <a href="/privacy#hardpack-rally">site privacy policy (Hardpack Rally section)</a> for data handling details.</p>
    </div>"""
    return render_shell(root, page, pages_cfg, game, m, body_html, is_hub=False, extra_ld=[bc_ld], asset_hashes=hashes)


def update_privacy_html(root: Path) -> None:
    p = root / "privacy.html"
    txt = p.read_text(encoding="utf-8")
    section = (
        '<section id="hardpack-rally" class="content-section">'
        "<h2>Hardpack Rally Guide Hub Section</h2>"
        "<p>Pages under <code>/hardpack-rally/</code> follow this domain&rsquo;s analytics and advertising policy. "
        "Content guides under <code>/hardpack-rally/</code> include Google Analytics (G-G0QRC4NKKP) and Google AdSense (ca-pub-8830315294299920); "
        "the section&rsquo;s <code>/hardpack-rally/about/</code> and <code>/hardpack-rally/contact/</code> pages exclude advertising loaders. "
        "Interactive car filters, symptom diagnostics, and launch-option copy buttons run locally in your browser via <code>/assets/hardpack-rally/hardpack-rally.js</code> and do not transmit filter inputs to any server. "
        "External links to Steam and hardpackrally.com are governed by those services&rsquo; own privacy policies.</p>"
        "</section>"
    )
    pat = re.compile(r'<section id="hardpack-rally" class="content-section">.*?</section>', re.S)
    if pat.search(txt):
        new_txt, n = pat.subn(section, txt, count=1)
        if n != 1:
            raise RuntimeError("Failed to update #hardpack-rally section in privacy.html")
    else:
        marker = "</main>"
        if marker not in txt:
            raise RuntimeError("Missing </main> marker in privacy.html")
        new_txt = txt.replace(marker, section + marker, 1)
    write_preserve_eol(p, new_txt)


def update_home_more_games(root: Path, m: dict, game: dict) -> None:
    entry = {
        "id": "hardpack-rally",
        "href": "/hardpack-rally/",
        "image": "/assets/hardpack-rally/frames/workshop-twin-summit-bend.webp",
        "alt": "Custom Workshop dusk rally stage bend in Hardpack Rally with Gate 1 of 24 clock and input HUD",
        "title": "Hardpack Rally Guide Hub",
        "summary": (
            f"All {m['car_count']} cars ({m['total_liveries']} liveries), {game['latest_patch']} DX12/stutter & steering fixes, "
            "PC/Mac/Steam Deck matrix, Phone Co-Driver QR steps, and Stage Studio."
        ),
        "cta": "Open Hardpack Rally Hub",
    }
    more_games_sync.upsert_more_game(root, entry)


def update_generate_sitemap_script(root: Path) -> None:
    p = root / "generate_sitemap.py"
    txt = p.read_text(encoding="utf-8")
    changed = False
    if "'/hardpack-rally/': '0.9'" not in txt:
        old = "    '/drift-boss/': '0.9',"
        if old not in txt:
            raise RuntimeError("Expected '/drift-boss/' priority marker in generate_sitemap.py")
        txt = txt.replace(
            old,
            "    '/drift-boss/': '0.9',\n    '/hardpack-rally/': '0.9',",
            1,
        )
        changed = True
    if "'/hardpack-rally/about/': '0.5'" not in txt:
        old = "    '/drift-boss/contact/': '0.5',"
        if old not in txt:
            raise RuntimeError("Expected '/drift-boss/contact/' priority marker in generate_sitemap.py")
        txt = txt.replace(
            old,
            "    '/drift-boss/contact/': '0.5',\n    '/hardpack-rally/about/': '0.5',\n    '/hardpack-rally/contact/': '0.5',",
            1,
        )
        changed = True
    if "'hardpack-rally'" not in txt:
        old = "for sub_dir in ['drift-boss', 'xtreme-city-drifting']:"
        if old not in txt:
            raise RuntimeError("Expected sub_dir list in generate_sitemap.py")
        txt = txt.replace(
            old,
            "for sub_dir in ['drift-boss', 'xtreme-city-drifting', 'hardpack-rally']:",
            1,
        )
        changed = True
    if changed:
        write_preserve_eol(p, txt)


def update_sitemap(root: Path, pages_cfg: dict) -> None:
    p = root / "sitemap.xml"
    tree = ET.parse(p)
    root_el = tree.getroot()
    prefix = pages_cfg["site_origin"].rstrip("/") + "/hardpack-rally/"
    existing = []
    for item in root_el:
        vals = {child.tag.rsplit("}", 1)[-1]: (child.text or "").strip() for child in item}
        existing.append(vals)

    kept = []
    first_idx = None
    for row in existing:
        if row.get("loc", "").startswith(prefix):
            if first_idx is None:
                first_idx = len(kept)
            continue
        kept.append(row)

    new_entries = []
    for pg in pages_cfg["pages"]:
        loc = pages_cfg["site_origin"].rstrip("/") + pg["url"]
        prio = "0.9" if pg["id"] == "hub" else ("0.5" if pg.get("plain") else "0.8")
        freq = "monthly" if prio == "0.5" else "weekly"
        new_entries.append({"loc": loc, "lastmod": pg["updated"], "changefreq": freq, "priority": prio})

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


def update_integrations(root: Path, pages_cfg: dict, js_hash: str, js_full_sha: str) -> None:
    p = root / "config" / "integrations.json"
    orig_raw = p.read_text(encoding="utf-8-sig")
    cfg = json.loads(orig_raw)
    before_dump = json.dumps(cfg, indent=2, ensure_ascii=False)
    all_files = [pg["file"] for pg in pages_cfg["pages"]]
    content_files = [pg["file"] for pg in pages_cfg["pages"] if not pg.get("plain")]
    trust_files = [pg["file"] for pg in pages_cfg["pages"] if pg.get("plain")]
    prefix = "hardpack-rally/"

    for item in cfg["integrations"]:
        iid = item["id"]
        if iid == "script-1":
            if "**/*.html" not in item["include"]:
                item["include"] = preserve_order_replace(item["include"], prefix, all_files)
        elif iid == "script-2":
            if "**/*.html" not in item["include"]:
                item["include"] = preserve_order_replace(item["include"], prefix, all_files)
        elif iid == "script-3":
            if "**/*.html" not in item["include"]:
                item["include"] = preserve_order_replace(item["include"], prefix, content_files)
            item["exclude"] = preserve_order_replace(item["exclude"], prefix, trust_files)

    ui_rule = {
        "id": "hardpack-rally-ui",
        "enabled": True,
        "include": all_files,
        "exclude": [],
        "authorization": "Authorized 2026-12-24 by user command '/yanjiu Hardpack Rally 目标老站:mywintercar.com(mywintercar.com/hardpack-rally/)' (GAME_HUB); local UI script with verified 64-hex file_sha256.",
        "checks": [
            {
                "tag": "script",
                "location": "body",
                "count": 1,
                "attrs": {"src": f"/assets/hardpack-rally/hardpack-rally.js?v={js_hash}"},
                "boolean_attrs": ["defer"],
                "file_sha256": js_full_sha,
            }
        ],
    }

    existing_ui = [i for i, it in enumerate(cfg["integrations"]) if it["id"] == "hardpack-rally-ui"]
    if existing_ui:
        if set(cfg["integrations"][existing_ui[0]].get("include", [])) == set(all_files):
            ui_rule["include"] = list(cfg["integrations"][existing_ui[0]]["include"])
        cfg["integrations"][existing_ui[0]] = ui_rule
    else:
        cfg["integrations"].append(ui_rule)

    after_dump = json.dumps(cfg, indent=2, ensure_ascii=False)
    if after_dump != before_dump:
        write_preserve_eol(p, after_dump)


def verify_outputs(root: Path, pages_cfg: dict, game: dict, m: dict) -> None:
    """Section-level consistency checks (no Python assert; raise explicit RuntimeError)."""
    cars_html = (root / "hardpack-rally" / "cars-and-career" / "index.html").read_text(encoding="utf-8")
    if f"Filter All {m['car_count']} Hardpack Rally Cars" not in cars_html:
        raise RuntimeError("Cars page H2 car count mismatch")
    if f"<strong>{m['car_count']} cars</strong>" not in cars_html:
        raise RuntimeError("Cars page answer box car count mismatch")
    if f"{m['total_liveries']} total liveries" not in cars_html:
        raise RuntimeError("Cars page livery total mismatch")
    if f"({m['stages_to_unlock_all']} cleared stages" not in cars_html:
        raise RuntimeError("Cars page total unlock stages mismatch")
    if f"all {m['car_count']} Hardpack Rally cars ({m['total_liveries']} liveries" not in cars_html:
        raise RuntimeError("Cars page meta description derived counts mismatch")

    ctrl_html = (root / "hardpack-rally" / "controls-and-fixes" / "index.html").read_text(encoding="utf-8")
    if f"Interactive Symptom &amp; Hardware Fix Finder ({m['fix_count']} Fixes)" not in ctrl_html:
        raise RuntimeError("Controls page H2 fix count mismatch")
    if f"Showing {m['fix_count']} of {m['fix_count']} verified fixes" not in ctrl_html:
        raise RuntimeError("Controls page status counter mismatch")
    if f"({m['fix_count']} verified issues" not in ctrl_html:
        raise RuntimeError("Controls page meta description fix count mismatch")

    hub_html = (root / "hardpack-rally" / "index.html").read_text(encoding="utf-8")
    if 'id="faq"' not in hub_html or "FAQPage" not in hub_html:
        raise RuntimeError("Hub page missing visible #faq or FAQPage JSON-LD")
    if f"Compare All {m['car_count']} Cars" not in hub_html:
        raise RuntimeError("Hub CTA car count mismatch")

    for pg in pages_cfg["pages"]:
        fp = root / pg["file"]
        raw = fp.read_bytes()
        if b"\r\n" in raw:
            raise RuntimeError(f"CRLF leaked into generated HTML: {fp}")
        if pg.get("plain") and "adsbygoogle.js" in raw.decode("utf-8"):
            raise RuntimeError(f"AdSense leaked into trust page: {fp}")


def build_all(root: Path, pages_cfg: dict, game: dict, *, sync_shared: bool = True) -> dict:
    m = compute_metrics(game)
    asset_hashes = {
        "layout": lf_hash(root, "/assets/guide-article-layout.css"),
        "theme": lf_hash(root, "/assets/hardpack-rally/theme.css"),
        "hub": lf_hash(root, "/assets/hardpack-rally/hub.css"),
        "js": lf_hash(root, "/assets/hardpack-rally/hardpack-rally.js"),
    }
    js_full_sha = raw_sha256(root, "/assets/hardpack-rally/hardpack-rally.js")

    builders = {
        "hub": build_hub,
        "cars": build_cars,
        "controls": build_controls,
        "platforms": build_platforms,
        "multiplayer": build_multiplayer,
        "studio": build_studio,
        "about": build_about,
        "contact": build_contact,
    }

    for pg in pages_cfg["pages"]:
        fn = builders[pg["id"]]
        html_out = fn(root, pg, pages_cfg, game, m, asset_hashes)
        write_lf(root / pg["file"], html_out)

    if sync_shared:
        update_privacy_html(root)
        update_home_more_games(root, m, game)
        update_generate_sitemap_script(root)
        update_sitemap(root, pages_cfg)
        update_integrations(root, pages_cfg, asset_hashes["js"], js_full_sha)

    verify_outputs(root, pages_cfg, game, m)
    return m


def run_self_test() -> None:
    pages_cfg = json.loads(DATA_PAGES.read_text(encoding="utf-8"))
    game = json.loads(DATA_GAME.read_text(encoding="utf-8"))

    # Full 4-axis mutation test: drop 1 car, 1 fix, 1 platform, and 1 multiplayer mode in memory
    mut_game = copy.deepcopy(game)
    removed_car = mut_game["cars"].pop()
    mut_game["fixes"].pop()
    mut_game["platforms"].pop()
    mut_game["multiplayer_modes"].pop()
    mut_m = compute_metrics(mut_game)
    if mut_m["car_count"] != 3 or mut_m["total_liveries"] != 72 or mut_m["stages_to_unlock_all"] != 24:
        raise RuntimeError(f"Mutation metrics mismatch for cars: {mut_m}")
    if mut_m["fix_count"] != len(game["fixes"]) - 1:
        raise RuntimeError(f"Mutation metrics mismatch for fixes: {mut_m}")
    if mut_m["platform_count"] != len(game["platforms"]) - 1 or mut_m["mp_mode_count"] != len(game["multiplayer_modes"]) - 1:
        raise RuntimeError(f"Mutation metrics mismatch for platforms/multiplayer: {mut_m}")

    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        for rel in (
            "assets/guide-article-layout.css",
            "assets/hardpack-rally",
        ):
            src = ROOT / rel
            dst = tmp / rel
            if src.is_dir():
                for fp in src.rglob("*"):
                    if fp.is_file():
                        out = tmp / fp.relative_to(ROOT)
                        out.parent.mkdir(parents=True, exist_ok=True)
                        out.write_bytes(fp.read_bytes())
            else:
                dst.parent.mkdir(parents=True, exist_ok=True)
                dst.write_bytes(src.read_bytes())

        build_all(tmp, pages_cfg, mut_game, sync_shared=False)

        hub_html = (tmp / "hardpack-rally" / "index.html").read_text(encoding="utf-8")
        if "All 3 Cars &amp; Career Unlocks" not in hub_html or "All 3 Career Cars &amp; One-Finish Unlock Guide" not in hub_html:
            raise RuntimeError("Mutation test failed: Hub task cards or Latest Updates did not update to 3 cars")
        if "How do you unlock all 3 cars in Hardpack Rally?" not in hub_html or removed_car["name"] in hub_html:
            raise RuntimeError("Mutation test failed: Hub FAQ / FAQPage leaked removed car or stale count")
        if "All 4 Cars" in hub_html or "All 4 Career Cars" in hub_html:
            raise RuntimeError("Mutation test failed: stale 'All 4' text remained on Hub page")

        cars_html = (tmp / "hardpack-rally" / "cars-and-career" / "index.html").read_text(encoding="utf-8")
        if "Filter All 3 Hardpack Rally Cars" not in cars_html or "72 total liveries" not in cars_html or "(24 cleared stages" not in cars_html:
            raise RuntimeError("Mutation test failed: Cars page did not reflect 3 cars / 72 liveries / 24 stages")
        if "Can you drive all 3 cars" not in cars_html or removed_car["name"] in cars_html:
            raise RuntimeError("Mutation test failed: Cars FAQ / FAQPage leaked removed car or stale count")

        ctrl_html = (tmp / "hardpack-rally" / "controls-and-fixes" / "index.html").read_text(encoding="utf-8")
        if f"({mut_m['fix_count']} Fixes)" not in ctrl_html or "All 3 Cars &amp; Career Unlocks" not in ctrl_html:
            raise RuntimeError("Mutation test failed: Controls page fix count or related car card drifted")

        plat_html = (tmp / "hardpack-rally" / "platforms-and-demo" / "index.html").read_text(encoding="utf-8")
        if f"({mut_m['platform_count']} Platforms)" not in plat_html:
            raise RuntimeError("Mutation test failed: Platforms page did not reflect reduced platform count")

        mp_html = (tmp / "hardpack-rally" / "multiplayer-and-codriver" / "index.html").read_text(encoding="utf-8")
        if f"All {mut_m['mp_mode_count']} Multiplayer" not in mp_html:
            raise RuntimeError("Mutation test failed: Multiplayer page did not reflect reduced mode count")

        # Cross-page sweep across all 8 generated pages: zero stale 'all 4 cars' or removed car leaks
        for pg in pages_cfg["pages"]:
            txt = (tmp / pg["file"]).read_text(encoding="utf-8")
            if "all 4 cars" in txt.lower() or removed_car["name"] in txt:
                raise RuntimeError(f"Mutation test failed: stale car count or removed car leaked into {pg['file']}")

    print("build_hardpack_rally.py --self-test PASS (4-axis full 8-page & FAQPage mutation assertions verified)")


def main() -> int:
    parser = argparse.ArgumentParser(description="Build Hardpack Rally GAME_HUB pages and sync shared manifests.")
    parser.add_argument("--self-test", action="store_true", help="Run mutation self-tests without modifying repo files.")
    args = parser.parse_args()
    if args.self_test:
        run_self_test()
        return 0

    pages_cfg = json.loads(DATA_PAGES.read_text(encoding="utf-8"))
    game = json.loads(DATA_GAME.read_text(encoding="utf-8"))
    build_all(ROOT, pages_cfg, game, sync_shared=True)
    print(f"Built {len(pages_cfg['pages'])} Hardpack Rally pages + synced privacy, index More Games, sitemap, and integrations.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
