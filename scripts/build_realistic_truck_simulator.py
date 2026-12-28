"""Deterministic static generator for the Realistic Truck Simulator GAME_HUB on mywintercar.com.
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

DATA_PAGES = ROOT / "data" / "realistic-truck-simulator-pages.json"
DATA_GAME = ROOT / "data" / "realistic-truck-simulator-data.json"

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
    meta = game["meta"]
    passes = game["gamepasses"]
    for_sale_passes = [p for p in passes if p.get("for_sale")]
    off_sale_passes = [p for p in passes if not p.get("for_sale")]
    total_robux = sum(int(p["price_robux"]) for p in for_sale_passes)
    min_robux = min((int(p["price_robux"]) for p in for_sale_passes), default=0)
    max_robux = max((int(p["price_robux"]) for p in for_sale_passes), default=0)

    badges = game["badges"]
    welcome_awarded = max((int(b["awarded"]) for b in badges if b["slug"] == "welcome"), default=1)
    rarest_badge = min(badges, key=lambda b: int(b["awarded"])) if badges else None
    top_rig_badge = next((b for b in badges if b["slug"] == "top-rig"), None)

    up = int(meta["up_votes"])
    down = int(meta["down_votes"])
    like_ratio = (up * 100.0 / (up + down)) if (up + down) > 0 else 0.0

    active_codes = game["codes"]["active"]
    wrong_codes = game["codes"]["wrong_game_codes"]

    return {
        "pass_count": len(passes),
        "for_sale_pass_count": len(for_sale_passes),
        "off_sale_pass_count": len(off_sale_passes),
        "total_robux": total_robux,
        "total_robux_fmt": f"{total_robux:,}",
        "min_robux": min_robux,
        "max_robux": max_robux,
        "badge_count": len(badges),
        "welcome_awarded": welcome_awarded,
        "rarest_badge_name": rarest_badge["name"] if rarest_badge else "",
        "rarest_badge_awarded": int(rarest_badge["awarded"]) if rarest_badge else 0,
        "rarest_badge_icon": rarest_badge["icon"] if rarest_badge else "/assets/realistic-truck-simulator/badges/badge-top-rig.webp",
        "top_rig_awarded": int(top_rig_badge["awarded"]) if top_rig_badge else 0,
        "like_ratio_fmt": f"{like_ratio:.1f}%",
        "active_code_count": len(active_codes),
        "wrong_code_count": len(wrong_codes),
        "truck_count": len(game["confirmed_trucks"]),
        "visits_fmt": f"{int(meta['visits_snapshot']):,}",
        "playing_fmt": f"{int(meta['playing_snapshot']):,}",
        "group_members_fmt": f"{int(meta['group_members']):,}",
    }


def fmt_tpl(text: str, m: dict) -> str:
    return text.format(
        pass_count=m["pass_count"],
        for_sale_pass_count=m["for_sale_pass_count"],
        off_sale_pass_count=m["off_sale_pass_count"],
        total_robux=m["total_robux"],
        total_robux_fmt=m["total_robux_fmt"],
        badge_count=m["badge_count"],
        active_code_count=m["active_code_count"],
        wrong_code_count=m["wrong_code_count"],
        truck_count=m["truck_count"],
    )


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
            '        <article class="rts-faq-item">\n'
            f'          <h3>{esc(it["q"])}</h3>\n'
            f'          <p>{esc(it["a"])}</p>\n'
            "        </article>"
        )
    return (
        '      <section id="faq" class="rts-section">\n'
        f"        <h2>{esc(heading)}</h2>\n"
        '        <div class="rts-faq-list">\n'
        + "\n".join(blocks)
        + "\n        </div>\n"
        "      </section>"
    )


def badge_funnel_pct(awarded: int, baseline: int) -> str:
    if baseline <= 0:
        return "0.0%"
    pct = (awarded * 100.0) / baseline
    if pct >= 10:
        return f"{pct:.1f}%"
    if pct >= 0.1:
        return f"{pct:.2f}%"
    return f"{pct:.3f}%"


def tier_tag_class(tier: str) -> str:
    t = tier.lower()
    if "best" in t or "common" in t:
        return "rts-tag rts-tag-best"
    if "high" in t or "uncommon" in t:
        return "rts-tag rts-tag-high"
    if "role" in t or "rare" in t and "ultra" not in t:
        return "rts-tag rts-tag-role"
    if "ultra" in t or "off" in t:
        return "rts-tag rts-tag-warn"
    return "rts-tag rts-tag-muted"


def build_hub_faq(game: dict, m: dict) -> list[dict]:
    meta = game["meta"]
    codes = game["codes"]
    code_ans = (
        f"No. As of {codes['checked_date']}, Driving Mania has not published any active promo codes for Realistic Truck Simulator (Place ID {meta['place_id']}). Codes like RTSBACK and MondayUpdate belong to Eleven Games' separate Roblox Truck Simulator and do not redeem here."
        if m["active_code_count"] == 0
        else f"Yes. There are currently {m['active_code_count']} active codes verified on {codes['checked_date']}. Check our Codes page for the live copy table and redemption details."
    )
    return [
        {
            "q": "Are there any working Realistic Truck Simulator codes right now?",
            "a": code_ans,
        },
        {
            "q": "Why do RTSBACK, MondayUpdate, and Welcome not work in Realistic Truck Simulator?",
            "a": f"Those codes belong to an older Roblox game called Roblox Truck Simulator by Eleven Games. Driving Mania's Realistic Truck Simulator (Place ID {meta['place_id']}) is a separate experience created on {meta['created_date']} and uses its own code list.",
        },
        {
            "q": f"How much do all {m['for_sale_pass_count']} Realistic Truck Simulator game passes cost in total?",
            "a": f"All {m['for_sale_pass_count']} on-sale passes total {m['total_robux_fmt']} Robux, ranging from {m['min_robux']} R$ (Custom Horns) to {m['max_robux']} R$ (Police Access). The Starter Pack is currently listed off-sale in the public Roblox catalog.",
        },
        {
            "q": "Which Realistic Truck Simulator game pass gives the best progression value?",
            "a": "X2 Cash (99 R$) delivers the best return per Robux because it doubles every delivery payout permanently and stacks with the in-game 2x Cash boost. K200 Truck (349 R$) is the strongest follow-up for instant Heavy loads and +10% job pay.",
        },
        {
            "q": "Can you play as Police in Realistic Truck Simulator without Robux?",
            "a": "No. Joining the highway patrol to spawn a police car with flashing lights, pull trucks over, and use the driver taser requires the Police Access game pass (499 R$).",
        },
        {
            "q": "Does Realistic Truck Simulator support multiplayer convoys with friends?",
            "a": f"Yes. Public servers hold up to {meta['max_players']} players, and Driving Mania built the map around running group convoys with friends across long-distance routes.",
        },
        {
            "q": f"How many badges are in Realistic Truck Simulator and which is the rarest?",
            "a": f"There are {m['badge_count']} official badges in the game. As of {meta['snapshot_date']}, {m['rarest_badge_name']} is the rarest with only {m['rarest_badge_awarded']} total earners, followed closely by Top Rig (Vanguard V9) at {m['top_rig_awarded']} earners.",
        },
        {
            "q": "What platforms can play Realistic Truck Simulator by Driving Mania?",
            "a": f"It runs free inside the Roblox client on PC, Mac, iOS, Android, and supported Roblox consoles via Place ID {meta['place_id']}. There is no separate standalone Android APK or Steam build.",
        },
    ]


def build_codes_faq(game: dict, m: dict) -> list[dict]:
    meta = game["meta"]
    codes = game["codes"]
    return [
        {
            "q": "Does Realistic Truck Simulator by Driving Mania have any active codes today?",
            "a": (
                f"There are {m['active_code_count']} active codes listed as of {codes['checked_date']}. Driving Mania's official game description notes that future codes will be posted through their social networks and community announcements."
                if m["active_code_count"] == 0
                else f"Yes, {m['active_code_count']} active codes are live as of {codes['checked_date']} in the table above."
            ),
        },
        {
            "q": "Why did RTSBACK or ElevenGames say invalid code?",
            "a": f"RTSBACK, MondayUpdate, Welcome, and ElevenGames belong to a different Roblox experience named Roblox Truck Simulator by Eleven Games. Confirm your game page shows Driving Mania and Place ID {meta['place_id']}.",
        },
        {
            "q": "Where will Driving Mania post the first Realistic Truck Simulator codes?",
            "a": f"Official code drops will appear on the Roblox experience description (Place ID {meta['place_id']}) and through the Driving Mania Roblox community ({m['group_members_fmt']} members) and linked social channels.",
        },
        {
            "q": "How can you earn fast cash without waiting for codes?",
            "a": "Focus on clean 5-star deliveries and Perfect Park bonuses to unlock upgraded rigs early, then shift into oversize contracts as your driver level rises. Paid X2 Cash (99 R$) stacks with in-game 2x Cash boosts if you choose to spend.",
        },
    ]


def build_passes_faq(game: dict, m: dict) -> list[dict]:
    return [
        {
            "q": "Does the X2 Cash game pass stack with the 2x Cash boost?",
            "a": "Yes. The official X2 Cash (99 R$) pass description explicitly confirms that permanent double delivery cash stacks with the 2x Cash boost.",
        },
        {
            "q": "Is the K200 Truck pass worth 349 Robux compared to grinding the Vanguard V9?",
            "a": "Yes if you want to skip early cash grinding. The Kestrel K200 unlocks at any driver level with zero in-game cash cost, hauls Heavy loads immediately, and adds +10% payout to every delivery you complete on the way to the Vanguard V9.",
        },
        {
            "q": "What cargo does the Max Oversize game pass unlock?",
            "a": "Max Oversize (299 R$) unlocks Max Oversize contracts at any driver level, including whole houses, space rockets, cranes, and jets.",
        },
        {
            "q": "Why is the Starter Pack not purchasable on the Roblox game pass page?",
            "a": "Driving Mania created the Starter Pack ($5,000 cash, 24h X2 Cash, Corvane T460, and +5 driver levels) on December 17, 2026, but the Roblox Game Pass API currently marks it Off-Sale (not for sale on the web catalog).",
        },
    ]


def build_badges_faq(game: dict, m: dict) -> list[dict]:
    meta = game["meta"]
    return [
        {
            "q": "How do you unlock the Top Rig badge in Realistic Truck Simulator?",
            "a": f"Top Rig requires owning the Vanguard V9 flagship truck. As of {meta['snapshot_date']}, only {m['top_rig_awarded']} players have earned it, so pairing high-payout oversize contracts with clean 5-star deliveries is the fastest route.",
        },
        {
            "q": "How many map areas do you need for the Explorer badge?",
            "a": f"Explorer requires discovering all {meta['map_areas_count']} areas of the map. Accepting jobs toward unvisited regions and keeping fuel topped up helps finish the full circuit without backtracking.",
        },
        {
            "q": "Why does the Welcome badge mention HOOK - Haul & Deliver?",
            "a": "HOOK - Haul & Deliver is the original internal subtitle written in the Welcome! badge description when Driving Mania published all 12 badges on December 25, 2026. It is the exact same Realistic Truck Simulator experience.",
        },
        {
            "q": f"Can you unlock all {m['badge_count']} badges without buying Robux game passes?",
            "a": f"Yes. Every badge in the {m['badge_count']}-badge set tracks driving, parking, customization, delivery count, cash, map areas, or owning the Vanguard V9—none require Police Access or paid cosmetic passes.",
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
) -> str:
    origin = pages_cfg["site_origin"].rstrip("/")
    canonical = origin + page["url"]
    og_image = origin + page["og_image"]
    title = fmt_tpl(page["title"], m)
    desc = fmt_tpl(page["description"], m)
    nav_pages = [p for p in pages_cfg["pages"] if p.get("nav")]
    footer_pages = [p for p in pages_cfg["pages"] if p.get("footer")]
    include_ads = not page.get("plain", False)

    nav_links = []
    for np in nav_pages:
        cur = ' aria-current="page"' if np["id"] == page["id"] else ""
        nav_links.append(f'          <a href="{esc(np["url"])}"{cur}>{esc(np["nav_label"])}</a>')

    footer_guides = []
    for fp in footer_pages:
        footer_guides.append(f'            <a href="{esc(fp["url"])}">{esc(fp["nav_label"])}</a>')

    footer_updates = []
    for upd in pages_cfg["latest_updates"]:
        footer_updates.append(
            f'            <a href="{esc(upd["href"])}">{esc(fmt_tpl(upd["title"], m))} ({esc(upd["date"])})</a>'
        )

    footer_official = []
    for off in pages_cfg["footer"]["official"]:
        footer_official.append(
            f'            <a href="{esc(off["href"])}" target="_blank" rel="noopener noreferrer">{esc(off["label"])}</a>'
        )

    footer_info = []
    for inf in pages_cfg["footer"]["info"]:
        footer_info.append(f'          <a href="{esc(inf["href"])}">{esc(inf["label"])}</a>')

    ads_tag = ""
    if include_ads:
        ads_tag = (
            '\n  <script async src="https://pagead2.googlesyndication.com/pagead/js/adsbygoogle.js?client=ca-pub-8830315294299920" crossorigin="anonymous"></script>'
        )

    hub_css_tag = ""
    if is_hub:
        hub_css_tag = (
            f'\n  <link rel="stylesheet" href="/assets/realistic-truck-simulator/hub.css?v={asset_hashes["hub"]}">'
        )

    ld_blocks = "\n  ".join(json_script(ld) for ld in extra_ld)
    body_cls = "rts-theme rts-hub" if is_hub else "rts-theme rts-guide"
    brand_icon = img_tag(
        root,
        "/assets/realistic-truck-simulator/promo/rts-game-icon.webp",
        "",
        eager=True,
        cls="rts-brand-icon",
    )

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <title>{esc(title)}</title>
  <meta name="description" content="{esc(desc)}">
  <link rel="canonical" href="{esc(canonical)}">
  <meta property="og:type" content="{'website' if is_hub else 'article'}">
  <meta property="og:title" content="{esc(title)}">
  <meta property="og:description" content="{esc(desc)}">
  <meta property="og:url" content="{esc(canonical)}">
  <meta property="og:image" content="{esc(og_image)}">
  <meta name="twitter:card" content="summary_large_image">
  <link rel="icon" href="/favicon.ico" sizes="any">
  <link rel="icon" type="image/svg+xml" href="/favicon.svg">
  <link rel="apple-touch-icon" href="/apple-touch-icon.png">
  <link rel="stylesheet" href="/assets/guide-article-layout.css?v={asset_hashes['layout']}">
  <link rel="stylesheet" href="/assets/realistic-truck-simulator/theme.css?v={asset_hashes['theme']}">{hub_css_tag}
  <script async src="https://www.googletagmanager.com/gtag/js?id=G-G0QRC4NKKP"></script>
  <script>
      {GA_INLINE_SCRIPT}
    </script>{ads_tag}
  {ld_blocks}
</head>
<body class="{body_cls}" data-format="{esc(page['format'])}">
  <a class="rts-skip" href="#main-content">Skip to content</a>
  <header class="rts-header">
    <div class="rts-header-inner">
      <a class="rts-brand" href="{esc(pages_cfg['hub_url'])}">
        {brand_icon}
        <span class="rts-brand-text">
          <span class="rts-brand-name">Realistic Truck Simulator</span>
          <span class="rts-brand-sub">Roblox Guide &amp; Dispatch Hub</span>
        </span>
      </a>
      <button type="button" class="rts-nav-toggle" data-rts-nav-toggle aria-expanded="false" aria-controls="rts-nav">Menu</button>
      <nav id="rts-nav" class="rts-nav" aria-label="Realistic Truck Simulator Navigation">
{chr(10).join(nav_links)}
      </nav>
    </div>
  </header>
{body_html}
  <footer class="site-footer rts-footer" data-reg="realistic-truck-simulator">
    <div class="rts-footer-inner">
      <div class="footer-grid">
        <div class="footer-brand">
          <strong>Realistic Truck Simulator Guide</strong>
          <p>{esc(pages_cfg['footer']['tagline'])}</p>
          <p>{esc(pages_cfg['footer']['disclaimer'])}</p>
          <span class="footer-version">{esc(pages_cfg['footer']['version'])}</span>
        </div>
        <div class="footer-col">
          <h2>Core Guides</h2>
{chr(10).join(footer_guides)}
        </div>
        <div class="footer-col">
          <h2>Latest Updates</h2>
{chr(10).join(footer_updates)}
        </div>
        <div class="footer-col">
          <h2>Official Links</h2>
{chr(10).join(footer_official)}
        </div>
      </div>
      <div class="footer-info">
        <span>Hosted on mywintercar.com · Independent Roblox vehicle sim hub</span>
        <div class="footer-info-links">
{chr(10).join(footer_info)}
        </div>
      </div>
    </div>
  </footer>
  <script defer src="/assets/realistic-truck-simulator/rts.js?v={asset_hashes['js']}"></script>
</body>
</html>
"""


