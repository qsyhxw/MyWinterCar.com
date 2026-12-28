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


def pass_price(gp: dict) -> int:
    val = gp.get("price_robux")
    return int(val) if isinstance(val, (int, float)) else 0


def pass_price_fmt(gp: dict) -> str:
    if not gp.get("for_sale") or gp.get("price_robux") is None:
        return "Off-Sale"
    return f"{int(gp['price_robux']):,} R$"


def find_pass(game: dict, slug: str) -> dict | None:
    return next((p for p in game["gamepasses"] if p["slug"] == slug), None)


def find_badge(game: dict, slug: str) -> dict | None:
    return next((b for b in game["badges"] if b["slug"] == slug), None)


def compute_metrics(game: dict) -> dict:
    meta = game["meta"]
    passes = game["gamepasses"]
    for_sale_passes = [p for p in passes if p.get("for_sale") and p.get("price_robux") is not None]
    off_sale_passes = [p for p in passes if not p.get("for_sale") or p.get("price_robux") is None]
    total_robux = sum(pass_price(p) for p in for_sale_passes)
    min_pass = min(for_sale_passes, key=pass_price) if for_sale_passes else None
    max_pass = max(for_sale_passes, key=pass_price) if for_sale_passes else None

    badges = game["badges"]
    welcome_awarded = max((int(b["awarded"]) for b in badges if b["slug"] == "welcome"), default=1)
    rarest_badge = min(badges, key=lambda b: int(b["awarded"])) if badges else None
    top_rig_badge = find_badge(game, "top-rig")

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
        "min_robux": pass_price(min_pass) if min_pass else 0,
        "min_pass_name": min_pass["name"] if min_pass else "",
        "max_robux": pass_price(max_pass) if max_pass else 0,
        "max_pass_name": max_pass["name"] if max_pass else "",
        "badge_count": len(badges),
        "welcome_awarded": welcome_awarded,
        "rarest_badge_name": rarest_badge["name"] if rarest_badge else "",
        "rarest_badge_awarded": int(rarest_badge["awarded"]) if rarest_badge else 0,
        "rarest_badge_icon": rarest_badge["icon"] if rarest_badge else "/assets/realistic-truck-simulator/badges/badge-top-rig.webp",
        "top_rig_awarded": int(top_rig_badge["awarded"]) if top_rig_badge else 0,
        "like_ratio_fmt": f"{like_ratio:.1f}%",
        "active_code_count": len(active_codes),
        "code_status_short": f"{len(active_codes)} Active" if len(active_codes) > 0 else "0 Listed",
        "wrong_code_count": len(wrong_codes),
        "truck_count": len(game["confirmed_trucks"]),
        "visits_fmt": f"{int(meta['visits_snapshot']):,}",
        "playing_fmt": f"{int(meta['playing_snapshot']):,}",
        "group_members_fmt": f"{int(meta['group_members']):,}",
    }


def resolve_presets(game: dict) -> list[dict]:
    """Derive every budget preset's slugs, exact integer Robux sum, label, and note from live on-sale gamepasses."""
    for_sale = [p for p in game["gamepasses"] if p.get("for_sale") and p.get("price_robux") is not None]
    by_slug = {p["slug"]: p for p in for_sale}
    resolved = []
    for pr in game["budget_presets"]:
        if pr.get("select_all_for_sale"):
            slugs = [p["slug"] for p in for_sale]
            cost = sum(pass_price(by_slug[s]) for s in slugs)
            note = f"Selects all {len(slugs)} currently on-sale game passes ({cost:,} R$ total)."
        else:
            raw_slugs = pr.get("slugs", [])
            if raw_slugs:
                # Drop preset completely if any constituent pass is removed or taken off-sale
                if not all(s in by_slug for s in raw_slugs):
                    continue
                slugs = list(raw_slugs)
                cost = sum(pass_price(by_slug[s]) for s in slugs)
                names = [f"{by_slug[s]['name']} ({pass_price_fmt(by_slug[s])})" for s in slugs]
                note = "Selects " + " + ".join(names) + f" ({cost:,} R$ total)."
            else:
                slugs = []
                cost = 0
                note = pr["note"]
        label = f"{pr['label_base']} ({cost:,} R$)"
        resolved.append(
            {
                "id": pr["id"],
                "label": label,
                "slugs": slugs,
                "cost": cost,
                "note": note,
            }
        )
    return resolved


