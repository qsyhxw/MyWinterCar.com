#!/usr/bin/env python3
"""Content gate for v3.20 pages (00 §1.4/§4, 08 format table).

Usage:
  python content_gate.py SITE_ROOT [paths...] [--allow ALLOW.json] [--report-only]
  python content_gate.py --sites PARENT_DIR [--min-sites 2]   (v3.21 cross-site fingerprint report)
  python content_gate.py --theme SITE_ROOT GAME_DIR [GAME_DIR ...] [--report-only]   (v3.22 game theme check)

- SITE_ROOT: project root (public files live here).
- paths: optional list of HTML files (relative to SITE_ROOT) to check; default = all
  public index.html / *.html excluding _private, node_modules, dist, build, outputs,
  scripts, src, config, and trust/404 pages.
- --allow: JSON {"/url/path/": {"max_external": 6, "reason": "..."}} for recorded exceptions.
- --report-only: always exit 0 (use for audits of old pages).

Exit code 1 when any checked page has a BLOCK finding.
"""
import html as html_lib
import hashlib
import json
import math
import re
import sys
from pathlib import Path
from urllib.parse import urlparse

SKIP_DIRS = {"_private", "node_modules", "dist", "build", "outputs", "scripts", "src",
             "config", ".git", "PAGE_REPORTS", "assets", "work", "tests", "fixtures", "tmp", "backup", "backups"}
TRUST = re.compile(r"(?:^|/)(about|contact|privacy|privacy-policy|terms|disclaimer|editorial-policy)(/|\.html$|$)")

BANNED = [
    r"not tested by this site", r"we have not (?:personally )?tested", r"no gameplay test",
    r"no hands-on test", r"no claim of hands-on", r"source-based (?:guide|guidance)",
    r"does not claim an independent playtest", r"community reports describe",
    r"one reported route", r"decision framework", r"this checklist is our",
    r"not an official tier list", r"what this guide does not rank",
    r"source changes detected", r"editorial recommendations are awaiting review",
    r"automatic checks do not validate", r"external site, opens in a new tab",
    r"\(opens in a new tab\)", r"未实测", r"本站未(?:实际)?测试",
]
# v3.21: retelling community posts instead of stating the answer (00 §1.2).
RETELL = [
    r"\b(?:a|one|another|the original|the stuck) (?:player|user|commenter|poster|redditor)s? (?:reports?|says?|said|describes?|points?|suggests?|warns?|claims?|supplied|mentions?)",
    r"\bin a (?:launch-week |recent |separate |late-progress )?(?:reddit|steam|forum|help|discussion) (?:thread|post|reply|discussion)",
    r"\b(?:another|a separate|the player|a single player) (?:report|reply)\b",
    r"\bthe reply (?:points|says|suggests)", r"\bplayer leads?\b", r"\bu/[A-Za-z0-9_-]{3,}",
    r"\bcommunity (?:guides?|wikis?|posts?|lore) (?:note|notes|document|documents|suggest|suggests|report|reports|claim|claims)\b",
    r"\bcommunity-documented [a-z -]{1,30} (?:notes?|suggests?|claims?)\b",
]
BANNED_H2 = re.compile(r"^((external\s+)?sources?(\s*(&|and)\s*(verification|checks|limits|version|evidence limits|edition limits))?|references|检查依据)$", re.I)

# Official store / promo / generic scene or background images do not count as task screenshots on inner pages (08, v3.37).
PROMO_IMG = re.compile(r"(?i)(?:/steam/|/promo/|/scenes/|scene[-_]\d+|capsule|key[-_]?art|press[-_]?kit|bar[-_]?bg|hero[-_]?bg)")
PRE_RELEASE_NOTICE = re.compile(r"(?i)(?:subject to (?:change|final)|pre-release information|发售前信息|以正式版为准)")
ROUTE_URL = re.compile(r"(?i)(?:how-to-|ending|location|puzzle|quest|route)")
DECOR_EMOJI = re.compile(r"[\U0001F300-\U0001FAFF\u2600-\u26FF\u2700-\u27BF]")