def render_related(pages_cfg: dict, page: dict, m: dict) -> str:
    by_id = {p["id"]: p for p in pages_cfg["pages"]}
    cards = []
    for rid in page.get("related", []):
        rp = by_id[rid]
        cards.append(
            f'          <a class="rts-related-card" href="{esc(rp["url"])}">\n'
            f'            <strong>{esc(fmt_tpl(rp["h1"], m))}</strong>\n'
            f'            <span>{esc(fmt_tpl(rp["description"], m))}</span>\n'
            "          </a>"
        )
    if not cards:
        return ""
    return (
        '      <section class="rts-section" aria-label="Related Guides">\n'
        "        <h2>Next Guides in This Hub</h2>\n"
        '        <div class="rts-related-grid">\n'
        + "\n".join(cards)
        + "\n        </div>\n"
        "      </section>"
    )


def render_breadcrumb(pages_cfg: dict, page: dict) -> tuple[str, dict]:
    origin = pages_cfg["site_origin"].rstrip("/")
    html_part = (
        '      <nav class="rts-breadcrumb" aria-label="Breadcrumb">\n'
        f'        <a href="{esc(pages_cfg["hub_url"])}">Realistic Truck Simulator</a>\n'
        '        <span aria-hidden="true">/</span>\n'
        f'        <span aria-current="page">{esc(page["nav_label"])}</span>\n'
        "      </nav>"
    )
    ld = {
        "@context": "https://schema.org",
        "@type": "BreadcrumbList",
        "itemListElement": [
            {"@type": "ListItem", "position": 1, "name": "Realistic Truck Simulator", "item": origin + pages_cfg["hub_url"]},
            {"@type": "ListItem", "position": 2, "name": page["nav_label"], "item": origin + page["url"]},
        ],
    }
    return html_part, ld


