#!/usr/bin/env python3
"""Extract PNG sprite sheets from extracted/unitycache into extracted/sheets/.

This is the bridge between "game data on disk" and "site build inputs":

  extracted/unitycache/<bundleName>/<hash128>/__data      (Unity asset bundle)
      -> TextAsset objects whose payload is a PNG (monster sheets, UI art)
  extracted/sheets/<bundleName>/<AssetName>.png            (what the site
      pipeline reads: tools/data/rigs/*.json point at cache/<bundle>/<Stage>.png)

Why this exists: the game only downloads a monster's art when the player
encounters it. Rigs/skeletons for every stage ship inside the APK
(tools/data/rigs, tools/data/rigs - complete since day one), but their "sheet"
field stays null until the PNG lands in extracted/unitycache. So after every
fetch_updates.py run, two things may need doing:

  1. new PNGs -> extracted/sheets/<bundleName>/
  2. any tools/data/rigs/<Stage>.json with "sheet": null whose PNG now
     exists gets patched to point at it (this is what flips a pedia entry
     from ART OFFLINE to rendered art after build_pedia.py re-runs)

Both steps are idempotent: existing identical files are skipped; sheet fields
are only ever filled when null (never overwritten).

The fill is also size-checked: the PNG's pixel size must match the atlas
canvas (within 1px). A 2x HD re-draw or an unrelated image with a similar
name would otherwise be paired with the old frames and the art falls apart
("散架"). When sizes differ the stage keeps sheet=null, which makes
build_pedia.py fall back to the sibling form's complete art. Known cases:
Flowergirlblue04, Lifephoenix04, Ninetailfox04 - see docs/site-update.md.

Usage:
  python3 tools/extract/extract_cache_sheets.py                 # all bundles
  python3 tools/extract/extract_cache_sheets.py --only monsterspritesheets
  python3 tools/extract/extract_cache_sheets.py --all-text      # also dump non-PNG TextAssets (.bytes)
  python3 tools/extract/extract_cache_sheets.py --no-fix-rigs    # skip rig/skeleton patching

Requires UnityPy.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path

PNG_MAGIC = b"\x89PNG\r\n\x1a\n"
ROOT = Path(__file__).resolve().parents[2]
SHARED = ROOT / "extracted" / "unitycache"
OUT = ROOT / "extracted" / "sheets"


def parse_args() -> argparse.Namespace:
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--only", default="",
                    help="comma-separated substrings; only process matching bundle dirs")
    ap.add_argument("--all-text", action="store_true",
                    help="also write non-PNG TextAssets as <name>.bytes "
                         "(e.g. localization increments)")
    ap.add_argument("--no-fix-rigs", action="store_true",
                    help="do not patch tools/data/rigs sheet fields")
    ap.add_argument("--workers", type=int, default=6)
    return ap.parse_args()


def newest_hash_dir(bundle_dir: Path) -> Path | None:
    """The cache entry for a bundle = its newest <hash128> dir.

    fetch_updates.py keeps exactly one per bundle, but device-pulled trees may
    still hold several; newest mtime wins (matches how the game uses the last
    downloaded version).
    """
    entries = [d for d in bundle_dir.iterdir()
               if d.is_dir() and (d / "__data").exists()]
    if not entries:
        return None
    return max(entries, key=lambda d: (d / "__data").stat().st_mtime)


def extract_bundle(bundle_dir: Path, out_dir: Path, all_text: bool) -> dict:
    """Dump PNG (optionally all) TextAssets from one bundle's newest entry."""
    import UnityPy

    name = bundle_dir.name
    res = {"bundle": name, "written": [], "skipped_same": 0, "non_png": 0}
    entry = newest_hash_dir(bundle_dir)
    if entry is None:
        return res
    env = UnityPy.load(str(entry / "__data"))
    out_dir.mkdir(parents=True, exist_ok=True)
    for obj in env.objects:
        if obj.type.name != "TextAsset":
            continue
        ta = obj.read()
        raw = ta.m_Script
        if isinstance(raw, str):
            raw = raw.encode("utf-8", "surrogateescape")
        if raw.startswith(PNG_MAGIC):
            target, data = out_dir / f"{ta.m_Name}.png", raw
        elif all_text:
            target, data = out_dir / f"{ta.m_Name}.bytes", raw
        else:
            res["non_png"] += 1
            continue
        if target.exists():
            if hashlib.md5(target.read_bytes()).hexdigest() == \
                    hashlib.md5(data).hexdigest():
                res["skipped_same"] += 1
                continue
        target.write_bytes(data)
        res["written"].append(target.name)
    return res


def png_size(path: Path) -> tuple[int, int] | None:
    """Width/height from the PNG IHDR header (no Pillow dependency)."""
    try:
        with path.open("rb") as fh:
            head = fh.read(24)
    except OSError:
        return None
    if len(head) < 24 or not head.startswith(PNG_MAGIC):
        return None
    return int.from_bytes(head[16:20], "big"), int.from_bytes(head[20:24], "big")


def atlas_size(data: dict, stage: str) -> tuple[int, int] | None:
    """The atlas canvas the rig's frames are authored against, if known."""
    rel = data.get("atlas") or f"game_data/{stage}.json"
    p = ROOT / "extracted" / rel
    if not p.exists():
        return None
    try:
        size = json.loads(p.read_text()).get("meta", {}).get("size", {})
        w, h = int(size.get("w") or 0), int(size.get("h") or 0)
    except (OSError, ValueError, TypeError):
        return None
    return (w, h) if w > 0 and h > 0 else None


