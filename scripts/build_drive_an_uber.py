"""Deterministic static generator for the Drive An Uber GAME_HUB on mywintercar.com.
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

DATA_PAGES = ROOT / "data" / "drive-an-uber-pages.json"
DATA_GAME = ROOT / "data" / "drive-an-uber-data.json"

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


def json_script(obj: dict, script_type: str = "application/ld+json", elem_id: str = "") -> str:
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


def compute_metrics(game: dict) -> dict:
    meta = game["meta"]
    passes = game["gamepasses"]
    for_sale = [p for p in passes if p.get("for_sale") and p.get("price_robux") is not None]
    off_sale = [p for p in passes if not p.get("for_sale") or p.get("price_robux") is None]
    bundles = [p for p in for_sale if p.get("category") == "bundle"]
    total_robux = sum(pass_price(p) for p in for_sale)
    min_pass = min(for_sale, key=pass_price) if for_sale else None
    max_pass = max(for_sale, key=pass_price) if for_sale else None

    # Dynamic Street King standalone component sum (only complete when all included passes are on-sale)
    sk = find_pass(game, "street-king")
    sk_parts_sum = 0
    sk_diff = 0
    sk_parts_complete = False
    sk_cash_grant = int(sk.get("cash_grant") or 0) if sk else 0
    if sk and sk.get("for_sale"):
        inc_slugs = sk.get("includes_slugs", [])
        if inc_slugs:
            found_parts = [find_pass(game, cslug) for cslug in inc_slugs]
            if all(cp and cp.get("for_sale") and cp.get("price_robux") is not None for cp in found_parts):
                sk_parts_sum = sum(pass_price(cp) for cp in found_parts)
                sk_diff = pass_price(sk) - sk_parts_sum
                sk_parts_complete = True

    # Dynamic First Ride vs Coast Starter diff
    fr = find_pass(game, "first-ride-pack")
    cs = find_pass(game, "coast-starter-pack")
    fr_cash_grant = int(fr.get("cash_grant") or 0) if fr else 0
    fr_vs_cs_complete = bool(fr and cs and fr.get("for_sale") and cs.get("for_sale"))
    fr_vs_cs_diff = (pass_price(fr) - pass_price(cs)) if fr_vs_cs_complete else 0
    aurora = find_pass(game, "aurora-gt-christmas")
    aurora_deadline = aurora.get("sale_deadline") if (aurora and aurora.get("for_sale")) else None

    up = int(meta["up_votes"])
    down = int(meta["down_votes"])
    like_ratio = (up * 100.0 / (up + down)) if (up + down) > 0 else 0.0

    active_codes = game["codes"]["active"]
    wrong_codes = game["codes"]["wrong_game_codes"]

    return {
        "pass_count": len(passes),
        "for_sale_count": len(for_sale),
        "off_sale_count": len(off_sale),
        "bundle_count": len(bundles),
        "total_robux": total_robux,
        "total_robux_fmt": f"{total_robux:,}",
        "min_robux": pass_price(min_pass) if min_pass else 0,
        "min_pass_name": min_pass["name"] if min_pass else "",
        "max_robux": pass_price(max_pass) if max_pass else 0,
        "max_pass_name": max_pass["name"] if max_pass else "",
        "sk_price": pass_price(sk) if (sk and sk.get("for_sale")) else 0,
        "sk_parts_sum": sk_parts_sum,
        "sk_diff": sk_diff,
        "sk_parts_complete": sk_parts_complete,
        "sk_cash_grant": sk_cash_grant,
        "fr_price": pass_price(fr) if (fr and fr.get("for_sale")) else 0,
        "fr_cash_grant": fr_cash_grant,
        "cs_price": pass_price(cs) if (cs and cs.get("for_sale")) else 0,
        "fr_vs_cs_complete": fr_vs_cs_complete,
        "fr_vs_cs_diff": fr_vs_cs_diff,
        "aurora_deadline": aurora_deadline,
        "active_code_count": len(active_codes),
        "code_status_short": f"{len(active_codes)} Listed" if len(active_codes) == 0 else f"{len(active_codes)} Active",
        "wrong_code_count": len(wrong_codes),
        "phone_app_count": len(game["phone_apps"]),
        "vehicle_count": len(game["vehicles"]),
        "like_ratio": f"{like_ratio:.1f}%",
        "playing_fmt": f"{int(meta['playing_snapshot']):,}",
        "visits_fmt": f"{int(meta['visits_snapshot']):,}",
        "favorites_fmt": f"{int(meta['favorites_snapshot']):,}",
        "group_members_fmt": f"{int(meta['group_members']):,}",
    }


def resolve_presets(game: dict) -> list[dict]:
    on_sale = {p["slug"]: p for p in game["gamepasses"] if p.get("for_sale") and p.get("price_robux") is not None}
    presets: list[dict] = []

    def add_strict(pid: str, title: str, req_slugs: list[str]) -> None:
        if all(s in on_sale for s in req_slugs):
            cost = sum(pass_price(on_sale[s]) for s in req_slugs)
            presets.append({"id": pid, "label": f"{title} ({cost:,} R$)", "slugs": req_slugs, "cost": cost})

    add_strict("grind-duo", "Grind Duo (2x + Dispatch)", ["2x-base-pay", "dispatch-pro"])
    add_strict("efficiency-trio", "Efficiency Trio (+City Pass)", ["2x-base-pay", "dispatch-pro", "miami-city-pass"])
    add_strict("street-king-pack", "Street King Bundle", ["street-king"])
    add_strict("kage-grind", "Kage RS + 2x Base Pay", ["kage-rs-shadow", "2x-base-pay"])
    add_strict("miami-collector", "Miami Ultimate Bundle", ["miami-ultimate"])

    all_slugs = list(on_sale.keys())
    all_cost = sum(pass_price(on_sale[s]) for s in all_slugs)
    presets.append({
        "id": "all-on-sale",
        "label": f"All {len(all_slugs)} On-Sale Passes ({all_cost:,} R$)",
        "slugs": all_slugs,
        "cost": all_cost,
    })
    return presets


def render_head(pg: dict, pages_cfg: dict, asset_hashes: dict, schemas: list[dict]) -> str:
    origin = pages_cfg["site_origin"].rstrip("/")
    canonical = origin + pg["url"]
    og_image = origin + pg["og_image"]
    is_hub = pg["id"] == "hub"
    is_plain = bool(pg.get("plain"))

    css_links = [
        f'  <link rel="stylesheet" href="/assets/guide-article-layout.css?v={asset_hashes["layout"]}">',
        f'  <link rel="stylesheet" href="/assets/drive-an-uber/theme.css?v={asset_hashes["theme"]}">',
    ]
    if is_hub:
        css_links.append(f'  <link rel="stylesheet" href="/assets/drive-an-uber/hub.css?v={asset_hashes["hub"]}">')

    ads_block = ""
    if not is_plain:
        ads_block = (
            '\n  <script async src="https://pagead2.googlesyndication.com/pagead/js/adsbygoogle.js?client=ca-pub-8830315294299920" crossorigin="anonymous"></script>'
        )

    schema_tags = "\n".join("  " + json_script(s) for s in schemas)

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <title>{esc(pg["title"])}</title>
  <meta name="description" content="{esc(pg["description"])}">
  <link rel="canonical" href="{esc(canonical)}">
  <meta property="og:type" content="{"website" if is_hub else "article"}">
  <meta property="og:title" content="{esc(pg["title"])}">
  <meta property="og:description" content="{esc(pg["description"])}">
  <meta property="og:url" content="{esc(canonical)}">
  <meta property="og:image" content="{esc(og_image)}">
  <meta name="twitter:card" content="summary_large_image">
  <link rel="icon" type="image/png" sizes="32x32" href="/favicon-32x32.png">
  <link rel="icon" type="image/png" sizes="16x16" href="/favicon-16x16.png">
  <link rel="apple-touch-icon" sizes="180x180" href="/apple-touch-icon.png">
{chr(10).join(css_links)}
  <script async src="https://www.googletagmanager.com/gtag/js?id=G-G0QRC4NKKP"></script>
  <script>
      {GA_INLINE_SCRIPT}
  </script>{ads_block}
{schema_tags}
</head>"""


def render_header(root: Path, pg: dict, pages_cfg: dict) -> str:
    nav_links = []
    for item in pages_cfg["pages"]:
        if not item.get("in_nav"):
            continue
        cur = ' aria-current="page"' if item["id"] == pg["id"] else ""
        nav_links.append(f'        <a href="{esc(item["url"])}"{cur}>{esc(item["nav_label"])}</a>')

    icon_html = img_tag(
        root,
        "/assets/drive-an-uber/promo/dau-game-icon.webp",
        "",
        eager=True,
        cls="dau-brand-icon",
    )

    return f"""  <a class="skip-link" href="#main-content">Skip to main content</a>
  <header class="dau-header">
    <div class="dau-header-inner">
      <a class="dau-brand" href="{esc(pages_cfg['hub_url'])}">
        {icon_html}
        <span class="dau-brand-text">
          <span class="dau-brand-title">Drive An Uber</span>
          <span class="dau-brand-sub">Roblox Guide &amp; Pass Database</span>
        </span>
      </a>
      <button id="dau-menu-btn" class="dau-menu-btn" type="button" aria-expanded="false" aria-controls="dau-primary-nav">Menu</button>
      <nav id="dau-primary-nav" class="dau-nav" aria-label="Drive An Uber sections">
{chr(10).join(nav_links)}
      </nav>
    </div>
  </header>"""


def render_footer(pages_cfg: dict) -> str:
    ft = pages_cfg["footer"]
    cols_html = []
    for col in ft["columns"]:
        items = []
        for lk in col["links"]:
            ext = ' target="_blank" rel="noopener noreferrer"' if lk.get("external") else ""
            items.append(f'            <li><a href="{esc(lk["href"])}"{ext}>{esc(lk["label"])}</a></li>')
        cols_html.append(
            f"""        <div class="footer-col">
          <h2>{esc(col["title"])}</h2>
          <ul>
{chr(10).join(items)}
          </ul>
        </div>"""
        )

    info_links = "".join(
        f'<a href="{esc(it["href"])}">{esc(it["label"])}</a>' for it in ft["info"]
    )
    return f"""  <footer class="site-footer" data-reg="drive-an-uber">
    <div class="footer-inner">
      <div class="footer-grid">
        <div class="footer-brand">
          <strong>Drive An Uber Guide Hub</strong>
          <p>{esc(ft["tagline"])}</p>
          <p>{esc(ft["disclaimer"])}</p>
          <span class="footer-version">{esc(pages_cfg["version_label"])} · Updated {esc(pages_cfg["updated"])}</span>
        </div>
{chr(10).join(cols_html)}
      </div>
      <div class="footer-info">
        <span>Hosted on mywintercar.com · Unofficial Roblox Driving Guide</span>
        <div class="footer-info-links">{info_links}</div>
      </div>
    </div>
  </footer>"""


def render_breadcrumb(pg: dict, pages_cfg: dict) -> tuple[str, dict]:
    origin = pages_cfg["site_origin"].rstrip("/")
    crumbs = [
        ("Drive An Uber", pages_cfg["hub_url"]),
        (pg["nav_label"], pg["url"]),
    ]
    lis = [
        f'<li><a href="{esc(crumbs[0][1])}">{esc(crumbs[0][0])}</a></li>',
        '<li aria-hidden="true">/</li>',
        f'<li aria-current="page">{esc(crumbs[1][0])}</li>',
    ]
    html_out = f'    <nav aria-label="Breadcrumb"><ol class="dau-breadcrumb">{"".join(lis)}</ol></nav>'
    schema = {
        "@context": "https://schema.org",
        "@type": "BreadcrumbList",
        "itemListElement": [
            {"@type": "ListItem", "position": 1, "name": crumbs[0][0], "item": origin + crumbs[0][1]},
            {"@type": "ListItem", "position": 2, "name": crumbs[1][0], "item": origin + crumbs[1][1]},
        ],
    }
    return html_out, schema