def build_hub(root: Path, page: dict, pages_cfg: dict, game: dict, m: dict, hashes: dict) -> str:
    meta = game["meta"]
    faq_items = build_hub_faq(game, m)
    origin = pages_cfg["site_origin"].rstrip("/")

    shot_main = img_tag(
        root,
        "/assets/realistic-truck-simulator/promo/rts-highway-sunset-hero.webp",
        "Red American long-nose semi hauling a white blue-striped trailer along a sunset coastal cliff highway in Realistic Truck Simulator",
        eager=True,
    )
    shot_cab = img_tag(
        root,
        "/assets/realistic-truck-simulator/promo/rts-cockpit-coast.webp",
        "First-person Realistic Truck Simulator truck interior showing twin gauges, woodgrain radio dash, and side mirror along the ocean road",
        eager=True,
    )
    shot_tanker = img_tag(
        root,
        "/assets/realistic-truck-simulator/promo/rts-yellow-tanker.webp",
        "Yellow cab-over diesel tanker truck accelerating down a coastal mountain bend in Realistic Truck Simulator",
        eager=True,
    )

    icon_codes = img_tag(root, "/assets/realistic-truck-simulator/passes/pass-x2-cash.webp", "", cls="rts-item-icon")
    icon_passes = img_tag(root, "/assets/realistic-truck-simulator/passes/pass-k200-truck.webp", "", cls="rts-item-icon")
    icon_badges = img_tag(root, "/assets/realistic-truck-simulator/badges/badge-top-rig.webp", "", cls="rts-item-icon")
    icon_police = img_tag(root, "/assets/realistic-truck-simulator/passes/pass-police-access.webp", "", cls="rts-item-icon-sm")
    icon_oversize = img_tag(root, "/assets/realistic-truck-simulator/passes/pass-max-oversize.webp", "", cls="rts-item-icon-sm")
    icon_explorer = img_tag(root, "/assets/realistic-truck-simulator/badges/badge-explorer.webp", "", cls="rts-item-icon-sm")

    code_tile_val = f"{m['active_code_count']} Active" if m["active_code_count"] > 0 else "0 Active"

    updates_li = []
    for u in pages_cfg["latest_updates"]:
        updates_li.append(
            f'          <li><span class="rts-updates-date">{esc(u["date"])}</span>'
            f'<a href="{esc(u["href"])}">{esc(fmt_tpl(u["title"], m))}</a></li>'
        )

    truck_cards = []
    for trk in game["confirmed_trucks"]:
        t_icon = img_tag(root, trk["icon"], "", cls="rts-item-icon")
        truck_cards.append(
            '          <article class="rts-card">\n'
            '            <div class="rts-icon-cell" style="margin-bottom:0.55rem;">\n'
            f"              {t_icon}\n"
            f'              <div><h3>{esc(trk["name"])}</h3><span class="rts-tag rts-tag-high">{esc(trk["role"])}</span></div>\n'
            "            </div>\n"
            f'            <p>{esc(trk["access"])}</p>\n'
            "          </article>"
        )

    disambig_rows = []
    for row in game["disambiguation"]:
        disambig_rows.append(
            "            <tr>\n"
            f'              <td><strong>{esc(row["title"])}</strong></td>\n'
            f'              <td>{esc(row["developer"])}</td>\n'
            f'              <td>{esc(row["platform"])}</td>\n'
            f'              <td>{esc(row["distinguishing_details"])}</td>\n'
            "            </tr>"
        )

    body_html = f"""  <main id="main-content" class="rts-hub-main">
    <section class="rts-hero" aria-label="Realistic Truck Simulator Overview">
      <div class="rts-hero-backdrop" aria-hidden="true"></div>
      <div class="rts-hero-inner">
        <div class="rts-hero-copy">
          <span class="rts-hero-eyebrow">Unofficial Roblox Guide · Place ID {meta['place_id']}</span>
          <h1>{esc(page['h1'])}</h1>
          <p class="rts-hero-lead">Verified Roblox dispatch hub for Driving Mania&rsquo;s Realistic Truck Simulator: live code status, all {m['for_sale_pass_count']} Robux game passes ({m['total_robux_fmt']} R$ total) with a budget planner, and all {m['badge_count']} badges with completion funnel data.</p>
          <p class="rts-hero-status">
            <span>Roblox (Free)</span>
            <span>By {esc(meta['group_name'])}</span>
            <span>Game Updated {esc(meta['last_game_update'])}</span>
            <span>Guide Updated {esc(page['updated'])}</span>
          </p>
          <div class="rts-hero-actions">
            <a class="rts-btn rts-btn-primary" href="/realistic-truck-simulator/codes/">Check Codes ({m['active_code_count']} Active)</a>
            <a class="rts-btn rts-btn-secondary" href="/realistic-truck-simulator/gamepasses/">Plan Robux Passes</a>
            <a class="rts-btn rts-btn-outline" href="{esc(meta['canonical_roblox_url'])}" target="_blank" rel="noopener noreferrer">Play on Roblox</a>
          </div>
        </div>
        <div class="rts-hero-media">
          <div class="rts-hero-shot-main">{shot_main}</div>
          <div class="rts-hero-shot-sub">{shot_cab}</div>
          <div class="rts-hero-shot-sub">{shot_tanker}</div>
        </div>
      </div>
    </section>

    <div class="rts-hub-container">
      <section class="rts-telemetry" aria-label="Verified Roblox Live Snapshot">
        <div class="rts-stat-tile is-alert">
          <span class="rts-stat-val">{esc(code_tile_val)}</span>
          <span class="rts-stat-lbl">Promo Codes ({esc(game['codes']['checked_date'])})</span>
        </div>
        <div class="rts-stat-tile">
          <span class="rts-stat-val">{esc(m['playing_fmt'])}</span>
          <span class="rts-stat-lbl">Playing Snapshot</span>
        </div>
        <div class="rts-stat-tile">
          <span class="rts-stat-val">{esc(m['visits_fmt'])}</span>
          <span class="rts-stat-lbl">Total Visits</span>
        </div>
        <div class="rts-stat-tile">
          <span class="rts-stat-val">{esc(m['like_ratio_fmt'])}</span>
          <span class="rts-stat-lbl">Positive Rating</span>
        </div>
        <div class="rts-stat-tile">
          <span class="rts-stat-val">{m['for_sale_pass_count']} Passes</span>
          <span class="rts-stat-lbl">{esc(m['total_robux_fmt'])} R$ On-Sale Total</span>
        </div>
        <div class="rts-stat-tile">
          <span class="rts-stat-val">{m['badge_count']} Badges</span>
          <span class="rts-stat-lbl">{meta['max_players']}-Player Convoy Servers</span>
        </div>
      </section>

      <section class="rts-dispatch-section" data-hub-entries aria-label="Core Task Routes">
        <div class="rts-dispatch-head">
          <h2>Freight Dispatch — Start Your Task</h2>
          <p>Jump straight into live code checks, Robux value comparisons, or the {m['badge_count']}-badge progression tracker.</p>
        </div>
        <div class="rts-dispatch-grid">
          <div class="rts-featured-stack">
            <a class="rts-task-card is-featured" href="/realistic-truck-simulator/codes/">
              {icon_codes}
              <div class="rts-task-card-body">
                <span class="rts-task-kicker">Updated {esc(game['codes']['checked_date'])} · {m['active_code_count']} Active</span>
                <h3>Realistic Truck Simulator Codes &amp; Mix-Up Check</h3>
                <p>Live active code tracker plus why RTSBACK and MondayUpdate fail (they belong to Eleven Games&rsquo; older game) and where Driving Mania posts new drops.</p>
              </div>
            </a>
            <a class="rts-task-card is-featured" href="/realistic-truck-simulator/gamepasses/">
              {icon_passes}
              <div class="rts-task-card-body">
                <span class="rts-task-kicker">Interactive Robux Planner · {m['for_sale_pass_count']} On-Sale Passes</span>
                <h3>Game Passes Tier &amp; Robux Budget Calculator</h3>
                <p>Compare X2 Cash (99 R$), Infinite Fuel (199 R$), Max Oversize (299 R$), Kestrel K200 (349 R$), Police Access (499 R$), and the off-sale Starter Pack.</p>
              </div>
            </a>
          </div>
          <div class="rts-compact-stack">
            <a class="rts-task-card" href="/realistic-truck-simulator/badges-and-progression/">
              {icon_badges}
              <div class="rts-task-card-body">
                <span class="rts-task-kicker">{m['badge_count']} Badges · Checklist</span>
                <h3>Badges &amp; Vanguard V9 Tracker</h3>
                <p>Track all {m['badge_count']} badges with real completion rates from Welcome! down to {esc(m['rarest_badge_name'])}.</p>
              </div>
            </a>
            <a class="rts-task-card" href="/realistic-truck-simulator/gamepasses/?pass=police-access#pass-table">
              {icon_police}
              <div class="rts-task-card-body">
                <span class="rts-task-kicker">499 R$ · Highway Patrol</span>
                <h3>Police Access &amp; Taser Role</h3>
                <p>What the Police pass unlocks on {meta['max_players']}-player servers and whether it helps freight cash.</p>
              </div>
            </a>
            <a class="rts-task-card" href="/realistic-truck-simulator/gamepasses/?pass=max-oversize#pass-table">
              {icon_oversize}
              <div class="rts-task-card-body">
                <span class="rts-task-kicker">299 R$ · Heavy Loads</span>
                <h3>Max Oversize Cargo Jobs</h3>
                <p>Haul whole houses, space rockets, cranes, and jets without waiting for late driver levels.</p>
              </div>
            </a>
            <a class="rts-task-card" href="/realistic-truck-simulator/badges-and-progression/?diff=Ultra+Rare#badge-table">
              {icon_explorer}
              <div class="rts-task-card-body">
                <span class="rts-task-kicker">Ultra Rare · 12 Areas</span>
                <h3>Explorer &amp; Endgame Milestones</h3>
                <p>Filter the rarest badges: all {meta['map_areas_count']} map areas, Vanguard V9 ({m['top_rig_awarded']} owners), and 100 deliveries.</p>
              </div>
            </a>
          </div>
        </div>
      </section>

      <section class="rts-section" id="live-data-preview">
        <h2>Verified Data Preview ({esc(meta['snapshot_date'])})</h2>
        <p>Snapshot values pulled from Roblox&rsquo;s public Universe {meta['universe_id']} endpoints on {esc(meta['snapshot_utc'])}. {esc(meta['chart_peak_note'])}</p>
        <div class="rts-preview-grid">
          <div class="rts-preview-card">
            <div class="rts-preview-top">
              {img_tag(root, "/assets/realistic-truck-simulator/passes/pass-x2-cash.webp", "", cls="rts-item-icon-sm")}
              <div>
                <h3>Codes Status: {m['active_code_count']} Active</h3>
                <span class="rts-tag rts-tag-warn">Beware Eleven Games Codes</span>
              </div>
            </div>
            <p>Driving Mania has not released a public code yet. Do not waste time typing RTSBACK, MondayUpdate, Welcome, or ElevenGames.</p>
            <a class="rts-preview-link" href="/realistic-truck-simulator/codes/">Open full codes tracker &rarr;</a>
          </div>
          <div class="rts-preview-card">
            <div class="rts-preview-top">
              {img_tag(root, "/assets/realistic-truck-simulator/passes/pass-k200-truck.webp", "", cls="rts-item-icon-sm")}
              <div>
                <h3>Top Robux Value: X2 Cash + K200</h3>
                <span class="rts-tag rts-tag-best">99 R$ + 349 R$ = 448 R$</span>
              </div>
            </div>
            <p>X2 Cash doubles every payout forever and stacks with the 2x Cash boost. Kestrel K200 adds Heavy loads and +10% job pay at level 1.</p>
            <a class="rts-preview-link" href="/realistic-truck-simulator/gamepasses/?cat=income#pass-table">Filter all income passes &rarr;</a>
          </div>
          <div class="rts-preview-card">
            <div class="rts-preview-top">
              {img_tag(root, m['rarest_badge_icon'], "", cls="rts-item-icon-sm")}
              <div>
                <h3>Rarest Badge: {esc(m['rarest_badge_name'])}</h3>
                <span class="rts-tag rts-tag-role">{m['rarest_badge_awarded']} Total Earners</span>
              </div>
            </div>
            <p>Over 368K players finish their first delivery, but fewer than 600 have discovered all {meta['map_areas_count']} map areas and only {m['top_rig_awarded']} own the Vanguard V9.</p>
            <a class="rts-preview-link" href="/realistic-truck-simulator/badges-and-progression/?sort=rarest#badge-table">View rarest badges first &rarr;</a>
          </div>
        </div>
      </section>

      <section class="rts-section" id="latest-updates">
        <h2>Latest Hub Updates</h2>
        <ul class="rts-updates-list">
{chr(10).join(updates_li)}
        </ul>
      </section>

      <section class="rts-section" id="how-to-start">
        <h2>Core Gameplay Loop &amp; Confirmed Trucks</h2>
        <p>Realistic Truck Simulator puts you in an {meta['max_players']}-player Roblox server where you pick cargo jobs, haul trailers across {meta['map_areas_count']} map areas, refuel diesel on route, and park trailers cleanly to earn 5-star payouts and driver levels. You can also organize multiplayer convoys with friends or switch to highway patrol if you own Police Access.</p>
        <ol>
          <li><strong>Pick an early contract and complete First Delivery:</strong> Start with standard freight to learn braking distance and trailer swing before attempting oversize hauls.</li>
          <li><strong>Aim for Perfect Park and Five-Star Driver:</strong> Line up straight before backing into the drop bay—clean parking and undamaged runs unlock both early milestones together.</li>
          <li><strong>Monitor diesel on long routes:</strong> Trucks burn diesel over distance, so stop at fuel points before crossing into remote map areas unless you own Infinite Fuel.</li>
          <li><strong>Reinvest into a new rig and customization:</strong> Buying your first upgrade unlocks New Wheels, and applying paint or visual changes triggers Custom Ride.</li>
          <li><strong>Push driver levels for Heavy and Max Oversize contracts:</strong> Higher-tier hauls fund the $100,000 Money Maker milestone and the endgame Vanguard V9.</li>
        </ol>
        <h3>Officially Named Trucks ({m['truck_count']} Confirmed in Public Store &amp; Badge Data)</h3>
        <div class="rts-card-grid">
{chr(10).join(truck_cards)}
        </div>
        <p>Join the official <a href="{esc(meta['group_url'])}" target="_blank" rel="noopener noreferrer">Driving Mania Roblox group</a> ({esc(m['group_members_fmt'])} members) for future vehicle announcements and milestone code drops.</p>
      </section>

      <section class="rts-section" id="disambiguation">
        <h2>Which Realistic Truck Simulator Is This?</h2>
        <p>Search results mix several Roblox and PC trucking titles under nearly identical names. Check this quick table so you never enter codes or look up controls for the wrong game.</p>
        <div class="rts-table-wrap">
          <table class="rts-table">
            <thead>
              <tr>
                <th>Game Title</th>
                <th>Developer</th>
                <th>Platform / ID</th>
                <th>How to Tell Them Apart</th>
              </tr>
            </thead>
            <tbody>
{chr(10).join(disambig_rows)}
            </tbody>
          </table>
        </div>
      </section>

{render_faq_section(faq_items)}
    </div>
  </main>"""

    ld_list = [
        {
            "@context": "https://schema.org",
            "@type": "WebSite",
            "name": "Realistic Truck Simulator Guide Hub on mywintercar.com",
            "url": origin + page["url"],
        },
        faq_ld_from_items(faq_items),
    ]
    return render_shell(root, page, pages_cfg, game, m, body_html, is_hub=True, extra_ld=ld_list, asset_hashes=hashes)


