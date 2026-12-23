"""Deterministic static generator for the Xtreme City Drifting LIGHT_CONTENT page on mywintercar.com.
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
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA_FILE = ROOT / "data" / "xtreme-city-drifting-data.json"
SITE_ORIGIN = "https://mywintercar.com"
PAGE_REL = "xtreme-city-drifting/index.html"
PAGE_URL = "/xtreme-city-drifting/"
PAGE_CANONICAL = SITE_ORIGIN + PAGE_URL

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


def fmt_usd(amount: int) -> str:
    return f"${amount:,}"


def json_ld_tag(obj: dict) -> str:
    raw = json.dumps(obj, ensure_ascii=False, separators=(",", ":")).replace("<", "\\u003c")
    return f'<script type="application/ld+json">{raw}</script>'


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


def img_tag(src: str, alt: str, *, eager: bool = False) -> str:
    w, h = webp_size(src)
    loading = "eager" if eager else "lazy"
    return (
        f'<img src="{esc(src)}" alt="{esc(alt)}" width="{w}" height="{h}" '
        f'loading="{loading}" decoding="async">'
    )


def compute_metrics(data: dict) -> dict:
    g = data["game"]
    total_votes = g["upvotes"] + g["downvotes"]
    pack_size = g["black_market_pack_size"]
    pack_limit = g["black_market_pack_limit"]
    max_blueprints_per_reset = pack_size * pack_limit
    starter_packs_needed = g["starter_upgrade_blueprints"] // pack_size

    tiers = []
    for t in data["black_market_tiers"]:
        full_cycle_cost = t["price_per_pack"] * pack_limit
        fifty_bp_cost = t["price_per_pack"] * starter_packs_needed
        tiers.append({
            **t,
            "full_cycle_cost": full_cycle_cost,
            "fifty_bp_cost": fifty_bp_cost,
        })

    weeks = []
    total_login_cash = 0
    for wk in data["daily_rewards"]:
        wk_sum = sum(wk["days"])
        total_login_cash += wk_sum
        weeks.append({**wk, "week_total": wk_sum, "week_total_2x": wk_sum * 2})

    resolved_faq = []
    faq_vars = {
        "download_size_mb": g["download_size_mb"],
        "starter_upgrade_blueprints": g["starter_upgrade_blueprints"],
        "starter_car": g["starter_car"],
        "black_market_pack_size": g["black_market_pack_size"],
        "black_market_reset_hours": g["black_market_reset_hours"],
        "total_login_cash": fmt_usd(total_login_cash),
        "total_login_cash_2x": fmt_usd(total_login_cash * 2),
        "week_count": len(weeks),
        "ad_cash_bonus": fmt_usd(g["ad_cash_bonus"]),
    }
    for item in data["faq"]:
        resolved_faq.append({
            "q": item["q"].format(**faq_vars),
            "a": item["a"].format(**faq_vars),
        })

    return {
        "total_votes": total_votes,
        "platform_count": len(data["platforms"]),
        "control_count": len(data["controls"]),
        "tier_count": len(tiers),
        "tiers": tiers,
        "max_blueprints_per_reset": max_blueprints_per_reset,
        "week_count": len(weeks),
        "weeks": weeks,
        "free_car_count": len(weeks),
        "total_login_cash": total_login_cash,
        "total_login_cash_2x": total_login_cash * 2,
        "settings_count": len(data["settings"]),
        "faq_count": len(resolved_faq),
        "faq": resolved_faq,
    }


def render_page(data: dict, m: dict, css_hash: str) -> str:
    g = data["game"]
    title = "Xtreme City Drifting Guide: Play, Controls & Garage"
    description = (
        f"Play Xtreme City Drifting free on CrazyGames (no download). "
        f"Full {m['control_count']}-key controls, blueprint upgrades, {m['tier_count']}-tier Black Market prices, "
        f"and {fmt_usd(m['total_login_cash'])} login rewards."
    )
    hero_img = "/assets/xtreme-city-drifting/frames/garage-gt96.webp"
    og_image = SITE_ORIGIN + hero_img

    graph = {
        "@context": "https://schema.org",
        "@graph": [
            {
                "@type": "WebPage",
                "@id": PAGE_CANONICAL + "#webpage",
                "url": PAGE_CANONICAL,
                "name": title,
                "description": description,
                "breadcrumb": {"@id": PAGE_CANONICAL + "#breadcrumb"},
            },
            {
                "@type": "Article",
                "@id": PAGE_CANONICAL + "#article",
                "headline": "Xtreme City Drifting Guide",
                "dateModified": g["updated"],
                "image": og_image,
                "author": {"@type": "Organization", "name": "My Winter Car Wiki"},
                "publisher": {"@type": "Organization", "name": "My Winter Car Wiki"},
                "mainEntityOfPage": {"@id": PAGE_CANONICAL + "#webpage"},
            },
            {
                "@type": "BreadcrumbList",
                "@id": PAGE_CANONICAL + "#breadcrumb",
                "itemListElement": [
                    {"@type": "ListItem", "position": 1, "name": "Home", "item": SITE_ORIGIN + "/"},
                    {"@type": "ListItem", "position": 2, "name": "More Games", "item": SITE_ORIGIN + "/#more-games"},
                    {"@type": "ListItem", "position": 3, "name": "Xtreme City Drifting", "item": PAGE_CANONICAL},
                ],
            },
            {
                "@type": "FAQPage",
                "@id": PAGE_CANONICAL + "#faq",
                "mainEntity": [
                    {
                        "@type": "Question",
                        "name": item["q"],
                        "acceptedAnswer": {"@type": "Answer", "text": item["a"]},
                    }
                    for item in m["faq"]
                ],
            },
        ],
    }

    platform_rows = "\n".join(
        f"<tr><td><strong>{esc(r['platform'])}</strong></td>"
        f"<td>{esc(r['availability'])}</td>"
        f"<td>{esc(r['download_needed'])}</td>"
        f"<td>{esc(r['controls_and_saves'])}</td></tr>"
        for r in data["platforms"]
    )

    control_rows = "\n".join(
        f"<tr><td><kbd>{esc(c['key'])}</kbd></td>"
        f"<td><strong>{esc(c['action'])}</strong></td>"
        f"<td>{esc(c['notes'])}</td></tr>"
        for c in data["controls"]
    )

    tier_rows = "\n".join(
        f"<tr><td><span class=\"tier-pill {esc(t['badge_class'])}\">{esc(t['tier'])}</span></td>"
        f"<td class=\"num\">{fmt_usd(t['price_per_pack'])}</td>"
        f"<td class=\"num\">{fmt_usd(t['full_cycle_cost'])}</td>"
        f"<td class=\"num\">{fmt_usd(t['fifty_bp_cost'])}</td>"
        f"<td>{esc(t['sample_cars'])}</td></tr>"
        for t in m["tiers"]
    )

    reward_rows = "\n".join(
        f"<tr><td><strong>Week {wk['week']}</strong></td>"
        f"<td class=\"num\">{fmt_usd(wk['days'][0])}</td>"
        f"<td class=\"num\">{fmt_usd(wk['days'][1])}</td>"
        f"<td class=\"num\">{fmt_usd(wk['days'][2])}</td>"
        f"<td class=\"num\">{fmt_usd(wk['days'][3])}</td>"
        f"<td class=\"num\">{fmt_usd(wk['days'][4])}</td>"
        f"<td class=\"num\">{fmt_usd(wk['days'][5])}</td>"
        f"<td class=\"num\">{fmt_usd(wk['week_total'])}</td>"
        f"<td><strong>{esc(wk['day7_car'])}</strong> ({esc(wk['day7_tier'])})</td></tr>"
        for wk in m["weeks"]
    )

    settings_rows = "\n".join(
        f"<tr><td><strong>{esc(s['option'])}</strong></td>"
        f"<td><code>{esc(s['default_value'])}</code></td>"
        f"<td>{esc(s['advice'])}</td></tr>"
        for s in data["settings"]
    )

    faq_cards = "\n".join(
        f'<div class="xcd-faq-item"><h3>{esc(item["q"])}</h3><p>{esc(item["a"])}</p></div>'
        for item in m["faq"]
    )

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
    <title>{esc(title)}</title>
    <meta name="description" content="{esc(description)}">
    <meta name="robots" content="index, follow">
    <link rel="canonical" href="{esc(PAGE_CANONICAL)}">
    <meta property="og:type" content="article">
    <meta property="og:title" content="{esc(title)}">
    <meta property="og:description" content="{esc(description)}">
    <meta property="og:url" content="{esc(PAGE_CANONICAL)}">
    <meta property="og:image" content="{esc(og_image)}">
    <meta property="og:site_name" content="My Winter Car Wiki">
    <meta name="twitter:card" content="summary_large_image">
    <meta name="twitter:title" content="{esc(title)}">
    <meta name="twitter:description" content="{esc(description)}">
    <meta name="twitter:image" content="{esc(og_image)}">
    <link rel="stylesheet" href="/assets/xtreme-city-drifting/page.css?v={esc(css_hash)}">
    <script async src="https://www.googletagmanager.com/gtag/js?id=G-G0QRC4NKKP"></script>
    <script>
      {GA_INLINE_SCRIPT}
    </script>
    <script async src="https://pagead2.googlesyndication.com/pagead/js/adsbygoogle.js?client=ca-pub-8830315294299920" crossorigin="anonymous"></script>
    {json_ld_tag(graph)}
</head>
<body class="xcd-page" data-format="play">
    <a class="skip-link" href="#main-content">Skip to main content</a>
    <header class="xcd-header">
        <div class="xcd-header-inner">
            <a class="xcd-brand" href="/"><span class="xcd-brand-mark" aria-hidden="true"></span>My Winter Car Wiki</a>
            <nav class="xcd-nav-desktop" aria-label="Xtreme City Drifting sections">
                <a href="#play-and-platforms">Play &amp; Platforms</a>
                <a href="#controls">Controls</a>
                <a href="#core-loop">Core Loop</a>
                <a href="#garage-and-cars">Garage &amp; Cars</a>
                <a href="#rewards-and-market">Rewards &amp; Market</a>
                <a href="#faq">FAQ</a>
                <a class="xcd-nav-more" href="/#more-games">More Games</a>
            </nav>
            <details class="xcd-nav-mobile">
                <summary>Menu</summary>
                <nav class="xcd-nav-drawer" aria-label="Xtreme City Drifting mobile sections">
                    <a href="#play-and-platforms">Play &amp; Platforms</a>
                    <a href="#controls">Controls ({m['control_count']} Keys)</a>
                    <a href="#core-loop">Core Loop &amp; Police</a>
                    <a href="#garage-and-cars">Garage &amp; Upgrades</a>
                    <a href="#rewards-and-market">Black Market &amp; Rewards</a>
                    <a href="#settings">Settings &amp; Fixes</a>
                    <a href="#faq">FAQ</a>
                    <a href="/#more-games">More Games</a>
                </nav>
            </details>
        </div>
    </header>

    <div class="xcd-crumb">
        <a href="/">Home</a> &rsaquo; <a href="/#more-games">More Games</a> &rsaquo; <span>Xtreme City Drifting</span>
    </div>

    <main id="main-content">
        <section class="xcd-hero">
            <div class="xcd-hero-grid">
                <div>
                    <div class="xcd-badge-row">
                        <span class="xcd-badge xcd-badge-accent">CrazyGames Originals</span>
                        <span class="xcd-badge">{esc(g['build_version'])}</span>
                        <span class="xcd-badge">Unofficial Guide</span>
                    </div>
                    <h1>Xtreme City Drifting Guide</h1>
                    <p class="xcd-meta">My Winter Car Wiki &middot; Updated {esc(g['updated_display'])} &middot; Build {esc(g['build_version'])} (Updated {esc(g['build_updated'])})</p>
                    <div class="xcd-answer">
                        <h2 class="xcd-answer-title">Quick Answer: Play &amp; Download Status</h2>
                        <p><strong>Play Xtreme City Drifting free in your browser on CrazyGames&mdash;no download or installer is required.</strong> Built by {esc(g['developer'])} on Unity 6 WebGL ({g['download_size_mb']} MB load), the {esc(g['build_updated'])} update centers on open-street night drifting, stealing cars, banking unbanked cash back at the garage before cops arrest you, and upgrading rides with Black Market blueprints and {m['week_count']} weeks of daily login rewards.</p>
                    </div>
                    <div class="xcd-cta-row">
                        <a class="xcd-btn-primary" href="{esc(g['official_url'])}" target="_blank" rel="noopener noreferrer">Play Xtreme City Drifting on CrazyGames</a>
                        <a class="xcd-btn-secondary" href="#controls">Jump to {m['control_count']}-Key Controls</a>
                    </div>
                    <div class="xcd-facts-strip">
                        <div class="xcd-fact-box">
                            <span class="xcd-fact-label">CrazyGames Rating</span>
                            <span class="xcd-fact-val">{g['rating_score']}/10 ({m['total_votes']:,} votes)</span>
                        </div>
                        <div class="xcd-fact-box">
                            <span class="xcd-fact-label">Browser Load</span>
                            <span class="xcd-fact-val">{g['download_size_mb']} MB · Free</span>
                        </div>
                        <div class="xcd-fact-box">
                            <span class="xcd-fact-label">28-Day Login Cash</span>
                            <span class="xcd-fact-val">{fmt_usd(m['total_login_cash'])} + {m['free_car_count']} Cars</span>
                        </div>
                    </div>
                </div>
                <div class="xcd-hero-media">
                    {img_tag(hero_img, "Xtreme City Drifting underground garage showing the starter GT-96 coupe, sidebar navigation, Open Container icon, and Drive button", eager=True)}
                </div>
            </div>
        </section>

        <div class="xcd-main">
            <nav class="xcd-jump" aria-label="Quick section jump">
                <div class="xcd-jump-title">On This Page</div>
                <div class="xcd-jump-grid">
                    <a href="#play-and-platforms">Play &amp; Download Check</a>
                    <a href="#controls">Full {m['control_count']}-Key Controls</a>
                    <a href="#core-loop">Drift, Police &amp; Minimap</a>
                    <a href="#garage-and-cars">Garage &amp; Blueprints</a>
                    <a href="#rewards-and-market">Black Market &amp; 28-Day Cash</a>
                    <a href="#settings">Settings &amp; Lag Fixes</a>
                </div>
            </nav>

            <section id="play-and-platforms" class="xcd-section">
                <h2>Play Entry, Download Status &amp; Platform Availability</h2>
                <p><strong>Xtreme City Drifting is exclusive to CrazyGames Originals and blocks third-party iframe embeds.</strong> Launch it directly on the official CrazyGames page above rather than mirror pages. Because the game streams a {g['download_size_mb']} MB Unity 6 WebGL package inside your browser, there is no standalone PC executable, Steam listing, or official mobile app store package.</p>
                <div class="table-wrap">
                    <table>
                        <thead>
                            <tr>
                                <th>Platform</th>
                                <th>Availability</th>
                                <th>Download / Install</th>
                                <th>Controls &amp; Save Notes</th>
                            </tr>
                        </thead>
                        <tbody>
                            {platform_rows}
                        </tbody>
                    </table>
                </div>
                <div class="xcd-callout xcd-callout-warn">
                    <p><strong>Lookalike App Warning:</strong> Titles such as <em>Extreme City Drifting Car Game</em> or <em>Extreme Drift City Driver</em> on Google Play and the Microsoft Store are separate games from unrelated developers. For the real {esc(g['developer'])} build with the {esc(g['starter_car'])} starter garage, Black Market blueprints, and cloud saves, use CrazyGames in a desktop or mobile browser.</p>
                </div>
            </section>

            <section id="controls" class="xcd-section">
                <h2>Full {m['control_count']}-Key Controls (Including Hidden R, X &amp; T Shortcuts)</h2>
                <p>The store page only lists seven core keys, leaving out two critical in-session controls: <kbd>X</kbd> toggles the on-screen keybind panel while driving, and <kbd>T</kbd> removes your active police wanted level when the fine readout appears in the top-right corner.</p>
                <div class="table-wrap">
                    <table>
                        <thead>
                            <tr>
                                <th>Key</th>
                                <th>Action</th>
                                <th>In-Game Behavior &amp; Tips</th>
                            </tr>
                        </thead>
                        <tbody>
                            {control_rows}
                        </tbody>
                    </table>
                </div>
            </section>

            <section id="core-loop" class="xcd-section">
                <h2>First 10 Minutes: Open-City Drift Loop, Minimap &amp; Escaping Police</h2>
                <p>Unlike level-based arcade racers, Xtreme City Drifting drops you straight into an open rain-slicked night city with one risk-reward objective shown in the top-left corner: <strong>earn money by drifting, steal cars, and return to the garage before the cops catch you</strong>.</p>
                <ol>
                    <li><strong>Claim Day 1 cash before driving:</strong> Collect the {fmt_usd(m['weeks'][0]['days'][0])} Day 1 login bonus (or use Claim x2) before hitting Drive so you start with upgrade flexibility.</li>
                    <li><strong>Learn the three minimap icons immediately:</strong> The <strong>garage icon</strong> banks your unbanked street cash safely, the <strong>wrench icon</strong> repairs damage for free without watching an ad, and the <strong>stacked cars icon</strong> marks street car-theft targets.</li>
                    <li><strong>Tap Space instead of holding it:</strong> Initiate drifts with a quick tap of <kbd>Space</kbd> plus <kbd>A</kbd>/<kbd>D</kbd>, then release the handbrake and feather <kbd>W</kbd> to climb your top-center multiplier without scrubbing speed into a curb.</li>
                    <li><strong>Save Shift (N2O) for escapes, not tight turns:</strong> Keep your bottom-right N2O gauge half full whenever police sirens start so you can break line-of-sight on straight avenues.</li>
                    <li><strong>Bank early when fines climb:</strong> Wanted heat rises in flame levels and escalates your Total Fine from $5,000 up to $100,000+. Head back to the garage marker after a strong combo—or press <kbd>T</kbd> to clear wanted heat—before getting pinned by the arrest timer.</li>
                </ol>
                <figure class="xcd-shot">
                    {img_tag("/assets/xtreme-city-drifting/frames/city-night-street-hud.webp", "Xtreme City Drifting night street HUD showing the drift-and-return objective, x1 multiplier, minimap garage marker, N2O meter, and speedometer")}
                    <figcaption>Live night-city HUD: unbanked cash and objective sit top-left, multiplier and wanted flame sit top-center, the garage return icon sits on the bottom-left minimap, and N2O plus RPM sit bottom-right.</figcaption>
                </figure>
            </section>

            <section id="garage-and-cars" class="xcd-section">
                <h2>Garage Progression, Car Shop &amp; Blueprint Upgrades</h2>
                <p>Your starting vehicle is the rear-wheel-drive <strong>{esc(g['starter_car'])}</strong> ({esc(m['tiers'][0]['tier'])} tier). In the {esc(g['build_version'])} garage, car progression splits into two tracks: buying higher-tier vehicles with cash in <strong>Buy Car</strong> and upgrading owned vehicles with car-specific <strong>Blueprints</strong> inside <strong>Garage</strong>.</p>
                <div class="xcd-card-grid">
                    <div class="xcd-card">
                        <h3>Test Drive Before Buying</h3>
                        <p>Every locked vehicle in the <strong>Buy Car</strong> strip—from $50,000 Stock coupes like the <strong>811 Classic</strong> and <strong>XR-7</strong> up to $5,000,000 Extreme exotics like the <strong>F588</strong>—includes a <strong>Test Drive</strong> button right above Purchase so you can feel its slide angle first.</p>
                    </div>
                    <div class="xcd-card">
                        <h3>Blueprint Upgrade Gate</h3>
                        <p>Owned cars display a blueprint counter above the <strong>Upgrade</strong> button (for example, the starter {esc(g['starter_car'])} requires <strong>{g['starter_upgrade_blueprints']} blueprints</strong> for its upgrade threshold). Earn blueprints from the Black Market or rewarded Containers.</p>
                    </div>
                    <div class="xcd-card">
                        <h3>Open Container &amp; Cash Boost</h3>
                        <p>The chained <strong>Open Container</strong> icon on the right side of the garage awards a random amount of blueprints for a random car after watching a rewarded ad, while the top-right button offers an optional <strong>+{fmt_usd(g['ad_cash_bonus'])}</strong> cash boost.</p>
                    </div>
                </div>
                <figure class="xcd-shot">
                    {img_tag("/assets/xtreme-city-drifting/frames/buy-car-shop-xr7.webp", "Buy Car catalog in Xtreme City Drifting displaying the XR-7 at $50,000 with Stock and Street badges, Test Drive, and Purchase buttons")}
                    <figcaption>Buy Car catalog showing tier badges along the bottom strip (Stock, Street, and higher classes) plus the Test Drive button directly above Purchase.</figcaption>
                </figure>
            </section>

            <section id="rewards-and-market" class="xcd-section">
                <h2>Black Market Blueprint Prices &amp; 28-Day Login Rewards</h2>
                <p>The <strong>Black Market</strong> refreshes every <strong>{g['black_market_reset_hours']} hours</strong> (or immediately via Reset Now) and stocks one vehicle per rarity tier across all <strong>{m['tier_count']} tiers</strong>. Each slot sells <strong>{g['black_market_pack_size']}x blueprints</strong> per purchase up to a <strong>{g['black_market_pack_limit']}/{g['black_market_pack_limit']}</strong> stock limit ({m['max_blueprints_per_reset']} blueprints maximum per rotation).</p>
                <div class="table-wrap">
                    <table>
                        <thead>
                            <tr>
                                <th>Car Tier</th>
                                <th class="num">Price per {g['black_market_pack_size']}x Pack</th>
                                <th class="num">Full {g['black_market_pack_limit']}/{g['black_market_pack_limit']} Buyout ({m['max_blueprints_per_reset']} BP)</th>
                                <th class="num">{g['starter_upgrade_blueprints']} BP Cost (10 Packs)</th>
                                <th>Confirmed Tier Examples</th>
                            </tr>
                        </thead>
                        <tbody>
                            {tier_rows}
                        </tbody>
                    </table>
                </div>
                <figure class="xcd-shot">
                    {img_tag("/assets/xtreme-city-drifting/frames/black-market-blueprints.webp", "Black Market blueprint shop listing 5x blueprint packs from Stock at $10,000 up to Legendary at $125,000 with a 4-hour reset timer")}
                    <figcaption>Black Market inventory covering Stock through Legendary tiers, 5/5 per-rotation stock limits, and the 4-hour reset timer in the top-right corner.</figcaption>
                </figure>

                <h3>All {m['week_count']} Weeks of Daily Login Rewards ({fmt_usd(m['total_login_cash'])} Base Cash + {m['free_car_count']} Free Cars)</h3>
                <p>Logging in daily scales cash payouts by 1x, 2x, 3x, and 4x across Weeks 1 through 4—totaling <strong>{fmt_usd(m['total_login_cash'])}</strong> in base cash (or up to <strong>{fmt_usd(m['total_login_cash_2x'])}</strong> with the Claim x2 button) plus <strong>{m['free_car_count']} free cars</strong> climbing straight from Street to Extreme tier. Prioritize saving street cash for upgrades and higher tiers instead of buying early Street or Sport cars you will unlock free on Day 7.</p>
                <div class="table-wrap">
                    <table>
                        <thead>
                            <tr>
                                <th>Week</th>
                                <th class="num">Day 1</th>
                                <th class="num">Day 2</th>
                                <th class="num">Day 3</th>
                                <th class="num">Day 4</th>
                                <th class="num">Day 5</th>
                                <th class="num">Day 6</th>
                                <th class="num">Week Cash</th>
                                <th>Day 7 Free Car</th>
                            </tr>
                        </thead>
                        <tbody>
                            {reward_rows}
                        </tbody>
                    </table>
                </div>
                <figure class="xcd-shot">
                    {img_tag("/assets/xtreme-city-drifting/frames/daily-login-rewards.webp", "Daily login reward popup in Xtreme City Drifting showing Week 1 cash payouts from $10,000 to $100,000 and the Day 7 Monster RTR unlock")}
                    <figcaption>Four-week daily reward track: claim each day's cash (or double it with Claim x2) to unlock Monster RTR, Stingray C7, S-Line GTR, and Hurricane GT on Day 7 of each week.</figcaption>
                </figure>
            </section>

            <section id="settings" class="xcd-section">
                <h2>Settings Menu &amp; Browser Performance Fixes</h2>
                <p>Because Xtreme City Drifting renders wet-asphalt reflections in Unity 6 WebGL, low-end laptops and school Chromebooks can stutter if browser hardware acceleration is off or the resolution slider is pushed too high. Open the gear icon at the bottom-left of the garage to tune all <strong>{m['settings_count']} settings</strong>:</p>
                <div class="table-wrap">
                    <table>
                        <thead>
                            <tr>
                                <th>Setting</th>
                                <th>Default</th>
                                <th>Recommended Adjustment</th>
                            </tr>
                        </thead>
                        <tbody>
                            {settings_rows}
                        </tbody>
                    </table>
                </div>
                <div class="xcd-callout">
                    <p><strong>Stuck Loading or Black Screen Fix:</strong> Enable <strong>Use graphics acceleration when available</strong> in Chrome or Edge settings, keep only one heavy WebGL tab open, and wait for the {g['download_size_mb']} MB initial package to finish downloading before switching tabs.</p>
                </div>
                <figure class="xcd-shot">
                    {img_tag("/assets/xtreme-city-drifting/frames/settings-performance.webp", "Xtreme City Drifting Settings screen displaying Language, Graphics Performance, Resolution 50, KM/H Speed Units, Mouse Sensitivity, audio sliders, and Kraken Ink Studio credits")}
                    <figcaption>In-game Settings menu showing the default Performance graphics preset, Resolution slider at 50, KM/H speed units, and developer credits ({esc(g['developer'])}, music by {esc(g['music_by'])}).</figcaption>
                </figure>
            </section>

            <section id="faq" class="xcd-section">
                <h2>Frequently Asked Questions</h2>
                <div class="xcd-faq-list">
                    {faq_cards}
                </div>
            </section>

            <section class="xcd-section">
                <h2>More Driving &amp; Drifting Guides on This Site</h2>
                <div class="xcd-card-grid">
                    <a class="xcd-related-card" href="/drift-boss/">
                        <h3>Drift Boss Guide Hub</h3>
                        <p>Compare grip stats for all 8 classic cars, use the booster break-even calculator, and learn all 10 track patterns.</p>
                        <span class="xcd-related-link">Open Drift Boss Hub &rarr;</span>
                    </a>
                    <a class="xcd-related-card" href="/#more-games">
                        <h3>More Games Directory</h3>
                        <p>Browse all driving and arcade game guides hosted alongside the main wiki on mywintercar.com.</p>
                        <span class="xcd-related-link">View More Games &rarr;</span>
                    </a>
                </div>
            </section>
        </div>
    </main>

    <footer class="xcd-footer">
        <div class="xcd-footer-inner">
            <p><strong>My Winter Car Wiki</strong> &middot; Unofficial fan guide for Xtreme City Drifting. Not affiliated with {esc(g['developer'])} or CrazyGames.</p>
            <div class="xcd-footer-links">
                <a href="/about">About</a>
                <a href="/contact">Contact</a>
                <a href="/privacy">Privacy</a>
                <a href="/#more-games">More Games</a>
            </div>
        </div>
    </footer>
</body>
</html>
"""