# format -> (max external links, min images, first-screen check)
FORMATS = {
    "codes": (2, 1, "table"), "build": (2, 8, "loadout"), "tier": (2, 10, "tier-grid"),
    "database": (2, 1, "filter"), "entry": (2, 1, "table"), "location": (2, 2, "img"),
    "fix": (2, 1, "ol"), "platform": (3, 1, "table"), "beginner": (2, 3, "ol"),
    "hub": (3, 6, "hub"), "play": (3, 1, None), "other": (3, 1, None),
}


def strip(html, tags=("script", "style", "svg", "noscript")):
    for t in tags:
        html = re.sub(rf"(?is)<{t}\b.*?</{t}>", " ", html)
    return html


def main_block(html):
    m = re.search(r"(?is)<main\b.*?</main>", html)
    if m:
        return m.group(0)
    body = re.sub(r"(?is)<(header|nav|footer)\b.*?</\1>", " ", html)
    return body


def text_of(fragment):
    t = re.sub(r"<[^>]+>", " ", fragment)
    t = html_lib.unescape(t)
    t = t.replace("\xa0", " ")
    t = re.sub(r"\s+", " ", t).strip()
    return re.sub(r"\s+([.,;:!?])", r"\1", t)


def check_faq_parity(html, findings):
    """Strict 1:1 FAQPage JSON-LD parity against visible HTML (v3.39; v3.44 strict container).

    Strips <script> blocks before checking visible content so JSON-LD can never
    match itself. Requires a visible, non-hidden <section id="faq"> whenever
    FAQPage JSON-LD is present (no fallback to loose full-page substring search):
      1. total <details> count == parsed <details><summary>/<p> pair count
         (catches extra non-standard markup such as <div> answers);
      2. visible pair count == JSON-LD mainEntity count;
      3. every (question, answer) pair matches in exact order (catches swapped answers);
      4. visible <section id="faq"> with <details> cannot omit FAQPage JSON-LD;
      5. hidden / aria-hidden="true" / display:none / renamed #faq triggers BLOCK.
    """
    visible_html = re.sub(r"(?is)<script\b[^>]*>.*?</script>", "", html)
    faq_sec_m = re.search(r'(?is)<section\b([^>]*\bid=["\']faq["\'][^>]*)>(.*?)</section>', visible_html)
    faq_attrs = faq_sec_m.group(1) if faq_sec_m else ""
    faq_hidden = bool(
        re.search(r'(?i)(?:^|\s)hidden(?:\s|=|$)', faq_attrs)
        or re.search(r'(?i)\baria-hidden\s*=\s*["\']true["\']', faq_attrs)
        or re.search(r'(?i)display\s*:\s*none', faq_attrs)
    )
    faq_sec = faq_sec_m.group(2) if (faq_sec_m and not faq_hidden) else ""
    total_details = len(re.findall(r"(?i)<details\b", faq_sec)) if faq_sec else 0
    vis_pairs = [
        (text_of(q), text_of(a))
        for q, a in re.findall(
            r"(?is)<details\b[^>]*>\s*<summary[^>]*>(.*?)</summary>\s*<p[^>]*>(.*?)</p>(?:\s*<div[^>]*>.*?</div>)?\s*</details>",
            faq_sec,
        )
    ] if faq_sec else []

    faq_schemas = []
    for raw in re.findall(r'(?is)<script\b[^>]*type=["\']application/ld\+json["\'][^>]*>(.*?)</script>', html):
        try:
            obj = json.loads(raw)
        except Exception:
            continue
        nodes = obj.get("@graph", [obj]) if isinstance(obj, dict) else (obj if isinstance(obj, list) else [])
        for n in nodes:
            if isinstance(n, dict) and n.get("@type") == "FAQPage":
                faq_schemas.append(n)

    if faq_sec and total_details > 0 and not faq_schemas:
        findings.append(("BLOCK", f"visible #faq section has {total_details} <details> items but no FAQPage JSON-LD"))
        return
    if not faq_schemas:
        return
    if len(faq_schemas) > 1:
        findings.append(("BLOCK", f"multiple FAQPage JSON-LD blocks ({len(faq_schemas)})"))
        return

    entities = faq_schemas[0].get("mainEntity") or []
    if not entities:
        findings.append(("BLOCK", "empty FAQPage JSON-LD mainEntity"))
        return

    if faq_sec:
        if total_details != len(vis_pairs):
            findings.append((
                "BLOCK",
                f"non-standard <details> FAQ markup in #faq: totalDetails={total_details} vs parsedPairs={len(vis_pairs)}",
            ))
            return
        if len(entities) != len(vis_pairs):
            findings.append((
                "BLOCK",
                f"FAQ count mismatch: schema={len(entities)} vs visible #faq={len(vis_pairs)}",
            ))
            return
        for idx, (item, (vq, va)) in enumerate(zip(entities, vis_pairs), start=1):
            sq = text_of(str(item.get("name") or ""))
            sa = text_of(str((item.get("acceptedAnswer") or {}).get("text") or ""))
            if not sq or sq != vq:
                findings.append(("BLOCK", f"FAQ question mismatch at #{idx}: schema='{sq[:60]}' vs visible='{vq[:60]}'"))
            if not sa or sa != va:
                findings.append(("BLOCK", f"FAQ answer mismatch at #{idx} ({sq[:60]})"))
    else:
        reason = 'hidden <section id="faq">' if (faq_sec_m and faq_hidden) else 'missing <section id="faq">'
        findings.append(("BLOCK", f'FAQPage JSON-LD present but visible non-hidden <section id="faq"> is required ({reason})'))


