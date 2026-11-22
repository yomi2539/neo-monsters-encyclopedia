#!/usr/bin/env python3
"""Dump every TextAsset from the game's data.unity3d into extracted/game_data/.

TextAssets ship inside `assets/bin/Data/data.unity3d` (base APK) and cover all
the static game tables plus the TexturePacker atlas JSONs:

  * Monsters.xml / Jobs.xml / Abilities.xml          Apple-plist XML
  * Localizable_<Language>                           iOS .strings tables
  * <Stage>.json                                     TexturePacker atlas metadata
  * <Stage>.bytes                                    TexturePacker binary atlas
  * small <array>/<dict> XML fragments referenced by <file> includes

The output is ADDITIVE: files that disappeared from a newer APK are kept,
because older rigs/skeletons may still reference them and the previous release
can ship duplicate atlases (e.g. `Foo04.json` == `Foo03.json`, dropped from
3.5 while `Foo04` rigs still point at it).

File extensions are chosen the same way the existing tree was built:
  * starts with '<'          -> .xml
  * starts with '{' or '['   -> .json
  * Localizable_*            -> keep the extension already used (.txt/.bytes)
  * anything else            -> .bytes  (TexturePacker binaries / fonts)

Usage:
  python3 tools/extract/extract_text_assets.py --data /tmp/opencode/unity/data.unity3d
  python3 tools/extract/extract_text_assets.py --dry-run
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

import UnityPy

TEXT_ASSETS = Path("extracted/game_data")


def parse_args() -> argparse.Namespace:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--data", default="/tmp/opencode/unity/data.unity3d",
                    help="Path to the extracted data.unity3d")
    ap.add_argument("--out", default=str(TEXT_ASSETS),
                    help="Output directory (default: extracted/game_data)")
    ap.add_argument("--dry-run", action="store_true",
                    help="Only report new/changed files")
    return ap.parse_args()


def payload(value) -> bytes:
    if isinstance(value, str):
        # UnityPy decodes TextAsset bytes as UTF-8 with surrogateescape; using
        # surrogateescape here round-trips binary textures byte-for-byte.
        return value.encode("utf-8", "surrogateescape")
    return bytes(value or b"")


def existing_ext(out: Path, name: str) -> str | None:
    for ext in (".bytes", ".txt", ".xml", ".json"):
        if (out / f"{name}{ext}").exists():
            return ext
    return None


def choose_ext(name: str, raw: bytes, out: Path) -> str:
    if raw.lstrip()[:1] == b"<":
        return ".xml"
    if raw.lstrip()[:1] in (b"{", b"["):
        return ".json"
    if name.startswith("Localizable_"):
        return existing_ext(out, name) or ".txt"
    return ".bytes"


def main() -> int:
    args = parse_args()
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)

    print(f"loading {args.data} ...", flush=True)
    env = UnityPy.load(args.data)
    new = changed = same = 0
    for o in env.objects:
        if o.type.name != "TextAsset":
            continue
        try:
            asset = o.read()
        except Exception as e:  # noqa: BLE001
            print(f"warn: cannot read TextAsset {o.path_id}: {e}", file=sys.stderr)
            continue
        name = (asset.m_Name or "").strip()
        if not name:
            continue
        raw = payload(asset.m_Script)
        ext = choose_ext(name, raw, out)
        path = out / f"{name}{ext}"
        if path.exists():
            if path.read_bytes() == raw:
                same += 1
                continue
            changed += 1
            action = "changed"
        else:
            new += 1
            action = "new"
        if args.dry_run:
            print(f"  [{action:7s}] {path.name}")
            continue
        path.write_bytes(raw)
        if new + changed <= 40 or (new + changed) % 200 == 0:
            print(f"  [{action:7s}] {path.name}", flush=True)

    print(f"DONE new={new} changed={changed} unchanged={same} -> {out}")
    if args.dry_run:
        print("dry run: nothing written")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
