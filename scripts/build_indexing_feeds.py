#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Zero-dependency generator for sitemap-recent.xml, RSS 2.0 feed.xml, IndexNow key file, and IndexNow push."""
import argparse
import email.utils
import hashlib
import html as html_lib
import json
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from pathlib import Path

DOMAIN = "mywintercar.com"
TRUST_SKIP_RE = re.compile(
    r"/(?:about|contact|privacy|privacy-policy|terms|terms-of-service|disclaimer|dmca|"
    r"cookies|cookie-policy|404|search|sitemap)(?:\.html|/)?$",
    re.I,
)
TITLE_RE = re.compile(r"<title[^>]*>(.*?)</title>", re.I | re.S)
META_DESC_RE = re.compile(
    r'<meta[^>]+name=["\']description["\'][^>]+content=["\'](.*?)["\']|'
    r'<meta[^>]+content=["\'](.*?)["\'][^>]+name=["\']description["\']',
    re.I | re.S,
)
YMD_RE = re.compile(r"(\d{4}-\d{2}-\d{2})")


def xml_escape(s: str) -> str:
    return (
        (s or "")
        .replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace('"', "&quot;")
        .replace("'", "&apos;")
    )


def indexnow_key_for_domain(domain: str) -> str:
    return hashlib.sha256(f"indexnow-key::{domain.strip().lower()}".encode("utf-8")).hexdigest()[:32]


def is_skip_url(url: str) -> bool:
    p = urllib.parse.urlparse(url or "").path or "/"
    return bool(TRUST_SKIP_RE.search(p))


def parse_sitemap(sitemap_path: Path) -> list:
    txt = sitemap_path.read_text(encoding="utf-8", errors="ignore")
    root = ET.fromstring(txt)
    entries = []
    for idx, child in enumerate(root):
        if child.tag.rsplit("}", 1)[-1].lower() != "url":
            continue
        loc, lm = "", ""
        for sub in child:
            st = sub.tag.rsplit("}", 1)[-1].lower()
            if st == "loc" and sub.text:
                loc = sub.text.strip()
            elif st == "lastmod" and sub.text:
                m = YMD_RE.search(sub.text)
                lm = m.group(1) if m else sub.text.strip()[:10]
        if loc:
            entries.append({"url": loc, "lastmod": lm, "_order": idx})
    entries.sort(key=lambda e: (e["lastmod"] or "", e["_order"]), reverse=True)
    return entries


def read_html_meta(root_dir: Path, url: str) -> tuple:
    path_str = urllib.parse.unquote(urllib.parse.urlparse(url).path or "/").strip("/")
    cands = [root_dir / "index.html"] if not path_str else [
        root_dir / Path(*path_str.split("/")) / "index.html",
        root_dir / f"{path_str}.html",
        root_dir / Path(*path_str.split("/")),
    ]
    fp = next((c for c in cands if c.is_file()), None)
    if not fp:
        slug = path_str.split("/")[-1] if path_str else DOMAIN
        return slug.replace("-", " ").title(), ""
    head = fp.read_text(encoding="utf-8", errors="ignore")[:12000]
    mt = TITLE_RE.search(head)
    title = html_lib.unescape(re.sub(r"\s+", " ", mt.group(1)).strip()) if mt else path_str
    md = META_DESC_RE.search(head)
    desc = html_lib.unescape(re.sub(r"\s+", " ", (md.group(1) or md.group(2) or "")).strip()) if md else ""
    return title, desc


def ymd_to_rfc2822(ymd: str) -> str:
    try:
        dt = datetime.strptime(ymd[:10], "%Y-%m-%d").replace(tzinfo=timezone.utc)
    except Exception:
        dt = datetime(2026, 1, 1, tzinfo=timezone.utc)
    return email.utils.format_datetime(dt)


