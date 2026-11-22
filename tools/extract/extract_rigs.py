#!/usr/bin/env python3
"""Extract Neo Monsters part rigs from data.unity3d — corrected.

Fixes over the previous tools/extract_skeletons.py:
  * DataSprite: the real atlas frame name is kept (was parsed then discarded, with
    the renderer guessing node.lower()+'.png' — which mismatches e.g. node
    'Body 1' -> frame 'canon.png').
  * DataSprite: customAlign was read 4 bytes early (PPtr is 12 bytes, followed by
    an int, then the two floats), so every pivot was wrong.
  * Transforms are emitted as LOCAL + parent index, matching Unity semantics, so
    AnimationClip curves can override any node's TRS before composition. The old
    output pre-baked world transforms that the web runtime then re-accumulated.
  * Paint order comes from SpriteRenderer.m_SortingOrder (sibling index breaks
    ties), not the hierarchy pre-order index.
  * Clip curve paths are made relative to the GameObject that actually owns the
    Animation component, instead of assuming '<root>/Animation/'.
  * Quaternion -> Z degrees handles the w<0 double cover (was emitting 359.2 for
    -0.8 degrees).

Output: one JSON per monster stage.
{
  "name": "Cannonbeast02",
  "animBase": 2,                       // index of the Animation-component node
  "atlas": "game_data/Cannonbeast02.json",
  "sheet": "sheets/monsterspritesheets2/Cannonbeast02.png",
  "canvas": {"w": 498, "h": 263},
  "nodes": [
    {"i":0,"name":"Cannonbeast02","parent":-1,"sib":0,"path":null,
     "x":0,"y":0,"ang":0,"sx":1,"sy":1,"order":null,"frame":null,
     "pivot":null,"align":null},
    ...
  ]
}
Local transforms, Unity space (y-up, atlas pixels as units).
"""
from __future__ import annotations

import argparse
import glob
import json
import math
import struct
import sys
from collections import defaultdict
from pathlib import Path

import UnityPy


def parse_args() -> argparse.Namespace:
    ap = argparse.ArgumentParser(description="Extract corrected monster rigs")
    ap.add_argument("--data", default="/tmp/opencode/unity/data.unity3d")
    ap.add_argument("--extracted", default="extracted")
    ap.add_argument("--out", default="tools/data/rigs")
    ap.add_argument("--only", default="", help="Comma-separated stage names")
    ap.add_argument("--limit", type=int, default=0)
    return ap.parse_args()


def rd_str(buf: bytes, off: int) -> tuple[str, int]:
    (n,) = struct.unpack_from("<i", buf, off)
    off += 4
    s = buf[off:off + n].decode("utf-8", "replace")
    return s, (off + n + 3) & ~3


def parse_datasprite(raw: bytes) -> dict | None:
    """Layout verified by raw-byte decode against several prefabs:
       string m_Name | int pivot | string atlasName | int sel | string frameName
       | PPtr atlas (12B) | int pivot2 | float align.x | float align.y | ...
    """
    try:
        off = 28
        _name, off = rd_str(raw, off)
        (pivot,) = struct.unpack_from("<i", raw, off)
        off += 4
        atlas_name, off = rd_str(raw, off)
        (sel,) = struct.unpack_from("<i", raw, off)
        off += 4
        frame_name, off = rd_str(raw, off)
        off += 12                                    # cachedObject atlas PPtr
        (pivot2,) = struct.unpack_from("<i", raw, off)
        off += 4
        ax, ay = struct.unpack_from("<ff", raw, off)
        return {"pivot": pivot, "pivot2": pivot2, "atlasName": atlas_name,
                "sel": sel, "frame": frame_name, "align": [round(ax, 4), round(ay, 4)]}
    except Exception:
        return None


def quat_z_deg(q) -> float:
    """Signed Z rotation in degrees; correct across the quaternion double cover."""
    x, y, z, w = q.x, q.y, q.z, q.w
    return math.degrees(math.atan2(2.0 * (w * z + x * y), 1.0 - 2.0 * (y * y + z * z)))


