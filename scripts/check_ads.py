#!/usr/bin/env python3
"""Site-wide AdSense coverage & trust-page exclusion guard (stdlib only)."""
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
EXPECTED_CLIENT = "ca-pub-8830315294299920"
SKIP_DIRS = {".git", "node_modules", "_private", "tests", ".artifacts", "backups", "outputs"}
SKIP_PREFIXES = ("google", "yandex_", "baidu_verify", "bing")
SKIP_EXACT = {"_template.html"}
TRUST_RE = re.compile(r'(?:^|/)(?:about|contact|privacy|privacy-policy|terms|disclaimer|404)(?:/|\.html|$)', re.I)
NOINDEX_RE = re.compile(r'<meta[^>]+name=["\x27]robots["\x27][^>]+noindex|<meta[^>]+http-equiv=["\x27]refresh["\x27]', re.I)
ADSENSE_RE = re.compile(r'pagead2\.googlesyndication\.com/pagead/js/adsbygoogle\.js\?client=(ca-pub-\d+)', re.I)


def main():
    errors = []
    content_count = 0
    trust_count = 0
    for path in sorted(ROOT.rglob("*.htm*")):
        if not path.is_file() or path.suffix.lower() not in (".html", ".htm"):
            continue
        rel = path.relative_to(ROOT).as_posix()
        if any(part in SKIP_DIRS for part in path.relative_to(ROOT).parts[:-1]):
            continue
        if path.name.lower().startswith(SKIP_PREFIXES) or rel in SKIP_EXACT:
            continue
        text = path.read_text(encoding="utf-8-sig", errors="ignore")
        clients = ADSENSE_RE.findall(text)
        if TRUST_RE.search(rel):
            trust_count += 1
            if clients:
                errors.append(f"{rel}: trust/404 page must not contain AdSense ({clients})")
            continue
        if NOINDEX_RE.search(text):
            continue
        content_count += 1
        if clients != [EXPECTED_CLIENT]:
            errors.append(f"{rel}: expected 1 AdSense {EXPECTED_CLIENT}, got {clients}")
    if errors:
        for e in errors:
            print("FAIL:", e)
        return 1
    print(f"ADS_PASS: {content_count} indexable content pages verified with AdSense {EXPECTED_CLIENT}; {trust_count} trust/404 pages clean")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