def build_codes(root: Path, page: dict, pages_cfg: dict, game: dict, m: dict, hashes: dict) -> str:
    meta = game["meta"]
    codes = game["codes"]
    faq_items = build_codes_faq(game, m)
    crumb_html, crumb_ld = render_breadcrumb(pages_cfg, page)

    if codes["active"]:
        code_rows = []
        for idx, c in enumerate(codes["active"], 1):
            cid = f"active-code-{idx}"
            code_rows.append(
                "              <tr>\n"
                f'                <td><span id="{cid}" class="rts-code-chip">{esc(c["code"])}</span></td>\n'
                f'                <td>{esc(c["reward"])}</td>\n'
                f'                <td>{esc(c["added"])}</td>\n'
                f'                <td><button type="button" class="rts-btn rts-btn-secondary rts-btn-sm" data-copy-text="{esc(c["code"])}" data-copy-target="{cid}">Copy</button></td>\n'
                "              </tr>"
            )
    else:
        code_rows = [
            "              <tr>\n"
            '                <td><strong>No active codes yet</strong></td>\n'
            '                <td>Driving Mania has not posted a redeemable promo code in the official description yet.</td>\n'
            f'                <td>{esc(codes["checked_date"])}</td>\n'
            f'                <td><span class="rts-tag rts-tag-warn">0 Active</span></td>\n'
            "              </tr>"
        ]

    wrong_rows = []
    for wc in codes["wrong_game_codes"]:
        wrong_rows.append(
            "              <tr>\n"
            f'                <td><span class="rts-code-chip">{esc(wc["code"])}</span></td>\n'
            f'                <td>{esc(wc["claimed_reward"])}</td>\n'
            f'                <td>{esc(wc["actual_game"])}</td>\n'
            f'                <td>{esc(wc["why_invalid"])}</td>\n'
            "              </tr>"
        )

    store_img = img_tag(
        root,
        "/assets/realistic-truck-simulator/store-ui/roblox-experience-page.webp",
        "Official Roblox experience page for Realistic Truck Simulator showing the Driving Mania creator label, cockpit preview, Play button, and rating counts",
        eager=True,
    )
    x2_icon = img_tag(root, "/assets/realistic-truck-simulator/passes/pass-x2-cash.webp", "", cls="rts-item-icon-sm")
    money_icon = img_tag(root, "/assets/realistic-truck-simulator/badges/badge-money-maker.webp", "", cls="rts-item-icon-sm")

    body_html = f"""  <main id="main-content" class="rts-main">
{crumb_html}
    <div class="rts-page-head">
      <h1>{esc(page['h1'])}</h1>
      <p class="rts-meta-line">
        <span>mywintercar.com · Updated {esc(page['updated'])}</span>
        <span class="rts-meta-pill">{m['active_code_count']} active codes · verified {esc(codes['checked_date'])}</span>
        <span class="rts-meta-pill">Place ID {meta['place_id']}</span>
      </p>
      <div class="rts-answer-box">
        <p><strong>Direct answer:</strong> There are <strong>{m['active_code_count']} active Realistic Truck Simulator codes</strong> as of {esc(codes['checked_date'])}. Driving Mania&rsquo;s official Roblox description confirms future codes are planned via their social channels, while older codes circulating online (<code>RTSBACK</code>, <code>MondayUpdate</code>, <code>Welcome</code>, <code>ElevenGames</code>) belong to a different Roblox game by Eleven Games.</p>
      </div>
      <div class="rts-table-wrap" style="margin-top:0.9rem;">
        <table class="rts-table">
          <thead>
            <tr>
              <th>Code</th>
              <th>Reward / Status</th>
              <th>Added / Checked</th>
              <th>Copy</th>
            </tr>
          </thead>
          <tbody>
{chr(10).join(code_rows)}
          </tbody>
        </table>
      </div>
    </div>

    <nav class="rts-toc" aria-label="On this page">
      <a href="#wrong-game-codes">Why RTSBACK Fails</a>
      <a href="#official-channels">Where Codes Drop</a>
      <a href="#free-cash-plan">Earn Cash Without Codes</a>
      <a href="#faq">FAQ</a>
    </nav>

    <section id="wrong-game-codes" class="rts-section">
      <h2>Codes That Do NOT Work Here ({m['wrong_code_count']} Wrong-Game Mix-Ups)</h2>
      <p>Because Driving Mania&rsquo;s Realistic Truck Simulator broke onto Roblox&rsquo;s Up-and-Coming chart on December 27, 2026, most search results still show legacy promo codes for <strong>Roblox Truck Simulator by Eleven Games</strong>. Skip every code in this table—none of them belong to Place ID {meta['place_id']}.</p>
      <div class="rts-table-wrap">
        <table class="rts-table">
          <thead>
            <tr>
              <th>Code Seen Online</th>
              <th>Claimed Reward</th>
              <th>Actual Game</th>
              <th>Why It Fails Here</th>
            </tr>
          </thead>
          <tbody>
{chr(10).join(wrong_rows)}
          </tbody>
        </table>
      </div>
    </section>

    <section id="official-channels" class="rts-section">
      <h2>Where Driving Mania Posts New Codes</h2>
      <p>Before trying any code from a video or list, verify that you are launching Driving Mania&rsquo;s experience rather than an older clone. Copy the exact Roblox Place ID below if you need to check your URL:</p>
      <p class="rts-copy-row">
        <span>Official Place ID:</span>
        <span id="rts-place-id" class="rts-code-chip">{meta['place_id']}</span>
        <button type="button" class="rts-btn rts-btn-secondary rts-btn-sm" data-copy-text="{meta['place_id']}" data-copy-target="rts-place-id">Copy Place ID</button>
      </p>
      <ol>
        <li>Open the <a href="{esc(meta['canonical_roblox_url'])}" target="_blank" rel="noopener noreferrer">official Realistic Truck Simulator Roblox page</a> and inspect the About description for new code milestones.</li>
        <li>Join the <a href="{esc(meta['group_url'])}" target="_blank" rel="noopener noreferrer">Driving Mania community group</a> ({esc(m['group_members_fmt'])} members, owned by {esc(meta['group_owner'])}) to catch update announcements and linked social channels.</li>
        <li>Once Driving Mania publishes the first active code and redemption menu, this page will update the top table with copyable codes and exact steps.</li>
      </ol>
      <figure class="rts-figure">
        {store_img}
        <figcaption>Official Roblox experience listing for Realistic Truck Simulator (Driving Mania, Place ID {meta['place_id']}).</figcaption>
      </figure>
    </section>

    <section id="free-cash-plan" class="rts-section">
      <h2>Fastest Way to Earn Cash Before Codes Release</h2>
      <p>Without starter cash codes, your early income depends on clean delivery grades and moving into heavier contracts quickly.</p>
      <div class="rts-card-grid">
        <article class="rts-card">
          <div class="rts-icon-cell" style="margin-bottom:0.5rem;">
            {money_icon}
            <h3>Free-to-Play Delivery Loop</h3>
          </div>
          <p>Prioritize undamaged runs and centered trailer drops to lock in 5-star payouts, then step up into oversize loads as soon as your driver level allows. Track your $100,000 Money Maker progress on our <a href="/realistic-truck-simulator/badges-and-progression/">Badges &amp; Progression tracker</a>.</p>
        </article>
        <article class="rts-card">
          <div class="rts-icon-cell" style="margin-bottom:0.5rem;">
            {x2_icon}
            <h3>Paid Multipliers That Stack</h3>
          </div>
          <p>If you spend Robux, X2 Cash (99 R$) permanently doubles delivery payouts and stacks with the in-game 2x Cash boost. Pairing it with the Kestrel K200 (+10% job pay) is detailed in our <a href="/realistic-truck-simulator/gamepasses/">Game Passes planner</a>.</p>
        </article>
      </div>
    </section>

{render_faq_section(faq_items)}
{render_related(pages_cfg, page, m)}
  </main>"""

    ld_list = [crumb_ld, faq_ld_from_items(faq_items)]
    return render_shell(root, page, pages_cfg, game, m, body_html, is_hub=False, extra_ld=ld_list, asset_hashes=hashes)


