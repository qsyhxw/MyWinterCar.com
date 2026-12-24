#!/usr/bin/env python3
"""Site-wide GA4 coverage & integrity guard (stdlib only)."""
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
EXPECTED_ID = "G-G0QRC4NKKP"
SKIP_DIRS = {".git", "node_modules", "_private", "tests", ".artifacts", "backups", "outputs"}
SKIP_PREFIXES = ("google", "yandex_", "baidu_verify", "bing")

LOADER_RE = re.compile(r'googletagmanager\.com/gtag/js\?id=(G-[A-Z0-9]+)', re.I)
CONFIG_RE = re.compile(r"gtag\s*\(\s*[\'\"]config[\'\"]\s*,\s*[\'\"](G-[A-Z0-9]+)[\'\"]", re.I)


def main():
    errors = []
    scanned = 0
    for path in sorted(ROOT.rglob("*.htm*")):
        if not path.is_file() or path.suffix.lower() not in (".html", ".htm"):
            continue
        rel = path.relative_to(ROOT).as_posix()
        if any(part in SKIP_DIRS for part in path.relative_to(ROOT).parts[:-1]):
            continue
        if path.name.lower().startswith(SKIP_PREFIXES):
            continue
        scanned += 1
        text = path.read_text(encoding="utf-8-sig", errors="ignore")
        loaders = LOADER_RE.findall(text)
        configs = CONFIG_RE.findall(text)
        if loaders != [EXPECTED_ID]:
            errors.append(f"{rel}: expected 1 GA4 loader {EXPECTED_ID}, got {loaders}")
        if configs != [EXPECTED_ID]:
            errors.append(f"{rel}: expected 1 GA4 config {EXPECTED_ID}, got {configs}")
    if errors:
        for e in errors:
            print("FAIL:", e)
        return 1
    print(f"GA4_PASS: {scanned} public HTML files verified with exact {EXPECTED_ID}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