def render_faq_section(title: str, faqs: list[dict]) -> tuple[str, dict]:
    items_html = []
    schema_entities = []
    for fq in faqs:
        link_row = ""
        if fq.get("link_href") and fq.get("link_label"):
            link_row = f'<div class="dau-faq-link-row"><a href="{esc(fq["link_href"])}">{esc(fq["link_label"])}</a></div>'
        items_html.append(
            f"""        <div class="dau-faq-item">
          <h3>{esc(fq["q"])}</h3>
          <p>{esc(fq["a"])}</p>{link_row}
        </div>"""
        )
        schema_entities.append({
            "@type": "Question",
            "name": fq["q"],
            "acceptedAnswer": {"@type": "Answer", "text": fq["a"]},
        })

    section_html = f"""    <section id="faq" class="dau-section">
      <h2>{esc(title)}</h2>
      <div class="dau-faq-list">
{chr(10).join(items_html)}
      </div>
    </section>"""
    schema = {"@context": "https://schema.org", "@type": "FAQPage", "mainEntity": schema_entities}
    return section_html, schema


def render_related_tasks(exclude_id: str) -> str:
    cards = [
        ("hub", "/drive-an-uber/", "Drive An Uber Hub Overview", "Live Roblox snapshot, Dec 28 bundle drop, and full Miami guide navigation."),
        ("codes", "/drive-an-uber/codes/", "Codes & Gift Title Check", "Active code tracker, 12-app phone UI verification, and cross-game fake code warnings."),
        ("gamepasses", "/drive-an-uber/gamepasses/", "All 18 Game Passes & Planner", "Compare prices, cash bonuses, and avoid non-stacking bundle overlaps before spending Robux."),
        ("beginner", "/drive-an-uber/cars-and-5-star-guide/", "Cars, 5-Star Rating & Money Guide", "First-30-minute loop, confirmed Miami vehicles, music requests, and LUMA stop tips."),
    ]
    picked = [c for c in cards if c[0] != exclude_id]
    rendered = []
    for _, href, title, desc in picked:
        rendered.append(
            f'        <a class="dau-related-card" href="{esc(href)}"><strong>{esc(title)}</strong><span>{esc(desc)}</span></a>'
        )
    return f"""    <section class="dau-section">
      <h2>Next Drive An Uber Guides</h2>
      <div class="dau-related-grid">
{chr(10).join(rendered)}
      </div>
    </section>"""


def build_hub(root: Path, pg: dict, pages_cfg: dict, game: dict, m: dict, asset_hashes: dict) -> str:
    meta = game["meta"]
    bundles = [p for p in game["gamepasses"] if p.get("for_sale") and p.get("category") == "bundle"]
    aurora = find_pass(game, "aurora-gt-christmas")
    kage = find_pass(game, "kage-rs-shadow")
    hana = find_pass(game, "hana-gt-blossom")
    x2 = find_pass(game, "2x-base-pay")

    dispatch_rows = []
    for bp in bundles:
        dispatch_rows.append(
            f"""          <a class="dau-dispatch-row" href="/drive-an-uber/gamepasses/?pass={esc(bp['slug'])}#pass-{esc(bp['slug'])}">
            {img_tag(root, bp['icon'], '', eager=True)}
            <span class="dau-dispatch-info">
              <strong>{esc(bp['name'])}</strong>
              <span>{esc(bp['cash_effect'])}</span>
            </span>
            <span class="dau-dispatch-price">{esc(pass_price_fmt(bp))}</span>
          </a>"""
        )

    hub_faqs = [
        {
            "q": "Are there any working Drive An Uber codes right now?",
            "a": (
                f"There are currently {m['active_code_count']} developer-listed active codes found in the checked official Roblox experience description, group overview, and captured 12-app phone home screens as of {meta['checked_date']}."
                if m["active_code_count"] == 0
                else f"There are currently {m['active_code_count']} developer-listed active code(s) tracked on the Codes page as of {meta['checked_date']}."
            ),
            "link_href": "/drive-an-uber/codes/",
            "link_label": "Open the Codes & Gift Check page",
        },
        {
            "q": "What does the gift icon in the Drive An Uber Roblox title mean?",
            "a": game["codes"]["gift_tag_note"],
            "link_href": "/drive-an-uber/codes/#gift-tag",
            "link_label": "Read the full gift-icon breakdown",
        },
        {
            "q": "How many Drive An Uber game passes exist and how much do they cost?",
            "a": f"The Roblox catalog lists {m['pass_count']} total passes: {m['for_sale_count']} currently on sale totaling {m['total_robux_fmt']} R$ (from {m['min_robux']} R$ up to {m['max_robux']} R$) plus {m['off_sale_count']} retired off-sale items.",
            "link_href": "/drive-an-uber/gamepasses/",
            "link_label": "Open all 18 passes in the Robux Planner",
        },
        {
            "q": "Do Drive An Uber bundles stack with items you already own?",
            "a": "No. The official Roblox bundle descriptions for Miami Ultimate, Street King, and First Ride Pack explicitly state that items you already own do not stack. Check your owned passes in the Bundle Overlap Planner before buying.",
            "link_href": "/drive-an-uber/gamepasses/#bundle-planner",
            "link_label": "Run the Bundle Overlap Planner",
        },
        {
            "q": "Which single game pass is best for making money fast?",
            "a": f"{x2['name']} ({pass_price_fmt(x2)}) is the highest-impact single pass because it doubles base pay on every finished fare permanently, whereas Fleet Manager ({pass_price_fmt(find_pass(game, 'fleet-manager'))}) caps NPC drivers at $15 per completed job and grants no offline earnings." if x2 else "2x Base Pay is the highest-impact single pass for active drivers.",
            "link_href": "/drive-an-uber/gamepasses/?cat=economy#pass-catalog",
            "link_label": "Filter Economy & Grind passes",
        },
        {
            "q": "Does Hana GT Blossom Edition give a cash bonus like Kage RS Shadow Edition?",
            "a": f"No. {hana['name']} ({pass_price_fmt(hana)}) explicitly states no cash bonus in its Roblox listing, while {kage['name']} ({pass_price_fmt(kage)}) adds +15% cash on every ride plus a free shadow charm." if (hana and kage) else "Hana GT Blossom Edition has no cash bonus, while Kage RS Shadow Edition adds +15% cash per ride.",
            "link_href": "/drive-an-uber/gamepasses/?cat=vehicle#pass-catalog",
            "link_label": "Compare Vehicle & Edition passes",
        },
        {
            "q": "How do you keep a 5-star rating in Drive An Uber?",
            "a": "Brake early to avoid hard stops, respond to passenger music requests through the cabin Music app, obey dashboard speed limits such as LIMIT 30, and keep fuel or EV charge topped up at LUMA stations between rides.",
            "link_href": "/drive-an-uber/cars-and-5-star-guide/#five-star-rules",
            "link_label": "View the 5-Star Rating checklist",
        },
        {
            "q": "Is this Drive An Uber guide about real-world Uber driving?",
            "a": f"No. This hub covers the Roblox Vehicle Sim experience Drive An Uber (Place ID {meta['place_id']}, Universe {meta['universe_id']}) by Roblox Group {meta['group_name']}, where players drive fares from Pine Bend to Downtown Miami.",
            "link_href": "/drive-an-uber/about/",
            "link_label": "Read hub scope & verification notes",
        },
    ]

    faq_html, faq_schema = render_faq_section("Drive An Uber Frequently Asked Questions", hub_faqs)

    # Top 6 task cards (2 featured + 4 compact) with real pass icons (0 emoji)
    featured_cards = [
        (
            "/drive-an-uber/gamepasses/",
            "/assets/drive-an-uber/icons/pass-miami-ultimate.webp",
            f"All {m['pass_count']} Game Passes & Bundle Planner",
            f"Compare all {m['for_sale_count']} on-sale passes ({m['total_robux_fmt']} R$ total), {m['off_sale_count']} off-sale items, and check non-stacking overlap traps on the Dec 28 bundles.",
            "Open Pass Database & Planner",
        ),
        (
            "/drive-an-uber/cars-and-5-star-guide/",
            "/assets/drive-an-uber/icons/pass-kage-rs-shadow.webp",
            "Cars, 5-Star Rating & Fast Money Guide",
            f"First-30-minute loop, all {m['phone_app_count']} phone apps, {m['vehicle_count']} confirmed vehicles, Uber Eats drops, LUMA stops, and braking rules for max tips.",
            "Open Beginner & Cars Guide",
        ),
    ]
    compact_cards = [
        (
            "/drive-an-uber/codes/",
            "/assets/drive-an-uber/icons/pass-aurora-gt-christmas.webp",
            f"Codes Check ({m['code_status_short']})",
            "0 listed in checked Roblox sources, 12-app phone home-screen check, gift-tag timeline, and cross-game code alerts.",
            "Check Codes Status",
        ),
        (
            "/drive-an-uber/gamepasses/?cat=bundle#pass-catalog",
            "/assets/drive-an-uber/icons/pass-street-king.webp",
            f"{m['bundle_count']} New Dec 28 Bundles",
            (
                f"Street King ({m['sk_price']:,} R$ vs {m['sk_parts_sum']:,} R$ parts), Miami Ultimate, and First Ride Pack math."
                if m["sk_parts_complete"]
                else "Compare Miami Ultimate, Street King, and First Ride Pack contents and overlap rules."
            ),
            "Filter Dec 28 Bundles",
        ),
        (
            "/drive-an-uber/gamepasses/?cat=economy#pass-catalog",
            "/assets/drive-an-uber/icons/pass-2x-base-pay.webp",
            "Economy & Utility ROI",
            "2x Base Pay vs Fleet Manager ($15 cap, no offline cash), Dispatch Pro, and LUMA Membership.",
            "Filter Economy Passes",
        ),
        (
            "/drive-an-uber/cars-and-5-star-guide/#phone-apps",
            "/assets/drive-an-uber/icons/pass-radar-speed-cameras.webp",
            f"All {m['phone_app_count']} In-Game Phone Apps",
            "Uber, Uber Eats, Garage, My Home, SpeedCam radar, Music requests, and touch GAS/BRAKE HUD.",
            "Inspect Phone Apps",
        ),
    ]

    feat_html = []
    for href, icon, title, desc, cta in featured_cards:
        feat_html.append(
            f"""          <a class="dau-task-card is-featured" href="{esc(href)}">
            <div class="dau-task-top">
              {img_tag(root, icon, '', eager=True)}
              <span class="dau-task-title">{esc(title)}</span>
            </div>
            <p class="dau-task-desc">{esc(desc)}</p>
            <span class="dau-task-cta">{esc(cta)} &rarr;</span>
          </a>"""
        )

    comp_html = []
    for href, icon, title, desc, cta in compact_cards:
        comp_html.append(
            f"""          <a class="dau-task-card" href="{esc(href)}">
            <div class="dau-task-top">
              {img_tag(root, icon, '', eager=False)}
              <span class="dau-task-title">{esc(title)}</span>
            </div>
            <p class="dau-task-desc">{esc(desc)}</p>
            <span class="dau-task-cta">{esc(cta)} &rarr;</span>
          </a>"""
        )

    updates_html = []
    for u in pages_cfg["latest_updates"]:
        updates_html.append(
            f"""          <a class="dau-update-item" href="{esc(u['url'])}">
            <span class="dau-update-date">{esc(u['date'])}</span>
            <strong>{esc(u['label'])}</strong>
            <span>{esc(u['summary'])}</span>
          </a>"""
        )

    # Preview table of top 5 high-decision passes dynamically from JSON
    preview_slugs = ["2x-base-pay", "street-king", "kage-rs-shadow", "hana-gt-blossom", "fleet-manager"]
    preview_rows = []
    for s in preview_slugs:
        p = find_pass(game, s)
        if not p:
            continue
        preview_rows.append(
            f"""            <tr>
              <td>
                <div class="dau-entity-cell">
                  {img_tag(root, p['icon'], '', cls='dau-icon-frame')}
                  <div class="dau-entity-meta">
                    <a class="dau-entity-name" href="/drive-an-uber/gamepasses/?pass={esc(p['slug'])}#pass-{esc(p['slug'])}">{esc(p['name'])}</a>
                    <span class="dau-entity-sub">{esc(p['category_label'])}</span>
                  </div>
                </div>
              </td>
              <td class="dau-price">{esc(pass_price_fmt(p))}</td>
              <td>{esc(p['cash_effect'])}</td>
              <td>{esc(p['buyer_verdict'])}</td>
            </tr>"""
        )

    aurora_deadline_note = (
        f"Limited seasonal alert: {aurora['name']} ({pass_price_fmt(aurora)}) is sold until {aurora['sale_deadline']} with locked paint, wheels, and parts."
        if aurora and aurora.get("sale_deadline")
        else ""
    )

    website_schema = {
        "@context": "https://schema.org",
        "@type": "WebPage",
        "name": pg["title"],
        "url": pages_cfg["site_origin"].rstrip("/") + pg["url"],
        "description": pg["description"],
        "dateModified": pg["updated"],
    }

    head_html = render_head(pg, pages_cfg, asset_hashes, [website_schema, faq_schema])
    header_html = render_header(root, pg, pages_cfg)
    footer_html = render_footer(pages_cfg)

    sk_card_html = (
        f"""        <div class="dau-mini-card">
          <h3>Street King ({m['sk_price']:,} R$) vs Standalone ({m['sk_parts_sum']:,} R$)</h3>
          <p>Bundles <a href="#pass-apex-gt">Apex GT</a> + <a href="#pass-2x-base-pay">2x Base Pay</a> + <a href="#pass-radar-speed-cameras">Radar</a> plus ${m['sk_cash_grant']:,} cash. Paying {m['sk_diff']:,} R$ above standalone adds ${m['sk_cash_grant']:,} cash, but already-owned items do not stack.</p>
        </div>"""
        if m["sk_parts_complete"]
        else """        <div class="dau-mini-card">
          <h3>Street King Bundle Components</h3>
          <p>Check current standalone availability in the table above before purchasing Street King — official bundle terms state items you already own do not stack.</p>
        </div>"""
    )
    fr_card_html = (
        f"""        <div class="dau-mini-card">
          <h3>First Ride Pack ({m['fr_price']:,} R$) vs Coast Starter ({m['cs_price']:,} R$)</h3>
          <p>First Ride Pack adds {m['fr_vs_cs_diff']:,} R$ over <a href="#pass-coast-starter-pack">Coast Starter Pack</a> for ${m['fr_cash_grant']:,} cash, Sunrise Coral paint, and a Coral Sunset charm. Both unlock Coast (different extras) and owned items do not stack.</p>
        </div>"""
        if m["fr_vs_cs_complete"]
        else """        <div class="dau-mini-card">
          <h3>Coast Starter Options</h3>
          <p>Compare current Coast pack availability in the catalog table above; already-owned Coast unlocks do not stack.</p>
        </div>"""
    )
    aurora_clause = (
        f' <a href="#pass-aurora-gt-christmas">Aurora GT Christmas</a> ends {esc(m["aurora_deadline"])} with locked customization.'
        if m["aurora_deadline"]
        else ""
    )

    return f"""{head_html}
<body class="drive-an-uber-theme drive-an-uber-hub" data-format="hub">
{header_html}
  <main id="main-content" class="dau-hub-main">
    <section class="dau-hero">
      <div class="dau-hero-inner">
        <div class="dau-hero-copy">
          <div class="dau-hero-kicker">
            <span class="dau-pill dau-pill-lime">Roblox Vehicle Sim</span>
            <span class="dau-pill dau-pill-cyan">Unofficial Guide Hub</span>
            <span class="dau-pill dau-pill-magenta">Updated {esc(meta['updated_date'])}</span>
          </div>
          <h1>{esc(pg['h1'])}</h1>
          <p class="dau-hero-lead">Complete Miami rideshare reference for Roblox Drive An Uber (Place ID {esc(meta['place_id'])}): verified codes status, all {m['pass_count']} game passes with non-stacking bundle overlap alerts, {m['phone_app_count']}-app phone walkthrough, and 5-star car progression.</p>
          <div class="dau-hero-status">
            <span>Platform: Roblox (Free · {meta['max_players']} players/server)</span>
            <span>Creator: {esc(meta['group_name'])}</span>
            <span>Checked: {esc(meta['checked_date'])}</span>
          </div>
          <div class="dau-btn-row">
            <a class="dau-btn dau-btn-primary" href="/drive-an-uber/gamepasses/">Open {m['pass_count']}-Pass Bundle Planner</a>
            <a class="dau-btn dau-btn-secondary" href="/drive-an-uber/codes/">Codes Status ({esc(m['code_status_short'])})</a>
            <a class="dau-btn dau-btn-secondary" href="{esc(meta['roblox_url'])}" target="_blank" rel="noopener noreferrer">Play on Roblox</a>
          </div>
        </div>
        <aside class="dau-dispatch-board" data-hub-entries="true" aria-label="December 28 bundle drop">
          <div class="dau-dispatch-head">
            <span class="dau-dispatch-title">Dec 28 New Bundles</span>
            <span class="dau-pill dau-pill-gold">Non-Stacking</span>
          </div>
          <div class="dau-dispatch-list">
{chr(10).join(dispatch_rows)}
          </div>
        </aside>
      </div>
    </section>

    <div class="dau-telemetry-wrap">
      <div class="dau-telemetry-grid">
        <div class="dau-metric-tile">
          <span class="dau-metric-label">Live Snapshot</span>
          <span class="dau-metric-val">{esc(m['playing_fmt'])}</span>
          <span class="dau-metric-note">Playing ({esc(meta['snapshot_utc'])})</span>
        </div>
        <div class="dau-metric-tile">
          <span class="dau-metric-label">Total Visits</span>
          <span class="dau-metric-val">{esc(m['visits_fmt'])}</span>
          <span class="dau-metric-note">{esc(m['like_ratio'])} positive votes</span>
        </div>
        <div class="dau-metric-tile">
          <span class="dau-metric-label">Active Codes</span>
          <span class="dau-metric-val">{esc(m['code_status_short'])}</span>
          <span class="dau-metric-note">Checked official sources</span>
        </div>
        <div class="dau-metric-tile">
          <span class="dau-metric-label">On-Sale Passes</span>
          <span class="dau-metric-val">{m['for_sale_count']} ({esc(m['total_robux_fmt'])} R$)</span>
          <span class="dau-metric-note">+ {m['off_sale_count']} retired passes</span>
        </div>
        <div class="dau-metric-tile">
          <span class="dau-metric-label">Roblox Group</span>
          <span class="dau-metric-val">{esc(m['group_members_fmt'])}</span>
          <span class="dau-metric-note">Official changelogs</span>
        </div>
      </div>
    </div>

    <div class="dau-hub-shell">
      <nav class="dau-quick-jump" aria-label="Quick shortcuts">
        <a href="/drive-an-uber/codes/">Codes ({esc(m['code_status_short'])})</a>
        <a href="/drive-an-uber/gamepasses/">All {m['pass_count']} Passes</a>
        <a href="/drive-an-uber/gamepasses/#bundle-planner">Bundle Planner</a>
        <a href="/drive-an-uber/cars-and-5-star-guide/">Best Cars</a>
        <a href="/drive-an-uber/cars-and-5-star-guide/#five-star-rules">5-Star Tips</a>
        <a href="#faq">Quick FAQ</a>
      </nav>

      <section class="dau-section" data-hub-entries="true">
        <h2>Core Drive An Uber Guides &amp; Tools</h2>
        <div class="dau-deck-featured">
{chr(10).join(feat_html)}
        </div>
        <div class="dau-deck-compact">
{chr(10).join(comp_html)}
        </div>
      </section>

      <section class="dau-section">
        <h2>High-Impact Robux Pass &amp; Bundle Snapshot</h2>
        <p>Before spending Robux on the {m['for_sale_count']} on-sale passes ({m['total_robux_fmt']} R$ combined), check the key earning trade-offs below. {esc(aurora_deadline_note)}</p>
        <div class="dau-table-wrap">
          <table class="dau-table">
            <thead>
              <tr>
                <th>Game Pass</th>
                <th>Price</th>
                <th>Key Effect</th>
                <th>Verdict</th>
              </tr>
            </thead>
            <tbody>
{chr(10).join(preview_rows)}
            </tbody>
          </table>
        </div>
        <div class="dau-btn-row">
          <a class="dau-btn dau-btn-primary" href="/drive-an-uber/gamepasses/">Filter All {m['pass_count']} Passes &amp; Test Overlaps</a>
          <a class="dau-btn dau-btn-secondary" href="/drive-an-uber/gamepasses/?cat=bundle#pass-catalog">Compare {m['bundle_count']} Dec 28 Bundles</a>
        </div>
      </section>

      <section class="dau-section">
        <h2>Latest Updates &amp; Miami Mode Highlights</h2>
        <div class="dau-updates-list">
{chr(10).join(updates_html)}
        </div>
        <div class="dau-visual-split">
          <div class="dau-visual-card">
            {img_tag(root, '/assets/drive-an-uber/promo/dau-first-person-bridge.webp', 'First-person Coast sedan steering wheel crossing the Miami bridge with dashboard speed 42 MPH and mounted Uber navigation phone')}
            <div class="dau-visual-body">
              <h3>First-Person Pine Bend to Downtown Miami Fares</h3>
              <p>Drive in first-person with live phone routing, watch rear-mirror passenger reactions, and avoid hard stops to keep your 5-star tips flowing. <a href="/drive-an-uber/cars-and-5-star-guide/">Read the 5-star route guide</a>.</p>
            </div>
          </div>
          <div class="dau-visual-card">
            {img_tag(root, '/assets/drive-an-uber/promo/dau-uber-eats-ocean-drive.webp', 'Uber Eats scooter delivery parked outside Ocean Drive with a paper delivery bag and a white Kage sports car on the right')}
            <div class="dau-visual-body">
              <h3>Uber Eats &amp; Ocean Drive Expansion</h3>
              <p>Switch from passenger trips to Uber Eats food drops from your in-game smartphone home screen, then spend earnings upgrading toward Coast, Apex GT, and track cars. <a href="/drive-an-uber/cars-and-5-star-guide/#phone-apps">See all {m['phone_app_count']} phone apps</a>.</p>
            </div>
          </div>
        </div>
      </section>

      <section class="dau-section">
        <h2>About Drive An Uber on Roblox</h2>
        <p>Drive An Uber is a first-person Miami taxi and rideshare simulator created on {esc(meta['created_date'])} by Roblox Group <a href="{esc(meta['group_url'])}" target="_blank" rel="noopener noreferrer">{esc(meta['group_name'])}</a> (owner {esc(meta['group_owner'])}). Up to {meta['max_players']} players share each server while comparing phone fares, fulfilling passenger music requests, refueling at LUMA stations, and scaling from a starter rental sedan to sports cars. Official changelogs are published on the developer group wall; this unofficial hub verifies real catalog prices, bundle overlaps, and code availability without mixing in unrelated racing games or real-world Uber applications.</p>
      </section>

{faq_html}
    </div>
  </main>
{footer_html}
  <script src="/assets/drive-an-uber/dau.js?v={asset_hashes['js']}" defer></script>
</body>
</html>"""