def update_home_more_games(data: dict, m: dict) -> None:
    p = ROOT / "index.html"
    txt = p.read_text(encoding="utf-8")
    img_src = "/assets/xtreme-city-drifting/frames/city-night-street-hud.webp"
    w, h = webp_size(img_src)
    g = data["game"]
    card_block = f"""                <!-- XCD_CARD_START -->
                <article style="background:var(--bg-card);border:1px solid var(--border-color);border-radius:10px;overflow:hidden;display:flex;flex-direction:column;">
                    <a href="/xtreme-city-drifting/" style="display:block;text-decoration:none;color:inherit;">
                        <img src="{img_src}" alt="Night city street HUD in Xtreme City Drifting showing the garage return marker and speedometer" width="{w}" height="{h}" loading="lazy" decoding="async" style="width:100%;height:auto;aspect-ratio:16/9;object-fit:cover;display:block;">
                        <div style="padding:1rem 1.15rem;">
                            <h3 style="font-size:1.2rem;color:var(--text-primary);margin:0 0 0.4rem;">Xtreme City Drifting Guide</h3>
                            <p style="font-size:0.9rem;color:var(--text-secondary);margin:0 0 0.75rem;">CrazyGames browser play check, full {m['control_count']}-key controls, {m['tier_count']}-tier Black Market blueprints, and {fmt_usd(m['total_login_cash'])} in 28-day login rewards.</p>
                            <span style="display:inline-block;font-weight:600;color:var(--accent-ice);font-size:0.9rem;">Open Xtreme City Drifting Guide &rarr;</span>
                        </div>
                    </a>
                </article>
                <!-- XCD_CARD_END -->"""

    card_pat = re.compile(r"                <!-- XCD_CARD_START -->.*?<!-- XCD_CARD_END -->", re.S)
    if card_pat.search(txt):
        new_txt, n = card_pat.subn(card_block, txt, count=1)
        if n != 1:
            raise RuntimeError("Failed to replace existing XCD_CARD block in index.html")
    else:
        anchor = "                </article>\n            </div>\n        </div>\n    </section>\n    <!-- MORE_GAMES_END -->"
        normalized = txt.replace("\r\n", "\n")
        if anchor not in normalized:
            raise RuntimeError("Could not find MORE_GAMES card insertion anchor in index.html")
        replacement = "                </article>\n" + card_block + "\n            </div>\n        </div>\n    </section>\n    <!-- MORE_GAMES_END -->"
        new_txt = normalized.replace(anchor, replacement, 1)
    write_preserve_eol(p, new_txt)