# DataSprite.spritePivot is UnityEngine.SpriteAlignment. Value 9 (Custom) means
# "use customAlignment"; 0..8 are the presets. Normalized, y measured from the
# BOTTOM edge -- confirmed by fitting assembled bounds against the 42 prefabs
# that ship a baked BoxCollider2D.
PRESET_ALIGN = {
    0: (0.5, 0.5),   # Center
    1: (0.0, 1.0),   # TopLeft
    2: (0.5, 1.0),   # TopCenter
    3: (1.0, 1.0),   # TopRight
    4: (0.0, 0.5),   # LeftCenter
    5: (1.0, 0.5),   # RightCenter
    6: (0.0, 0.0),   # BottomLeft
    7: (0.5, 0.0),   # BottomCenter
    8: (1.0, 0.0),   # BottomRight
}
CUSTOM_PIVOT = 9


def resolve_align(pivot: int | None, align: list[float] | None) -> list[float]:
    """Final normalized pivot for a part, y-up."""
    if pivot == CUSTOM_PIVOT and align is not None:
        return align
    ax, ay = PRESET_ALIGN.get(pivot, (0.5, 0.5))
    return [ax, ay]


def parse_character(raw: bytes) -> float | None:
    """Character.pixelsPerPoint -- the authoritative pixelsPerUnit for the rig.
    Character.Start() copies it onto every child DataSprite, overriding theirs.
    """
    try:
        _name, off = rd_str(raw, 28)
        (ppp,) = struct.unpack_from("<f", raw, off + 36)
        return round(ppp, 4)
    except Exception:
        return None


def load_atlas_index(extracted: Path) -> dict[str, dict]:
    index: dict[str, dict] = {}
    for p in (extracted / "game_data").glob("*.json"):
        try:
            meta = json.loads(p.read_text()).get("meta", {})
        except Exception:
            continue
        size = meta.get("size", {})
        image = (meta.get("image") or "").strip()
        image_stem = Path(image).stem if image else ""
        # keep original case but also lower for tolerant matching
        index[p.stem] = {"w": int(size.get("w", 0)), "h": int(size.get("h", 0)),
                         "atlas": f"game_data/{p.name}",
                         "image": image,
                         "image_stem": image_stem}
    return index


def load_sheet_index(extracted: Path) -> dict[str, list[str]]:
    """Map stem -> list of candidate sheet paths.

    A stem may have multiple files (e.g. Starmonster01: 80×101 icon PNG in
    sheets/onlineassets and 505×181 monster sheet in game_data/*.bytes).
    The old setdefault kept only the first (icon) and hid the correct one.
    We keep all candidates and let resolve_sheet_for_stage pick the size-matched one.
    """
    sheets: dict[str, list[str]] = {}
    def _add(stem: str, rel: str):
        sheets.setdefault(stem, []).append(rel)
        sheets.setdefault(stem.lower(), []).append(rel)

    for d in (extracted / "sheets").iterdir() if (extracted / "sheets").is_dir() else []:
        if d.is_dir() and d.name.startswith("monsterspritesheets"):
            for p in d.glob("*.png"):
                _add(p.stem, str(p.relative_to(extracted)))
    # also consider onlineassets etc. which may contain monster sheets
    for d in (extracted / "sheets").iterdir() if (extracted / "sheets").is_dir() else []:
        if d.is_dir() and d.name.startswith("onlineassets"):
            for p in d.glob("*.png"):
                _add(p.stem, str(p.relative_to(extracted)))
    for p in (extracted / "game_data").glob("*.bytes"):
        _add(p.stem, f"game_data/{p.name}")
    # de-duplicate while preserving order
    for k in list(sheets.keys()):
        seen=set()
        uniq=[]
        for v in sheets[k]:
            if v not in seen:
                seen.add(v)
                uniq.append(v)
        sheets[k]=uniq
    return sheets