def build_gamepasses(root: Path, page: dict, pages_cfg: dict, game: dict, m: dict, hashes: dict) -> str:
    meta = game["meta"]
    passes = game["gamepasses"]
    faq_items = build_passes_faq(game, m)
    crumb_html, crumb_ld = render_breadcrumb(pages_cfg, page)

    preset_buttons = []
    for idx, pr in enumerate(game["budget_presets"]):
        # Compute dynamic preset label for "all-passes"
        lbl = pr["label"]
        slugs = [s for s in pr["slugs"] if any(p["slug"] == s and p["for_sale"] for p in passes)]
        if pr["id"] == "all-passes":
            lbl = f"Full Store Bundle ({m['total_robux_fmt']} R$)"
        preset_buttons.append(
            f'          <button type="button" class="rts-preset-btn" aria-pressed="false" '
            f'data-preset-slugs="{esc(",".join(slugs))}" data-preset-note="{esc(pr["note"])}">{esc(lbl)}</button>'
        )

    pass_rows = []
    for order_idx, gp in enumerate(passes):
        p_icon = img_tag(root, gp["icon"], "", cls="rts-item-icon-sm")
        price_disp = f"{int(gp['price_robux']):,} R$" if gp["for_sale"] else "Off-Sale"
        cb_disabled = "" if gp["for_sale"] else " disabled"
        cb_label = f"Select {gp['name']} ({price_disp})"
        pass_rows.append(
            f'              <tr id="pass-{esc(gp["slug"])}" data-slug="{esc(gp["slug"])}" '
            f'data-name="{esc(gp["name"])}" data-category="{esc(gp["category"])}" '
            f'data-price="{int(gp["price_robux"])}" data-for-sale="{"true" if gp["for_sale"] else "false"}" '
            f'data-order="{order_idx}">\n'
            f'                <td><input type="checkbox" class="rts-check-input" aria-label="{esc(cb_label)}"{cb_disabled}></td>\n'
            "                <td>\n"
            '                  <div class="rts-icon-cell">\n'
            f"                    {p_icon}\n"
            f'                    <div><strong>{esc(gp["name"])}</strong><br><span class="rts-tag {tier_tag_class(gp["priority_tier"])}">{esc(gp["priority_tier"])}</span></div>\n'
            "                  </div>\n"
            "                </td>\n"
            f'                <td><strong>{esc(price_disp)}</strong></td>\n'
            f'                <td>{esc(gp["category_label"])}</td>\n'
            f'                <td>{esc(gp["official_summary"])}</td>\n'
            f'                <td>{esc(gp["who_should_buy"])}</td>\n'
            "              </tr>"
        )

    body_html = f"""  <main id="main-content" class="rts-main">
{crumb_html}
    <div class="rts-page-head">
      <h1>{esc(page['h1'])}</h1>
      <p class="rts-meta-line">
        <span>mywintercar.com · Updated {esc(page['updated'])}</span>
        <span class="rts-meta-pill">{m['for_sale_pass_count']} On-Sale ({esc(m['total_robux_fmt'])} R$ Total)</span>
        <span class="rts-meta-pill">{m['off_sale_pass_count']} Off-Sale Bundle</span>
      </p>
      <div class="rts-answer-box">
        <p><strong>Best buy order:</strong> Start with <strong>X2 Cash (99 R$)</strong> for permanent doubled delivery cash that stacks with the 2x Cash boost, then add <strong>K200 Truck (349 R$)</strong> if you want instant Heavy loads and +10% job pay. Buy <strong>Police Access (499 R$)</strong> only for highway-patrol roleplay—it does not speed up trucking income.</p>
      </div>
    </div>

    <nav class="rts-toc" aria-label="On this page">
      <a href="#pass-table">All {m['pass_count']} Game Passes</a>
      <a href="#buying-tiers">Robux Priority Breakdown</a>
      <a href="#police-and-oversize">Police vs Max Oversize</a>
      <a href="#faq">FAQ</a>
    </nav>

    <section id="pass-table" class="rts-section" data-rts-pass-tool>
      <h2>Interactive Game Pass Database &amp; Robux Planner ({m['pass_count']} Listed)</h2>
      <p>Check individual passes or click a preset bundle below to total your exact Robux spend. Prices and official descriptions match Roblox Universe {meta['universe_id']} on {esc(meta['snapshot_date'])}.</p>

      <div class="rts-preset-row" role="group" aria-label="Robux Budget Presets">
{chr(10).join(preset_buttons)}
      </div>

      <div class="rts-summary-strip" aria-live="polite">
        <div>
          <span>Selected Passes: <strong id="rts-budget-count">0</strong> · Total Cost: <strong id="rts-budget-robux">0 R$</strong></span>
          <div id="rts-budget-note" style="font-size:0.86rem;color:#d6e4f3;margin-top:0.2rem;">No Robux passes selected. You can complete all {m['badge_count']} badges free-to-play.</div>
        </div>
        <button type="button" id="rts-budget-clear" class="rts-btn rts-btn-outline rts-btn-sm">Clear Selection</button>
      </div>

      <div class="rts-tool-bar">
        <div class="rts-field">
          <label for="rts-pass-search">Search pass or effect</label>
          <input id="rts-pass-search" type="search" placeholder="e.g. K200, fuel, taser, radio">
        </div>
        <div class="rts-field">
          <label for="rts-pass-category">Category</label>
          <select id="rts-pass-category">
            <option value="all">All categories ({m['pass_count']})</option>
            <option value="income">Income &amp; Progress</option>
            <option value="gameplay">Cargo &amp; Roles</option>
            <option value="utility">Quality of Life</option>
            <option value="cosmetic">Audio &amp; Cosmetic</option>
            <option value="retired">Off-Sale Bundle</option>
          </select>
        </div>
        <div class="rts-field">
          <label for="rts-pass-sort">Sort order</label>
          <select id="rts-pass-sort">
            <option value="recommended">Recommended priority</option>
            <option value="price-asc">Price: Low to High</option>
            <option value="price-desc">Price: High to Low</option>
          </select>
        </div>
        <div class="rts-field" style="justify-content:flex-end;">
          <button type="button" id="rts-pass-reset" class="rts-btn rts-btn-outline">Reset Filters</button>
        </div>
      </div>

      <p id="rts-pass-status" class="rts-status-line" aria-live="polite">Showing {m['pass_count']} of {m['pass_count']} game passes</p>

      <div class="rts-table-wrap">
        <table class="rts-table">
          <thead>
            <tr>
              <th>Plan</th>
              <th>Game Pass</th>
              <th>Price</th>
              <th>Category</th>
              <th>Official Effect</th>
              <th>Who Should Buy</th>
            </tr>
          </thead>
          <tbody id="rts-pass-tbody">
{chr(10).join(pass_rows)}
            <tr id="rts-pass-empty" hidden>
              <td colspan="6">No game passes matched your current filter. Click Reset Filters to view all {m['pass_count']} entries.</td>
            </tr>
          </tbody>
        </table>
      </div>
      <p>Official store purchases happen inside the <a href="{esc(meta['canonical_roblox_url'])}" target="_blank" rel="noopener noreferrer">Realistic Truck Simulator Roblox page</a>.</p>
    </section>

    <section id="buying-tiers" class="rts-section">
      <h2>Which Game Passes Pay Back Fastest?</h2>
      <ul>
        <li><strong>Under 100 R$ — <a href="#pass-x2-cash">X2 Cash (99 R$)</a>:</strong> Doubles every delivery payout permanently and stacks with the in-game 2x Cash boost. It cuts the grind for Money Maker ($100,000) and the Vanguard V9 in half.</li>
        <li><strong>Mid Budget (448 R$) — X2 Cash + <a href="#pass-k200-truck">K200 Truck (349 R$)</a>:</strong> Gives you the Kestrel K200 long-nose flagship at level 1 with zero cash cost, immediate Heavy-load eligibility, and a permanent +10% job bonus.</li>
        <li><strong>Long-Haul Comfort (+199 R$) — <a href="#pass-infinite-fuel">Infinite Fuel (199 R$)</a>:</strong> Removes diesel refueling across every truck you drive—especially handy while running the {meta['map_areas_count']}-area Explorer circuit on our <a href="/realistic-truck-simulator/badges-and-progression/">Badges &amp; Progression page</a>.</li>
        <li><strong>Audio Cosmetics — <a href="#pass-truck-radio">Truck Radio (149 R$)</a> &amp; <a href="#pass-custom-horns">Custom Horns (49 R$)</a>:</strong> Both accept custom Roblox audio IDs (Radio adds 5 stations heard around your rig; Custom Horns adds train, ship, fire engine, La Cucaracha, and goat presets up to 8 seconds). Save these for after income passes.</li>
      </ul>
    </section>

    <section id="police-and-oversize" class="rts-section">
      <h2>Police Access vs Max Oversize: Roleplay vs Cargo</h2>
      <div class="rts-card-grid">
        <article class="rts-card">
          <h3><a href="#pass-max-oversize">Max Oversize (299 R$)</a></h3>
          <p>Unlocks the heaviest spectacle loads at any driver level: <strong>whole houses, space rockets, cranes, and jets</strong>. Best if you want high-stakes hauling and the Heavy Hauler badge right away without leveling first.</p>
        </article>
        <article class="rts-card">
          <h3><a href="#pass-police-access">Police Access (499 R$)</a></h3>
          <p>The most expensive pass in the store. Lets you spawn a highway patrol car with flashing lights, pull other truckers over, and carry a taser that stops drivers in their tracks. Buy this strictly for multiplayer roleplay with friends.</p>
        </article>
      </div>
    </section>

{render_faq_section(faq_items)}
{render_related(pages_cfg, page, m)}
  </main>"""

    ld_list = [crumb_ld, faq_ld_from_items(faq_items)]
    return render_shell(root, page, pages_cfg, game, m, body_html, is_hub=False, extra_ld=ld_list, asset_hashes=hashes)