def check_jsonld_and_fragments(path, root, html, findings):
    """Validate JSON-LD parsing/script safety and internal #fragment targets (v3.40)."""
    for idx, raw in enumerate(re.findall(r'(?is)<script\b[^>]*type=["\']application/ld\+json["\'][^>]*>(.*?)</script>', html), start=1):
        if re.search(r"</script", raw, re.I):
            findings.append(("BLOCK", f"JSON-LD #{idx} contains unescaped </script sequence"))
        elif "<" in raw:
            findings.append(("WARN", f"JSON-LD #{idx} contains unescaped '<' (prefer \\u003c)"))
        try:
            json.loads(raw)
        except Exception as exc:
            findings.append(("BLOCK", f"invalid JSON-LD #{idx}: {exc}"))

    visible_html = re.sub(r"(?is)<script\b[^>]*>.*?</script>", "", html)
    checked = set()
    for raw_href in re.findall(r'(?i)<a\b[^>]*\bhref=["\']([^"\']*#[^"\']+)["\']', visible_html):
        if re.match(r"^(?:https?:|mailto:|tel:|javascript:)", raw_href, re.I):
            continue
        path_part, frag = raw_href.split("#", 1)
        frag = frag.strip()
        if not frag or frag.lower() == "top":
            continue
        clean = path_part.split("?")[0]
        if not clean:
            target = path
        elif clean == "/":
            target = root / "index.html"
        elif clean.startswith("/"):
            rel_t = clean.lstrip("/")
            target = (root / rel_t / "index.html") if clean.endswith("/") else (root / rel_t)
        else:
            continue
        key = (str(target), frag)
        if key in checked:
            continue
        checked.add(key)
        if not target.exists() or target.suffix.lower() != ".html":
            continue
        t_html = html if target.resolve() == path.resolve() else target.read_text(encoding="utf-8", errors="ignore")
        if not re.search(rf'(?i)\b(?:id|name)=["\']{re.escape(frag)}["\']', t_html):
            findings.append(("BLOCK", f"broken internal fragment anchor: {raw_href}"))

    # v3.45: verify 8-hex ?v= query hashes on local text assets match LF-normalized SHA-256 (prevents CRLF/LF drift).
    checked_assets = set()
    for raw_asset, ver in re.findall(r'(?i)\b(?:href|src)=["\'](/[^"\'?#]+\.(?:css|js|json|svg))\?v=([0-9a-f]{8})["\']', html):
        key = (raw_asset, ver.lower())
        if key in checked_assets:
            continue
        checked_assets.add(key)
        asset_path = root / raw_asset.lstrip("/")
        if not asset_path.is_file():
            continue
        lf_hash = hashlib.sha256(asset_path.read_bytes().replace(b"\r\n", b"\n")).hexdigest()[:8]
        if lf_hash != ver.lower():
            findings.append(("BLOCK", f"asset ?v= hash mismatch (LF-normalized): {raw_asset}?v={ver} != {lf_hash}"))