def _png_dimensions(path: Path) -> tuple[int, int] | None:
    """Read PNG IHDR dimensions without Pillow."""
    try:
        import struct
        with path.open("rb") as f:
            if f.read(8) != b"\x89PNG\r\n\x1a\n":
                return None
            # IHDR chunk
            f.read(4)  # length
            if f.read(4) != b"IHDR":
                return None
            w = struct.unpack(">I", f.read(4))[0]
            h = struct.unpack(">I", f.read(4))[0]
            return w, h
    except Exception:
        return None


def resolve_sheet_for_stage(stage: str, meta: dict | None, sheet_index: dict[str, list[str]], extracted: Path) -> str | None:
    """Find sheet path for a stage, preferring size-matched PNG.

    Priority:
      1. Direct lookup by stage name where PNG dimensions match atlas canvas
         (e.g. Basketboid02.png 485x282 matches atlas 485x282, while
         Basketboid01.png 396x423 does not).
      2. If atlas declares meta.image, try that image's stem with size check
         (handles shared art like Ninetailfox04 -> ninetailfox03.png where
         no stage PNG exists).
      3. Fallback to any name match without size check (legacy).
    """
    atlas_w = int(meta.get("w", 0)) if meta else 0
    atlas_h = int(meta.get("h", 0)) if meta else 0

    def _candidate_ok(rel: str) -> bool:
        if not rel:
            return False
        p = extracted / rel
        if not p.exists():
            return False
        if atlas_w and atlas_h:
            dim = _png_dimensions(p)
            if dim and dim != (atlas_w, atlas_h):
                # 1-2px 误差常见于 TexturePacker 裁剪（如 Whitetiger02 707x122 vs 706x121），
                # 放宽到 2px 容差；仍会拦截 Lifephoenix04 126x384 vs 251x767 这类 2 倍错配
                if dim and abs(dim[0] - atlas_w) <= 2 and abs(dim[1] - atlas_h) <= 2:
                    return True
                return False
        return True
    def _first_ok(candidates: list[str]) -> str | None:
        for rel in candidates:
            if _candidate_ok(rel):
                return rel
        return None

    # 1) stage direct with size check (try all candidates for the stem)
    for c in (stage, stage.lower()):
        hits = sheet_index.get(c, [])
        hit = _first_ok(hits)
        if hit:
            return hit
    # also case-insensitive scan for stage (cover any lower/upper mismatch)
    lower_stage = stage.lower()
    for k, v in sheet_index.items():
        if k.lower() == lower_stage:
            hit = _first_ok(v)
            if hit:
                return hit
    # 1.5) Shiny variant fallback: ur/shiny stages should prefer sibling ur sheets over base form sheets
    # e.g. 3Headedfiredragonur04 direct miss -> try ur03/ur02 before falling back to normal 03 via image
    import re as _re
    if "ur" in stage.lower():
        # Try preceding numbers of the same ur family (ur04 -> ur03 -> ur02 -> ur01)
        m = _re.match(r"^(.*ur)(\d+)$", stage, _re.IGNORECASE)
        if m:
            prefix, num_str = m.groups()
            try:
                cur_num = int(num_str)
                pad = len(num_str)
                for n in range(cur_num - 1, 0, -1):
                    cand = f"{prefix}{n:0{pad}d}"
                    for c in (cand, cand.lower()):
                        hits = sheet_index.get(c, [])
                        hit = _first_ok(hits)
                        if hit:
                            return hit
                    lower_cand = cand.lower()
                    for k, v in sheet_index.items():
                        if k.lower() == lower_cand:
                            hit = _first_ok(v)
                            if hit:
                                return hit
            except Exception:
                pass
        # Also try same-stage without number fallback (e.g. Rockeggur01 already handled)
        # For non-numeric ur suffix, no extra fallback needed

    # 1.6) General numeric sibling fallback: 04 -> 03 -> 02 -> 01 sharing with size check
    # e.g. Giraffegirl04 should reuse Giraffegirl03.png when direct 04 missing and image 02 mismatched
    # This is for all families, not just ur. Only try when stage ends with digits and not already handled by ur block.
    import re as _re2
    if True:
        m_n = _re.match(r"^(.*?)(\d+)$", stage)
        if m_n:
            prefix_n, num_str_n = m_n.groups()
            # Skip if this was already handled as ur case (ur fallback already tried)
            is_ur_handled = "ur" in stage.lower() and _re.match(r"^(.*ur)(\d+)$", stage, _re.IGNORECASE)
            if not is_ur_handled:
                try:
                    cur_n = int(num_str_n)
                    pad_n = len(num_str_n)
                    for n in range(cur_n - 1, 0, -1):
                        cand_n = f"{prefix_n}{n:0{pad_n}d}"
                        for c in (cand_n, cand_n.lower()):
                            hits = sheet_index.get(c, [])
                            hit = _first_ok(hits)
                            if hit:
                                return hit
                        lower_cand_n = cand_n.lower()
                        for k, v in sheet_index.items():
                            if k.lower() == lower_cand_n:
                                hit = _first_ok(v)
                                if hit:
                                    return hit
                except Exception:
                    pass
            else:
                # For ur, we already tried ur siblings above, but also try non-ur base sibling as last resort?
                # No, for ur we already blocked wrong base fallback, so don't try base here
                pass

    # 2) image stem with size check
    if meta and meta.get("image_stem"):
        # For shiny variants, avoid falling back to non-shiny base sheet when a shiny sibling exists.
        # e.g. ur04 with image 03.png should not reuse normal 03 if ur03.png exists.
        img_stem = meta.get("image_stem") or ""
        if "ur" in stage.lower() and "ur" not in img_stem.lower():
            # Check if a shiny sibling sheet for the same family exists with matching size
            has_shiny_sibling = False
            m2 = _re.match(r"^(.*ur)(\d+)$", stage, _re.IGNORECASE)
            if m2:
                pf, _ = m2.groups()
                pf_low = pf.lower()
                for k, v in sheet_index.items():
                    if k.lower().startswith(pf_low):
                        for rel in v:
                            if _candidate_ok(rel):
                                has_shiny_sibling = True
                                break
                    if has_shiny_sibling:
                        break
            if has_shiny_sibling:
                return None
        for c in (meta["image_stem"], meta["image_stem"].lower()):
            hits = sheet_index.get(c, [])
            hit = _first_ok(hits)
            if hit:
                return hit
        lower_img = meta["image_stem"].lower()
        for k, v in sheet_index.items():
            if k.lower() == lower_img:
                hit = _first_ok(v)
                if hit:
                    return hit
    # No size-matched PNG found -> treat as art missing (don't force wrong binding)
    # This prevents e.g. Lifephoenix04 (atlas 126x384) from reusing Lifephoenix03.png (251x767)
    # which would render at wrong scale.
    return None