def build_badges(root: Path, page: dict, pages_cfg: dict, game: dict, m: dict, hashes: dict) -> str:
    meta = game["meta"]
    badges = game["badges"]
    faq_items = build_badges_faq(game, m)
    crumb_html, crumb_ld = render_breadcrumb(pages_cfg, page)

    badge_rows = []
    for order_idx, bd in enumerate(badges):
        b_icon = img_tag(root, bd["icon"], "", cls="rts-item-icon-sm")
        pct_str = badge_funnel_pct(int(bd["awarded"]), m["welcome_awarded"])
        badge_rows.append(
            f'              <tr id="badge-{esc(bd["slug"])}" data-slug="{esc(bd["slug"])}" '
            f'data-name="{esc(bd["name"])}" data-category="{esc(bd["category"])}" '
            f'data-difficulty="{esc(bd["difficulty"])}" data-awarded="{int(bd["awarded"])}" '
            f'data-past-day="{int(bd["past_day"])}" data-order="{order_idx}">\n'
            f'                <td><input type="checkbox" class="rts-check-input" aria-label="Mark {esc(bd["name"])} completed"></td>\n'
            "                <td>\n"
            '                  <div class="rts-icon-cell">\n'
            f"                    {b_icon}\n"
            f'                    <div><strong>{esc(bd["name"])}</strong><br><span class="rts-tag {tier_tag_class(bd["difficulty"])}">{esc(bd["difficulty"])}</span></div>\n'
            "                  </div>\n"
            "                </td>\n"
            f'                <td>{esc(bd["description"])}</td>\n'
            f'                <td><strong>{int(bd["awarded"]):,}</strong><br><span style="font-size:0.82rem;color:var(--rts-muted);">+{int(bd["past_day"]):,} / 24h</span></td>\n'
            f'                <td><strong>{esc(pct_str)}</strong></td>\n'
            f'                <td>{esc(bd["how_to_unlock"])}</td>\n'
            "              </tr>"
        )

    truck_rows = []
    for trk in game["confirmed_trucks"]:
        t_icon = img_tag(root, trk["icon"], "", cls="rts-item-icon-sm")
        truck_rows.append(
            "              <tr>\n"
            "                <td>\n"
            '                  <div class="rts-icon-cell">\n'
            f"                    {t_icon}\n"
            f'                    <strong>{esc(trk["name"])}</strong>\n'
            "                  </div>\n"
            "                </td>\n"
            f'                <td>{esc(trk["role"])}</td>\n'
            f'                <td>{esc(trk["source_type"])}</td>\n'
            f'                <td>{esc(trk["access"])}</td>\n'
            "              </tr>"
        )

    body_html = f"""  <main id="main-content" class="rts-main">
{crumb_html}
    <div class="rts-page-head">
      <h1>{esc(page['h1'])}</h1>
      <p class="rts-meta-line">
        <span>mywintercar.com · Updated {esc(page['updated'])}</span>
        <span class="rts-meta-pill">{m['badge_count']} Official Badges</span>
        <span class="rts-meta-pill">Baseline: {m['welcome_awarded']:,} Welcome! Earners</span>
      </p>
      <div class="rts-answer-box">
        <p><strong>Progression snapshot:</strong> All <strong>{m['badge_count']} badges</strong> are unlockable free-to-play. Five early badges pass 50% completion within your first session, then completion drops sharply at <strong>Custom Ride</strong>, <strong>Heavy Hauler</strong>, <strong>Explorer ({meta['map_areas_count']} map areas)</strong>, <strong>Top Rig (Vanguard V9)</strong>, and <strong>{esc(m['rarest_badge_name'])}</strong> ({m['rarest_badge_awarded']} earners).</p>
      </div>
    </div>

    <nav class="rts-toc" aria-label="On this page">
      <a href="#badge-table">All {m['badge_count']} Badges Tracker</a>
      <a href="#confirmed-trucks">Confirmed Trucks</a>
      <a href="#hardest-milestones">Beating the Drop-Offs</a>
      <a href="#faq">FAQ</a>
    </nav>

    <section id="badge-table" class="rts-section" data-rts-badge-tool>
      <h2>Interactive {m['badge_count']}-Badge Funnel &amp; Personal Checklist</h2>
      <p>Check off badges as you earn them—your checklist saves locally in your browser. Funnel rates compare each badge&rsquo;s total earners against the {m['welcome_awarded']:,} players who received Welcome! (Roblox API snapshot {esc(meta['snapshot_utc'])}).</p>

      <div class="rts-summary-strip" aria-live="polite">
        <div style="flex:1;min-width:220px;">
          <span>Your Progress: <strong id="rts-checked-count">0 / {m['badge_count']}</strong> (<strong id="rts-checked-pct">0%</strong>)</span>
          <div id="rts-next-goal" style="font-size:0.86rem;color:#d6e4f3;margin-top:0.2rem;">Next suggested target: Welcome!</div>
          <div class="rts-progress-bar" aria-hidden="true"><div id="rts-progress-fill" class="rts-progress-fill"></div></div>
        </div>
        <button type="button" id="rts-checks-clear" class="rts-btn rts-btn-outline rts-btn-sm">Reset Checklist</button>
      </div>

      <div class="rts-tool-bar">
        <div class="rts-field">
          <label for="rts-badge-search">Search badge or requirement</label>
          <input id="rts-badge-search" type="search" placeholder="e.g. Vanguard, 12 areas, 100, park">
        </div>
        <div class="rts-field">
          <label for="rts-badge-category">Category</label>
          <select id="rts-badge-category">
            <option value="all">All categories ({m['badge_count']})</option>
            <option value="starter">Starter</option>
            <option value="delivery">Delivery Mastery</option>
            <option value="trucks">Trucks &amp; Gear</option>
            <option value="exploration">Map Exploration</option>
          </select>
        </div>
        <div class="rts-field">
          <label for="rts-badge-difficulty">Rarity tier</label>
          <select id="rts-badge-difficulty">
            <option value="all">All tiers</option>
            <option value="Common">Common</option>
            <option value="Uncommon">Uncommon</option>
            <option value="Rare">Rare</option>
            <option value="Ultra Rare">Ultra Rare</option>
          </select>
        </div>
        <div class="rts-field">
          <label for="rts-badge-sort">Sort order</label>
          <select id="rts-badge-sort">
            <option value="easiest">Easiest first (most earners)</option>
            <option value="rarest">Rarest first (fewest earners)</option>
            <option value="momentum">24h momentum (highest daily gain)</option>
          </select>
        </div>
        <div class="rts-field" style="justify-content:flex-end;">
          <button type="button" id="rts-badge-reset" class="rts-btn rts-btn-outline">Reset Filters</button>
        </div>
      </div>

      <p id="rts-badge-status" class="rts-status-line" aria-live="polite">Showing {m['badge_count']} of {m['badge_count']} badges</p>

      <div class="rts-table-wrap">
        <table class="rts-table">
          <thead>
            <tr>
              <th>Done</th>
              <th>Badge</th>
              <th>Official Requirement</th>
              <th>Earners (24h)</th>
              <th>Funnel %</th>
              <th>How to Unlock Faster</th>
            </tr>
          </thead>
          <tbody id="rts-badge-tbody">
{chr(10).join(badge_rows)}
            <tr id="rts-badge-empty" hidden>
              <td colspan="6">No badges matched your current filter. Click Reset Filters to display all {m['badge_count']} badges.</td>
            </tr>
          </tbody>
        </table>
      </div>
    </section>

    <section id="confirmed-trucks" class="rts-section">
      <h2>Officially Confirmed Trucks ({m['truck_count']} Verified Models)</h2>
      <p>Driving Mania&rsquo;s public Roblox store and badge catalog confirm three specific truck models by name. Full in-game dealership pricing for every intermediate rig will be added here once verified.</p>
      <div class="rts-table-wrap">
        <table class="rts-table">
          <thead>
            <tr>
              <th>Truck Model</th>
              <th>Role</th>
              <th>Official Source</th>
              <th>Unlock &amp; Perks</th>
            </tr>
          </thead>
          <tbody>
{chr(10).join(truck_rows)}
          </tbody>
        </table>
      </div>
    </section>

    <section id="hardest-milestones" class="rts-section">
      <h2>Clearing the Four Biggest Progression Drop-Offs</h2>
      <ol>
        <li><strong><a href="#badge-custom-ride">Custom Ride</a> &amp; <a href="#badge-perfect-park">Perfect Park</a>:</strong> Do not leave the garage without painting or tweaking your first upgraded rig—only 3.4% of players trigger Custom Ride. For Perfect Park, pull slightly past the striped bay so your tractor and trailer straighten out before reversing slowly inside the lines.</li>
        <li><strong><a href="#badge-heavy-hauler">Heavy Hauler</a> &amp; <a href="#badge-money-maker">Money Maker ($100,000)</a>:</strong> Oversize hauls are the main bridge into six-figure earnings. If you prefer skipping early level gates, compare <a href="/realistic-truck-simulator/gamepasses/?pass=max-oversize#pass-table">Max Oversize</a> and <a href="/realistic-truck-simulator/gamepasses/?pass=x2-cash#pass-table">X2 Cash</a> in our pass planner.</li>
        <li><strong><a href="#badge-explorer">Explorer ({meta['map_areas_count']} Map Areas)</a>:</strong> Repeating one lucrative corridor stalls Explorer. Pick jobs heading into unvisited regions and top up diesel before entering outer highways.</li>
        <li><strong><a href="#badge-top-rig">Top Rig (Vanguard V9)</a> &amp; High-Count Delivery Milestones:</strong> Split your grind by goal—chain shorter routes when pushing 25 and 100 delivery counts, and run heavy long-distance loads when saving cash for the Vanguard V9.</li>
      </ol>
      <p>Check the official <a href="{esc(meta['canonical_roblox_url'])}" target="_blank" rel="noopener noreferrer">Realistic Truck Simulator Roblox page</a> for live badge counts as the community grows.</p>
    </section>

{render_faq_section(faq_items)}
{render_related(pages_cfg, page, m)}
  </main>"""

    ld_list = [crumb_ld, faq_ld_from_items(faq_items)]
    return render_shell(root, page, pages_cfg, game, m, body_html, is_hub=False, extra_ld=ld_list, asset_hashes=hashes)