def update_sitemap(data: dict) -> None:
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

    updated = data["game"]["updated"]
    new_entry = {
        "loc": PAGE_CANONICAL,
        "lastmod": updated,
        "changefreq": "weekly",
        "priority": "0.8",
    }

    first_idx = None
    kept = []
    for item in existing:
        if item["loc"] == PAGE_CANONICAL:
            if first_idx is None:
                first_idx = len(kept)
            continue
        if item["loc"] == SITE_ORIGIN + "/" and item["lastmod"] < updated:
            item["lastmod"] = updated
        kept.append(item)

    if first_idx is None:
        kept.append(new_entry)
    else:
        kept[first_idx:first_idx] = [new_entry]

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


def update_integrations() -> None:
    p = ROOT / "config" / "integrations.json"
    cfg = json.loads(p.read_text(encoding="utf-8-sig"))
    prefix = "xtreme-city-drifting/"
    for item in cfg["integrations"]:
        if item["id"] in ("script-1", "script-2", "script-3"):
            item["include"] = preserve_order_replace(item["include"], prefix, [PAGE_REL])
    write_preserve_eol(p, json.dumps(cfg, indent=2, ensure_ascii=False))


def verify_rendered_html(html_text: str, data: dict, m: dict) -> None:
    """Section-level consistency checks without Python assert."""
    g = data["game"]
    if "\r\n" in html_text:
        raise RuntimeError("CRLF leaked into generated HTML")
    meta_match = re.search(r'<meta name="description" content="([^"]+)">', html_text)
    if not meta_match:
        raise RuntimeError("Missing meta description")
    meta_desc = html.unescape(meta_match.group(1))
    if f"{m['control_count']}-key controls" not in meta_desc or fmt_usd(m["total_login_cash"]) not in meta_desc:
        raise RuntimeError(f"Meta description out of sync with data: {meta_desc}")

    controls_sec = re.search(r'<section id="controls".*?</section>', html_text, re.S)
    if not controls_sec or f"Full {m['control_count']}-Key Controls" not in controls_sec.group(0):
        raise RuntimeError("Controls section heading count mismatch")

    rewards_sec = re.search(r'<section id="rewards-and-market".*?</section>', html_text, re.S)
    if not rewards_sec:
        raise RuntimeError("Missing rewards-and-market section")
    r_txt = rewards_sec.group(0)
    if fmt_usd(m["total_login_cash"]) not in r_txt or fmt_usd(m["total_login_cash_2x"]) not in r_txt:
        raise RuntimeError("Daily login reward totals missing from rewards section")
    for t in m["tiers"]:
        if fmt_usd(t["full_cycle_cost"]) not in r_txt or fmt_usd(t["fifty_bp_cost"]) not in r_txt:
            raise RuntimeError(f"Black Market derived cost missing for tier {t['tier']}")

    faq_sec = re.search(r'<section id="faq".*?</section>', html_text, re.S)
    if not faq_sec or len(re.findall(r'class="xcd-faq-item"', faq_sec.group(0))) != m["faq_count"]:
        raise RuntimeError("FAQ card count mismatch with data")
    if '"@type":"FAQPage"' not in html_text:
        raise RuntimeError("Missing FAQPage JSON-LD")
    if g["official_url"] not in html_text:
        raise RuntimeError("Missing official CrazyGames action link")


