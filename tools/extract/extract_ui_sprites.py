#!/usr/bin/env python3
"""Extract named sprites from the game's NGUI UIAtlas atlases.

The game packs its UI icons (tribe sigils `TypeBeast`..., stat sigils
`StatAttack`..., frames, buttons) as sub-sprites of a handful of NGUI
atlases.  Each atlas = one `UIAtlas` MonoBehaviour (`mSprites`: name+rect)
plus one Texture2D reached via material._MainTex.  Rects in this APK use a
TOP-LEFT y-origin (unlike stock NGUI's bottom-left) - verified visually.

First run builds a cache (sprite index + atlas PNGs) which takes a minute;
after that listing/cropping is instant and needs only Pillow.

Examples:
  python3 tools/extract/extract_ui_sprites.py --list Type            # search names
  python3 tools/extract/extract_ui_sprites.py --list                 # everything
  python3 tools/extract/extract_ui_sprites.py TypeBeast TypeDragon \
      --out src/jsMain/resources/assets/tribes --lower
  python3 tools/extract/extract_ui_sprites.py --all NGUIGeneralAtlas4 --out /tmp/a4
  python3 tools/extract/extract_ui_sprites.py --fresh --list         # rebuild cache

Requires: UnityPy, TypeTreeGeneratorAPI (only for cache build), Pillow.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import zipfile
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_APK = next((p for p in (ROOT / "ref_apk").iterdir() if p.is_file()), None)
DUMMY_DLL = ROOT / "extracted" / "re" / "il2cpp_dump" / "DummyDll"
DEFAULT_CACHE = ROOT / "build" / "atlas_cache"
DEFAULT_OUT = ROOT / "extracted" / "reference" / "ui_sprites"
FALLBACK_UNITY = "2022.3.62f3"


def detect_unity_version(apk: Path) -> str:
    """Pull the revision string (e.g. 2022.3.62f3) out of the UnityFS header."""
    try:
        with zipfile.ZipFile(apk) as z:
            head = z.read("assets/bin/Data/data.unity3d")[:96]
        m = re.search(rb"20\d\d\.\d+\.\d+[fpb]\d+", head)
        if m:
            return m.group().decode()
    except Exception:
        pass
    return FALLBACK_UNITY


def script_name_for(env, pid: int) -> str | None:
    """Best-effort MonoScript name lookup by path_id (single scripts file)."""
    for obj in env.objects:
        if obj.type.name != "MonoScript" or obj.path_id != pid:
            continue
        try:
            return getattr(obj.read(), "m_Name", None)
        except Exception:
            return None
    return None


def build_cache(cache_dir: Path, apk: Path) -> dict:
    """Load the APK, index every UIAtlas, export atlas textures. Slow path."""
    try:
        from UnityPy import Environment
        from UnityPy.helpers.TypeTreeGenerator import TypeTreeGenerator
    except ImportError as e:
        sys.exit(f"missing dependency: {e}\n"
                 "pip install UnityPy TypeTreeGeneratorAPI Pillow")

    ver = detect_unity_version(apk)
    print(f"[cache] unity {ver}, loading {apk.name} ...")
    gen = TypeTreeGenerator(ver)
    if not DUMMY_DLL.is_dir():
        sys.exit(f"DummyDll not found: {DUMMY_DLL} (run Il2CppDumper first)")
    gen.load_local_dll_folder(str(DUMMY_DLL))
    atlas_nodes = json.loads(gen.get_nodes_as_json("Assembly-CSharp", "UIAtlas"))
    env = Environment(str(apk))

    # 1) which (file_id, path_id) script refs are UIAtlas?
    refs = Counter()
    for obj in env.objects:
        if obj.type.name != "MonoBehaviour":
            continue
        try:
            sp = obj.parse_monobehaviour_head().m_Script
            refs[(sp.file_id, sp.path_id)] += 1
        except Exception:
            continue
    ui_refs = {k for k in refs if script_name_for(env, k[1]) == "UIAtlas"}
    print(f"[cache] UIAtlas script refs: {sorted(ui_refs)}")

    # 2) read each instance, resolve material -> texture (same file only)
    cache_dir.mkdir(parents=True, exist_ok=True)
    index: dict[str, dict] = {}
    for obj in env.objects:
        if obj.type.name != "MonoBehaviour":
            continue
        try:
            sp = obj.parse_monobehaviour_head().m_Script
            if (sp.file_id, sp.path_id) not in ui_refs:
                continue
            data = obj.read_typetree(nodes=atlas_nodes)
        except Exception:
            continue
        mat = data.get("material") or {}
        sprites = {s["name"]: [s["x"], s["y"], s["width"], s["height"]]
                   for s in data.get("mSprites") or [] if s.get("name")}
        if not sprites:
            continue
        samefile = obj.assets_file
        mat_pid = mat.get("m_PathID")
        mat_name, tex_pid = None, None
        for o in env.objects:  # material lives in the same serialized file
            if o.type.name != "Material" or o.path_id != mat_pid \
                    or o.assets_file is not samefile:
                continue
            md = o.read_typetree()
            mat_name = md.get("m_Name")
            texs = md.get("m_SavedProperties", {}).get("m_TexEnvs") or []
            for _, env_map in texs:
                t = env_map.get("m_Texture") or {}
                if t.get("m_PathID"):
                    tex_pid = t["m_PathID"]
                    break
            break
        if tex_pid is None:
            continue
        img = None
        for o in env.objects:
            if o.type.name == "Texture2D" and o.path_id == tex_pid \
                    and o.assets_file is samefile:
                img = o.read().image
                break
        if img is None:
            continue
        key = mat_name or f"atlas_{len(index)}"
        png = cache_dir / f"{key}.png"
        img.save(png)
        index[key] = {"texture": png.name,
                      "size": list(img.size),
                      "sprites": sprites}
        print(f"[cache] {key}: {len(sprites)} sprites, texture {img.size}")

    if not index:
        sys.exit("no UIAtlas instances found - APK layout changed?")
    (cache_dir / "index.json").write_text(json.dumps(index, ensure_ascii=False))
    print(f"[cache] wrote {cache_dir / 'index.json'}")
    return index


def load_cache(cache_dir: Path, apk: Path, fresh: bool) -> dict:
    marker = cache_dir / "index.json"
    if fresh or not marker.is_file():
        return build_cache(cache_dir, apk)
    return json.loads(marker.read_text())


def find(index: dict, name: str) -> tuple[str, list] | None:
    for atlas, entry in index.items():
        rect = entry["sprites"].get(name)
        if rect:
            return atlas, rect
    return None


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("names", nargs="*", help="exact sprite names to extract")
    ap.add_argument("--out", type=Path, default=DEFAULT_OUT,
                    help=f"output dir (default {DEFAULT_OUT.relative_to(ROOT)})")
    ap.add_argument("--cache", type=Path, default=DEFAULT_CACHE)
    ap.add_argument("--apk", type=Path, default=DEFAULT_APK)
    ap.add_argument("--list", nargs="?", const="", metavar="PATTERN",
                    help="list sprite names (optionally matching PATTERN)")
    ap.add_argument("--all", metavar="ATLAS",
                    help="extract every sprite of an atlas")
    ap.add_argument("--lower", action="store_true",
                    help="lowercase output file names")
    ap.add_argument("--fresh", action="store_true", help="rebuild the cache")
    args = ap.parse_args()

    index = load_cache(args.cache, args.apk, args.fresh)

    if args.list is not None:
        for atlas in sorted(index):
            names = sorted(index[atlas]["sprites"])
            if args.list:
                names = [n for n in names if args.list.lower() in n.lower()]
            if not names:
                continue
            print(f"\n{atlas} ({len(names)}):")
            for n in names:
                print(f"  {n} {tuple(index[atlas]['sprites'][n])}")
        return

    from PIL import Image

    targets: list[tuple[str, str]] = []  # (sprite name, output stem)
    if args.all:
        entry = index.get(args.all)
        if not entry:
            sys.exit(f"unknown atlas {args.all!r}; have: {', '.join(sorted(index))}")
        targets += [(n, n) for n in entry["sprites"]]
    targets += [(n, n) for n in args.names]
    if not targets:
        ap.error("give sprite names, --list or --all")

    args.out.mkdir(parents=True, exist_ok=True)
    saved, missing = 0, []
    tex_cache: dict[str, Image.Image] = {}
    for name, stem in targets:
        hit = find(index, name)
        if hit is None:
            missing.append(name)
            continue
        atlas, (x, y, w, h) = hit
        tex_name = index[atlas]["texture"]
        if tex_name not in tex_cache:
            tex_cache[tex_name] = Image.open(args.cache / tex_name)
        box = (x, y, x + w, y + h)  # TOP-LEFT origin in this APK
        out = args.out / f"{stem.lower() if args.lower else stem}.png"
        tex_cache[tex_name].crop(box).save(out)
        saved += 1
        print(f"  {name} <- {atlas} {box} -> {out}")
    if missing:
        print(f"\n{len(missing)} not found: {', '.join(missing)}\n"
              f"try: --list <substring>")
    print(f"\n{saved} sprite(s) saved to {args.out}")


if __name__ == "__main__":
    main()