def build_about(root: Path, page: dict, pages_cfg: dict, game: dict, m: dict, hashes: dict) -> str:
    meta = game["meta"]
    body_html = f"""  <main id="main-content" class="rts-main">
    <div class="rts-page-head">
      <h1>{esc(page['h1'])}</h1>
      <p class="rts-meta-line">
        <span>mywintercar.com · Updated {esc(page['updated'])}</span>
        <span class="rts-meta-pill">Independent Fan Hub · Ad-Free Trust Page</span>
      </p>
    </div>

    <section class="rts-section">
      <h2>Purpose and Independence</h2>
      <p>This Realistic Truck Simulator section is an independent, unofficial player guide hosted on mywintercar.com. It is not affiliated with, endorsed by, or sponsored by Driving Mania (Roblox Group {meta['group_id']}) or Roblox Corporation.</p>
      <p>We built this hub specifically for Driving Mania&rsquo;s <strong>Realistic Truck Simulator</strong> (Place ID {meta['place_id']}, Universe ID {meta['universe_id']}) so players have accurate numbers separated from older, identically named trucking games.</p>
    </section>

    <section class="rts-section">
      <h2>Data Sources and Verification</h2>
      <ul>
        <li><strong>Roblox Public Endpoints:</strong> Game metadata, player snapshots, voting totals, all {m['pass_count']} game pass prices/descriptions, and all {m['badge_count']} badge counts are verified directly against Roblox&rsquo;s public games, game-passes, and badges endpoints (latest snapshot: {esc(meta['snapshot_utc'])}).</li>
        <li><strong>Strict Scope Discipline:</strong> Values that Driving Mania has not published in public endpoints (such as unannounced future promo codes or unverified dealership prices for intermediate trucks) are never invented or guessed.</li>
        <li><strong>Ongoing Updates:</strong> Because the game is actively updating, we monitor official experience updates and refresh affected pages when Driving Mania releases codes, passes, badges, or new trucks.</li>
      </ul>
    </section>

    <section class="rts-section">
      <h2>Covered Sections</h2>
      <ul>
        <li><a href="/realistic-truck-simulator/">Overview Hub</a> — Live status snapshot, gameplay loop, confirmed trucks, and game disambiguation.</li>
        <li><a href="/realistic-truck-simulator/codes/">Codes Tracker</a> — Active code status and Eleven Games mix-up warnings.</li>
        <li><a href="/realistic-truck-simulator/gamepasses/">Game Passes &amp; Robux Planner</a> — Interactive budget calculator for all {m['for_sale_pass_count']} on-sale passes and the off-sale Starter Pack.</li>
        <li><a href="/realistic-truck-simulator/badges-and-progression/">Badges &amp; Progression</a> — {m['badge_count']}-badge completion funnel and local checklist.</li>
      </ul>
      <p>Spot a new code, balance change, or correction? Reach us via the <a href="/realistic-truck-simulator/contact/">section contact page</a>.</p>
    </section>
  </main>"""

    return render_shell(root, page, pages_cfg, game, m, body_html, is_hub=False, extra_ld=[], asset_hashes=hashes)


def build_contact(root: Path, page: dict, pages_cfg: dict, game: dict, m: dict, hashes: dict) -> str:
    email = pages_cfg["contact_email"]
    meta = game["meta"]
    body_html = f"""  <main id="main-content" class="rts-main">
    <div class="rts-page-head">
      <h1>{esc(page['h1'])}</h1>
      <p class="rts-meta-line">
        <span>mywintercar.com · Updated {esc(page['updated'])}</span>
        <span class="rts-meta-pill">Corrections &amp; Code Tips · Ad-Free Trust Page</span>
      </p>
    </div>

    <section class="rts-section">
      <h2>Send Corrections or New Code Reports</h2>
      <p>If Driving Mania drops a new Realistic Truck Simulator code, adds a truck or game pass, or changes badge requirements, email us directly at <a href="mailto:{esc(email)}?subject=%5Bmywintercar.com%5D%20Realistic%20Truck%20Simulator%20Update">{esc(email)}</a>.</p>
      <p>Helpful details to include in your message:</p>
      <ul>
        <li>The exact code string, reward received, and date you redeemed it in Place ID {meta['place_id']}.</li>
        <li>Any updated Robux game pass price, newly added pass, or dealership truck cost you verified in-game.</li>
        <li>The page URL on mywintercar.com and the exact fact that needs correction.</li>
      </ul>
    </section>

    <section class="rts-section">
      <h2>Support Boundaries</h2>
      <p>We are an independent guide site, not Driving Mania or Roblox Support. Do not send your Roblox password, account recovery codes, or payment receipts. For billing issues, missing Robux passes, or moderation appeals, contact Roblox Support or the official <a href="{esc(meta['group_url'])}" target="_blank" rel="noopener noreferrer">Driving Mania community</a>.</p>
      <p>For domain-wide privacy details covering this section, review our <a href="/privacy#realistic-truck-simulator">Privacy Policy section</a>.</p>
    </section>
  </main>"""

    return render_shell(root, page, pages_cfg, game, m, body_html, is_hub=False, extra_ld=[], asset_hashes=hashes)


def update_privacy_html(root: Path) -> None:
    p = root / "privacy.html"
    txt = p.read_text(encoding="utf-8")
    sec_html = (
        '<section id="realistic-truck-simulator" class="content-section">'
        "<h2>Realistic Truck Simulator Guide Hub Section</h2>"
        "<p>Pages under <code>/realistic-truck-simulator/</code> follow this domain&rsquo;s analytics and advertising policy. "
        "Content guides under <code>/realistic-truck-simulator/</code> include Google Analytics (G-G0QRC4NKKP) and Google AdSense (ca-pub-8830315294299920); "
        "the section&rsquo;s <code>/realistic-truck-simulator/about/</code> and <code>/realistic-truck-simulator/contact/</code> pages exclude advertising loaders. "
        "Interactive game pass calculators and badge checklists run locally in your browser via <code>/assets/realistic-truck-simulator/rts.js</code> "
        "(badge ticks are stored only in your own browser localStorage and are never sent to any server). "
        "External links to Roblox are governed by Roblox Corporation&rsquo;s privacy policy.</p></section>"
    )
    existing_re = re.compile(r'<section id="realistic-truck-simulator" class="content-section">.*?</section>', re.S)
    if existing_re.search(txt):
        new_txt, n = existing_re.subn(sec_html, txt, count=1)
        if n != 1:
            raise RuntimeError("Failed to replace #realistic-truck-simulator section in privacy.html")
    else:
        marker = "</main>"
        if marker not in txt:
            raise RuntimeError("Missing </main> marker in privacy.html")
        new_txt = txt.replace(marker, sec_html + marker, 1)
    if new_txt != txt:
        write_preserve_eol(p, new_txt)