def check(path, root, domain, allow):
    rel = path.relative_to(root).as_posix()
    url = "/" + re.sub(r"(index)?\.html$", "", rel)
    raw_bytes = path.read_bytes()
    html = raw_bytes.decode("utf-8", errors="ignore")
    if re.search(r'(?i)<meta[^>]+name="robots"[^>]+noindex', html):
        return url, None, []
    body = strip(html)
    main = main_block(body)
    fmt_m = re.search(r'<body[^>]*data-format="([a-z-]+)"', html)
    fmt = fmt_m.group(1) if fmt_m else None
    findings = []

    if b"\r\n" in raw_bytes and b"\n" in raw_bytes.replace(b"\r\n", b""):
        findings.append(("WARN", "mixed CRLF/LF line endings (normalize generator output to LF)"))

    txt = text_of(main)
    for pat in BANNED:
        n = len(re.findall(pat, txt, re.I))
        if n:
            findings.append(("BLOCK", f"banned phrase x{n}: /{pat}/"))
    retell = sum(len(re.findall(p, txt, re.I)) for p in RETELL)
    if retell:
        findings.append(("BLOCK", f"retelling community posts x{retell} (state the answer; sources go to FACT_CHECK)"))
    for h2 in re.findall(r"(?is)<h2[^>]*>(.*?)</h2>", main):
        if BANNED_H2.match(text_of(h2)):
            findings.append(("BLOCK", f"sources-style H2: {text_of(h2)}"))
    cites = len(re.findall(r'href="#source-\d+"|<sup[^>]*>\s*<a[^>]+href="#', main))
    if cites:
        findings.append(("BLOCK", f"citation markers x{cites}"))

    ext = []
    # A video's "Watch on YouTube" caption link is creator credit, not an outbound step (08 video rules).
    no_video = re.sub(r'(?is)<figure class="yt-embed">.*?</figure>', "", main)
    for href in re.findall(r'(?i)<a\b[^>]*href="(https?://[^"]+)"', no_video):
        host = urlparse(href).netloc.lower().removeprefix("www.")
        if domain and host.endswith(domain):
            continue
        ext.append(href)
    limits = FORMATS.get(fmt or "other") or FORMATS["other"]
    max_ext = allow.get(url, {}).get("max_external", limits[0])
    if len(ext) > max_ext:
        findings.append(("BLOCK", f"external links {len(ext)} > {max_ext} ({len(set(urlparse(e).netloc for e in ext))} domains)"))

    # Video thumbnails are the creator's artwork, not page media (08 video rules, v3.21).
    # Official promo / store / background art does not count as task screenshots on inner pages (08, v3.36).
    no_yt_img = re.sub(r'(?is)<button[^>]*class="yt-facade".*?</button>', "", main)
    img_tags = re.findall(r"(?i)<img\b[^>]*>", no_yt_img)
    promo_imgs = 0
    if fmt != "hub":
        real_tags = []
        for tag in img_tags:
            src_m = re.search(r'\bsrc="([^"]+)"', tag)
            src = src_m.group(1) if src_m else ""
            if PROMO_IMG.search(src):
                promo_imgs += 1
            else:
                real_tags.append(tag)
        imgs = len(real_tags)
    else:
        imgs = len(img_tags)
    is_trust = bool(TRUST.search(path.relative_to(root).as_posix()))
    min_img = 0 if is_trust else allow.get(url, {}).get("min_images", limits[1])
    if imgs < min_img:
        extra = f" ({promo_imgs} promo/store img excluded; use gameplay frames)" if promo_imgs else ""
        findings.append(("BLOCK" if fmt else "WARN", f"images {imgs} < {min_img} for format {fmt or 'other'}{extra}"))
    if fmt == "other" and ROUTE_URL.search(url) and imgs < 2:
        findings.append(("WARN", "route/ending page uses format 'other' with <2 gameplay images (consider F5 location + gameplay frames)"))

    # v3.24 alt rules (08): content images need a descriptive, unique alt; filenames are not alt text.
    alts = []
    for tag in re.findall(r"(?i)<img\b[^>]*>", re.sub(r'(?is)<button[^>]*class="yt-facade".*?</button>', "", main)):
        alt = re.search(r'\balt="([^"]*)"', tag)
        if alt is None:
            findings.append(("BLOCK", "img without alt attribute"))
            continue
        a = alt.group(1).strip()
        if a and re.fullmatch(r"[\w\-]+\.(?:png|jpe?g|webp|gif|svg)", a, re.I):
            findings.append(("BLOCK", f"alt is a filename: {a}"))
        if a:
            alts.append(a.lower())
    dup = [a for a in set(alts) if alts.count(a) > 1 and len(a) > 3]
    if dup:
        findings.append(("WARN", f"same alt on several images: {dup[0][:60]}"))

    # v3.42 image declared width/height vs real local image aspect ratio check (avoid CLS from stale 16:9 estimates)
    try:
        from PIL import Image as _PILImage
    except Exception:
        _PILImage = None
    if _PILImage is not None:
        for tag in img_tags:
            src_m = re.search(r'\bsrc="([^"]+)"', tag)
            w_m = re.search(r'\bwidth="(\d+)"', tag)
            h_m = re.search(r'\bheight="(\d+)"', tag)
            if not (src_m and w_m and h_m):
                continue
            src = src_m.group(1).split("?", 1)[0]
            dw, dh = int(w_m.group(1)), int(h_m.group(1))
            if not src.startswith("/") or dw < 120 or dh < 120:
                continue
            img_file = root / src.lstrip("/")
            if not img_file.is_file():
                continue
            try:
                with _PILImage.open(img_file) as im:
                    rw, rh = im.size
            except Exception:
                continue
            if rw > 0 and rh > 0:
                diff = abs((dw / dh) - (rw / rh)) / (rw / rh)
                if diff > 0.08:
                    findings.append(("WARN", f"img width/height ratio mismatch ({dw}x{dh} vs actual {rw}x{rh}): {src}"))

    h1 = re.search(r"(?is)<h1[^>]*>(.*?)</h1>", body)
    if not h1:
        findings.append(("BLOCK", "missing H1"))
    else:
        h1_txt = text_of(h1.group(1))
        # Database numeric promise check (v3.36): "All 35" in H1 should not be collapsed into 14 summary rows.
        if fmt == "database":
            num_m = re.search(r"\b(?:all|every)\s+(\d{2,3})\b", h1_txt, re.I)
            if num_m:
                want_n = int(num_m.group(1))
                tb = re.search(r"(?is)<tbody[^>]*>(.*?)</tbody>", main)
                row_n = len(re.findall(r"(?i)<tr\b", tb.group(1))) if tb else 0
                if row_n < want_n:
                    findings.append(("BLOCK", f"database H1 promises {want_n} items but table has {row_n} rows"))

    # Title & meta description length check (03 §4, Advisory WARN so existing TDK protection is respected).
    t_m = re.search(r"(?is)<title[^>]*>(.*?)</title>", html)
    d_m = re.search(r'(?i)<meta[^>]+name="description"[^>]+content="([^"]*)"', html)
    if t_m:
        t_txt = text_of(t_m.group(1))
        is_cjk = bool(re.search(r"[\u4e00-\u9fff\u3040-\u30ff]", t_txt))
        t_lim = 30 if is_cjk else 60
        if len(t_txt) > t_lim:
            findings.append(("WARN", f"title length {len(t_txt)} > {t_lim} chars"))
    if d_m:
        d_txt = text_of(d_m.group(1))
        is_cjk = bool(re.search(r"[\u4e00-\u9fff\u3040-\u30ff]", d_txt))
        if is_cjk:
            if len(d_txt) > 80:
                findings.append(("WARN", f"meta description length {len(d_txt)} > 80 chars"))
        else:
            if len(d_txt) < 100 or len(d_txt) > 160:
                findings.append(("WARN", f"meta description length {len(d_txt)} outside 100-160 chars"))

    first = re.split(r"(?i)<h2\b", main, maxsplit=1)[0]
    need = limits[2]
    if need == "table" and "<table" not in first.lower():
        findings.append(("WARN", "no table before first H2"))
    elif need == "ol" and "<ol" not in first.lower():
        findings.append(("WARN", "no ordered steps before first H2"))
    elif need == "img" and "<img" not in first.lower():
        findings.append(("WARN", "no image before first H2"))
    elif need in ("loadout", "tier-grid") and need not in first:
        findings.append(("WARN", f"no .{need} before first H2"))
    elif need == "filter":
        if not re.search(r"(?i)<input|<select", main):
            findings.append(("WARN", "no search/filter control"))
        if not re.search(r"(?i)(?:data-sort|aria-sort|sortable|sort[-_]?by|\bsort\b)", main):
            findings.append(("WARN", "database page lacks sortable control (08 F4)"))
        tb = re.search(r"(?is)<tbody[^>]*>(.*?)</tbody>", main)
        tb_rows = re.findall(r"(?is)<tr\b[^>]*>.*?</tr>", tb.group(1)) if tb else []
        if len(tb_rows) >= 5 and not allow.get(url, {}).get("skip_row_icons"):
            icon_rows = sum(1 for r in tb_rows if re.search(r"(?i)<img\b", r))
            need_icons = math.ceil(len(tb_rows) * 0.8)
            if icon_rows < need_icons:
                findings.append(("WARN", f"database table has {len(tb_rows)} rows but only {icon_rows} rows with icons (<80%, 08 F4)"))
        if re.search(r"(?i)\bevery\s+(?:confirmed|single)\b", text_of(first)):
            row_n = len(tb_rows)
            if row_n < 15:
                findings.append(("WARN", f"database claims 'every ...' with only {row_n} rows (verify split granularity)"))
    elif need == "hub":
        pre_h2_links = set(re.findall(r'(?i)<a\b[^>]*href="(/[^"#?]*[^"]*)"', first))
        entry_links = set()
        for m in re.finditer(r'(?is)<(section|div|ul|nav)\b[^>]*data-hub-entries\b[^>]*>.*?</\1>', main):
            entry_links.update(re.findall(r'(?i)<a\b[^>]*href="(/[^"#?]*[^"]*)"', m.group(0)))
        cards = max(len(re.findall(r'(?i)<a\b[^>]*href="/[^"]*"', first)), len(pre_h2_links | entry_links))
        if cards < 6:
            findings.append(("WARN", f"hub first screen has {cards} internal entries (<6)"))

    # Pre-release boundary check (v3.37, 00 §1.2): pages marked data-lifecycle="pre-release" must state pre-release boundary near top.
    if re.search(r'(?i)<body[^>]*data-lifecycle="pre-release"', html):
        if not PRE_RELEASE_NOTICE.search(text_of(first)):
            findings.append(("BLOCK", "pre-release page missing top 'pre-release / subject to change' notice (00 §1.2)"))

    # Strict FAQPage 1:1 visible parity check (v3.39, 03 §4.1 / 04 §1).
    check_faq_parity(html, findings)

    # JSON-LD parse/escape & internal #fragment anchor checks (v3.40).
    check_jsonld_and_fragments(path, root, html, findings)

    # Full-page decorative emoji check (v3.40, 02 §2.1).
    if DECOR_EMOJI.search(body):
        findings.append(("WARN", "decorative emoji found in HTML body (02 §2.1: use real in-game icons)"))

    if not fmt:
        findings.append(("WARN", "no data-format on <body> (08)"))
    dated = len(re.findall(r"(?i)\b(checked|verified)\b[^.]{0,40}\b20\d\d\b", txt))
    if dated > 1:
        findings.append(("WARN", f"{dated} 'checked <date>' lines (keep one Updated line)"))
    return url, fmt, findings