def build_codes(root: Path, pg: dict, pages_cfg: dict, game: dict, m: dict, asset_hashes: dict) -> str:
    meta = game["meta"]
    codes_data = game["codes"]
    active_list = codes_data["active"]

    if active_list:
        code_rows = []
        for idx, c in enumerate(active_list, 1):
            cid = f"dau-code-{idx}"
            code_rows.append(
                f"""            <tr>
              <td><code id="{cid}">{esc(c['code'])}</code></td>
              <td>{esc(c['reward'])}</td>
              <td>{esc(c['added'])}</td>
              <td><button type="button" class="dau-copy-btn" data-copy-text="{esc(c['code'])}" data-copy-target="{cid}">Copy Code</button></td>
            </tr>"""
            )
    else:
        code_rows = [
            f"""            <tr>
              <td><code id="dau-no-code">None listed ({esc(m['code_status_short'])})</code></td>
              <td>No developer promo codes found in checked official sources or captured phone home screens</td>
              <td>Checked {esc(meta['checked_date'])}</td>
              <td><button type="button" class="dau-copy-btn" data-copy-text="{esc(meta['place_id'])}" data-copy-target="dau-place-id-val">Copy Place ID</button></td>
            </tr>"""
        ]

    wrong_rows = []
    for w in codes_data["wrong_game_codes"]:
        wrong_rows.append(
            f"""            <tr>
              <td><code>{esc(w['fake_code'])}</code></td>
              <td>{esc(w['actual_game'])}</td>
              <td>{esc(w['why_invalid'])}</td>
            </tr>"""
        )

    app_items = "".join(
        f"<li><strong>{esc(a['name'])}</strong>: {esc(a['role'])}</li>" for a in game["phone_apps"]
    )

    faqs = [
        {
            "q": "Are there working Drive An Uber codes for free cash?",
            "a": (
                f"As of {meta['checked_date']}, there are {m['active_code_count']} developer-listed active codes found in the checked official Roblox experience description, group overview, and captured 12-app phone home screens."
                if m["active_code_count"] == 0
                else f"As of {meta['checked_date']}, {m['active_code_count']} active developer-listed code(s) appear in the table at the top of this page. Copy each code directly and redeem it in-game."
            ),
        },
        {
            "q": "Why does the Roblox game title have a gift icon if there are no codes?",
            "a": codes_data["gift_tag_note"],
        },
        {
            "q": "Where will Drive An Uber codes be posted if the developer adds them?",
            "a": f"The official description states that game changelogs and announcements are posted in the {meta['group_name']} Roblox Group (Group ID {meta['group_id']}).",
        },
        {
            "q": "Why do Driving Empire or Taxi Boss codes fail in Drive An Uber?",
            "a": f"Those codes belong to completely separate Roblox games. Always confirm you are playing Place ID {meta['place_id']} (Universe {meta['universe_id']}) before trusting any code list.",
        },
    ]

    bc_html, bc_schema = render_breadcrumb(pg, pages_cfg)
    faq_html, faq_schema = render_faq_section("Drive An Uber Codes FAQ", faqs)
    head_html = render_head(pg, pages_cfg, asset_hashes, [bc_schema, faq_schema])
    header_html = render_header(root, pg, pages_cfg)
    footer_html = render_footer(pages_cfg)

    sk_card_html = (
        f"""        <div class="dau-mini-card">
          <h3>Street King ({m['sk_price']:,} R$) vs Standalone ({m['sk_parts_sum']:,} R$)</h3>
          <p>Bundles <a href="#pass-apex-gt">Apex GT</a> + <a href="#pass-2x-base-pay">2x Base Pay</a> + <a href="#pass-radar-speed-cameras">Radar</a> plus ${m['sk_cash_grant']:,} cash. Paying {m['sk_diff']:,} R$ above standalone adds ${m['sk_cash_grant']:,} cash, but already-owned items do not stack.</p>
        </div>"""
        if m["sk_parts_complete"]
        else """        <div class="dau-mini-card">
          <h3>Street King Bundle Components</h3>
          <p>Check current standalone availability in the table above before purchasing Street King — official bundle terms state items you already own do not stack.</p>
        </div>"""
    )
    fr_card_html = (
        f"""        <div class="dau-mini-card">
          <h3>First Ride Pack ({m['fr_price']:,} R$) vs Coast Starter ({m['cs_price']:,} R$)</h3>
          <p>First Ride Pack adds {m['fr_vs_cs_diff']:,} R$ over <a href="#pass-coast-starter-pack">Coast Starter Pack</a> for ${m['fr_cash_grant']:,} cash, Sunrise Coral paint, and a Coral Sunset charm. Both unlock Coast (different extras) and owned items do not stack.</p>
        </div>"""
        if m["fr_vs_cs_complete"]
        else """        <div class="dau-mini-card">
          <h3>Coast Starter Options</h3>
          <p>Compare current Coast pack availability in the catalog table above; already-owned Coast unlocks do not stack.</p>
        </div>"""
    )
    aurora_clause = (
        f' <a href="#pass-aurora-gt-christmas">Aurora GT Christmas</a> ends {esc(m["aurora_deadline"])} with locked customization.'
        if m["aurora_deadline"]
        else ""
    )

    return f"""{head_html}
<body class="drive-an-uber-theme drive-an-uber-guide" data-format="codes">
{header_html}
  <main id="main-content" class="dau-container">
{bc_html}
    <div class="dau-page-head">
      <h1>{esc(pg['h1'])}</h1>
      <div class="dau-byline">
        <span>mywintercar.com · Updated {esc(pg['updated'])} · {esc(pages_cfg['version_label'])}</span>
        <span class="dau-pill dau-pill-cyan">{esc(m['code_status_short'])} in checked Roblox sources</span>
        <span class="dau-pill dau-pill-muted">Place ID: <code id="dau-place-id-val">{esc(meta['place_id'])}</code></span>
      </div>
      <div class="dau-answer-box">
        <p><strong>Direct answer:</strong> {esc(codes_data['status_summary'])} The table below tracks official developer code status and lets you copy the exact Roblox Place ID to verify the right experience.</p>
      </div>
      <div class="dau-table-wrap">
        <table class="dau-table">
          <thead>
            <tr>
              <th>Code</th>
              <th>Reward / Status</th>
              <th>Checked / Added</th>
              <th>Copy</th>
            </tr>
          </thead>
          <tbody>
{chr(10).join(code_rows)}
          </tbody>
        </table>
      </div>
      <div class="dau-btn-row">
        <a class="dau-btn dau-btn-primary" href="{esc(meta['roblox_url'])}" target="_blank" rel="noopener noreferrer">Launch Drive An Uber on Roblox</a>
        <a class="dau-btn dau-btn-secondary" href="{esc(meta['group_url'])}" target="_blank" rel="noopener noreferrer">Open Official Roblox Group</a>
      </div>
    </div>

    <nav class="dau-toc" aria-label="On this page">
      <a href="#phone-check">In-Game Phone UI Check</a>
      <a href="#gift-tag">Why the Title Has a Gift Tag</a>
      <a href="#fake-codes">Fake &amp; Cross-Game Codes</a>
      <a href="#redeem-steps">How Redemption Will Work</a>
      <a href="#faq">Codes FAQ</a>
    </nav>

    <section id="phone-check" class="dau-section">
      <h2>In-Game Smartphone Check (No Dedicated Codes App on Home Screen)</h2>
      <p>Core player utilities in Drive An Uber live on the cockpit smartphone. Across all {m['phone_app_count']} captured home-screen apps plus the bottom dock (Phone, Messages, Browser, and Settings), no dedicated Codes, Twitter, or Gift Code app appears on the home screen.</p>
      <div class="dau-frame-grid">
        <figure class="dau-figure">
          {img_tag(root, '/assets/drive-an-uber/frames/phone-apps-night.webp', 'In-game smartphone home screen at night inside Drive An Uber showing 12 apps including Uber, Uber Eats, Garage, My Home, Maps, SpeedCam, Music, and Notes with no dedicated Codes app visible', eager=True)}
          <figcaption>Night shift phone screen showing all 12 installed home-screen apps and bottom dock Settings — no dedicated Codes app appears on the captured home screen.</figcaption>
        </figure>
        <figure class="dau-figure">
          {img_tag(root, '/assets/drive-an-uber/frames/phone-apps-rain-day.webp', 'Daytime rainy cabin view in Drive An Uber with the open smartphone home screen, balance pill, and center navigation display')}
          <figcaption>Daytime rain view confirming the same 12-app home-screen layout alongside the balance bar and dashboard navigation display.</figcaption>
        </figure>
      </div>
      <p>Verified apps on the smartphone grid:</p>
      <ul>
        {app_items}
      </ul>
    </section>

    <section id="gift-tag" class="dau-section">
      <h2>Possible Meaning of the Gift Icon in the Roblox Title</h2>
      <p>{esc(codes_data['gift_tag_note'])}</p>
      <p>If you want extra starting cash or faster fare earnings today without waiting for promo codes, compare <a href="/drive-an-uber/gamepasses/?cat=bundle#pass-catalog">the {m['bundle_count']} December 28 bundles</a> (First Ride Pack at {m['fr_price']} R$, Street King at {m['sk_price']} R$, and Miami Ultimate at 799 R$) or follow our free <a href="/drive-an-uber/cars-and-5-star-guide/">5-star fast-money loop</a>.</p>
    </section>

    <section id="fake-codes" class="dau-section">
      <h2>Fake &amp; Wrong-Game Codes to Ignore</h2>
      <p>Because Drive An Uber launched on {esc(meta['created_date'])}, search pages frequently mix in codes from older Roblox driving games. None of the codes below work in Drive An Uber:</p>
      <div class="dau-table-wrap">
        <table class="dau-table">
          <thead>
            <tr>
              <th>Commonly Listed Fake / Wrong Code</th>
              <th>Actual Game</th>
              <th>Why It Fails in Drive An Uber</th>
            </tr>
          </thead>
          <tbody>
{chr(10).join(wrong_rows)}
          </tbody>
        </table>
      </div>
    </section>

    <section id="redeem-steps" class="dau-section">
      <h2>How to Check for Future Codes &amp; Redeem Pack Vouchers</h2>
      <ol class="dau-step-list">
        <li>
          <span class="dau-step-num">1</span>
          <div class="dau-step-body">
            <strong>Verify the exact Roblox experience (Place ID {esc(meta['place_id'])})</strong>
            <p>Confirm the creator reads <em>{esc(meta['group_name'])}</em> with 8 players per server before trusting external code posts.</p>
          </div>
        </li>
        <li>
          <span class="dau-step-num">2</span>
          <div class="dau-step-body">
            <strong>Watch official changelogs in Group {esc(meta['group_id'])}</strong>
            <p>The game description points all update notes to the developer Roblox group — any future code box update will appear there first.</p>
          </div>
        </li>
        <li>
          <span class="dau-step-num">3</span>
          <div class="dau-step-body">
            <strong>Redeem Coast Starter Pack vouchers inside Garage (not a code box)</strong>
            <p>If you bought Coast Starter Pack ({m['cs_price']} R$), open the <strong>Garage</strong> app on your phone to claim your paint and rim finish vouchers.</p>
          </div>
        </li>
      </ol>
    </section>

{faq_html}
{render_related_tasks('codes')}
  </main>
{footer_html}
  <script src="/assets/drive-an-uber/dau.js?v={asset_hashes['js']}" defer></script>
</body>
</html>"""


