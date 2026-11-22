#!/usr/bin/env python3
"""Extract Neo Monsters AnimationClips from BOTH sources.

The previous tools/extract_animations.py read only data.unity3d and found 1759
clips. The downloadable bundles under extracted/unitycache/{idle,attack}
animations* hold 4375 clips — most monsters' animations were never extracted.

Curve kinds:
  p: [t,x,y, ...]      m_PositionCurves
  r: [t,deg, ...]      m_RotationCurves (quaternion -> signed z) or m_EulerCurves
  s: [t,sx,sy, ...]    m_ScaleCurves
  a: [t,alpha, ...]    m_FloatCurves on m_Color.a  (was silently dropped)
  v: [t,0|1, ...]      m_FloatCurves on m_IsActive (was silently dropped —
                       parts that should appear/disappear stayed visible)
Paths are relative to the GameObject owning the Animation component, matching
tools/extract/extract_rigs.py's node `path`.
"""
from __future__ import annotations

import argparse
import glob
import json
import math
from collections import Counter
from pathlib import Path

import UnityPy


def parse_args() -> argparse.Namespace:
    ap = argparse.ArgumentParser(description="Extract monster AnimationClips")
    ap.add_argument("--data", default="/tmp/opencode/unity/data.unity3d")
    ap.add_argument("--cache", default="extracted/unitycache",
                    help="Where the idleanimations*/attackanimations* bundles live")
    ap.add_argument("--out", default="tools/data/clips")
    return ap.parse_args()


def quat_z_deg(q) -> float:
    x, y, z, w = q.x, q.y, q.z, q.w
    return math.degrees(math.atan2(2.0 * (w * z + x * y), 1.0 - 2.0 * (y * y + z * z)))


def keys_of(curve):
    return list(getattr(curve, "m_Curve", None) or getattr(curve, "keys", None) or [])


def extract_clip(c, stats: Counter) -> dict | None:
    d = c.__dict__
    paths: dict[str, dict[str, list[float]]] = {}
    dur = 0.0

    def push(path: str, kind: str, t: float, *vals: float) -> None:
        nonlocal dur
        arr = paths.setdefault(path, {}).setdefault(kind, [])
        arr.append(round(t, 5))
        arr.extend(round(v, 5) for v in vals)
        if t > dur:
            dur = t

    for cv in d.get("m_PositionCurves") or []:
        for k in keys_of(cv.curve):
            push(cv.path, "p", k.time, k.value.x, k.value.y)
    # A path targeted by both rotation kinds would interleave into one array, so
    # keep euler separate and prefer quaternion when both exist.
    quat_paths = set()
    for cv in d.get("m_RotationCurves") or []:
        quat_paths.add(cv.path)
        for k in keys_of(cv.curve):
            push(cv.path, "r", k.time, quat_z_deg(k.value))
    for cv in d.get("m_EulerCurves") or []:
        if cv.path in quat_paths:
            stats["euler_conflict"] += 1
            continue
        for k in keys_of(cv.curve):
            push(cv.path, "r", k.time, k.value.z)
    for cv in d.get("m_ScaleCurves") or []:
        for k in keys_of(cv.curve):
            push(cv.path, "s", k.time, k.value.x, k.value.y)
    for cv in d.get("m_FloatCurves") or []:
        attr = getattr(cv, "attribute", "") or ""
        if attr == "m_Color.a":
            for k in keys_of(cv.curve):
                push(cv.path, "a", k.time, k.value)
            stats["alpha"] += 1
        elif attr == "m_IsActive":
            for k in keys_of(cv.curve):
                push(cv.path, "v", k.time, k.value)
            stats["active"] += 1
        else:
            stats[f"float:{attr}"] += 1

    if not paths:
        return None
    return {"name": c.m_Name, "duration": round(dur, 5) or 1.0, "paths": paths}