def shell_phrases(html):
    """Fixed copy outside the article answer: header/nav/footer text, badges, eyebrow labels."""
    blocks = [m.group(0) for m in re.finditer(r"(?is)<(header|nav|footer)\b.*?</\1>", html)]
    blocks += re.findall(r'(?is)<[^>]+class="[^"]*(?:eyebrow|kicker|badge|tagline|camp-note|site-note)[^"]*"[^>]*>.*?</[a-z0-9]+>', html)
    out = set()
    for b in blocks:
        for seg in re.split(r"[.!?|·•\n]", text_of(strip(b))):
            w = re.sub(r"[^a-z0-9' ]", " ", seg.lower()).split()
            if len(w) >= 3:
                out.add(" ".join(w))
    return out


def cross_sites(parent, min_sites=2):
    """Report shell copy shared by independent domains (00 §3, v3.21)."""
    parent = Path(parent)
    seen = {}
    for site in sorted(d for d in parent.iterdir() if d.is_dir() and "." in d.name and (d / "index.html").exists()):
        name = site.name.lower()
        game = re.split(r"[.-]", name)[0]
        files = [site / "index.html"] + [f for f in list(site.glob("*/index.html"))[:6]]
        for f in files:
            for ph in shell_phrases(f.read_text(encoding="utf-8", errors="ignore")):
                if game[:6] in ph.replace(" ", ""):
                    continue
                seen.setdefault(ph, set()).add(name)
    rows = sorted(((ph, s) for ph, s in seen.items() if len(s) >= min_sites), key=lambda x: -len(x[1]))
    for ph, s in rows[:80]:
        print(f"WARN shared x{len(s)}: \"{ph}\" -> {', '.join(sorted(s)[:6])}{' ...' if len(s) > 6 else ''}")
    print(f"\n{len(rows)} shell phrases shared by >= {min_sites} domains")
    return 0