def update_home_more_games(root: Path, m: dict) -> None:
    entry = {
        "id": "realistic-truck-simulator",
        "href": "/realistic-truck-simulator/",
        "image": "/assets/realistic-truck-simulator/promo/rts-highway-sunset-hero.webp",
        "alt": "Red American semi hauling a white blue-striped trailer along a sunset coastal highway in Realistic Truck Simulator",
        "title": "Realistic Truck Simulator Guide Hub",
        "summary": (
            f"Roblox Driving Mania hub: live codes check ({m['active_code_count']} active + Eleven Games mix-up warning), "
            f"all {m['for_sale_pass_count']} game passes ({m['total_robux_fmt']} R$) planner, and {m['badge_count']}-badge Vanguard V9 tracker."
        ),
        "cta": "Open Realistic Truck Simulator Hub",
    }
    more_games_sync.upsert_more_game(root, entry)


def update_generate_sitemap_script(root: Path) -> None:
    p = root / "generate_sitemap.py"
    txt = p.read_text(encoding="utf-8")
    changed = False
    if "'/realistic-truck-simulator/': '0.9'" not in txt:
        old = "    '/hardpack-rally/': '0.9',"
        if old not in txt:
            raise RuntimeError("Expected '/hardpack-rally/' priority marker in generate_sitemap.py")
        txt = txt.replace(
            old,
            "    '/hardpack-rally/': '0.9',\n    '/realistic-truck-simulator/': '0.9',",
            1,
        )
        changed = True
    if "'/realistic-truck-simulator/about/': '0.5'" not in txt:
        old = "    '/hardpack-rally/contact/': '0.5',"
        if old not in txt:
            raise RuntimeError("Expected '/hardpack-rally/contact/' priority marker in generate_sitemap.py")
        txt = txt.replace(
            old,
            "    '/hardpack-rally/contact/': '0.5',\n    '/realistic-truck-simulator/about/': '0.5',\n    '/realistic-truck-simulator/contact/': '0.5',",
            1,
        )
        changed = True
    if "'realistic-truck-simulator'" not in txt:
        old = "for sub_dir in ['drift-boss', 'xtreme-city-drifting', 'hardpack-rally']:"
        if old not in txt:
            raise RuntimeError("Expected sub_dir list in generate_sitemap.py")
        txt = txt.replace(
            old,
            "for sub_dir in ['drift-boss', 'xtreme-city-drifting', 'hardpack-rally', 'realistic-truck-simulator']:",
            1,
        )
        changed = True
    if changed:
        write_preserve_eol(p, txt)


def update_sitemap(root: Path, pages_cfg: dict) -> None:
    p = root / "sitemap.xml"
    tree = ET.parse(p)
    root_el = tree.getroot()
    prefix = pages_cfg["site_origin"].rstrip("/") + "/realistic-truck-simulator/"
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
    prefix = "realistic-truck-simulator/"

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
        "id": "realistic-truck-simulator-ui",
        "enabled": True,
        "include": all_files,
        "exclude": [],
        "authorization": "Authorized 2026-12-28 by user command '/yanjiu Realistic Truck Simulator 目标老站:mywintercar.com(mywintercar.com/realistic-truck-simulator/)' (GAME_HUB); local UI script with verified 64-hex file_sha256.",
        "checks": [
            {
                "tag": "script",
                "location": "body",
                "count": 1,
                "attrs": {"src": f"/assets/realistic-truck-simulator/rts.js?v={js_hash}"},
                "boolean_attrs": ["defer"],
                "file_sha256": js_full_sha,
            }
        ],
    }

    existing_ui = [i for i, it in enumerate(cfg["integrations"]) if it["id"] == "realistic-truck-simulator-ui"]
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
    hub_html = (root / "realistic-truck-simulator" / "index.html").read_text(encoding="utf-8")
    if f"all {m['for_sale_pass_count']} Robux game passes ({m['total_robux_fmt']} R$ total)" not in hub_html:
        raise RuntimeError("Hub pass count/total mismatch")
    if f"all {m['badge_count']} badges" not in hub_html:
        raise RuntimeError("Hub badge count mismatch")
    if 'id="faq"' not in hub_html or "FAQPage" not in hub_html:
        raise RuntimeError("Hub missing visible #faq or FAQPage JSON-LD")

    passes_html = (root / "realistic-truck-simulator" / "gamepasses" / "index.html").read_text(encoding="utf-8")
    if f"Interactive Game Pass Database &amp; Robux Planner ({m['pass_count']} Listed)" not in passes_html:
        raise RuntimeError("Gamepasses H2 count mismatch")
    if f"{m['for_sale_pass_count']} On-Sale ({m['total_robux_fmt']} R$ Total)" not in passes_html:
        raise RuntimeError("Gamepasses pill Robux total mismatch")

    badges_html = (root / "realistic-truck-simulator" / "badges-and-progression" / "index.html").read_text(encoding="utf-8")
    if f"Interactive {m['badge_count']}-Badge Funnel &amp; Personal Checklist" not in badges_html:
        raise RuntimeError("Badges H2 count mismatch")
    if f"Showing {m['badge_count']} of {m['badge_count']} badges" not in badges_html:
        raise RuntimeError("Badges status line count mismatch")

    codes_html = (root / "realistic-truck-simulator" / "codes" / "index.html").read_text(encoding="utf-8")
    if f"{m['active_code_count']} active codes" not in codes_html:
        raise RuntimeError("Codes page active count mismatch")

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
        "theme": lf_hash(root, "/assets/realistic-truck-simulator/theme.css"),
        "hub": lf_hash(root, "/assets/realistic-truck-simulator/hub.css"),
        "js": lf_hash(root, "/assets/realistic-truck-simulator/rts.js"),
    }
    js_full_sha = raw_sha256(root, "/assets/realistic-truck-simulator/rts.js")

    builders = {
        "hub": build_hub,
        "codes": build_codes,
        "gamepasses": build_gamepasses,
        "badges": build_badges,
        "about": build_about,
        "contact": build_contact,
    }

    for pg in pages_cfg["pages"]:
        html_out = builders[pg["id"]](root, pg, pages_cfg, game, m, asset_hashes)
        write_lf(root / pg["file"], html_out)

    if sync_shared:
        update_privacy_html(root)
        update_home_more_games(root, m)
        update_generate_sitemap_script(root)
        update_sitemap(root, pages_cfg)
        update_integrations(root, pages_cfg, asset_hashes["js"], js_full_sha)

    verify_outputs(root, pages_cfg, game, m)
    return m


def run_self_test() -> None:
    pages_cfg = json.loads(DATA_PAGES.read_text(encoding="utf-8"))
    game = json.loads(DATA_GAME.read_text(encoding="utf-8"))

    # 3-axis mutation test: drop 1 on-sale pass (Custom Horns 49 R$), drop 1 badge (King of Deliveries), inject 1 active code
    mut_game = copy.deepcopy(game)
    mut_game["gamepasses"] = [p for p in mut_game["gamepasses"] if p["slug"] != "custom-horns"]
    mut_game["badges"] = [b for b in mut_game["badges"] if b["slug"] != "king-of-deliveries"]
    mut_game["codes"]["active"] = [
        {"code": "TESTHAUL2026", "reward": "$2,500 Cash", "added": "2026-12-28"}
    ]
    mut_m = compute_metrics(mut_game)
    if mut_m["for_sale_pass_count"] != 6 or mut_m["total_robux"] != 1594:
        raise RuntimeError(f"Mutation pass total mismatch: {mut_m}")
    if mut_m["badge_count"] != 11 or mut_m["rarest_badge_name"] != "Top Rig":
        raise RuntimeError(f"Mutation badge metrics mismatch: {mut_m}")
    if mut_m["active_code_count"] != 1:
        raise RuntimeError(f"Mutation active code count mismatch: {mut_m}")

    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        for rel in ("assets/guide-article-layout.css", "assets/realistic-truck-simulator"):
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

        hub_html = (tmp / "realistic-truck-simulator" / "index.html").read_text(encoding="utf-8")
        if "6 Passes" not in hub_html or "1,594 R$" not in hub_html or "11 Badges" not in hub_html or "1 Active" not in hub_html:
            raise RuntimeError("Mutation test failed: Hub metrics did not reflect mutated counts")
        if "King of Deliveries" in hub_html:
            raise RuntimeError("Mutation test failed: removed badge leaked into Hub")

        codes_html = (tmp / "realistic-truck-simulator" / "codes" / "index.html").read_text(encoding="utf-8")
        if "TESTHAUL2026" not in codes_html or 'data-copy-text="TESTHAUL2026"' not in codes_html:
            raise RuntimeError("Mutation test failed: active code row or copy button missing")

        passes_html = (tmp / "realistic-truck-simulator" / "gamepasses" / "index.html").read_text(encoding="utf-8")
        if "1,594 R$ Total" not in passes_html or "1,643" in passes_html:
            raise RuntimeError("Mutation test failed: Gamepasses did not update total Robux")

        badges_html = (tmp / "realistic-truck-simulator" / "badges-and-progression" / "index.html").read_text(encoding="utf-8")
        if "11-Badge Funnel" not in badges_html or "King of Deliveries" in badges_html:
            raise RuntimeError("Mutation test failed: Badges page leaked removed badge or stale count")

    print("build_realistic_truck_simulator.py --self-test PASS (3-axis pass/badge/code mutation assertions verified)")


def main() -> int:
    parser = argparse.ArgumentParser(description="Build Realistic Truck Simulator GAME_HUB pages and sync shared manifests.")
    parser.add_argument("--self-test", action="store_true", help="Run mutation self-tests without modifying repo files.")
    args = parser.parse_args()
    if args.self_test:
        run_self_test()
        return 0

    pages_cfg = json.loads(DATA_PAGES.read_text(encoding="utf-8"))
    game = json.loads(DATA_GAME.read_text(encoding="utf-8"))
    build_all(ROOT, pages_cfg, game, sync_shared=True)
    print(f"Built {len(pages_cfg['pages'])} Realistic Truck Simulator pages + synced privacy, index More Games, sitemap, and integrations.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