def build_gamepasses(root: Path, pg: dict, pages_cfg: dict, game: dict, m: dict, asset_hashes: dict) -> str:
    meta = game["meta"]
    passes = game["gamepasses"]
    on_sale = [p for p in passes if p.get("for_sale") and p.get("price_robux") is not None]
    presets = resolve_presets(game)

    preset_btns = []
    for pr in presets:
        preset_btns.append(
            f'          <button type="button" class="dau-preset-btn" data-preset-slugs="{esc(",".join(pr["slugs"]))}">{esc(pr["label"])}</button>'
        )

    owned_checks = []
    plan_checks = []
    for p in on_sale:
        owned_checks.append(
            f"""            <label class="dau-check-item">
              <input type="checkbox" data-role="owned" value="{esc(p['slug'])}">
              <span class="dau-check-label"><span>{esc(p['name'])}</span><span class="dau-check-price">{esc(pass_price_fmt(p))}</span></span>
            </label>"""
        )
        plan_checks.append(
            f"""            <label class="dau-check-item">
              <input type="checkbox" data-role="plan" value="{esc(p['slug'])}">
              <span class="dau-check-label"><span>{esc(p['name'])}</span><span class="dau-check-price">{esc(pass_price_fmt(p))}</span></span>
            </label>"""
        )

    table_rows = []
    for idx, p in enumerate(passes, 1):
        p_asc = pass_price(p) if (p.get("for_sale") and p.get("price_robux") is not None) else 999999
        p_desc = pass_price(p) if (p.get("for_sale") and p.get("price_robux") is not None) else -1
        tier_cls = {
            "Top Value": "dau-pill-lime",
            "Strong Utility": "dau-pill-cyan",
            "Collector": "dau-pill-magenta",
            "Skip Early": "dau-pill-gold",
            "Retired": "dau-pill-muted",
        }.get(p["priority_tier"], "dau-pill-muted")

        deadline_badge = (
            f' <span class="dau-pill dau-pill-magenta">Until {esc(p["sale_deadline"])}</span>'
            if p.get("sale_deadline")
            else ""
        )
        table_rows.append(
            f"""            <tr id="pass-{esc(p['slug'])}" data-slug="{esc(p['slug'])}" data-cat="{esc(p['category'])}" data-price-sort="{p_asc}" data-price-desc="{p_desc}" data-created="{esc(p['created'])}" data-order="{idx}">
              <td>
                <div class="dau-entity-cell">
                  {img_tag(root, p['icon'], '', cls='dau-icon-frame')}
                  <div class="dau-entity-meta">
                    <span class="dau-entity-name">{esc(p['name'])}</span>
                    <span class="dau-entity-sub">{esc(p['category_label'])} · Added {esc(p['created'])}{deadline_badge}</span>
                  </div>
                </div>
              </td>
              <td class="dau-price">{esc(pass_price_fmt(p))}</td>
              <td><span class="dau-pill {tier_cls}">{esc(p['priority_tier'])}</span></td>
              <td>{esc(p['cash_effect'])}</td>
              <td>{esc(p['buyer_verdict'])}</td>
              <td>{esc(p['overlap_note'])}</td>
            </tr>"""
        )

    planner_json = {
        "passes": [
            {
                "slug": p["slug"],
                "name": p["name"],
                "price_robux": pass_price(p),
                "cash_grant": int(p.get("cash_grant") or 0),
                "includes_slugs": p.get("includes_slugs") or [],
                "grants": p.get("grants") or [],
            }
            for p in on_sale
        ]
    }

    street_king_faq_q = (
        f"Is the Street King bundle worth {m['sk_price']:,} R$?"
        if m["sk_price"] > 0
        else "How do Drive An Uber bundles handle already-owned passes?"
    )
    if m["sk_parts_complete"]:
        sk_diff_clause = (
            f"costs {m['sk_diff']:,} R$ more than buying its standalone passes ({m['sk_parts_sum']:,} R$) in exchange for ${m['sk_cash_grant']:,} one-time cash"
            if m["sk_diff"] >= 0
            else f"saves {abs(m['sk_diff']):,} R$ over standalone passes plus ${m['sk_cash_grant']:,} one-time cash"
        )
        street_king_faq_a = (
            f"Street King ({m['sk_price']:,} R$) {sk_diff_clause}. "
            "It only makes sense if you do not already own Apex GT, 2x Base Pay, or Radar, because the official listing explicitly states that items you already own do not stack."
        )
    else:
        street_king_faq_a = (
            "Check each bundle's current component lineup in the Overlap Planner before buying, because official bundle terms explicitly state that items you already own do not stack."
        )

    kage = find_pass(game, "kage-rs-shadow")
    hana = find_pass(game, "hana-gt-blossom")
    fleet = find_pass(game, "fleet-manager")
    x2 = find_pass(game, "2x-base-pay")

    faqs = [
        {
            "q": street_king_faq_q,
            "a": street_king_faq_a,
        },
        {
            "q": "Should I buy 2x Base Pay or Fleet Manager first?",
            "a": f"Buy {x2['name']} ({pass_price_fmt(x2)}) first. Both cost the same Robux, but {fleet['name']} ({pass_price_fmt(fleet)}) requires at least two owned cars, caps each NPC driver at $15 per completed ride, and pays zero offline earnings." if (x2 and fleet) else "Buy 2x Base Pay first because Fleet Manager caps each NPC at $15 per ride and pays no offline earnings.",
        },
        {
            "q": "Does Hana GT Blossom Edition boost ride earnings?",
            "a": f"No. {hana['name']} ({pass_price_fmt(hana)}) explicitly states no cash bonus in its Roblox description. Choose {kage['name']} ({pass_price_fmt(kage)}) if you want a permanent +15% cash boost on every ride." if (hana and kage) else "No. Hana GT Blossom Edition explicitly states no cash bonus.",
        },
        {
            "q": "Can you still buy Kairo GT Beta Edition or Custom Home Sign?",
            "a": f"No. Both retired items ({m['off_sale_count']} total) are marked off-sale in the Roblox catalog. Existing Kairo GT Beta owners keep the car permanently and spawn it from Garage or Pine Bend Auto.",
        },
    ]

    bc_html, bc_schema = render_breadcrumb(pg, pages_cfg)
    faq_html, faq_schema = render_faq_section("Drive An Uber Game Passes FAQ", faqs)
    app_schema = {
        "@context": "https://schema.org",
        "@type": "WebApplication",
        "name": "Drive An Uber Robux Bundle & Overlap Planner",
        "applicationCategory": "GameApplication",
        "operatingSystem": "Any",
        "url": pages_cfg["site_origin"].rstrip("/") + pg["url"] + "#bundle-planner",
    }
    head_html = render_head(pg, pages_cfg, asset_hashes, [bc_schema, faq_schema, app_schema])
    header_html = render_header(root, pg, pages_cfg)
    footer_html = render_footer(pages_cfg)

    sk_card_html = (
        f"""        <div class="dau-mini-card">
          <h3>Street King ({m['sk_price']:,} R$) vs Standalone ({m['sk_parts_sum']:,} R$)</h3>
          <p>Bundles <a href="#pass-apex-gt">Apex GT</a> + <a href="#pass-2x-base-pay">2x Base Pay</a> + <a href="#pass-radar-speed-cameras">Radar</a> plus ${m['sk_cash_grant']:,} cash. Paying {m['sk_diff']:,} R$ above standalone adds ${m['sk_cash_grant']:,} cash, but already-owned items do not stack.</p>
        </div>"""
        if m["sk_parts_complete"]
        else """        <div class="dau-mini-card">
          <h3>Street King Bundle Components</h3>
          <p>Check current standalone availability in the table above before purchasing Street King — official bundle terms state items you already own do not stack.</p>
        </div>"""
    )
    fr_card_html = (
        f"""        <div class="dau-mini-card">
          <h3>First Ride Pack ({m['fr_price']:,} R$) vs Coast Starter ({m['cs_price']:,} R$)</h3>
          <p>First Ride Pack adds {m['fr_vs_cs_diff']:,} R$ over <a href="#pass-coast-starter-pack">Coast Starter Pack</a> for ${m['fr_cash_grant']:,} cash, Sunrise Coral paint, and a Coral Sunset charm. Both unlock Coast (different extras) and owned items do not stack.</p>
        </div>"""
        if m["fr_vs_cs_complete"]
        else """        <div class="dau-mini-card">
          <h3>Coast Starter Options</h3>
          <p>Compare current Coast pack availability in the catalog table above; already-owned Coast unlocks do not stack.</p>
        </div>"""
    )
    aurora_clause = (
        f' <a href="#pass-aurora-gt-christmas">Aurora GT Christmas</a> ends {esc(m["aurora_deadline"])} with locked customization.'
        if m["aurora_deadline"]
        else ""
    )

    return f"""{head_html}
<body class="drive-an-uber-theme drive-an-uber-guide" data-format="database">
{header_html}
  <main id="main-content" class="dau-container">
{bc_html}
    <div class="dau-page-head">
      <h1>{esc(pg['h1'])}</h1>
      <div class="dau-byline">
        <span>mywintercar.com · Updated {esc(pg['updated'])} · {esc(pages_cfg['version_label'])}</span>
        <span class="dau-pill dau-pill-cyan">{m['for_sale_count']} On-Sale ({esc(m['total_robux_fmt'])} R$ Total)</span>
        <span class="dau-pill dau-pill-muted">{m['off_sale_count']} Off-Sale Retired</span>
      </div>
      <div class="dau-answer-box">
        <p><strong>Best buy order:</strong> Buy <strong>2x Base Pay</strong> + <strong>Dispatch Pro</strong> standalone, or grab <strong>Street King ({m['sk_price']:,} R$)</strong> only if you own none of its three unlocks (items you already own do not stack).</p>
      </div>
      <div class="dau-btn-row">
        <a class="dau-btn dau-btn-primary" href="#bundle-planner">Bundle Overlap Planner</a>
        <a class="dau-btn dau-btn-secondary" href="{esc(meta['roblox_url'])}" target="_blank" rel="noopener noreferrer">Official Store</a>
      </div>
    </div>

    <nav class="dau-toc" aria-label="On this page">
      <a href="#pass-catalog">All {m['pass_count']} Passes Table</a>
      <a href="#bundle-planner">Bundle Overlap Planner</a>
      <a href="#bundle-math">Dec 28 Bundle Math</a>
      <a href="#faq">Game Passes FAQ</a>
    </nav>

    <section id="pass-catalog" class="dau-section">
      <h2>Interactive Game Pass Database ({m['pass_count']} Listed)</h2>
      <p>Filter all {m['for_sale_count']} active and {m['off_sale_count']} retired passes verified from Roblox Universe {esc(meta['universe_id'])}. Click any quick link or use the search and category controls below.</p>
      <div class="dau-filter-bar">
        <div class="dau-field">
          <label for="dau-pass-search">Search pass, car, or effect</label>
          <input id="dau-pass-search" type="search" placeholder="e.g. Kage, 2x, Street King, LUMA...">
        </div>
        <div class="dau-field">
          <label for="dau-pass-cat">Category</label>
          <select id="dau-pass-cat">
            <option value="all">All Categories ({m['pass_count']})</option>
            <option value="bundle">Dec 28 Bundles</option>
            <option value="economy">Economy &amp; Grind</option>
            <option value="vehicle">Vehicles &amp; Editions</option>
            <option value="utility">Utility &amp; Travel</option>
            <option value="legacy">Retired / Off-Sale</option>
          </select>
        </div>
        <div class="dau-field">
          <label for="dau-pass-sort">Sort by</label>
          <select id="dau-pass-sort">
            <option value="recommended">Recommended Priority</option>
            <option value="price-asc">Price: Low to High</option>
            <option value="price-desc">Price: High to Low</option>
            <option value="newest">Newest Added</option>
          </select>
        </div>
        <button id="dau-pass-reset" type="button" class="dau-btn dau-btn-secondary">Reset</button>
      </div>
      <div class="dau-status-line">
        <span id="dau-pass-status" aria-live="polite">Showing {m['pass_count']} of {m['pass_count']} game passes</span>
        <span>Data: Roblox Game Passes API ({esc(meta['checked_date'])})</span>
      </div>
      <div class="dau-table-wrap">
        <table id="dau-pass-table" class="dau-table">
          <thead>
            <tr>
              <th>Game Pass</th>
              <th>Price</th>
              <th>Tier</th>
              <th>Effect / Contents</th>
              <th>Buyer Verdict</th>
              <th>Overlap &amp; Limits</th>
            </tr>
          </thead>
          <tbody>
{chr(10).join(table_rows)}
            <tr id="dau-pass-empty" hidden>
              <td colspan="6">No game passes matched that filter. Click Reset to view all {m['pass_count']} passes.</td>
            </tr>
          </tbody>
        </table>
      </div>
    </section>

    <section id="bundle-planner" class="dau-section">
      <h2>Robux Budget &amp; Non-Stacking Bundle Overlap Planner</h2>
      <p>Mark passes you already own on the left, then pick a preset or check passes on the right. The planner sums exact Robux plus one-time cash grants and flags any non-stacking bundle overlap immediately.</p>
      <div class="dau-planner">
        <div class="dau-preset-row">
{chr(10).join(preset_btns)}
          <button id="dau-planner-clear" type="button" class="dau-preset-btn">Clear Selection</button>
        </div>
        <div class="dau-planner-columns">
          <div class="dau-planner-panel">
            <h3>1. Already Owned (Overlap Guard)</h3>
            <div class="dau-check-grid">
{chr(10).join(owned_checks)}
            </div>
          </div>
          <div class="dau-planner-panel">
            <h3>2. Planned Purchases</h3>
            <div class="dau-check-grid">
              {chr(10).join(plan_checks)}
            </div>
          </div>
        </div>
        <div class="dau-planner-summary">
          <div class="dau-stat-tile">
            <span class="dau-stat-label">Planned Robux Cost</span>
            <span id="dau-plan-robux" class="dau-stat-value">0 R$</span>
          </div>
          <div class="dau-stat-tile">
            <span class="dau-stat-label">Included One-Time Cash</span>
            <span id="dau-plan-cash" class="dau-stat-value">$0</span>
          </div>
          <div class="dau-stat-tile">
            <span class="dau-stat-label">Selected Passes</span>
            <span id="dau-plan-count" class="dau-stat-value">0</span>
          </div>
        </div>
        <div id="dau-plan-alert" class="dau-alert-box" role="alert" hidden></div>
        <div id="dau-plan-ok" class="dau-ok-box" aria-live="polite">Pick a preset above or check passes under Planned Purchases to calculate exact Robux cost and check for bundle overlap traps.</div>
      </div>
      {json_script(planner_json, script_type="application/json", elem_id="dau-planner-data")}
    </section>

    <section id="bundle-math" class="dau-section">
      <h2>December 28 Bundle Breakdown &amp; Key Traps</h2>
      <div class="dau-card-grid">
{sk_card_html}
{fr_card_html}
        <div class="dau-mini-card">
          <h3>Kage RS Shadow (+15%) vs Hana GT Blossom (0%)</h3>
          <p><a href="#pass-kage-rs-shadow">Kage RS Shadow Edition</a> boosts every fare by +15% permanently, whereas <a href="#pass-hana-gt-blossom">Hana GT Blossom Edition</a> explicitly gives zero cash bonus.{aurora_clause}</p>
        </div>
      </div>
    </section>

{faq_html}
{render_related_tasks('gamepasses')}
  </main>
{footer_html}
  <script src="/assets/drive-an-uber/dau.js?v={asset_hashes['js']}" defer></script>
</body>
</html>"""