def theme_check(root, games, report_only=False):
    """Every page under /{game}/ loads /assets/{game}/theme.css and no CSS from another game's asset folder (02 §2.1)."""
    root = Path(root)
    asset_dirs = {d.name for d in (root / "assets").iterdir() if d.is_dir()} if (root / "assets").exists() else set()
    blocks = 0
    for game in games:
        for f in sorted((root / game).rglob("*.html")):
            rel = f.relative_to(root).as_posix()
            if any(p in SKIP_DIRS or p.startswith(".") for p in f.relative_to(root).parts[:-1]):
                continue
            html = f.read_text(encoding="utf-8", errors="ignore")
            if re.search(r'(?i)<meta[^>]+name="robots"[^>]+noindex', html):
                continue
            css = [h.split("?")[0] for h in re.findall(r'<link rel="stylesheet" href="([^"]+)"', html)]
            issues = []
            if f"/assets/{game}/theme.css" not in css:
                issues.append(f"missing /assets/{game}/theme.css")
            foreign = [c for c in css if c.startswith("/assets/") and c.split("/")[2] in asset_dirs and c.split("/")[2] != game]
            if foreign:
                issues.append("loads other games' CSS: " + ", ".join(foreign))
            if issues:
                blocks += 1
                print(f"/{rel}")
                for i in issues:
                    print(f"  BLOCK: {i}")
    print(f"\ntheme check: {blocks} pages with BLOCK findings")
    return 0 if report_only or not blocks else 1