def fix_rig_sheets() -> tuple[list[str], list[str]]:
    """Fill 'sheet': null in tools/data/rigs/<Stage>.json when art exists.

    Returns (patched, skipped); skipped lists size-mismatched candidates that
    were deliberately left null so build_pedia can use the sibling art.
    """
    patched: list[str] = []
    skipped: list[str] = []
    # stage basename -> relative cache path of its newest sheet
    index: dict[str, str] = {}
    for png in OUT.glob("*/*.png"):
        rel = f"sheets/{png.parent.name}/{png.name}"
        prev = index.get(png.stem)
        # deterministic pick: lexicographically greatest path wins on collision
        if prev is None or rel > prev:
            index[png.stem] = rel
        # also register lower-case alias for case-mismatch atlases
        lower = png.stem.lower()
        prev_l = index.get(lower)
        if prev_l is None or rel > prev_l:
            index[lower] = rel

    # also build atlas image map for shared-art cases (e.g. Ninetailfox04's
    # atlas JSON says image=ninetailfox03.png). A rig with sheet=null can be
    # completed via its atlas's declared image.
    atlas_image: dict[str, str] = {}  # stem -> image_stem
    text_assets = ROOT / "extracted" / "game_data"
    for p in text_assets.glob("*.json"):
        try:
            meta = json.loads(p.read_text()).get("meta", {})
            img = (meta.get("image") or "").strip()
            if img:
                atlas_image[p.stem] = Path(img).stem
                atlas_image[p.stem.lower()] = Path(img).stem
        except Exception:
            continue

    for kind in ("rigs",):
        d = ROOT / "tools" / "data" / kind
        for jf in sorted(d.glob("*.json")):
            data = json.loads(jf.read_text())
            if data.get("sheet") is not None:
                continue
            # 1) direct by stage name
            rel = index.get(jf.stem) or index.get(jf.stem.lower())
            # 2) via atlas's declared image (shared art)
            if rel is None:
                img_stem = atlas_image.get(jf.stem) or atlas_image.get(jf.stem.lower())
                if img_stem:
                    rel = index.get(img_stem) or index.get(img_stem.lower())
                    # case-insensitive scan as last resort
                    if rel is None:
                        for k, v in index.items():
                            if k.lower() == img_stem.lower():
                                rel = v
                                break
            # 3) case-insensitive direct scan
            if rel is None:
                for k, v in index.items():
                    if k.lower() == jf.stem.lower():
                        rel = v
                        break
            if rel is None:
                # also try canvas-based fallback via atlas image lower scan
                continue
            # Refuse a sheet whose pixel size disagrees with the atlas canvas:
            # frames are authored in atlas pixels, so a 2x HD re-draw (or an
            # unrelated image) renders half-scale parts at old coordinates and
            # the art falls apart. Keeping sheet=null lets build_pedia.py fall
            # back to the sibling form's complete art instead.
            got = png_size(OUT / Path(rel).relative_to("sheets"))
            want = atlas_size(data, jf.stem)
            if got and want and (abs(got[0] - want[0]) > 1 or abs(got[1] - want[1]) > 1):
                skipped.append(
                    f"{kind}/{jf.stem}: kept null, {rel} is "
                    f"{got[0]}x{got[1]} but atlas canvas is {want[0]}x{want[1]}")
                continue
            # fill canvas if missing (shared art may have canvas 0 before)
            if not data.get("canvas") or data["canvas"].get("w", 0) == 0:
                # borrow size from the atlas that declared this image
                try:
                    atlas_file = text_assets / f"{jf.stem}.json"
                    if not atlas_file.exists():
                        # try image-derived atlas
                        img_stem = atlas_image.get(jf.stem) or atlas_image.get(jf.stem.lower())
                        if img_stem:
                            # find atlas whose image is this sheet
                            for q in text_assets.glob("*.json"):
                                try:
                                    m = json.loads(q.read_text()).get("meta", {})
                                    if Path(m.get("image","")).stem.lower() == jf.stem.lower():
                                        atlas_file = q
                                        break
                                except: pass
                    if atlas_file.exists():
                        meta = json.loads(atlas_file.read_text()).get("meta", {})
                        size = meta.get("size", {})
                        data["canvas"] = {"w": int(size.get("w", 0)), "h": int(size.get("h", 0))}
                        if not data.get("atlas"):
                            data["atlas"] = f"game_data/{atlas_file.name}"
                except Exception:
                    pass
            data["sheet"] = rel
            jf.write_text(json.dumps(data, ensure_ascii=False,
                                     separators=(",", ":")))
            patched.append(f"{kind}/{jf.stem} -> {rel}")
    return patched, skipped


def main() -> int:
    args = parse_args()
    if not SHARED.is_dir():
        print(f"error: {SHARED} missing", file=sys.stderr)
        return 2
    only = [s for s in args.only.split(",") if s]
    bundles = sorted(d for d in SHARED.iterdir()
                     if d.is_dir()
                     and (not only or any(s.lower() in d.name.lower() for s in only)))

    total_new = 0
    with ProcessPoolExecutor(max_workers=args.workers) as pool:
        futs = {pool.submit(extract_bundle, b, OUT / b.name, args.all_text): b
                for b in bundles}
        for fut in as_completed(futs):
            r = fut.result()
            if r["written"]:
                total_new += len(r["written"])
                print(f"{r['bundle']}: +{len(r['written'])} "
                      f"({', '.join(sorted(r['written'])[:8])}"
                      f"{' ...' if len(r['written']) > 8 else ''})")

    patched: list[str] = []
    skipped: list[str] = []
    if not args.no_fix_rigs:
        patched, skipped = fix_rig_sheets()
    for p in patched:
        print(f"sheet fix: {p}")
    for s in skipped:
        print(f"sheet skip: {s}")

    print(f"done: {total_new} new file(s) under {OUT}, "
          f"{len(patched)} rig/skeleton sheet field(s) filled, "
          f"{len(skipped)} left null (size mismatch)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