def build_beginner(root: Path, pg: dict, pages_cfg: dict, game: dict, m: dict, asset_hashes: dict) -> str:
    meta = game["meta"]
    steps_html = []
    for idx, st in enumerate(game["first_30_min"], 1):
        steps_html.append(
            f"""        <li>
          <span class="dau-step-num">{idx}</span>
          <div class="dau-step-body">
            <strong>{esc(st['step'])}</strong>
            <p>{esc(st['detail'])}</p>
          </div>
        </li>"""
        )

    veh_rows = []
    for v in game["vehicles"]:
        veh_rows.append(
            f"""            <tr>
              <td>
                <div class="dau-entity-cell">
                  {img_tag(root, v['icon'], '', cls='dau-icon-frame')}
                  <div class="dau-entity-meta">
                    <span class="dau-entity-name">{esc(v['name'])}</span>
                    <span class="dau-entity-sub">{esc(v['tier'])}</span>
                  </div>
                </div>
              </td>
              <td>{esc(v['unlock'])}</td>
              <td>{esc(v['robux_required'])}</td>
              <td>{esc(v['bonus'])}</td>
              <td>{esc(v['notes'])}</td>
            </tr>"""
        )

    rating_rows = []
    for r in game["five_star_rules"]:
        rating_rows.append(
            f"""            <tr>
              <td><strong>{esc(r['factor'])}</strong></td>
              <td>{esc(r['impact'])}</td>
              <td>{esc(r['action'])}</td>
            </tr>"""
        )

    app_cards = []
    for a in game["phone_apps"]:
        app_cards.append(
            f"""        <div class="dau-mini-card">
          <h3>{esc(a['name'])}</h3>
          <p>{esc(a['role'])}</p>
        </div>"""
        )

    dist_cards = []
    for d in game["districts"]:
        dist_cards.append(
            f"""        <div class="dau-mini-card">
          <h3>{esc(d['name'])}</h3>
          <p><strong>{esc(d['role'])}</strong> — {esc(d['tips'])}</p>
        </div>"""
        )

    faqs = [
        {
            "q": "Can you earn Apex GT without spending Robux?",
            "a": "Yes. The official Apex GT game pass description explicitly confirms that the same Apex sports car can be earned using in-game cash — paying 79 R$ simply skips the Coast prerequisite.",
        },
        {
            "q": "Why do passengers leave bad reviews in Drive An Uber?",
            "a": "Hard stops, erratic braking, and ignoring passenger music requests lower review scores and tips. Coast early into intersections and open the cabin Music app when prompted.",
        },
        {
            "q": "Does Drive An Uber work on mobile phones and tablets?",
            "a": "Yes. Mobile gameplay includes on-screen touch GAS and BRAKE controls on the right dashboard panel alongside the full 12-app smartphone UI.",
        },
        {
            "q": "How do you fast travel between Pine Bend, Downtown Miami, and Miami Beach?",
            "a": "With the Miami City Pass (49 R$), park your car and step out between active fares to teleport yourself and your vehicle directly to another district.",
        },
    ]

    bc_html, bc_schema = render_breadcrumb(pg, pages_cfg)
    faq_html, faq_schema = render_faq_section("Drive An Uber Beginner & Cars FAQ", faqs)
    head_html = render_head(pg, pages_cfg, asset_hashes, [bc_schema, faq_schema])
    header_html = render_header(root, pg, pages_cfg)
    footer_html = render_footer(pages_cfg)

    sk_card_html = (
        f"""        <div class="dau-mini-card">
          <h3>Street King ({m['sk_price']:,} R$) vs Standalone ({m['sk_parts_sum']:,} R$)</h3>
          <p>Bundles <a href="#pass-apex-gt">Apex GT</a> + <a href="#pass-2x-base-pay">2x Base Pay</a> + <a href="#pass-radar-speed-cameras">Radar</a> plus ${m['sk_cash_grant']:,} cash. Paying {m['sk_diff']:,} R$ above standalone adds ${m['sk_cash_grant']:,} cash, but already-owned items do not stack.</p>
        </div>"""
        if m["sk_parts_complete"]
        else """        <div class="dau-mini-card">
          <h3>Street King Bundle Components</h3>
          <p>Check current standalone availability in the table above before purchasing Street King — official bundle terms state items you already own do not stack.</p>
        </div>"""
    )
    fr_card_html = (
        f"""        <div class="dau-mini-card">
          <h3>First Ride Pack ({m['fr_price']:,} R$) vs Coast Starter ({m['cs_price']:,} R$)</h3>
          <p>First Ride Pack adds {m['fr_vs_cs_diff']:,} R$ over <a href="#pass-coast-starter-pack">Coast Starter Pack</a> for ${m['fr_cash_grant']:,} cash, Sunrise Coral paint, and a Coral Sunset charm. Both unlock Coast (different extras) and owned items do not stack.</p>
        </div>"""
        if m["fr_vs_cs_complete"]
        else """        <div class="dau-mini-card">
          <h3>Coast Starter Options</h3>
          <p>Compare current Coast pack availability in the catalog table above; already-owned Coast unlocks do not stack.</p>
        </div>"""
    )
    aurora_clause = (
        f' <a href="#pass-aurora-gt-christmas">Aurora GT Christmas</a> ends {esc(m["aurora_deadline"])} with locked customization.'
        if m["aurora_deadline"]
        else ""
    )

    return f"""{head_html}
<body class="drive-an-uber-theme drive-an-uber-guide" data-format="beginner">
{header_html}
  <main id="main-content" class="dau-container">
{bc_html}
    <div class="dau-page-head">
      <h1>{esc(pg['h1'])}</h1>
      <div class="dau-byline">
        <span>mywintercar.com · Updated {esc(pg['updated'])} · {esc(pages_cfg['version_label'])}</span>
        <span class="dau-pill dau-pill-lime">6-Step First-30-Minute Plan</span>
        <span class="dau-pill dau-pill-cyan">{m['vehicle_count']} Confirmed Vehicles</span>
      </div>
      <div class="dau-answer-box">
        <p><strong>Fastest free start:</strong> Compare fares on the Uber phone app instead of taking long empty pickups, brake smoothly to protect 5-star tips, fulfill passenger music prompts, refuel at LUMA between shifts, and save early cash for <strong>Coast</strong> and <strong>Apex GT</strong> before buying cosmetics.</p>
      </div>
      <ol class="dau-step-list">
{chr(10).join(steps_html)}
      </ol>
      <div class="dau-btn-row">
        <a class="dau-btn dau-btn-primary" href="#cars-ladder">View {m['vehicle_count']} Confirmed Cars</a>
        <a class="dau-btn dau-btn-secondary" href="{esc(meta['roblox_url'])}" target="_blank" rel="noopener noreferrer">Play Drive An Uber on Roblox</a>
      </div>
    </div>

    <nav class="dau-toc" aria-label="On this page">
      <a href="#core-loop">Cockpit HUD &amp; Controls</a>
      <a href="#cars-ladder">Confirmed Cars &amp; Upgrade Ladder</a>
      <a href="#five-star-rules">5-Star Rating &amp; Money Rules</a>
      <a href="#phone-apps">All {m['phone_app_count']} Phone Apps</a>
      <a href="#miami-zones">Miami Districts &amp; Fast Travel</a>
      <a href="#faq">Beginner FAQ</a>
    </nav>

    <section id="core-loop" class="dau-section">
      <h2>First-Person Cockpit HUD, Boarding &amp; Mobile Controls</h2>
      <p>Your cockpit displays live route banners at the top of the screen (for example, <code>PICKUP · Bahia · 2.6 km</code> or <code>DESTINATION · Flagler Theatre · 1.5 km</code>), street names on the center GPS, and gear, speed limit (<code>LIMIT 30</code>), and energy bars behind the wheel. On mobile devices, touch <code>BRAKE</code> and <code>GAS</code> buttons appear directly over the right screen.</p>
      <div class="dau-frame-grid">
        <figure class="dau-figure">
          {img_tag(root, '/assets/drive-an-uber/frames/cockpit-flagler-destination.webp', 'First-person Coast steering wheel HUD showing DESTINATION Flagler Theatre 1.5 km banner, Biscayne Park GPS map, and mounted Uber phone', eager=True)}
          <figcaption>Active drop-off HUD heading toward Flagler Theatre (1.5 km) with mounted phone GPS and Biscayne Park center navigation.</figcaption>
        </figure>
        <figure class="dau-figure">
          {img_tag(root, '/assets/drive-an-uber/frames/passenger-boarding-backseat.webp', 'First-person cabin view of a passenger opening the rear car door to board the sedan in Drive An Uber')}
          <figcaption>Passengers physically open the rear door and step inside once you pull cleanly into the pickup zone.</figcaption>
        </figure>
        <figure class="dau-figure">
          {img_tag(root, '/assets/drive-an-uber/frames/cockpit-speed-limit-mobile.webp', 'First-person dashboard cluster in Drive An Uber showing D gear, LIMIT 30 speed indicator, 29 percent fuel bar, and mobile touch BRAKE and GAS buttons')}
          <figcaption>Watch the center gauge for <code>LIMIT 30</code> speed zones and remaining fuel/charge; mobile drivers get dedicated touch GAS and BRAKE controls.</figcaption>
        </figure>
        <figure class="dau-figure">
          {img_tag(root, '/assets/drive-an-uber/frames/miami-pickup-stop-sign.webp', 'Miami street approach in Drive An Uber showing PICKUP Bahia 2.6 km banner, STOP sign intersection, and Flagler St center screen')}
          <figcaption>Coast early before STOP intersections on Flagler St (PICKUP Bahia 2.6 km) — hard stops immediately hurt passenger satisfaction.</figcaption>
        </figure>
      </div>
      <figure class="dau-figure">
        {img_tag(root, '/assets/drive-an-uber/frames/miami-bridge-dolphin-expy.webp', 'Bridge approach along Dolphin Expy in Drive An Uber with PICKUP Bahia 1.2 km route indicator')}
        <figcaption>Cross-town bridge runs along Dolphin Expy (PICKUP Bahia 1.2 km) link Pine Bend, Downtown Miami, and waterfront pickups.</figcaption>
      </figure>
    </section>

    <section id="cars-ladder" class="dau-section">
      <h2>Confirmed Cars &amp; Upgrade Progression ({m['vehicle_count']} Models)</h2>
      <p>Focus your early earnings on climbing out of the starter rental sedan. If you plan to mix in Robux upgrades, check our <a href="/drive-an-uber/gamepasses/#bundle-planner">Game Passes &amp; Bundle Overlap Planner</a> so you do not double-buy Coast or Apex GT.</p>
      <div class="dau-table-wrap">
        <table class="dau-table">
          <thead>
            <tr>
              <th>Vehicle</th>
              <th>How to Unlock</th>
              <th>Robux Needed?</th>
              <th>Special Bonus</th>
              <th>Progression Note</th>
            </tr>
          </thead>
          <tbody>
{chr(10).join(veh_rows)}
          </tbody>
        </table>
      </div>
    </section>

    <section id="five-star-rules" class="dau-section">
      <h2>5-Star Rating &amp; Fast Money Checklist</h2>
      <p>Tips scale with passenger satisfaction. Keep these six rules active on every shift to protect your star rating and avoid wasted cash:</p>
      <div class="dau-table-wrap">
        <table class="dau-table">
          <thead>
            <tr>
              <th>Factor</th>
              <th>Impact</th>
              <th>What to Do</th>
            </tr>
          </thead>
          <tbody>
{chr(10).join(rating_rows)}
          </tbody>
        </table>
      </div>
    </section>

    <section id="phone-apps" class="dau-section">
      <h2>All {m['phone_app_count']} In-Game Smartphone Apps Explained</h2>
      <p>Your phone manages rides, deliveries, garage swaps, music, and speed camera alerts. (Looking for promo codes? See our <a href="/drive-an-uber/codes/">Codes Check</a> — there is no code redemption app in this grid.)</p>
      <div class="dau-card-grid">
{chr(10).join(app_cards)}
      </div>
    </section>

    <section id="miami-zones" class="dau-section">
      <h2>Miami Districts &amp; Repositioning Strategy</h2>
      <div class="dau-card-grid">
{chr(10).join(dist_cards)}
      </div>
    </section>

{faq_html}
{render_related_tasks('beginner')}
  </main>
{footer_html}
  <script src="/assets/drive-an-uber/dau.js?v={asset_hashes['js']}" defer></script>
</body>
</html>"""