def manifest_check(root, manifest_path, assets_dir, report_only=False):
    """Verify active media-manifest.json entries match disk image files (0 symmetric diff + SHA-256 + origin_url, v3.43)."""
    root = Path(root).resolve()
    mpath = Path(manifest_path).resolve()
    adir = (root / assets_dir).resolve() if not Path(assets_dir).is_absolute() else Path(assets_dir).resolve()
    raw = json.loads(mpath.read_text(encoding="utf-8"))
    entries = raw if isinstance(raw, list) else raw.get("files", raw.get("items", []))
    blocks = 0
    warns = 0

    active = {}
    for e in entries:
        if e.get("status", "active") != "active":
            continue
        f_rel = str(e.get("file", "")).lstrip("/")
        if f_rel:
            active[f_rel] = e

    exts = {".webp", ".png", ".jpg", ".jpeg"}
    disk = {}
    if adir.exists():
        for p in sorted(adir.rglob("*")):
            if p.is_file() and p.suffix.lower() in exts:
                disk[p.relative_to(root).as_posix()] = p

    for f_rel in sorted(set(disk) - set(active)):
        blocks += 1
        print(f"  BLOCK: disk image missing from active manifest: /{f_rel}")
    for f_rel in sorted(set(active) - set(disk)):
        blocks += 1
        print(f"  BLOCK: active manifest entry missing on disk: /{f_rel}")

    for f_rel in sorted(set(disk) & set(active)):
        e = active[f_rel]
        p = disk[f_rel]
        want_sha = e.get("sha256")
        if want_sha:
            got_sha = hashlib.sha256(p.read_bytes()).hexdigest()
            if got_sha != want_sha:
                blocks += 1
                print(f"  BLOCK: sha256 mismatch for /{f_rel} (manifest={want_sha[:12]} disk={got_sha[:12]})")
        else:
            warns += 1
            print(f"  WARN: missing sha256 in manifest for /{f_rel}")
        if not e.get("origin_url") and not e.get("derived_from"):
            warns += 1
            print(f"  WARN: missing origin_url/derived_from in manifest for /{f_rel}")

    print(f"\nmanifest check: {len(disk)} disk images, {len(active)} active entries; {blocks} BLOCK, {warns} WARN")
    return 0 if report_only or blocks == 0 else 1