def run_self_test() -> None:
    data = json.loads(DATA_FILE.read_text(encoding="utf-8"))
    css_hash = lf_hash("/assets/xtreme-city-drifting/page.css")
    m = compute_metrics(data)
    rendered = render_page(data, m, css_hash)
    verify_rendered_html(rendered, data, m)

    # In-memory mutation test: drop 1 control, 1 tier, and 1 week and assert derived totals move together
    mut = copy.deepcopy(data)
    mut["controls"].pop()
    mut["black_market_tiers"].pop()
    mut["daily_rewards"].pop()
    m_mut = compute_metrics(mut)
    if m_mut["control_count"] != m["control_count"] - 1:
        raise RuntimeError("Mutation test failed: control count did not decrement")
    if m_mut["tier_count"] != m["tier_count"] - 1:
        raise RuntimeError("Mutation test failed: tier count did not decrement")
    if m_mut["total_login_cash"] != m["total_login_cash"] - 1000000:
        raise RuntimeError("Mutation test failed: 28-day login cash did not adjust by -$1,000,000")
    rendered_mut = render_page(mut, m_mut, css_hash)
    verify_rendered_html(rendered_mut, mut, m_mut)
    if fmt_usd(m["total_login_cash"]) in rendered_mut:
        raise RuntimeError("Mutation test failed: stale unmutated login total leaked into mutated HTML")
    print("build_xtreme_city_drifting.py --self-test PASS")


def main() -> int:
    parser = argparse.ArgumentParser(description="Build Xtreme City Drifting LIGHT_CONTENT guide page.")
    parser.add_argument("--self-test", action="store_true", help="Run in-memory mutation self-tests without modifying files.")
    args = parser.parse_args()

    if args.self_test:
        run_self_test()
        return 0

    data = json.loads(DATA_FILE.read_text(encoding="utf-8"))
    m = compute_metrics(data)
    css_hash = lf_hash("/assets/xtreme-city-drifting/page.css")
    html_out = render_page(data, m, css_hash)
    verify_rendered_html(html_out, data, m)

    write_lf(ROOT / PAGE_REL, html_out)
    update_home_more_games(data, m)
    update_sitemap(data)
    update_integrations()
    print(f"Built {PAGE_REL} + synced index More Games, sitemap, and integrations.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