def build_about(root: Path, pg: dict, pages_cfg: dict, game: dict, m: dict, asset_hashes: dict) -> str:
    meta = game["meta"]
    bc_html, bc_schema = render_breadcrumb(pg, pages_cfg)
    head_html = render_head(pg, pages_cfg, asset_hashes, [bc_schema])
    header_html = render_header(root, pg, pages_cfg)
    footer_html = render_footer(pages_cfg)

    sk_card_html = (
        f"""        <div class="dau-mini-card">
          <h3>Street King ({m['sk_price']:,} R$) vs Standalone ({m['sk_parts_sum']:,} R$)</h3>
          <p>Bundles <a href="#pass-apex-gt">Apex GT</a> + <a href="#pass-2x-base-pay">2x Base Pay</a> + <a href="#pass-radar-speed-cameras">Radar</a> plus ${m['sk_cash_grant']:,} cash. Paying {m['sk_diff']:,} R$ above standalone adds ${m['sk_cash_grant']:,} cash, but already-owned items do not stack.</p>
        </div>"""
        if m["sk_parts_complete"]
        else """        <div class="dau-mini-card">
          <h3>Street King Bundle Components</h3>
          <p>Check current standalone availability in the table above before purchasing Street King — official bundle terms state items you already own do not stack.</p>
        </div>"""
    )
    fr_card_html = (
        f"""        <div class="dau-mini-card">
          <h3>First Ride Pack ({m['fr_price']:,} R$) vs Coast Starter ({m['cs_price']:,} R$)</h3>
          <p>First Ride Pack adds {m['fr_vs_cs_diff']:,} R$ over <a href="#pass-coast-starter-pack">Coast Starter Pack</a> for ${m['fr_cash_grant']:,} cash, Sunrise Coral paint, and a Coral Sunset charm. Both unlock Coast (different extras) and owned items do not stack.</p>
        </div>"""
        if m["fr_vs_cs_complete"]
        else """        <div class="dau-mini-card">
          <h3>Coast Starter Options</h3>
          <p>Compare current Coast pack availability in the catalog table above; already-owned Coast unlocks do not stack.</p>
        </div>"""
    )
    aurora_clause = (
        f' <a href="#pass-aurora-gt-christmas">Aurora GT Christmas</a> ends {esc(m["aurora_deadline"])} with locked customization.'
        if m["aurora_deadline"]
        else ""
    )

    return f"""{head_html}
<body class="drive-an-uber-theme drive-an-uber-guide" data-format="other">
{header_html}
  <main id="main-content" class="dau-container">
{bc_html}
    <div class="dau-page-head">
      <h1>{esc(pg['h1'])}</h1>
      <div class="dau-byline">
        <span>mywintercar.com · Updated {esc(pg['updated'])} · {esc(pages_cfg['version_label'])}</span>
        <span class="dau-pill dau-pill-cyan">Independent Fan Resource</span>
        <span class="dau-pill dau-pill-muted">Ad-Free Trust Page</span>
      </div>
    </div>

    <section class="dau-section dau-prose">
      <h2>Scope and Independence</h2>
      <p>This section of <strong>mywintercar.com</strong> is an unofficial, fan-maintained guide hub dedicated exclusively to the Roblox experience <strong>Drive An Uber</strong> (Root Place ID <code>{esc(meta['place_id'])}</code>, Universe ID <code>{esc(meta['universe_id'])}</code>, created by Roblox Group <strong>{esc(meta['group_name'])}</strong> / owner <strong>{esc(meta['group_owner'])}</strong>).</p>
      <p>We are not affiliated with, endorsed by, or connected to the Drive An Uber development group, Roblox Corporation, or Uber Technologies. This guide covers virtual Roblox gameplay only and does not provide real-world rideshare driver onboarding or employment advice.</p>

      <h2>How Data on This Hub Is Verified</h2>
      <ul>
        <li><strong>Game catalog &amp; pricing:</strong> Verified directly against Roblox public universe and game-pass endpoints ({m['pass_count']} total passes: {m['for_sale_count']} on-sale totaling {m['total_robux_fmt']} R$ plus {m['off_sale_count']} off-sale items as of {esc(meta['checked_date'])}).</li>
        <li><strong>Codes &amp; in-game phone UI:</strong> Checked against the official Roblox experience description, developer group page, and real gameplay screen captures showing all {m['phone_app_count']} smartphone apps.</li>
        <li><strong>Bundle math &amp; overlap planner:</strong> Calculated automatically from structured JSON data so every bundle comparison stays synced whenever prices or lineups change.</li>
      </ul>

      <h2>Covered Sections</h2>
      <ul>
        <li><a href="/drive-an-uber/">Drive An Uber Guide &amp; Wiki Overview</a> — live snapshot, Dec 28 bundle board, and FAQ.</li>
        <li><a href="/drive-an-uber/codes/">Codes &amp; Gift Icon Check</a> — official code tracker and cross-game fake code warnings.</li>
        <li><a href="/drive-an-uber/gamepasses/">All {m['pass_count']} Game Passes &amp; Bundle Overlap Planner</a> — interactive filterable table and Robux budget checker.</li>
        <li><a href="/drive-an-uber/cars-and-5-star-guide/">Cars, 5-Star Rating &amp; Fast Money Guide</a> — beginner steps, HUD frames, vehicle ladder, and Miami zones.</li>
      </ul>

      <h2>Corrections and Updates</h2>
      <p>Roblox experiences evolve rapidly. If the developer launches a new promo code box, adjusts Robux pricing, or adds new cars after {esc(meta['checked_date'])}, send details through our <a href="/drive-an-uber/contact/">Contact page</a>.</p>
    </section>
  </main>
{footer_html}
  <script src="/assets/drive-an-uber/dau.js?v={asset_hashes['js']}" defer></script>
</body>
</html>"""