def self_test():
    """Built-in regression self-test for v3.44 strict FAQ container parity."""
    base = (
        '<script type="application/ld+json">'
        '{"@context":"https://schema.org","@type":"FAQPage","mainEntity":'
        '[{"@type":"Question","name":"Q1?","acceptedAnswer":{"@type":"Answer","text":"A1."}}]}'
        '</script>'
        '<section id="faq"><details><summary>Q1?</summary><p>A1.</p></details></section>'
    )
    ok_findings = []
    check_faq_parity(base, ok_findings)
    if ok_findings:
        raise RuntimeError(f"Expected 0 findings on valid FAQ, got {ok_findings}")
    mutations = {
        "renamed_id": base.replace('id="faq"', 'id="faq2"', 1),
        "hidden_attr": base.replace('id="faq"', 'id="faq" hidden', 1),
        "aria_hidden": base.replace('id="faq"', 'id="faq" aria-hidden="true"', 1),
        "display_none": base.replace('id="faq"', 'id="faq" style="display:none"', 1),
    }
    for name, mutated in mutations.items():
        f = []
        check_faq_parity(mutated, f)
        if not any(lvl == "BLOCK" for lvl, _ in f):
            raise RuntimeError(f"Mutation {name} failed to trigger BLOCK: {f}")
    print("content_gate.py self-test PASS (valid FAQ + 4 container mutations blocked).")
    return 0


def main():
    args = [a for a in sys.argv[1:]]
    if "--self-test" in args:
        sys.exit(self_test())
    if "--manifest" in args:
        i = args.index("--manifest")
        mpath = args[i + 1]
        del args[i:i + 2]
        if "--assets-dir" not in args:
            print("usage: content_gate.py <root> --manifest <manifest.json> --assets-dir <rel-or-abs-dir>")
            sys.exit(2)
        j = args.index("--assets-dir")
        adir = args[j + 1]
        del args[j:j + 2]
        report_only = "--report-only" in args
        rest = [a for a in args if not a.startswith("--")]
        if not rest:
            print("usage: content_gate.py <root> --manifest <manifest.json> --assets-dir <rel-or-abs-dir>")
            sys.exit(2)
        sys.exit(manifest_check(rest[0], mpath, adir, report_only))
    if "--theme" in args:
        rest = [a for a in args if not a.startswith("--")]
        sys.exit(theme_check(rest[0], rest[1:], "--report-only" in args))
    if "--sites" in args:
        i = args.index("--sites")
        ms = int(args[args.index("--min-sites") + 1]) if "--min-sites" in args else 2
        sys.exit(cross_sites(args[i + 1], ms))
    report_only = "--report-only" in args
    allow = {}
    if "--allow" in args:
        i = args.index("--allow")
        allow = json.loads(Path(args[i + 1]).read_text(encoding="utf-8"))
        del args[i:i + 2]
    args = [a for a in args if not a.startswith("--")]
    if not args:
        print(__doc__)
        sys.exit(2)
    root = Path(args[0]).resolve()
    domain = root.name.lower().removeprefix("www.")
    if args[1:]:
        files = [root / p for p in args[1:]]
    else:
        files = []
        for f in root.rglob("*.html"):
            parts = f.relative_to(root).parts
            if any(p in SKIP_DIRS or p.startswith(".") for p in parts[:-1]) or f.name == "404.html":
                continue
            if TRUST.search(f.relative_to(root).as_posix()):
                continue
            files.append(f)
    blocks = 0
    summary = {}
    for f in sorted(files):
        url, fmt, findings = check(f, root, domain, allow)
        if not findings:
            continue
        for level, msg in findings:
            key = re.sub(r"(?<![A-Za-z])\d+", "N", msg.split(":")[0] if "phrase" in msg else msg)
            key = re.sub(r"\(.*?\)", "", key).strip()
            summary[key] = summary.get(key, 0) + 1
        if any(l == "BLOCK" for l, _ in findings):
            blocks += 1
        print(f"{url} [{fmt or '-'}]")
        for level, msg in findings:
            print(f"  {level}: {msg}")
    print(f"\nchecked {len(files)} pages; {blocks} with BLOCK findings")
    for k, v in sorted(summary.items(), key=lambda x: -x[1]):
        print(f"  {v:4d}  {k}")
    sys.exit(0 if report_only or blocks == 0 else 1)


if __name__ == "__main__":
    main()