def build_reverse_atlas_index(atlas_index: dict[str, dict]) -> dict[str, dict]:
    """Map image_stem -> primary atlas entry whose meta.image points to it.

    For stages like Ninetailfox03 that have a sheet but no direct atlas JSON,
    their atlas lives under a sibling's file (Ninetailfox04.json with image
    ninetailfox03.png). This reverse map lets a stage borrow its sibling's atlas.
    If multiple atlases point to the same image, the lexicographically smallest
    atlas name wins (deterministic).
    """
    rev: dict[str, dict] = {}
    for stem, meta in atlas_index.items():
        img_stem = (meta.get("image_stem") or "").strip()
        if not img_stem:
            continue
        # register both original case and lower-case alias
        for key in (img_stem, img_stem.lower()):
            prev = rev.get(key)
            if prev is None or meta["atlas"] < prev["atlas"]:
                rev[key] = meta
        # also keep exact image name lower scan via lower dict later
    return rev


class RigExtractor:
    def __init__(self, data_path: str):
        print(f"loading {data_path} ...", flush=True)
        self.env = UnityPy.load(data_path)
        self.per: dict[int, dict[int, object]] = defaultdict(dict)
        for o in self.env.objects:
            self.per[id(o.assets_file)][o.path_id] = o
        self.scripts: dict[int, str] = {}
        for o in self.env.objects:
            if o.type.name != "MonoScript":
                continue
            try:
                s = o.read()
                ns = getattr(s, "m_Namespace", "") or ""
                cn = getattr(s, "m_ClassName", "") or ""
                self.scripts[o.path_id] = (ns + "." + cn) if ns else cn
            except Exception:
                pass
        # name -> [(assets_file, transform_obj)] for every GameObject with a Transform
        self.by_name: dict[str, list] = defaultdict(list)
        for o in self.env.objects:
            if o.type.name != "GameObject":
                continue
            try:
                go = o.read()
            except Exception:
                continue
            for c in go.m_Components:
                comp = self.deref(c, o.assets_file)
                if comp is not None and comp.type.name == "Transform":
                    self.by_name[go.m_Name].append((o.assets_file, comp))
                    break
        print(f"  {len(self.scripts)} scripts, {len(self.by_name)} named GameObjects", flush=True)

    def deref(self, ptr, af):
        if ptr is None or getattr(ptr, "m_FileID", 99) != 0:
            return None
        return self.per[id(af)].get(ptr.m_PathID)

    def extract(self, name: str) -> dict | None:
        cands = self.by_name.get(name)
        if not cands:
            return None
        # A stage name can match several GameObjects; keep the richest rig.
        best = None
        for af, tr in cands:
            rig = self._walk_rig(name, af, tr)
            if rig is None:
                continue
            score = sum(1 for n in rig["nodes"] if n["frame"])
            if best is None or score > best[0]:
                best = (score, rig)
        return best[1] if best else None

    def _walk_rig(self, name: str, af, root_tr) -> dict | None:
        nodes: list[dict] = []
        # Clips are legacy and play through the legacy `Animation` component.
        # Several rigs also carry a vestigial `Animator` on the root; taking that
        # one would prefix every path with "Animation/" and break clip binding.
        legacy_base = [-1]
        animator_base = [-1]
        ppp = [None]

        def walk(tr_raw, parent: int, sibling: int, depth: int) -> None:
            if depth > 32:
                return
            tr = tr_raw.read()
            go_obj = self.deref(tr.m_GameObject, af)
            if go_obj is None:
                return
            go = go_obj.read()
            idx = len(nodes)
            sprite = None
            order = None
            for c in go.m_Components:
                comp = self.deref(c, af)
                if comp is None:
                    continue
                tn = comp.type.name
                if tn == "Animation":
                    if legacy_base[0] < 0:
                        legacy_base[0] = idx
                elif tn == "Animator":
                    if animator_base[0] < 0:
                        animator_base[0] = idx
                elif tn == "SpriteRenderer":
                    order = getattr(comp.read(), "m_SortingOrder", 0)
                elif tn == "MonoBehaviour":
                    raw = comp.get_raw_data()
                    try:
                        (pid,) = struct.unpack_from("<q", raw, 20)
                    except Exception:
                        continue
                    cls = self.scripts.get(pid)
                    if cls == "DataSprite":
                        sprite = parse_datasprite(raw)
                    elif cls == "Character" and ppp[0] is None:
                        ppp[0] = parse_character(raw)
            p, r, s = tr.m_LocalPosition, tr.m_LocalRotation, tr.m_LocalScale
            pivot = sprite["pivot"] if sprite else None
            nodes.append({
                "i": idx, "name": go.m_Name, "parent": parent, "sib": sibling,
                "x": round(p.x, 4), "y": round(p.y, 4), "ang": round(quat_z_deg(r), 4),
                "sx": round(s.x, 5), "sy": round(s.y, 5), "order": order,
                "frame": sprite["frame"] if sprite else None,
                "pivot": pivot,
                "align": resolve_align(pivot, sprite["align"]) if sprite else None,
            })
            for k, cp in enumerate(tr.m_Children):
                ch = self.deref(cp, af)
                if ch is not None:
                    walk(ch, idx, k, depth + 1)

        walk(root_tr, -1, 0, 0)
        if not nodes:
            return None
        base = legacy_base[0] if legacy_base[0] >= 0 else animator_base[0]
        for n in nodes:
            chain: list[str] = []
            cur = n["i"]
            while cur != -1 and cur != base:
                chain.append(nodes[cur]["name"])
                cur = nodes[cur]["parent"]
            n["path"] = "/".join(reversed(chain)) if cur == base else None
        return {"name": name, "animBase": base, "ppp": ppp[0] or 1.0, "nodes": nodes}