def build_feeds(root_dir: Path, domain: str, recent_days: int = 30, max_recent: int = 120, max_rss: int = 35) -> list:
    sm_path = root_dir / "sitemap.xml"
    entries = [e for e in parse_sitemap(sm_path) if not is_skip_url(e["url"])]
    latest_ymd = next((e["lastmod"] for e in entries if e["lastmod"]), datetime.now(timezone.utc).strftime("%Y-%m-%d"))
    ref_date = datetime.strptime(latest_ymd[:10], "%Y-%m-%d").date()
    cutoff_ymd = (ref_date - timedelta(days=max(1, int(recent_days)))).strftime("%Y-%m-%d")

    recent = [e for e in entries if e["lastmod"] and e["lastmod"] >= cutoff_ymd]
    if len(recent) < 10:
        recent = entries[: min(30, len(entries))]
    recent = recent[: max_recent]

    # 1. sitemap-recent.xml
    sm_lines = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">',
    ]
    for e in recent:
        sm_lines.append("  <url>")
        sm_lines.append(f"    <loc>{xml_escape(e['url'])}</loc>")
        if e["lastmod"]:
            sm_lines.append(f"    <lastmod>{xml_escape(e['lastmod'])}</lastmod>")
        sm_lines.append("  </url>")
    sm_lines.append("</urlset>")
    (root_dir / "sitemap-recent.xml").write_text("\n".join(sm_lines) + "\n", encoding="utf-8", newline="\n")

    # 2. feed.xml (RSS 2.0, deterministic lastBuildDate from latest_ymd)
    site_title, site_desc = read_html_meta(root_dir, f"https://{domain}/")
    site_title = site_title or domain
    site_desc = site_desc or f"Latest guides, recipes, codes, and updates on {domain}."
    rss_entries = recent[: max_rss]
    rss_lines = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        '<rss version="2.0" xmlns:atom="http://www.w3.org/2005/Atom">',
        "  <channel>",
        f"    <title>{xml_escape(site_title)}</title>",
        f"    <link>https://{xml_escape(domain)}/</link>",
        f"    <description>{xml_escape(site_desc)}</description>",
        "    <language>en</language>",
        f"    <lastBuildDate>{ymd_to_rfc2822(latest_ymd)}</lastBuildDate>",
        f'    <atom:link href="https://{xml_escape(domain)}/feed.xml" rel="self" type="application/rss+xml" />',
    ]
    for e in rss_entries:
        t, d = read_html_meta(root_dir, e["url"])
        rss_lines.append("    <item>")
        rss_lines.append(f"      <title>{xml_escape(t)}</title>")
        rss_lines.append(f"      <link>{xml_escape(e['url'])}</link>")
        rss_lines.append(f'      <guid isPermaLink="true">{xml_escape(e["url"])}</guid>')
        rss_lines.append(f"      <pubDate>{ymd_to_rfc2822(e['lastmod'] or latest_ymd)}</pubDate>")
        if d:
            rss_lines.append(f"      <description>{xml_escape(d)}</description>")
        rss_lines.append("    </item>")
    rss_lines.append("  </channel>")
    rss_lines.append("</rss>")
    (root_dir / "feed.xml").write_text("\n".join(rss_lines) + "\n", encoding="utf-8", newline="\n")

    # 3. IndexNow static key file
    key = indexnow_key_for_domain(domain)
    kf = root_dir / f"{key}.txt"
    if not kf.exists() or kf.read_text(encoding="utf-8", errors="ignore").strip() != key:
        kf.write_text(key + "\n", encoding="utf-8", newline="\n")

    # 4. Ensure robots.txt references sitemap-recent.xml and feed.xml
    rob_p = root_dir / "robots.txt"
    if rob_p.is_file():
        rtxt = rob_p.read_text(encoding="utf-8", errors="ignore")
        add_lines = []
        for fn in ("sitemap-recent.xml", "feed.xml"):
            full_u = f"https://{domain}/{fn}"
            if full_u.lower() not in rtxt.lower():
                add_lines.append(f"Sitemap: {full_u}")
        if add_lines:
            sep = "" if rtxt.endswith("\n") else "\n"
            rob_p.write_text(rtxt + sep + "\n".join(add_lines) + "\n", encoding="utf-8", newline="\n")

    print(f"[indexing_feeds] {domain}: sitemap-recent={len(recent)} URLs, feed.xml={len(rss_entries)} items, key={key}")
    return recent


def push_indexnow(domain: str, urls: list) -> None:
    key = indexnow_key_for_domain(domain)
    clean = list(dict.fromkeys(u for u in urls if u.startswith("http")))[:500]
    if not clean:
        print("[indexnow] no URLs to push")
        return
    body = json.dumps({
        "host": domain,
        "key": key,
        "keyLocation": f"https://{domain}/{key}.txt",
        "urlList": clean,
    }).encode("utf-8")
    req = urllib.request.Request(
        "https://api.indexnow.org/indexnow",
        data=body,
        headers={"Content-Type": "application/json; charset=utf-8"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            print(f"[indexnow] {domain}: HTTP {resp.status}, pushed {len(clean)} URLs")
    except urllib.error.HTTPError as exc:
        print(f"[indexnow] {domain}: HTTP {exc.code} (non-blocking): {exc.read().decode('utf-8', 'ignore')[:200]}")
    except Exception as exc:
        print(f"[indexnow] {domain}: error (non-blocking): {exc}")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--domain", default=DOMAIN)
    ap.add_argument("--recent-days", type=int, default=30)
    ap.add_argument("--push-indexnow", action="store_true")
    ap.add_argument("--push-days", type=int, default=7)
    args = ap.parse_args()

    root_dir = Path(__file__).resolve().parent.parent
    recent = build_feeds(root_dir, args.domain, recent_days=args.recent_days)
    if args.push_indexnow:
        latest_ymd = next((e["lastmod"] for e in recent if e["lastmod"]), datetime.now(timezone.utc).strftime("%Y-%m-%d"))
        cut = (datetime.strptime(latest_ymd[:10], "%Y-%m-%d").date() - timedelta(days=max(1, args.push_days))).strftime("%Y-%m-%d")
        push_urls = [e["url"] for e in recent if not e["lastmod"] or e["lastmod"] >= cut]
        push_indexnow(args.domain, push_urls)
    return 0


if __name__ == "__main__":
    sys.exit(main())