def fmt_tpl(text: str, m: dict) -> str:
    return text.format(
        pass_count=m["pass_count"],
        for_sale_pass_count=m["for_sale_pass_count"],
        off_sale_pass_count=m["off_sale_pass_count"],
        total_robux=m["total_robux"],
        total_robux_fmt=m["total_robux_fmt"],
        badge_count=m["badge_count"],
        active_code_count=m["active_code_count"],
        code_status_short=m["code_status_short"],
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
    if "role" in t or ("rare" in t and "ultra" not in t):
        return "rts-tag rts-tag-role"
    if "ultra" in t or "off" in t:
        return "rts-tag rts-tag-warn"
    return "rts-tag rts-tag-muted"


def build_hub_faq(game: dict, m: dict) -> list[dict]:
    meta = game["meta"]
    codes = game["codes"]
    p_x2 = find_pass(game, "x2-cash")
    p_k200 = find_pass(game, "k200-truck")
    p_pol = find_pass(game, "police-access")

    code_ans = (
        "No verifiable active codes were found in the Roblox experience description or Driving Mania community page as of {date}."
        .format(date=codes["checked_date"])
        + " Codes such as RTSBACK and MondayUpdate belong to Eleven Games' separate Roblox Truck Simulator."
        if m["active_code_count"] == 0
        else f"Yes. There are {m['active_code_count']} listed active codes as of {codes['checked_date']}. Check our Codes page for the copy table."
    )

    if p_x2 and p_k200:
        best_val_ans = (
            f"{p_x2['name']} ({pass_price_fmt(p_x2)}) permanently doubles cash from every delivery and stacks with the in-game 2x Cash boost. "
            f"{p_k200['name']} ({pass_price_fmt(p_k200)}) adds instant Heavy-load eligibility at any level with +10% pay per job."
        )
    elif p_x2:
        best_val_ans = f"{p_x2['name']} ({pass_price_fmt(p_x2)}) permanently doubles cash from every delivery and stacks with the in-game 2x Cash boost."
    else:
        best_val_ans = f"Compare all {m['for_sale_pass_count']} currently on-sale passes ({m['total_robux_fmt']} R$ total) in the Game Passes planner."

    police_ans = (
        f"According to the official store listing, joining the highway patrol to spawn a police car with flashing lights, pull trucks over, and carry a driver taser is tied to the {p_pol['name']} game pass ({pass_price_fmt(p_pol)})."
        if p_pol
        else "Check the Game Passes catalog for current highway patrol access rules."
    )

    rarest_line = (
        f"As of {meta['snapshot_date']}, {m['rarest_badge_name']} has the lowest total earner count at {m['rarest_badge_awarded']}."
        if m["rarest_badge_name"]
        else f"Snapshot checked {meta['snapshot_date']}."
    )

    return [
        {
            "q": "Are there any working Realistic Truck Simulator codes right now?",
            "a": code_ans,
        },
        {
            "q": "Why do RTSBACK, MondayUpdate, and Welcome not match Realistic Truck Simulator?",
            "a": f"Those codes come from historical lists for an older Roblox experience named Roblox Truck Simulator by Eleven Games. Driving Mania's Realistic Truck Simulator (Place ID {meta['place_id']}) is a separate experience created on {meta['created_date']}.",
        },
        {
            "q": f"How much do all {m['for_sale_pass_count']} Realistic Truck Simulator game passes cost in total?",
            "a": f"All {m['for_sale_pass_count']} currently on-sale passes total {m['total_robux_fmt']} Robux, ranging from {m['min_robux']:,} R$ ({m['min_pass_name']}) to {m['max_robux']:,} R$ ({m['max_pass_name']}). The Starter Pack is currently listed off-sale in the public Roblox catalog.",
        },
        {
            "q": "Which Realistic Truck Simulator game pass focuses on delivery cash?",
            "a": best_val_ans,
        },
        {
            "q": "Does joining the Police force require a game pass?",
            "a": police_ans,
        },
        {
            "q": "Does Realistic Truck Simulator support multiplayer convoys with friends?",
            "a": f"Yes. Public servers hold up to {meta['max_players']} players, and Driving Mania's official description highlights teaming up with friends to organize convoys across the map.",
        },
        {
            "q": f"How many badges are in Realistic Truck Simulator and which has the fewest earners?",
            "a": f"There are {m['badge_count']} official badges in the Roblox API catalog. {rarest_line}",
        },
        {
            "q": "What platforms can play Realistic Truck Simulator by Driving Mania?",
            "a": f"It runs free inside the Roblox client on PC, Mac, iOS, Android, and supported Roblox consoles via Place ID {meta['place_id']}. There is no separate standalone Android APK or Steam build.",
        },
    ]


def build_codes_faq(game: dict, m: dict) -> list[dict]:
    meta = game["meta"]
    codes = game["codes"]
    p_x2 = find_pass(game, "x2-cash")
    x2_bit = (
        f" If you spend Robux, {p_x2['name']} ({pass_price_fmt(p_x2)}) permanently doubles delivery payouts and stacks with the in-game 2x Cash boost."
        if p_x2
        else ""
    )
    return [
        {
            "q": "Are there verified Realistic Truck Simulator codes by Driving Mania today?",
            "a": (
                f"No verifiable active codes were found in checked official sources (the Roblox experience description and Driving Mania community page) as of {codes['checked_date']}. Driving Mania's official description tells players to stay tuned for new codes, updates, and announcements through their social networks."
                if m["active_code_count"] == 0
                else f"Yes, {m['active_code_count']} listed active codes are shown in the table above as of {codes['checked_date']}."
            ),
        },
        {
            "q": "Why do RTSBACK and ElevenGames show up in search results?",
            "a": f"RTSBACK, MondayUpdate, Welcome, and ElevenGames come from code lists for a separate Roblox experience called Roblox Truck Simulator by Eleven Games. Check that your experience page shows Driving Mania and Place ID {meta['place_id']}.",
        },
        {
            "q": "Where does Driving Mania point players for code announcements?",
            "a": f"The official Roblox experience description (Place ID {meta['place_id']}) directs players to stay tuned through Driving Mania's social networks and community page ({m['group_members_fmt']} members).",
        },
        {
            "q": "How can you build cash while no promo codes are listed?",
            "a": f"Focus on clean 5-star deliveries and Perfect Park drops to upgrade trucks and reach oversize contracts.{x2_bit}",
        },
    ]


def build_passes_faq(game: dict, m: dict) -> list[dict]:
    p_x2 = find_pass(game, "x2-cash")
    p_k200 = find_pass(game, "k200-truck")
    p_over = find_pass(game, "max-oversize")
    items = []
    if p_x2:
        items.append(
            {
                "q": f"Does the {p_x2['name']} game pass stack with the 2x Cash boost?",
                "a": f"Yes. The official {p_x2['name']} ({pass_price_fmt(p_x2)}) pass description explicitly states that permanent double delivery cash stacks with the 2x Cash boost.",
            }
        )
    if p_k200:
        items.append(
            {
                "q": f"What does the {p_k200['name']} pass unlock for {pass_price_fmt(p_k200)}?",
                "a": f"The official {p_k200['name']} ({pass_price_fmt(p_k200)}) listing grants the Kestrel K200 long-nose flagship at any driver level with zero in-game cash cost, Heavy-load capability, and +10% payout on every job.",
            }
        )
    if p_over:
        items.append(
            {
                "q": f"What cargo does the {p_over['name']} game pass unlock?",
                "a": f"{p_over['name']} ({pass_price_fmt(p_over)}) unlocks Max Oversize contracts at any driver level, including whole houses, space rockets, cranes, and jets.",
            }
        )
    p_starter = find_pass(game, "starter-pack")
    if p_starter:
        if p_starter.get("for_sale") and p_starter.get("price_robux") is not None:
            items.append(
                {
                    "q": f"How much is the {p_starter['name']} bundle?",
                    "a": f"{p_starter['name']} is currently on sale for {pass_price_fmt(p_starter)} (updated {p_starter.get('updated_utc', p_starter['updated'])}): {p_starter['official_summary']}",
                }
            )
        else:
            items.append(
                {
                    "q": f"Why is the {p_starter['name']} not purchasable on the Roblox game pass page?",
                    "a": f"Driving Mania created {p_starter['name']} ({p_starter['official_summary']}) on {p_starter['created']} (last updated {p_starter.get('updated_utc', p_starter['updated'])}), and the public Roblox Game Pass API currently marks it Off-Sale with price null.",
                }
            )
    return items


def build_badges_faq(game: dict, m: dict) -> list[dict]:
    meta = game["meta"]
    return [
        {
            "q": "How do you unlock the Top Rig badge in Realistic Truck Simulator?",
            "a": f"The official Top Rig badge requirement is owning the Vanguard V9 truck. In the {meta['snapshot_date']} Roblox API snapshot, {m['top_rig_awarded']} players held this badge.",
        },
        {
            "q": "How many map areas do you need for the Explorer badge?",
            "a": f"Explorer requires discovering all {meta['map_areas_count']} areas of the map. Taking jobs toward unvisited regions and refilling diesel along long corridors helps cover all {meta['map_areas_count']} zones.",
        },
        {
            "q": "Why does the Welcome badge mention HOOK - Haul & Deliver?",
            "a": f"HOOK - Haul & Deliver is the subtitle written inside the Welcome! badge description when Driving Mania published the {m['badge_count']}-badge set on December 25, 2026 under Realistic Truck Simulator (Universe 10781870366).",
        },
        {
            "q": f"Do any of the {m['badge_count']} official badge descriptions require Robux game passes?",
            "a": f"None of the {m['badge_count']} official badge descriptions list a Robux pass requirement (such as Police Access or audio passes); every badge tracks joining the game (Welcome!), deliveries, parking, customization, earnings, map discovery, or owning the Vanguard V9.",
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
    footer_tagline = fmt_tpl(pages_cfg["footer"]["tagline"], m)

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
          <p>{esc(footer_tagline)}</p>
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
    p_x2 = find_pass(game, "x2-cash")
    p_inf = find_pass(game, "infinite-fuel")
    p_over = find_pass(game, "max-oversize")
    p_k200 = find_pass(game, "k200-truck")
    p_pol = find_pass(game, "police-access")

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
        "Yellow cab-over diesel tanker truck on a coastal mountain road bend in Realistic Truck Simulator",
        eager=True,
    )

    icon_codes = img_tag(root, "/assets/realistic-truck-simulator/passes/pass-x2-cash.webp", "", cls="rts-item-icon")
    icon_passes = img_tag(root, "/assets/realistic-truck-simulator/passes/pass-k200-truck.webp", "", cls="rts-item-icon")
    icon_badges = img_tag(root, "/assets/realistic-truck-simulator/badges/badge-top-rig.webp", "", cls="rts-item-icon")
    icon_police = img_tag(root, "/assets/realistic-truck-simulator/passes/pass-police-access.webp", "", cls="rts-item-icon-sm")
    icon_oversize = img_tag(root, "/assets/realistic-truck-simulator/passes/pass-max-oversize.webp", "", cls="rts-item-icon-sm")
    icon_explorer = img_tag(root, "/assets/realistic-truck-simulator/badges/badge-explorer.webp", "", cls="rts-item-icon-sm")

    code_tile_val = f"{m['active_code_count']} Listed" if m["active_code_count"] > 0 else "0 Listed"

    pass_card_parts = []
    for p in (p_x2, p_inf, p_over, p_k200, p_pol):
        if p:
            pass_card_parts.append(f"{p['name']} ({pass_price_fmt(p)})")
    pass_card_summary = (
        "Compare " + ", ".join(pass_card_parts) + ", and the off-sale Starter Pack."
        if pass_card_parts
        else f"Compare all {m['for_sale_pass_count']} on-sale game passes ({m['total_robux_fmt']} R$ total) in the budget calculator."
    )

    income_combo_tag = (
        f"{pass_price_fmt(p_x2)} + {pass_price_fmt(p_k200)} = {pass_price(p_x2) + pass_price(p_k200):,} R$"
        if (p_x2 and p_k200)
        else f"{m['total_robux_fmt']} R$ On-Sale Total"
    )
    police_kicker = f"{pass_price_fmt(p_pol)} · Highway Patrol" if p_pol else "Highway Patrol"
    oversize_kicker = f"{pass_price_fmt(p_over)} · Heavy Loads" if p_over else "Heavy Loads"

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
          <span class="rts-hero-eyebrow">Unofficial Roblox Guide</span>
          <h1>{esc(page['h1'])}</h1>
          <p class="rts-hero-lead">Dispatch guide for Driving Mania&rsquo;s Realistic Truck Simulator (Place ID {meta['place_id']}): checked codes status, all {m['for_sale_pass_count']} Robux game passes ({m['total_robux_fmt']} R$ total), and all {m['badge_count']} badges.</p>
          <p class="rts-hero-status">
            <span>Roblox (Free)</span>
            <span>By {esc(meta['group_name'])}</span>
            <span>Game Updated {esc(meta['last_game_update'])}</span>
            <span>Guide Updated {esc(page['updated'])}</span>
          </p>
          <div class="rts-hero-actions">
            <a class="rts-btn rts-btn-primary" href="/realistic-truck-simulator/codes/">Check Codes ({esc(m['code_status_short'])})</a>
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
          <p>Jump straight into checked code status, Robux pass comparisons, or the {m['badge_count']}-badge progression tracker.</p>
        </div>
        <div class="rts-dispatch-grid">
          <div class="rts-featured-stack">
            <a class="rts-task-card is-featured" href="/realistic-truck-simulator/codes/">
              {icon_codes}
              <div class="rts-task-card-body">
                <span class="rts-task-kicker">Updated {esc(game['codes']['checked_date'])} · {esc(m['code_status_short'])}</span>
                <h3>Realistic Truck Simulator Codes &amp; Mix-Up Check</h3>
                <p>Checked code status plus why RTSBACK and MondayUpdate belong to Eleven Games&rsquo; separate Roblox Truck Simulator rather than Driving Mania&rsquo;s experience.</p>
              </div>
            </a>
            <a class="rts-task-card is-featured" href="/realistic-truck-simulator/gamepasses/">
              {icon_passes}
              <div class="rts-task-card-body">
                <span class="rts-task-kicker">Interactive Robux Planner · {m['for_sale_pass_count']} On-Sale Passes</span>
                <h3>Game Passes Tier &amp; Robux Budget Calculator</h3>
                <p>{esc(pass_card_summary)}</p>
              </div>
            </a>
          </div>
          <div class="rts-compact-stack">
            <a class="rts-task-card" href="/realistic-truck-simulator/badges-and-progression/">
              {icon_badges}
              <div class="rts-task-card-body">
                <span class="rts-task-kicker">{m['badge_count']} Badges · Checklist</span>
                <h3>Badges &amp; Vanguard V9 Tracker</h3>
                <p>Track all {m['badge_count']} badges with official earner totals from Welcome! down to {esc(m['rarest_badge_name'])}.</p>
              </div>
            </a>
            <a class="rts-task-card" href="/realistic-truck-simulator/gamepasses/?pass=police-access#pass-table">
              {icon_police}
              <div class="rts-task-card-body">
                <span class="rts-task-kicker">{esc(police_kicker)}</span>
                <h3>Police Access &amp; Taser Role</h3>
                <p>Official highway patrol cruiser, flashing lights, traffic stops, and taser details on {meta['max_players']}-player servers.</p>
              </div>
            </a>
            <a class="rts-task-card" href="/realistic-truck-simulator/gamepasses/?pass=max-oversize#pass-table">
              {icon_oversize}
              <div class="rts-task-card-body">
                <span class="rts-task-kicker">{esc(oversize_kicker)}</span>
                <h3>Max Oversize Cargo Jobs</h3>
                <p>Haul whole houses, space rockets, cranes, and jets at any driver level via the Max Oversize pass.</p>
              </div>
            </a>
            <a class="rts-task-card" href="/realistic-truck-simulator/badges-and-progression/?diff=Ultra+Rare#badge-table">
              {icon_explorer}
              <div class="rts-task-card-body">
                <span class="rts-task-kicker">Ultra Rare · {meta['map_areas_count']} Areas</span>
                <h3>Explorer &amp; Endgame Milestones</h3>
                <p>Filter the rarest badges: all {meta['map_areas_count']} map areas, Vanguard V9 ({m['top_rig_awarded']} earners), and {esc(m['rarest_badge_name'])}.</p>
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
                <h3>Codes Status: {esc(m['code_status_short'])}</h3>
                <span class="rts-tag rts-tag-warn">Beware Eleven Games Codes</span>
              </div>
            </div>
            <p>No verifiable active codes were found in the official Roblox description or Driving Mania group on {esc(game['codes']['checked_date'])}. Older codes like RTSBACK and ElevenGames belong to a separate Roblox title.</p>
            <a class="rts-preview-link" href="/realistic-truck-simulator/codes/">Open full codes tracker &rarr;</a>
          </div>
          <div class="rts-preview-card">
            <div class="rts-preview-top">
              {img_tag(root, "/assets/realistic-truck-simulator/passes/pass-k200-truck.webp", "", cls="rts-item-icon-sm")}
              <div>
                <h3>Income Focus: X2 Cash + K200</h3>
                <span class="rts-tag rts-tag-best">{esc(income_combo_tag)}</span>
              </div>
            </div>
            <p>X2 Cash doubles every delivery payout forever and stacks with the 2x Cash boost. Kestrel K200 adds Heavy loads and +10% job pay at any level.</p>
            <a class="rts-preview-link" href="/realistic-truck-simulator/gamepasses/?cat=income#pass-table">Filter all income passes &rarr;</a>
          </div>
          <div class="rts-preview-card">
            <div class="rts-preview-top">
              {img_tag(root, m['rarest_badge_icon'], "", cls="rts-item-icon-sm")}
              <div>
                <h3>Lowest Earner Badge: {esc(m['rarest_badge_name'])}</h3>
                <span class="rts-tag rts-tag-role">{m['rarest_badge_awarded']} Total Earners</span>
              </div>
            </div>
            <p>Over 368K players hold First Delivery, while fewer than 600 hold Explorer (all {meta['map_areas_count']} map areas) and {m['top_rig_awarded']} hold Top Rig (Vanguard V9).</p>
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
        <p>Realistic Truck Simulator puts you in an {meta['max_players']}-player Roblox server where you pick cargo jobs, haul trailers across {meta['map_areas_count']} map areas, refuel diesel on route, and park trailers cleanly to earn 5-star payouts and driver levels. You can also organize multiplayer convoys with friends or switch to highway patrol with Police Access.</p>
        <ol>
          <li><strong>Pick an early contract and complete First Delivery:</strong> Start with standard freight to get comfortable with trailer swing and stopping distance before hauling oversize cargo.</li>
          <li><strong>Aim for Perfect Park and Five-Star Driver:</strong> Line up straight before entering the drop bay so your trailer lands cleanly inside the marked lines.</li>
          <li><strong>Monitor diesel on long routes:</strong> Trucks consume diesel over distance, so refuel before long highway legs unless you own Infinite Fuel.</li>
          <li><strong>Upgrade and customize your rig:</strong> Buying your first new truck triggers New Wheels, and customizing an owned truck triggers Custom Ride.</li>
          <li><strong>Build driver levels for Heavy and Max Oversize contracts:</strong> Higher-tier hauls help build toward the $100,000 Money Maker milestone and the Vanguard V9.</li>
        </ol>
        <h3>Officially Named Trucks ({m['truck_count']} Confirmed in Public Store &amp; Badge Data)</h3>
        <div class="rts-card-grid">
{chr(10).join(truck_cards)}
        </div>
        <p>Check the official <a href="{esc(meta['group_url'])}" target="_blank" rel="noopener noreferrer">Driving Mania Roblox group</a> ({esc(m['group_members_fmt'])} members) for future vehicle updates and community announcements.</p>
      </section>

      <section class="rts-section" id="disambiguation">
        <h2>Which Realistic Truck Simulator Is This?</h2>
        <p>Search results mix several Roblox and PC trucking titles under nearly identical names. Check this quick table so you match Place ID {meta['place_id']} before looking up codes or passes.</p>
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
    p_x2 = find_pass(game, "x2-cash")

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
            '                <td><strong>No verified active codes</strong></td>\n'
            '                <td>No active promo code was found in Driving Mania&rsquo;s checked Roblox experience description or community page.</td>\n'
            f'                <td>{esc(codes["checked_date"])}</td>\n'
            f'                <td><span class="rts-tag rts-tag-warn">0 Listed</span></td>\n'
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

    x2_note = (
        f"If you spend Robux, {p_x2['name']} ({pass_price_fmt(p_x2)}) permanently doubles delivery payouts and stacks with the in-game 2x Cash boost."
        if p_x2
        else "Check our Game Passes planner for current cash multiplier options."
    )

    body_html = f"""  <main id="main-content" class="rts-main">
{crumb_html}
    <div class="rts-page-head">
      <h1>{esc(page['h1'])}</h1>
      <p class="rts-meta-line">
        <span>mywintercar.com · Updated {esc(page['updated'])}</span>
        <span class="rts-meta-pill">{esc(m['code_status_short'])} in checked Roblox sources · {esc(codes['checked_date'])}</span>
        <span class="rts-meta-pill">Place ID {meta['place_id']}</span>
      </p>
      <div class="rts-answer-box">
        <p><strong>Direct answer:</strong> As of {esc(codes['checked_date'])}, <strong>{m['active_code_count']} active Realistic Truck Simulator codes</strong> were found in checked official sources (the Roblox experience description and Driving Mania community page). Driving Mania&rsquo;s description tells players to stay tuned for new codes via their social networks, while older codes circulating online (<code>RTSBACK</code>, <code>MondayUpdate</code>, <code>Welcome</code>, <code>ElevenGames</code>) belong to Eleven Games&rsquo; separate Roblox Truck Simulator.</p>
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
      <a href="#wrong-game-codes">Wrong-Game Codes</a>
      <a href="#official-channels">Official Channels</a>
      <a href="#free-cash-plan">Earn Cash Without Codes</a>
      <a href="#faq">FAQ</a>
    </nav>

    <section id="wrong-game-codes" class="rts-section">
      <h2>Codes Listed for a Different Game ({m['wrong_code_count']} Common Mix-Ups)</h2>
      <p>Because Driving Mania&rsquo;s Realistic Truck Simulator entered Roblox&rsquo;s Up-and-Coming chart on December 27, 2026, many search results still surface historical code lists for <strong>Roblox Truck Simulator by Eleven Games</strong>. Every entry below belongs to that separate experience rather than Place ID {meta['place_id']}.</p>
      <div class="rts-table-wrap">
        <table class="rts-table">
          <thead>
            <tr>
              <th>Code Seen Online</th>
              <th>Claimed Reward</th>
              <th>Actual Game</th>
              <th>Why It Does Not Match</th>
            </tr>
          </thead>
          <tbody>
{chr(10).join(wrong_rows)}
          </tbody>
        </table>
      </div>
    </section>

    <section id="official-channels" class="rts-section">
      <h2>Official Channels Mentioned by Driving Mania</h2>
      <p>Before trying a code from a list or video, verify that you are opening Driving Mania&rsquo;s experience (Place ID {meta['place_id']}) rather than an older identically named title:</p>
      <p class="rts-copy-row">
        <span>Official Place ID:</span>
        <span id="rts-place-id" class="rts-code-chip">{meta['place_id']}</span>
        <button type="button" class="rts-btn rts-btn-secondary rts-btn-sm" data-copy-text="{meta['place_id']}" data-copy-target="rts-place-id">Copy Place ID</button>
      </p>
      <ol>
        <li>Check the <a href="{esc(meta['canonical_roblox_url'])}" target="_blank" rel="noopener noreferrer">official Realistic Truck Simulator Roblox page</a> description, where Driving Mania notes that new codes, updates, and announcements are shared through their social networks.</li>
        <li>Follow the <a href="{esc(meta['group_url'])}" target="_blank" rel="noopener noreferrer">Driving Mania community group</a> ({esc(m['group_members_fmt'])} members, owned by {esc(meta['group_owner'])}) for official social links and update posts.</li>
        <li>When Driving Mania publishes verified codes in official channels, we will add them to the top copy table with their listed rewards.</li>
      </ol>
      <figure class="rts-figure">
        {store_img}
        <figcaption>Official Roblox experience listing for Realistic Truck Simulator (Driving Mania, Place ID {meta['place_id']}).</figcaption>
      </figure>
    </section>

    <section id="free-cash-plan" class="rts-section">
      <h2>Earning Cash While No Promo Codes Are Listed</h2>
      <p>Without starter promo codes, delivery earnings come from completing contracts cleanly and scaling up to heavier loads.</p>
      <div class="rts-card-grid">
        <article class="rts-card">
          <div class="rts-icon-cell" style="margin-bottom:0.5rem;">
            {money_icon}
            <h3>Free-to-Play Delivery Loop</h3>
          </div>
          <p>Prioritize undamaged runs and centered trailer drops to lock in 5-star payouts and build toward oversize contracts. Track your $100,000 Money Maker milestone on our <a href="/realistic-truck-simulator/badges-and-progression/">Badges &amp; Progression tracker</a>.</p>
        </article>
        <article class="rts-card">
          <div class="rts-icon-cell" style="margin-bottom:0.5rem;">
            {x2_icon}
            <h3>Paid Multipliers That Stack</h3>
          </div>
          <p>{esc(x2_note)} Compare every pass in our <a href="/realistic-truck-simulator/gamepasses/">Game Passes planner</a>.</p>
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
    presets = resolve_presets(game)
    faq_items = build_passes_faq(game, m)
    crumb_html, crumb_ld = render_breadcrumb(pages_cfg, page)

    p_x2 = find_pass(game, "x2-cash")
    p_inf = find_pass(game, "infinite-fuel")
    p_over = find_pass(game, "max-oversize")
    p_k200 = find_pass(game, "k200-truck")
    p_pol = find_pass(game, "police-access")
    p_rad = find_pass(game, "truck-radio")
    p_horn = find_pass(game, "custom-horns")

    preset_buttons = []
    for pr in presets:
        preset_buttons.append(
            f'          <button type="button" class="rts-preset-btn" aria-pressed="false" '
            f'data-preset-slugs="{esc(",".join(pr["slugs"]))}" data-preset-note="{esc(pr["note"])}">{esc(pr["label"])}</button>'
        )

    pass_rows = []
    for order_idx, gp in enumerate(passes):
        p_icon = img_tag(root, gp["icon"], "", cls="rts-item-icon-sm")
        price_disp = pass_price_fmt(gp)
        price_num = pass_price(gp)
        cb_disabled = "" if (gp.get("for_sale") and gp.get("price_robux") is not None) else " disabled"
        cb_label = f"Select {gp['name']} ({price_disp})"
        pass_rows.append(
            f'              <tr id="pass-{esc(gp["slug"])}" data-slug="{esc(gp["slug"])}" '
            f'data-name="{esc(gp["name"])}" data-category="{esc(gp["category"])}" '
            f'data-price="{price_num}" data-for-sale="{"true" if gp.get("for_sale") else "false"}" '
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

    # Dynamic answer summary & buying tier items (zero hardcoded prices or dangling anchors)
    ans_parts = []
    if p_x2:
        ans_parts.append(
            f"Start with <strong>{esc(p_x2['name'])} ({esc(pass_price_fmt(p_x2))})</strong> for permanent doubled delivery cash that stacks with the in-game 2x Cash boost"
        )
    if p_k200:
        ans_parts.append(
            f"add <strong>{esc(p_k200['name'])} ({esc(pass_price_fmt(p_k200))})</strong> if you want instant Heavy loads and +10% job pay at any level"
        )
    ans_lead = ", then ".join(ans_parts) + "." if ans_parts else f"Compare all {m['for_sale_pass_count']} currently on-sale passes ({m['total_robux_fmt']} R$ total) below."
    if p_pol:
        ans_lead += f" Buy <strong>{esc(p_pol['name'])} ({esc(pass_price_fmt(p_pol))})</strong> strictly for highway-patrol roleplay—its official description lists patrol tools rather than freight payout bonuses."

    tier_li = []
    if p_x2:
        tier_li.append(
            f'        <li><strong>Cash Multiplier — <a href="#pass-{esc(p_x2["slug"])}">{esc(p_x2["name"])} ({esc(pass_price_fmt(p_x2))})</a>:</strong> Permanently doubles delivery cash and stacks with the in-game 2x Cash boost, accelerating earnings toward $100,000 Money Maker and truck upgrades.</li>'
        )
    if p_x2 and p_k200:
        combo_cost = pass_price(p_x2) + pass_price(p_k200)
        tier_li.append(
            f'        <li><strong>Income + Heavy Rig ({combo_cost:,} R$) — {esc(p_x2["name"])} + <a href="#pass-{esc(p_k200["slug"])}">{esc(p_k200["name"])} ({esc(pass_price_fmt(p_k200))})</a>:</strong> Grants the Kestrel K200 long-nose flagship at any level with zero in-game cash cost, Heavy-load capability, and a +10% job payout bonus.</li>'
        )
    elif p_k200:
        tier_li.append(
            f'        <li><strong>Heavy Rig — <a href="#pass-{esc(p_k200["slug"])}">{esc(p_k200["name"])} ({esc(pass_price_fmt(p_k200))})</a>:</strong> Grants the Kestrel K200 long-nose flagship at any level with Heavy-load capability and +10% job pay.</li>'
        )
    if p_inf:
        tier_li.append(
            f'        <li><strong>Long-Haul Comfort — <a href="#pass-{esc(p_inf["slug"])}">{esc(p_inf["name"])} ({esc(pass_price_fmt(p_inf))})</a>:</strong> Keeps every truck at a full diesel tank forever—convenient while touring all {meta["map_areas_count"]} map areas on our <a href="/realistic-truck-simulator/badges-and-progression/">Badges &amp; Progression page</a>.</li>'
        )
    audio_links = []
    if p_rad:
        audio_links.append(f'<a href="#pass-{esc(p_rad["slug"])}">{esc(p_rad["name"])} ({esc(pass_price_fmt(p_rad))})</a>')
    if p_horn:
        audio_links.append(f'<a href="#pass-{esc(p_horn["slug"])}">{esc(p_horn["name"])} ({esc(pass_price_fmt(p_horn))})</a>')
    if audio_links:
        tier_li.append(
            f'        <li><strong>Audio Cosmetics — {" &amp; ".join(audio_links)}:</strong> Cosmetic sound passes supporting custom Roblox audio IDs; save these for after progression passes.</li>'
        )

    role_cards = []
    if p_over:
        role_cards.append(
            '        <article class="rts-card">\n'
            f'          <h3><a href="#pass-{esc(p_over["slug"])}">{esc(p_over["name"])} ({esc(pass_price_fmt(p_over))})</a></h3>\n'
            '          <p>Unlocks Max Oversize contracts at any driver level: <strong>whole houses, space rockets, cranes, and jets</strong>. Best if you want oversize spectacles without leveling first.</p>\n'
            "        </article>"
        )
    if p_pol:
        role_cards.append(
            '        <article class="rts-card">\n'
            f'          <h3><a href="#pass-{esc(p_pol["slug"])}">{esc(p_pol["name"])} ({esc(pass_price_fmt(p_pol))})</a></h3>\n'
            '          <p>Lets you spawn a highway patrol car with flashing lights, pull other truckers over, and carry a taser that stops drivers in their tracks. Buy this strictly for multiplayer roleplay with friends.</p>\n'
            "        </article>"
        )

    empty_note = f"No Robux passes selected; none of the {m['badge_count']} official badge descriptions require Robux passes."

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
        <p><strong>Best buy order:</strong> {ans_lead}</p>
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
          <div id="rts-budget-note" data-empty-note="{esc(empty_note)}" style="font-size:0.86rem;color:#d6e4f3;margin-top:0.2rem;">{esc(empty_note)}</div>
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
      <h2>Game Pass Value Breakdown</h2>
      <ul>
{chr(10).join(tier_li)}
      </ul>
    </section>

    <section id="police-and-oversize" class="rts-section">
      <h2>Police Access vs Max Oversize: Roleplay vs Cargo</h2>
      <div class="rts-card-grid">
{chr(10).join(role_cards)}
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
        <p><strong>Progression snapshot:</strong> None of the <strong>{m['badge_count']} official badge descriptions</strong> list a Robux pass requirement. Five early badges exceed a 50% cumulative ratio (<code>Awarded &divide; Welcome! awarded</code>), then earner counts drop sharply at <strong>Custom Ride</strong>, <strong>Heavy Hauler</strong>, <strong>Explorer ({meta['map_areas_count']} map areas)</strong>, <strong>Top Rig (Vanguard V9)</strong>, and <strong>{esc(m['rarest_badge_name'])}</strong> ({m['rarest_badge_awarded']} earners).</p>
      </div>
    </div>

    <nav class="rts-toc" aria-label="On this page">
      <a href="#badge-table">All {m['badge_count']} Badges Tracker</a>
      <a href="#confirmed-trucks">Confirmed Trucks</a>
      <a href="#hardest-milestones">Key Milestone Tips</a>
      <a href="#faq">FAQ</a>
    </nav>

    <section id="badge-table" class="rts-section" data-rts-badge-tool>
      <h2>Interactive {m['badge_count']}-Badge Funnel &amp; Personal Checklist</h2>
      <p>Check off badges as you earn them—your checklist saves locally in your browser. Ratio column equals each badge&rsquo;s cumulative earners divided by the {m['welcome_awarded']:,} cumulative Welcome! earners (Roblox API snapshot {esc(meta['snapshot_utc'])}; cumulative ratio, not single-session cohort retention).</p>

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
            <option value="easiest">Most earners first</option>
            <option value="rarest">Fewest earners first</option>
            <option value="momentum">24h gain (highest first)</option>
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
              <th>Awarded / Welcome!</th>
              <th>How to Unlock</th>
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
      <p>Driving Mania&rsquo;s public Roblox store and badge catalog confirm three specific truck models by name. Full in-game dealership pricing for every intermediate rig will be added once verified.</p>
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
      <h2>Practical Tips for the Rarest Milestones</h2>
      <ol>
        <li><strong><a href="#badge-custom-ride">Custom Ride</a> &amp; <a href="#badge-perfect-park">Perfect Park</a>:</strong> Apply a customization change to an owned truck early so you do not miss Custom Ride. For Perfect Park, straighten your cab and trailer before backing slowly inside the bay lines.</li>
        <li><strong><a href="#badge-heavy-hauler">Heavy Hauler</a> &amp; <a href="#badge-money-maker">Money Maker ($100,000)</a>:</strong> Step into oversize hauls once unlocked through progression, or compare optional passes like <a href="/realistic-truck-simulator/gamepasses/?pass=max-oversize#pass-table">Max Oversize</a> and <a href="/realistic-truck-simulator/gamepasses/?pass=x2-cash#pass-table">X2 Cash</a> in our planner.</li>
        <li><strong><a href="#badge-explorer">Explorer ({meta['map_areas_count']} Map Areas)</a>:</strong> Repeating one highway corridor leaves outer zones undiscovered—pick deliveries heading into unvisited regions and top up diesel along the way.</li>
        <li><strong><a href="#badge-top-rig">Top Rig (Vanguard V9)</a> &amp; High-Count Delivery Milestones:</strong> Keep your focus aligned to your goal—repeat shorter jobs when counting toward 25 or 100 deliveries, and prioritize higher-paying hauls when saving cash for the Vanguard V9.</li>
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
        <li><a href="/realistic-truck-simulator/codes/">Codes Tracker</a> — Checked code status and Eleven Games mix-up warnings.</li>
        <li><a href="/realistic-truck-simulator/gamepasses/">Game Passes &amp; Robux Planner</a> — Interactive budget calculator for all {m['for_sale_pass_count']} on-sale passes and the off-sale Starter Pack.</li>
        <li><a href="/realistic-truck-simulator/badges-and-progression/">Badges &amp; Progression</a> — {m['badge_count']}-badge cumulative ratio table and local checklist.</li>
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
            f"Roblox Driving Mania hub: checked codes status ({m['code_status_short']} + Eleven Games mix-up warning), "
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
    if f"Full On-Sale Store ({m['total_robux_fmt']} R$)" not in passes_html:
        raise RuntimeError("Full On-Sale Store preset label mismatch")

    badges_html = (root / "realistic-truck-simulator" / "badges-and-progression" / "index.html").read_text(encoding="utf-8")
    if f"Interactive {m['badge_count']}-Badge Funnel &amp; Personal Checklist" not in badges_html:
        raise RuntimeError("Badges H2 count mismatch")
    if f"Showing {m['badge_count']} of {m['badge_count']} badges" not in badges_html:
        raise RuntimeError("Badges status line count mismatch")

    codes_html = (root / "realistic-truck-simulator" / "codes" / "index.html").read_text(encoding="utf-8")
    if f"{m['code_status_short']} in checked Roblox sources" not in codes_html:
        raise RuntimeError("Codes page status pill mismatch")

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

    # 4-axis mutation test:
    # 1) remove Custom Horns (49 R$)
    # 2) add a brand-new 10 R$ on-sale pass (verify Full On-Sale Store preset label & slugs stay 100% synced)
    # 3) reprice X2 Cash from 99 R$ -> 120 R$ (verify zero stale '99 R$' anywhere in generated outputs)
    # 4) remove King of Deliveries badge & inject 1 active promo code
    mut_game = copy.deepcopy(game)
    mut_game["gamepasses"] = [p for p in mut_game["gamepasses"] if p["slug"] != "custom-horns"]
    for p in mut_game["gamepasses"]:
        if p["slug"] == "x2-cash":
            p["price_robux"] = 120
    mut_game["gamepasses"].append(
        {
            "slug": "test-decal-pack",
            "id": 9999999991,
            "name": "Test Decal Pack",
            "for_sale": True,
            "price_robux": 10,
            "category": "cosmetic",
            "category_label": "Audio & Cosmetic",
            "priority_tier": "Optional",
            "created": "2026-12-28",
            "updated": "2026-12-28",
            "icon": "/assets/realistic-truck-simulator/passes/pass-truck-radio.webp",
            "official_summary": "Synthetic test pass for mutation checks.",
            "who_should_buy": "Synthetic test pass.",
            "stacks_note": "Test only.",
        }
    )
    mut_game["badges"] = [b for b in mut_game["badges"] if b["slug"] != "king-of-deliveries"]
    mut_game["codes"]["active"] = [
        {"code": "TESTHAUL2026", "reward": "$2,500 Cash", "added": "2026-12-28"}
    ]

    # Expected on-sale total: 1643 - 49 + (120 - 99) + 10 = 1625 R$, 7 on-sale passes
    mut_m = compute_metrics(mut_game)
    if mut_m["for_sale_pass_count"] != 7 or mut_m["total_robux"] != 1625:
        raise RuntimeError(f"Mutation pass total mismatch: {mut_m}")
    if mut_m["badge_count"] != 11 or mut_m["rarest_badge_name"] != "Top Rig":
        raise RuntimeError(f"Mutation badge metrics mismatch: {mut_m}")
    if mut_m["active_code_count"] != 1:
        raise RuntimeError(f"Mutation active code count mismatch: {mut_m}")

    mut_presets = resolve_presets(mut_game)
    full_preset = next(p for p in mut_presets if p["id"] == "all-passes")
    if "test-decal-pack" not in full_preset["slugs"] or "custom-horns" in full_preset["slugs"] or full_preset["cost"] != 1625:
        raise RuntimeError(f"Full store preset did not dynamically track added/removed pass: {full_preset}")
    x2_preset = next(p for p in mut_presets if p["id"] == "budget-x2")
    if x2_preset["cost"] != 120 or "(120 R$)" not in x2_preset["label"]:
        raise RuntimeError(f"Budget preset did not dynamically reflect X2 Cash reprice: {x2_preset}")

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

        for pg in pages_cfg["pages"]:
            txt = (tmp / pg["file"]).read_text(encoding="utf-8")
            if re.search(r"(?<!\d)99 R\$", txt) or "1,643" in txt or "Custom Horns" in txt or "#pass-custom-horns" in txt:
                raise RuntimeError(f"Mutation test failed: stale pass price/name/anchor leaked into {pg['file']}")
            if "King of Deliveries" in txt or "12-badge" in txt or "12 badges" in txt:
                raise RuntimeError(f"Mutation test failed: stale badge name/count leaked into {pg['file']}")

        passes_html = (tmp / "realistic-truck-simulator" / "gamepasses" / "index.html").read_text(encoding="utf-8")
        if "Full On-Sale Store (1,625 R$)" not in passes_html or "test-decal-pack" not in passes_html:
            raise RuntimeError("Mutation test failed: Full On-Sale Store preset button did not include new 10 R$ pass")
        if "Cash Multiplier Only (120 R$)" not in passes_html or "Income + Heavy Rig (469 R$)" not in passes_html:
            raise RuntimeError("Mutation test failed: dynamic preset totals did not reflect X2 Cash 120 R$ reprice")

        codes_html = (tmp / "realistic-truck-simulator" / "codes" / "index.html").read_text(encoding="utf-8")
        if "TESTHAUL2026" not in codes_html or 'data-copy-text="TESTHAUL2026"' not in codes_html:
            raise RuntimeError("Mutation test failed: active code row or copy button missing")

    # 5th axis: taking Infinite Fuel off-sale must drop Long-Haul Trio preset completely (no mismatched 'Trio' with 2 passes)
    off_inf_game = copy.deepcopy(game)
    for p in off_inf_game["gamepasses"]:
        if p["slug"] == "infinite-fuel":
            p["for_sale"] = False
            p["price_robux"] = None
    off_inf_presets = resolve_presets(off_inf_game)
    if any(p["id"] == "long-haul-combo" for p in off_inf_presets):
        raise RuntimeError(f"Mutation test failed: Long-Haul Trio survived after Infinite Fuel went off-sale: {off_inf_presets}")

    print("build_realistic_truck_simulator.py --self-test PASS (5-axis add/remove/reprice/off-sale pass + badge + code mutation assertions verified)")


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