def main() -> int:
    args = parse_args()
    extracted = Path(args.extracted)
    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)

    atlas_index = load_atlas_index(extracted)
    sheet_index = load_sheet_index(extracted)
    reverse_atlas = build_reverse_atlas_index(atlas_index)
    only = {s.strip() for s in args.only.split(",") if s.strip()}
    # Stages must include any monster that has a rig in data.unity3d, not just
    # those with an atlas JSON. The atlas_index alone misses cases where a
    # stage shares its sibling's atlas (e.g. Ninetailfox03 has sheet but no
    # own JSON; its atlas is Ninetailfox04.json). So we union atlas keys with
    # sheet-borne stems and with explicit --only targets.
    if only:
        stages = sorted(only)
    else:
        # Prefer the authoritative stage list from Monsters.xml (covers all
        # monsters even when their atlas uses a lower-case filename or when
        # they share a sibling's art). Fall back to atlas+sheet union.
        stage_candidates: set[str] = set()
        monsters_xml = extracted / "game_data" / "Monsters.xml"
        if monsters_xml.exists():
            try:
                import re
                import xml.etree.ElementTree as ET
                txt = monsters_xml.read_text(encoding="utf-8", errors="replace")
                txt = re.sub(r"<!--.*?-->", "", txt, flags=re.S)
                txt = re.sub(r"<!DOCTYPE[^>]*>", "", txt)
                root = ET.fromstring(txt)
                def _conv(e):
                    t = e.tag
                    if t == "dict":
                        out = {}
                        kids = list(e)
                        i = 0
                        while i < len(kids):
                            if kids[i].tag == "key":
                                k = kids[i].text or ""
                                if i + 1 < len(kids) and kids[i + 1].tag != "key":
                                    out[k] = _conv(kids[i + 1]); i += 2
                                else: out[k] = None; i += 1
                            else: i += 1
                        return out
                    if t == "array": return [_conv(c) for c in e]
                    if t == "string": return e.text or ""
                    if t == "integer": return int((e.text or "0").strip())
                    if t == "real": return float((e.text or "0").strip())
                    if t == "true": return True
                    if t == "false": return False
                    return e.text
                data = _conv(root[0] if root.tag == "plist" else root)
                for group, entries in data.items():
                    if not isinstance(entries, dict): continue
                    for name, node in entries.items():
                        if isinstance(node, dict) and "index" in node:
                            stage_candidates.add(name)
            except Exception as e:
                print(f"warn: cannot parse Monsters.xml for stage list: {e}", file=sys.stderr)
        if not stage_candidates:
            stage_candidates = set(atlas_index.keys())
            for k in sheet_index.keys():
                if k and k[0].isupper():
                    stage_candidates.add(k)
            for k in reverse_atlas.keys():
                if k and k[0].isupper():
                    stage_candidates.add(k)
        stages = sorted(stage_candidates)
    print(f"stages to extract: {len(stages)}")

    ex = RigExtractor(args.data)
    written = missing = 0
    for stage in stages:
        if args.limit and written >= args.limit:
            break
        rig = ex.extract(stage)
        if rig is None:
            missing += 1
            continue
        # Resolve atlas / canvas: direct (case-sensitive and -insensitive) first,
        # then reverse via image (shared art like Ninetailfox04 -> 03.png).
        meta = atlas_index.get(stage) or atlas_index.get(stage.lower())
        if meta is None:
            # case-insensitive scan over atlas keys
            for k, v in atlas_index.items():
                if k.lower() == stage.lower():
                    meta = v
                    break
        if meta is None:
            meta = reverse_atlas.get(stage) or reverse_atlas.get(stage.lower())
            if meta is None:
                for k, v in reverse_atlas.items():
                    if k.lower() == stage.lower():
                        meta = v
                        break
        if meta is None:
            meta = {}
        # For sheet, prefer the image-declared PNG when available
        direct_meta = atlas_index.get(stage) or atlas_index.get(stage.lower())
        # also scan case-insensitive for direct
        if direct_meta is None:
            for k, v in atlas_index.items():
                if k.lower() == stage.lower():
                    direct_meta = v
                    break
        sheet_meta = meta if meta else direct_meta
        rig["atlas"] = meta.get("atlas")
        rig["sheet"] = resolve_sheet_for_stage(stage, sheet_meta, sheet_index, extracted)
        rig["canvas"] = {"w": int(meta.get("w", 0)), "h": int(meta.get("h", 0))}
        # Super-chain fallback: many super evolutions reuse the base form's
        # art (e.g. Wingedsnakesuper04's clip is Wingedsnake04, Clionesuper01
        # reuses Clione01). If super's own sheet/atlas is missing, borrow from
        # the base form by stripping "super" (and optional "x").
        if (rig["sheet"] is None or rig["atlas"] is None or rig["canvas"]["w"] == 0) and "super" in stage.lower():
            import re
            base = re.sub(r"(?i)super", "", stage)
            cand_list = [base]
            # Lavaslimesuperx04 -> Lavaslime04 (strip x before digits)
            if re.search(r"(?i)x\d+$", base):
                cand_list.append(re.sub(r"(?i)x(?=\d+$)", "", base))
            # also try without trailing digits variant? keep simple
            for cand in cand_list:
                b_meta = atlas_index.get(cand) or atlas_index.get(cand.lower())
                if b_meta is None:
                    for k, v in atlas_index.items():
                        if k.lower() == cand.lower():
                            b_meta = v
                            break
                if b_meta is None:
                    b_meta = reverse_atlas.get(cand) or reverse_atlas.get(cand.lower())
                    if b_meta is None:
                        for k, v in reverse_atlas.items():
                            if k.lower() == cand.lower():
                                b_meta = v
                                break
                b_sheet = resolve_sheet_for_stage(cand, b_meta if b_meta else atlas_index.get(cand), sheet_index, extracted)
                # need both sheet and atlas to be considered art-complete
                if b_sheet is not None and b_meta is not None and b_meta.get("atlas"):
                    if rig["sheet"] is None:
                        rig["sheet"] = b_sheet
                        print(f"  super fallback sheet: {stage} -> {cand} ({b_sheet})", flush=True)
                    if rig["atlas"] is None:
                        rig["atlas"] = b_meta.get("atlas")
                        rig["canvas"] = {"w": int(b_meta.get("w", 0)), "h": int(b_meta.get("h", 0))}
                        print(f"  super fallback atlas: {stage} -> {cand} ({b_meta.get('atlas')})", flush=True)
                    elif rig["canvas"]["w"] == 0:
                        rig["canvas"] = {"w": int(b_meta.get("w", 0)), "h": int(b_meta.get("h", 0))}
                    # if we filled sheet, break
                    if rig["sheet"] is not None and rig["atlas"] is not None:
                        break
            # last resort: if still no sheet, try any sheet that matches base case-insensitively
            if rig["sheet"] is None:
                for cand in cand_list:
                    # scan sheet_index case-insensitive
                    for k, v in sheet_index.items():
                        if k.lower() == cand.lower():
                            # v is list of candidates; pick first existing
                            first = v[0] if isinstance(v, list) and v else v
                            # also handle list type
                            if isinstance(first, list):
                                first = first[0] if first else None
                            rig["sheet"] = first if isinstance(first, str) else (v[0] if isinstance(v, list) and v else None)
                            print(f"  super fallback sheet (scan): {stage} -> {cand} ({rig['sheet']})", flush=True)
                            break
                    if rig["sheet"] is not None:
                        break
        (out_dir / f"{stage}.json").write_text(json.dumps(rig, separators=(",", ":")))
        written += 1
        if written % 250 == 0:
            print(f"  {written} rigs...", flush=True)
    print(f"DONE wrote={written} missing={missing} -> {out_dir}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
