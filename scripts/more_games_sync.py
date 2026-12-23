"""Shared More Games section renderer for mywintercar.com.
Standard library only (CI zero-third-party-dependency compliant).
Keeps homepage #more-games cards synced from data/more-games.json so
rebuilding any single game generator never overwrites sibling game cards.
"""
from __future__ import annotations

import argparse
import copy
import html
import json
import re
import struct
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MORE_GAMES_REL = Path("data") / "more-games.json"
REQUIRED_KEYS = ("id", "href", "image", "alt", "title", "summary", "cta")


def esc(text: object) -> str:
    return html.escape(str(text), quote=True)


def webp_size(root: Path, rel_path: str) -> tuple[int, int]:
    p = root / rel_path.lstrip("/")
    if not p.is_file():
        raise FileNotFoundError(f"Missing More Games thumbnail: {p}")
    data = p.read_bytes()
    if data[:4] != b"RIFF" or data[8:12] != b"WEBP":
        raise ValueError(f"Unsupported non-WebP thumbnail: {p}")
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


def validate_entry(entry: dict) -> None:
    for key in REQUIRED_KEYS:
        val = entry.get(key)
        if not isinstance(val, str) or not val.strip():
            raise RuntimeError(f"More Games entry missing required field {key!r}: {entry}")
    href = entry["href"].strip()
    if not href.startswith("/") or href.startswith("//"):
        raise RuntimeError(f"More Games card href must be an internal site path (02 §2.7), got: {href!r}")
    img = entry["image"].strip()
    if not img.startswith("/assets/"):
        raise RuntimeError(f"More Games card image must be a local /assets/ path, got: {img!r}")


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


def render_more_games_block(root: Path, manifest: dict) -> str:
    games = manifest.get("games")
    if not isinstance(games, list) or not games:
        raise RuntimeError("data/more-games.json must contain a non-empty games list")
    cards = []
    seen_ids = set()
    for entry in games:
        validate_entry(entry)
        gid = entry["id"]
        if gid in seen_ids:
            raise RuntimeError(f"Duplicate More Games id: {gid}")
        seen_ids.add(gid)
        w, h = webp_size(root, entry["image"])
        cards.append(
            "                <article style=\"background:var(--bg-card);border:1px solid var(--border-color);border-radius:10px;overflow:hidden;display:flex;flex-direction:column;\">\n"
            f"                    <a href=\"{esc(entry['href'])}\" style=\"display:block;text-decoration:none;color:inherit;\">\n"
            f"                        <img src=\"{esc(entry['image'])}\" alt=\"{esc(entry['alt'])}\" width=\"{w}\" height=\"{h}\" loading=\"lazy\" decoding=\"async\" style=\"width:100%;height:auto;aspect-ratio:16/9;object-fit:cover;display:block;\">\n"
            "                        <div style=\"padding:1rem 1.15rem;\">\n"
            f"                            <h3 style=\"font-size:1.2rem;color:var(--text-primary);margin:0 0 0.4rem;\">{esc(entry['title'])}</h3>\n"
            f"                            <p style=\"font-size:0.9rem;color:var(--text-secondary);margin:0 0 0.75rem;\">{esc(entry['summary'])}</p>\n"
            f"                            <span style=\"display:inline-block;font-weight:600;color:var(--accent-ice);font-size:0.9rem;\">{esc(entry['cta'])} &rarr;</span>\n"
            "                        </div>\n"
            "                    </a>\n"
            "                </article>"
        )
    cards_html = "\n".join(cards)
    heading = esc(manifest.get("heading", "More Driving & Arcade Games"))
    subtitle = esc(manifest.get("subtitle", "Explore standalone guide hubs and play guides hosted on mywintercar.com."))
    return (
        "    <!-- MORE_GAMES_START -->\n"
        "    <section id=\"more-games\" class=\"more-games-section\" style=\"padding:3rem 0;border-top:1px solid var(--border-color);background:var(--bg-secondary);scroll-margin-top:90px;\">\n"
        "        <div class=\"container\">\n"
        f"            <h2 style=\"font-size:1.75rem;margin-bottom:0.5rem;color:var(--accent-ice);\">{heading}</h2>\n"
        f"            <p style=\"color:var(--text-secondary);margin-bottom:1.5rem;\">{subtitle}</p>\n"
        "            <div style=\"display:grid;grid-template-columns:repeat(auto-fit,minmax(280px,360px));gap:1.25rem;\">\n"
        f"{cards_html}\n"
        "            </div>\n"
        "        </div>\n"
        "    </section>\n"
        "    <!-- MORE_GAMES_END -->"
    )