def build_contact(root: Path, pg: dict, pages_cfg: dict, game: dict, m: dict, asset_hashes: dict) -> str:
    email = pages_cfg["contact_email"]
    meta = game["meta"]
    bc_html, bc_schema = render_breadcrumb(pg, pages_cfg)
    head_html = render_head(pg, pages_cfg, asset_hashes, [bc_schema])
    header_html = render_header(root, pg, pages_cfg)
    footer_html = render_footer(pages_cfg)

    sk_card_html = (
        f"""        <div class="dau-mini-card">
          <h3>Street King ({m['sk_price']:,} R$) vs Standalone ({m['sk_parts_sum']:,} R$)</h3>
          <p>Bundles <a href="#pass-apex-gt">Apex GT</a> + <a href="#pass-2x-base-pay">2x Base Pay</a> + <a href="#pass-radar-speed-cameras">Radar</a> plus ${m['sk_cash_grant']:,} cash. Paying {m['sk_diff']:,} R$ above standalone adds ${m['sk_cash_grant']:,} cash, but already-owned items do not stack.</p>
        </div>"""
        if m["sk_parts_complete"]
        else """        <div class="dau-mini-card">
          <h3>Street King Bundle Components</h3>
          <p>Check current standalone availability in the table above before purchasing Street King — official bundle terms state items you already own do not stack.</p>
        </div>"""
    )
    fr_card_html = (
        f"""        <div class="dau-mini-card">
          <h3>First Ride Pack ({m['fr_price']:,} R$) vs Coast Starter ({m['cs_price']:,} R$)</h3>
          <p>First Ride Pack adds {m['fr_vs_cs_diff']:,} R$ over <a href="#pass-coast-starter-pack">Coast Starter Pack</a> for ${m['fr_cash_grant']:,} cash, Sunrise Coral paint, and a Coral Sunset charm. Both unlock Coast (different extras) and owned items do not stack.</p>
        </div>"""
        if m["fr_vs_cs_complete"]
        else """        <div class="dau-mini-card">
          <h3>Coast Starter Options</h3>
          <p>Compare current Coast pack availability in the catalog table above; already-owned Coast unlocks do not stack.</p>
        </div>"""
    )
    aurora_clause = (
        f' <a href="#pass-aurora-gt-christmas">Aurora GT Christmas</a> ends {esc(m["aurora_deadline"])} with locked customization.'
        if m["aurora_deadline"]
        else ""
    )

    return f"""{head_html}
<body class="drive-an-uber-theme drive-an-uber-guide" data-format="other">
{header_html}
  <main id="main-content" class="dau-container">
{bc_html}
    <div class="dau-page-head">
      <h1>{esc(pg['h1'])}</h1>
      <div class="dau-byline">
        <span>mywintercar.com · Updated {esc(pg['updated'])} · {esc(pages_cfg['version_label'])}</span>
        <span class="dau-pill dau-pill-muted">Ad-Free Trust Page</span>
      </div>
    </div>

    <section class="dau-section dau-prose">
      <h2>Direct Editorial Contact</h2>
      <p>For factual corrections, newly released Drive An Uber codes, updated game pass prices, or new Miami vehicles in Roblox Place ID <code>{esc(meta['place_id'])}</code>, email our editorial inbox:</p>
      <p><a href="mailto:{esc(email)}?subject=%5Bmywintercar.com%5D%20Drive%20An%20Uber%20feedback">{esc(email)}</a></p>

      <h2>Helpful Details to Include</h2>
      <ul>
        <li>The exact page URL on <code>mywintercar.com/drive-an-uber/</code> that needs an update.</li>
        <li>The new game pass name, Robux price, active code text, or vehicle unlock requirement.</li>
        <li>The date you checked in-game (please never send Roblox passwords, cookies, or private account details).</li>
      </ul>

      <h2>Account and Billing Support Boundary</h2>
      <p>This fan guide cannot refund Robux purchases, restore missing game passes, or resolve Roblox account issues. For purchase or moderation support, contact Roblox Support or the official developer group directly.</p>
      <p>Review our <a href="/privacy#drive-an-uber">Privacy Policy section for Drive An Uber</a> to see how analytics and email correspondence are handled.</p>
    </section>
  </main>
{footer_html}
  <script src="/assets/drive-an-uber/dau.js?v={asset_hashes['js']}" defer></script>
</body>
</html>"""


def update_privacy_html(root: Path) -> None:
    p = root / "privacy.html"
    txt = p.read_text(encoding="utf-8")
    sec_html = (
        '<section id="drive-an-uber" class="content-section">'
        "<h2>Drive An Uber Guide Hub Section</h2>"
        "<p>Pages under <code>/drive-an-uber/</code> follow this domain&rsquo;s analytics and advertising policy. "
        "Content guides under <code>/drive-an-uber/</code> include Google Analytics (G-G0QRC4NKKP) and Google AdSense (ca-pub-8830315294299920); "
        "the section&rsquo;s <code>/drive-an-uber/about/</code> and <code>/drive-an-uber/contact/</code> pages exclude advertising loaders. "
        "Interactive game pass filters, bundle overlap checks, and copy buttons run locally in your browser via <code>/assets/drive-an-uber/dau.js</code> "
        "and do not transmit calculator inputs to any server. External links to Roblox are governed by Roblox Corporation&rsquo;s privacy policy.</p>"
        "</section>"
    )
    existing_re = re.compile(r'<section id="drive-an-uber" class="content-section">.*?</section>', re.S)
    if existing_re.search(txt):
        new_txt, n = existing_re.subn(sec_html, txt, count=1)
        if n != 1:
            raise RuntimeError("Failed to replace #drive-an-uber section in privacy.html")
    else:
        marker = "</main>"
        if marker not in txt:
            raise RuntimeError("Missing </main> marker in privacy.html")
        new_txt = txt.replace(marker, sec_html + marker, 1)
    if new_txt != txt:
        write_preserve_eol(p, new_txt)


def update_home_more_games(root: Path, m: dict) -> None:
    entry = {
        "id": "drive-an-uber",
        "href": "/drive-an-uber/",
        "image": "/assets/drive-an-uber/promo/dau-miami-night-hero.webp",
        "alt": "Neon Art Deco Miami night street with a waiting Uber sedan and glowing green pickup pin in Drive An Uber",
        "title": "Drive An Uber Guide Hub",
        "summary": (
            f"Roblox Miami taxi sim hub: checked codes status ({m['code_status_short']} + phone UI check), "
            f"all {m['pass_count']} game passes ({m['total_robux_fmt']} R$ on-sale) bundle overlap planner, and 5-star car guide."
        ),
        "cta": "Open Drive An Uber Hub",
    }
    more_games_sync.upsert_more_game(root, entry)