def emit_prefab_aliases(data_path: str, out: Path, stats: Counter) -> int:
    data_file = Path(data_path)
    if not data_file.exists():
        return 0
    stages: set[str] = set()
    for cand in (Path("tools/data/rigs"),):
        if cand.is_dir():
            stages.update(p.stem for p in cand.glob("*.json"))
    if not stages:
        return 0
    try:
        env = UnityPy.load(str(data_file))
    except Exception:  # noqa: BLE001
        return 0
    objs = {o.path_id: o for o in env.objects}
    emitted = 0
    for o in env.objects:
        if o.type.name != "Animation":
            continue
        try:
            anim = o.read()
            owner_ptr = getattr(anim, "m_GameObject", None)
            owner = objs.get(owner_ptr.path_id) if owner_ptr is not None else None
            if owner is None:
                continue
            owner_go = owner.read()
            owner_t = None
            for comp in getattr(owner_go, "m_Components", []) or []:
                co = objs.get(comp.path_id)
                if co is not None and co.type.name in ("Transform", "RectTransform"):
                    owner_t = co.read()
                    break
            if owner_t is None:
                continue
            cur = owner_t
            guard = 0
            while cur is not None and guard < 64:
                guard += 1
                father = getattr(cur, "m_Father", None)
                if father is None or getattr(father, "path_id", 0) == 0:
                    break
                parent = objs.get(father.path_id)
                if parent is None:
                    break
                cur = parent.read()
            if cur is None:
                continue
            owner_ref = getattr(cur, "m_GameObject", None)
            root_go = objs.get(owner_ref.path_id) if owner_ref is not None else None
            root_name = root_go.read().m_Name if root_go is not None else None
            if not root_name or root_name not in stages:
                continue
            try:
                tt = o.read_typetree()
            except Exception:  # noqa: BLE001
                continue
            for ref in tt.get("m_Animations", []) or []:
                clip_obj = objs.get(ref.get("m_PathID", 0))
                if clip_obj is None:
                    continue
                try:
                    clip = clip_obj.read()
                except Exception:  # noqa: BLE001
                    continue
                clip_name = getattr(clip, "m_Name", "") or ""
                suffix = "_attack" if clip_name.lower().endswith("_attack") else ""
                target = f"{root_name}{suffix}"
                if clip_name == target and (out / f"{target}.json").exists():
                    continue
                data = extract_clip(clip, stats)
                if data is None:
                    continue
                data["name"] = target
                (out / f"{target}.json").write_text(json.dumps(data, separators=(",", ":")))
                emitted += 1
                stats["prefab_alias"] += 1
        except Exception:  # noqa: BLE001
            continue
    return emitted


def main() -> int:
    args = parse_args()
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    stats = Counter()

    sources: list[str] = []
    for pat in ("idleanimations*", "attackanimations*"):
        sources += sorted(glob.glob(f"{args.cache}/{pat}/*/__data"))
    if Path(args.data).exists():
        sources.append(args.data)          # last: bundles win on duplicate names
    print(f"sources: {len(sources)}")

    seen: dict[str, int] = {}
    written = 0
    for src in sources:
        try:
            env = UnityPy.load(src)
        except Exception as e:  # noqa: BLE001
            print(f"warn: cannot load {src}: {e}")
            continue
        n_here = 0
        for o in env.objects:
            if o.type.name != "AnimationClip":
                continue
            try:
                c = o.read()
            except Exception:  # noqa: BLE001
                continue
            name = c.m_Name
            data = extract_clip(c, stats)
            if data is None:
                stats["empty"] += 1
                continue
            # Several objects can share a name; keep the one with the most curves.
            score = sum(len(v) for kinds in data["paths"].values() for v in kinds.values())
            if seen.get(name, -1) >= score:
                stats["dup_skipped"] += 1
                continue
            seen[name] = score
            (out / f"{name}.json").write_text(json.dumps(data, separators=(",", ":")))
            n_here += 1
        written += n_here
        print(f"  {Path(src).parent.parent.name or Path(src).name}: {n_here} clips", flush=True)

    aliased = emit_prefab_aliases(args.data, out, stats)
    if aliased:
        print(f"  prefab aliases: {aliased} clips", flush=True)

    print(f"\nDONE unique clips={len(seen)} writes={written} -> {out}")
    print(f"stats: {dict(stats)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