def apply_more_games_to_index(root: Path, manifest: dict) -> None:
    p = root / "index.html"
    txt = p.read_text(encoding="utf-8")
    block = render_more_games_block(root, manifest)
    pattern = re.compile(r"    <!-- MORE_GAMES_START -->.*?<!-- MORE_GAMES_END -->", re.S)
    if pattern.search(txt):
        new_txt, n = pattern.subn(block, txt, count=1)
        if n != 1:
            raise RuntimeError("Failed to update MORE_GAMES block in index.html")
    else:
        marker = "    <!-- Footer -->"
        if marker not in txt:
            raise RuntimeError("Missing <!-- Footer --> marker in index.html")
        new_txt = txt.replace(marker, block + "\n\n" + marker, 1)
    write_preserve_eol(p, new_txt)


def upsert_more_game(root: Path, entry: dict) -> dict:
    """In-place preserve-order update of one game card in data/more-games.json and index.html."""
    validate_entry(entry)
    cfg_path = root / MORE_GAMES_REL
    manifest = json.loads(cfg_path.read_text(encoding="utf-8"))
    games = list(manifest.get("games", []))

    replaced = False
    for idx, existing in enumerate(games):
        if existing.get("id") == entry["id"]:
            games[idx] = entry
            replaced = True
            break
    if not replaced:
        games.append(entry)

    manifest["games"] = games
    write_lf(cfg_path, json.dumps(manifest, indent=2, ensure_ascii=False))
    apply_more_games_to_index(root, manifest)
    return manifest


def run_self_test() -> None:
    manifest = json.loads((ROOT / MORE_GAMES_REL).read_text(encoding="utf-8"))
    block = render_more_games_block(ROOT, manifest)
    if "/drift-boss/" not in block or "/xtreme-city-drifting/" not in block:
        raise RuntimeError("Self-test failed: expected both game cards in rendered More Games block")
    if "https://" in block or "http://" in block:
        raise RuntimeError("Self-test failed: external URL leaked into More Games block")

    # Verify external URL rejection
    bad = copy.deepcopy(manifest["games"][0])
    bad["href"] = "https://example.com/"
    try:
        validate_entry(bad)
    except RuntimeError:
        pass
    else:
        raise RuntimeError("Self-test failed: external href was not rejected")

    # Verify in-place preserve-order upsert does not drop sibling cards or change order
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        (tmp / "data").mkdir(parents=True)
        for g in manifest["games"]:
            src_img = ROOT / g["image"].lstrip("/")
            dst_img = tmp / g["image"].lstrip("/")
            dst_img.parent.mkdir(parents=True, exist_ok=True)
            dst_img.write_bytes(src_img.read_bytes())
        (tmp / MORE_GAMES_REL).write_bytes((ROOT / MORE_GAMES_REL).read_bytes())
        (tmp / "index.html").write_text("<body>\n    <!-- Footer -->\n</body>\n", encoding="utf-8")

        expected_ids = [g["id"] for g in manifest["games"]]
        updated_first = copy.deepcopy(manifest["games"][0])
        updated_first["summary"] = "Updated Drift Boss summary check."
        out = upsert_more_game(tmp, updated_first)
        ids = [g["id"] for g in out["games"]]
        if ids != expected_ids:
            raise RuntimeError(f"Self-test failed: card order drifted to {ids}, expected {expected_ids}")
        idx_html = (tmp / "index.html").read_text(encoding="utf-8")
        if "/drift-boss/" not in idx_html or "/xtreme-city-drifting/" not in idx_html:
            raise RuntimeError("Self-test failed: sibling card dropped after single-game upsert")

    print("more_games_sync.py --self-test PASS")


def main() -> int:
    parser = argparse.ArgumentParser(description="Render #more-games on index.html from data/more-games.json.")
    parser.add_argument("--self-test", action="store_true", help="Run self-tests without touching repo files.")
    args = parser.parse_args()
    if args.self_test:
        run_self_test()
        return 0
    manifest = json.loads((ROOT / MORE_GAMES_REL).read_text(encoding="utf-8"))
    apply_more_games_to_index(ROOT, manifest)
    print(f"Synced {len(manifest['games'])} More Games cards into index.html.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