def update_generate_sitemap_script(root: Path) -> None:
    p = root / "generate_sitemap.py"
    txt = p.read_text(encoding="utf-8")
    changed = False
    if "'/drive-an-uber/': '0.9'" not in txt:
        old = "    '/realistic-truck-simulator/': '0.9',"
        if old not in txt:
            raise RuntimeError("Expected '/realistic-truck-simulator/' priority marker in generate_sitemap.py")
        txt = txt.replace(old, old + "\n    '/drive-an-uber/': '0.9',", 1)
        changed = True
    if "'/drive-an-uber/about/': '0.5'" not in txt:
        old = "    '/realistic-truck-simulator/contact/': '0.5',"
        if old not in txt:
            raise RuntimeError("Expected '/realistic-truck-simulator/contact/' priority marker in generate_sitemap.py")
        txt = txt.replace(
            old,
            old + "\n    '/drive-an-uber/about/': '0.5',\n    '/drive-an-uber/contact/': '0.5',",
            1,
        )
        changed = True
    if "'drive-an-uber'" not in txt:
        old = "for sub_dir in ['drift-boss', 'xtreme-city-drifting', 'hardpack-rally', 'realistic-truck-simulator']:"
        if old not in txt:
            raise RuntimeError("Expected sub_dir list in generate_sitemap.py")
        txt = txt.replace(
            old,
            "for sub_dir in ['drift-boss', 'xtreme-city-drifting', 'hardpack-rally', 'realistic-truck-simulator', 'drive-an-uber']:",
            1,
        )
        changed = True
    if changed:
        write_preserve_eol(p, txt)


def update_sitemap(root: Path, pages_cfg: dict) -> None:
    p = root / "sitemap.xml"
    raw = p.read_text(encoding="utf-8")
    norm = raw.replace("\r\n", "\n")
    prefix = pages_cfg["site_origin"].rstrip("/") + "/drive-an-uber/"

    new_blocks = []
    for pg in pages_cfg["pages"]:
        loc = pages_cfg["site_origin"].rstrip("/") + pg["url"]
        prio = "0.9" if pg["id"] == "hub" else ("0.5" if pg.get("plain") else "0.8")
        freq = "monthly" if prio == "0.5" else "weekly"
        new_blocks.append(
            "  <url>\n"
            f"    <loc>{loc}</loc>\n"
            f"    <lastmod>{pg['updated']}</lastmod>\n"
            f"    <changefreq>{freq}</changefreq>\n"
            f"    <priority>{prio}</priority>\n"
            "  </url>"
        )
    replacement_chunk = "\n".join(new_blocks)

    # Remove ONLY individual /drive-an-uber/ <url> blocks (never deleting interleaved sibling blocks),
    # then insert the fresh section blocks at the first prior occurrence or before </urlset>.
    url_block_re = re.compile(r"  <url>\s*<loc>([^<]+)</loc>.*?</url>\n?", re.S)
    inserted = False

    def _replace_match(m_obj: re.Match) -> str:
        nonlocal inserted
        loc = m_obj.group(1).strip()
        if not loc.startswith(prefix):
            return m_obj.group(0)
        if not inserted:
            inserted = True
            return replacement_chunk + "\n"
        return ""

    new_norm = url_block_re.sub(_replace_match, norm)
    if not inserted:
        close_tag = "</urlset>"
        idx = new_norm.rfind(close_tag)
        if idx == -1:
            raise RuntimeError("Missing </urlset> in sitemap.xml")
        before = new_norm[:idx].rstrip("\n")
        new_norm = before + "\n" + replacement_chunk + "\n\n</urlset>"

    # Validate well-formed XML before writing
    ET.fromstring(new_norm)
    if new_norm.rstrip("\n") != norm.rstrip("\n"):
        write_preserve_eol(p, new_norm)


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
    prefix = "drive-an-uber/"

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
        "id": "drive-an-uber-ui",
        "enabled": True,
        "include": all_files,
        "exclude": [],
        "authorization": "Authorized 2026-12-28 by user command '/yanjiu Drive an Uber 目标老站:mywintercar.com(mywintercar.com/drive-an-uber/)' (GAME_HUB); local UI script with verified 64-hex file_sha256.",
        "checks": [
            {
                "tag": "script",
                "location": "body",
                "count": 1,
                "attrs": {"src": f"/assets/drive-an-uber/dau.js?v={js_hash}"},
                "boolean_attrs": ["defer"],
                "file_sha256": js_full_sha,
            }
        ],
    }

    existing_ui = [i for i, it in enumerate(cfg["integrations"]) if it["id"] == "drive-an-uber-ui"]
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
    hub_html = (root / "drive-an-uber" / "index.html").read_text(encoding="utf-8")
    if f"{m['for_sale_count']} ({m['total_robux_fmt']} R$)" not in hub_html:
        raise RuntimeError("Hub pass count/total mismatch")
    if 'id="faq"' not in hub_html or "FAQPage" not in hub_html:
        raise RuntimeError("Hub missing visible #faq or FAQPage JSON-LD")

    passes_html = (root / "drive-an-uber" / "gamepasses" / "index.html").read_text(encoding="utf-8")
    if f"Interactive Game Pass Database ({m['pass_count']} Listed)" not in passes_html:
        raise RuntimeError("Gamepasses H2 count mismatch")
    if f"{m['for_sale_count']} On-Sale ({m['total_robux_fmt']} R$ Total)" not in passes_html:
        raise RuntimeError("Gamepasses pill Robux total mismatch")
    if f"All {m['for_sale_count']} On-Sale Passes ({m['total_robux_fmt']} R$)" not in passes_html:
        raise RuntimeError("All On-Sale Passes preset label mismatch")

    codes_html = (root / "drive-an-uber" / "codes" / "index.html").read_text(encoding="utf-8")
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
        "theme": lf_hash(root, "/assets/drive-an-uber/theme.css"),
        "hub": lf_hash(root, "/assets/drive-an-uber/hub.css"),
        "js": lf_hash(root, "/assets/drive-an-uber/dau.js"),
    }
    js_full_sha = raw_sha256(root, "/assets/drive-an-uber/dau.js")

    builders = {
        "hub": build_hub,
        "codes": build_codes,
        "gamepasses": build_gamepasses,
        "beginner": build_beginner,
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

    # 5-axis mutation test:
    # 1) remove LUMA Membership (79 R$)
    # 2) add a brand-new 25 R$ on-sale pass
    # 3) reprice 2x Base Pay from 149 R$ -> 160 R$ (verifies Street King parts sum 277 -> 288 and diff 22 -> 11)
    # 4) inject 1 active promo code
    mut_game = copy.deepcopy(game)
    mut_game["gamepasses"] = [p for p in mut_game["gamepasses"] if p["slug"] != "luma-membership"]
    for p in mut_game["gamepasses"]:
        if p["slug"] == "2x-base-pay":
            p["price_robux"] = 160
    mut_game["gamepasses"].append(
        {
            "slug": "test-neon-horn",
            "id": 9999999991,
            "name": "Test Neon Horn",
            "for_sale": True,
            "price_robux": 25,
            "category": "utility",
            "category_label": "Utility & Travel",
            "priority_tier": "Collector",
            "cash_effect": "Synthetic horn effect",
            "created": "2026-12-28",
            "updated": "2026-12-28",
            "sale_deadline": None,
            "includes_slugs": [],
            "cash_grant": 0,
            "icon": "/assets/drive-an-uber/icons/pass-radar-speed-cameras.webp",
            "official_summary": "Synthetic test pass.",
            "buyer_verdict": "Synthetic test pass.",
            "overlap_note": "Standalone synthetic pass.",
        }
    )
    mut_game["codes"]["active"] = [
        {"code": "MIAMI2026", "reward": "$1,000 Cash", "added": "2026-12-28"}
    ]

    # Expected on-sale total: 2834 - 79 + (160 - 149) + 25 = 2791 R$, 16 on-sale passes
    mut_m = compute_metrics(mut_game)
    if mut_m["for_sale_count"] != 16 or mut_m["total_robux"] != 2791:
        raise RuntimeError(f"Mutation pass total mismatch: {mut_m}")
    if mut_m["sk_parts_sum"] != 288 or mut_m["sk_diff"] != 11:
        raise RuntimeError(f"Mutation Street King dynamic math mismatch: {mut_m}")
    if mut_m["active_code_count"] != 1:
        raise RuntimeError(f"Mutation active code count mismatch: {mut_m}")

    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        for rel in ("assets/guide-article-layout.css", "assets/drive-an-uber"):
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

        passes_html = (tmp / "drive-an-uber" / "gamepasses" / "index.html").read_text(encoding="utf-8")
        if "2,834" in passes_html or "LUMA Membership" in passes_html:
            raise RuntimeError("Mutation test failed: stale pass total or removed pass leaked")
        if "All 16 On-Sale Passes (2,791 R$)" not in passes_html or "test-neon-horn" not in passes_html:
            raise RuntimeError("Mutation test failed: All On-Sale preset did not track added pass")
        if "Grind Duo (2x + Dispatch) (219 R$)" not in passes_html:
            raise RuntimeError("Mutation test failed: Grind Duo preset did not reflect 160 R$ reprice")
        if "Standalone (288 R$)" not in passes_html:
            raise RuntimeError("Mutation test failed: Street King standalone sum did not update to 288 R$")

        codes_html = (tmp / "drive-an-uber" / "codes" / "index.html").read_text(encoding="utf-8")
        if "MIAMI2026" not in codes_html or 'data-copy-text="MIAMI2026"' not in codes_html:
            raise RuntimeError("Mutation test failed: active code row or copy button missing")

    # 5th axis: taking Dispatch Pro off-sale must drop Efficiency Trio & Grind Duo presets cleanly
    off_disp = copy.deepcopy(game)
    for p in off_disp["gamepasses"]:
        if p["slug"] == "dispatch-pro":
            p["for_sale"] = False
            p["price_robux"] = None
    off_presets = resolve_presets(off_disp)
    if any(p["id"] in ("grind-duo", "efficiency-trio") for p in off_presets):
        raise RuntimeError(f"Mutation test failed: presets survived after Dispatch Pro went off-sale: {off_presets}")

    # 6th axis: interleaved non-DAU URL in sitemap.xml must survive update_sitemap untouched
    with tempfile.TemporaryDirectory() as td_sm:
        sm_root = Path(td_sm)
        sample_sm = (
            '<?xml version="1.0" encoding="UTF-8"?>\n'
            '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n\n'
            '  <url>\n    <loc>https://mywintercar.com/drive-an-uber/</loc>\n    <lastmod>2026-12-27</lastmod>\n    <changefreq>weekly</changefreq>\n    <priority>0.9</priority>\n  </url>\n'
            '  <url>\n    <loc>https://mywintercar.com/interleaved-sibling/</loc>\n    <lastmod>2026-12-20</lastmod>\n    <changefreq>weekly</changefreq>\n    <priority>0.8</priority>\n    <xhtml:link/>\n  </url>\n'
            '  <url>\n    <loc>https://mywintercar.com/drive-an-uber/codes/</loc>\n    <lastmod>2026-12-27</lastmod>\n    <changefreq>weekly</changefreq>\n    <priority>0.8</priority>\n  </url>\n\n'
            '</urlset>\n'
        ).replace("<xhtml:link/>", "")
        (sm_root / "sitemap.xml").write_text(sample_sm, encoding="utf-8")
        update_sitemap(sm_root, pages_cfg)
        sm_out = (sm_root / "sitemap.xml").read_text(encoding="utf-8")
        if "https://mywintercar.com/interleaved-sibling/" not in sm_out or sm_out.count("https://mywintercar.com/drive-an-uber/") != 6:
            raise RuntimeError(f"Mutation test failed: interleaved sibling lost or wrong DAU count in sitemap:\n{sm_out}")

    print("build_drive_an_uber.py --self-test PASS (6-axis pass/bundle/code/interleaved-sitemap mutation verified)")


def main() -> int:
    parser = argparse.ArgumentParser(description="Build Drive An Uber GAME_HUB pages and sync shared manifests.")
    parser.add_argument("--self-test", action="store_true", help="Run mutation self-tests without modifying repo files.")
    args = parser.parse_args()
    if args.self_test:
        run_self_test()
        return 0

    pages_cfg = json.loads(DATA_PAGES.read_text(encoding="utf-8"))
    game = json.loads(DATA_GAME.read_text(encoding="utf-8"))
    build_all(ROOT, pages_cfg, game, sync_shared=True)
    print(f"Built {len(pages_cfg['pages'])} Drive An Uber pages + synced privacy, index More Games, sitemap, and integrations.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
