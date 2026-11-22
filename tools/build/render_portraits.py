#!/usr/bin/env python3
"""Batch-render assembled monster portraits using website-correct logic.

Mimics src/jsMain/kotlin/com/neomonsters/anim/MonsterPlayer.kt exactly:
 - Rig hierarchy via parent + matMul(localMatrix)
 - quadOf with align pivot (y from bottom) + unit=1/ppp
 - drawOrder sorted by (order, i)
 - poseAt with clip curves (sampleCurve/sampleAngle) at t=0
 - boundsOf over 13 poses (rest + 12 samples) for stable framing
 - drawMonster affine: ox/oy/k + per-sprite setTransform mapping

Data source: build/site/catalog.json + build/site/data/shard_*.json + build/site/sheets/*.png
(Old tools/data/rigs + extracted is obsolete and produces scattered output.)

Outputs (WebP with alpha):
  <out>/detail/<stage>.webp   native assembled size, capped at --detail-max
  <out>/thumb/<stage>.webp    max dimension --thumb-size
"""
from __future__ import annotations

import argparse
import json
import math
import sys
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path

from PIL import Image

# ------------------------------------------------------------------ math

def mat_mul(a, b):
    # a,b are [a0,c,e,b0,d,f] row-major 2x3  [a,c,e,b,d,f]
    return [
        a[0] * b[0] + a[1] * b[3],
        a[0] * b[1] + a[1] * b[4],
        a[0] * b[2] + a[1] * b[5] + a[2],
        a[3] * b[0] + a[4] * b[3],
        a[3] * b[1] + a[4] * b[4],
        a[3] * b[2] + a[4] * b[5] + a[5],
    ]

def local_matrix(x, y, ang, sx, sy):
    rad = ang * math.pi / 180.0
    c = math.cos(rad)
    sn = math.sin(rad)
    return [c * sx, -sn * sy, x, sn * sx, c * sy, y]

def sample_curve(arr, t, stride):
    n = len(arr) // stride
    if n == 0:
        return None
    if n == 1 or t <= arr[0]:
        return [arr[1 + j] for j in range(stride - 1)]
    last = n - 1
    if t >= arr[last * stride]:
        return [arr[last * stride + 1 + j] for j in range(stride - 1)]
    i = 0
    while i < last - 1 and arr[(i + 1) * stride] < t:
        i += 1
    t0 = arr[i * stride]
    t1 = arr[(i + 1) * stride]
    f = (t - t0) / (t1 - t0) if t1 > t0 else 0.0
    return [arr[i * stride + 1 + j] + (arr[(i + 1) * stride + 1 + j] - arr[i * stride + 1 + j]) * f for j in range(stride - 1)]

def sample_angle(arr, t):
    n = len(arr) // 2
    if n == 0:
        return None
    if n == 1 or t <= arr[0]:
        return arr[1]
    last = n - 1
    if t >= arr[last * 2]:
        return arr[last * 2 + 1]
    i = 0
    while i < last - 1 and arr[(i + 1) * 2] < t:
        i += 1
    t0 = arr[i * 2]
    t1 = arr[(i + 1) * 2]
    a0 = arr[i * 2 + 1]
    delta = arr[(i + 1) * 2 + 1] - a0
    if delta > 180:
        delta -= 360
    if delta < -180:
        delta += 360
    f = (t - t0) / (t1 - t0) if t1 > t0 else 0.0
    return a0 + delta * f

def pose_at(rig, clip, t):
    nodes = rig["nodes"]
    n = len(nodes)
    mats = [None] * n
    alpha = [1.0] * n
    visible = [True] * n
    curves = clip["paths"] if clip and "paths" in clip else None
    for node in nodes:
        i = node["i"]
        x, y, ang, sx, sy = node["x"], node["y"], node["ang"], node["sx"], node["sy"]
        a_val = 1.0
        v_val = True
        path = node.get("path")
        curve = curves.get(path) if (path is not None and curves is not None and path in curves) else None
        if curve is not None:
            pv = sample_curve(curve.get("p", []), t, 3)
            if pv is not None:
                x, y = pv[0], pv[1]
            rv = sample_angle(curve.get("r", []), t)
            if rv is not None:
                ang = rv
            sv = sample_curve(curve.get("s", []), t, 3)
            if sv is not None:
                sx, sy = sv[0], sv[1]
            av = sample_curve(curve.get("a", []), t, 2)
            if av is not None:
                a_val = av[0]
            vv = sample_curve(curve.get("v", []), t, 2)
            if vv is not None:
                v_val = vv[0] >= 0.5
        local = local_matrix(x, y, ang, sx, sy)
        p = node["parent"]
        if p < 0:
            mats[i] = local
        else:
            mats[i] = mat_mul(mats[p], local)
        alpha[i] = a_val * (1.0 if p < 0 else alpha[p])
        visible[i] = v_val and (True if p < 0 else visible[p])
    return mats, alpha, visible

def quad_of(frame, align, unit):
    ax = align[0] if align and len(align) > 0 else 0.5
    ay = align[1] if align and len(align) > 1 else 0.5
    w = frame["w"] * unit
    h = frame["h"] * unit
    return [-ax * w, (1.0 - ay) * h, w, h]

def parse_args():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--catalog", default="build/site/catalog.json", help="catalog.json path")
    ap.add_argument("--shards", default="build/site/data", help="shard directory")
    ap.add_argument("--sheets", default="build/site/sheets", help="sheets png directory")
    ap.add_argument("--out", default="out/portraits", help="output directory")
    ap.add_argument("--thumb", type=int, default=160, help="thumb max dimension")
    ap.add_argument("--detail-max", type=int, default=512, help="detail max dimension")
    ap.add_argument("--workers", type=int, default=8)
    ap.add_argument("--only", default="", help="Comma-separated stage ids")
    # keep deprecated for compat
    ap.add_argument("--skeletons", default="", help="(deprecated, ignored)")
    return ap.parse_args()

# cache per process
_shard_cache: dict[int, dict] = {}

def get_shard(shard_dir: Path, bucket: int):
    if bucket in _shard_cache:
        return _shard_cache[bucket]
    p = shard_dir / f"shard_{bucket}.json"
    data = json.loads(p.read_text())
    _shard_cache[bucket] = data
    return data

def compose_entry(entry: dict, catalog_path: str, shards_dir: str, sheets_dir: str, out_dir: str, thumb_size: int, detail_max: int) -> dict:
    stage = entry["id"]
    result = {"stage": stage, "ok": False, "error": None}
    try:
        art_id = entry.get("artId") or entry.get("rig") or stage
        shard_bucket = entry.get("shard", 0)
        # ppp from entry or rig
        shard_data = get_shard(Path(shards_dir), shard_bucket)
        rigs = shard_data.get("rigs", {})
        atlases = shard_data.get("atlas", {})
        clips = shard_data.get("clips", {})
        rig = rigs.get(art_id)
        if rig is None:
            result["error"] = f"rig missing for {art_id} in shard {shard_bucket}"
            return result
        atlas = atlases.get(art_id)
        if atlas is None:
            result["error"] = f"atlas missing for {art_id}"
            return result
        ppp = rig.get("ppp", entry.get("ppp", 1.0))
        if not ppp or ppp <= 0:
            ppp = 1.0
        unit = 1.0 / ppp

        # sheet path: entry["sheet"] like sheets/Birdblue01.png
        sheet_rel = entry.get("sheet") or f"sheets/{art_id}.png"
        # sheets_dir may be build/site/sheets, sheet_rel may contain sheets/ prefix
        sheet_name = Path(sheet_rel).name
        # try shards_dir parent / sheet_rel
        candidates = [
            Path(sheets_dir) / sheet_name,
            Path("build/site") / sheet_rel,
            Path(sheet_rel),
        ]
        sheet_path = None
        for c in candidates:
            if c.exists():
                sheet_path = c
                break
        if sheet_path is None:
            result["error"] = f"sheet not found {sheet_rel}"
            return result

        sheet = Image.open(sheet_path).convert("RGBA")
        frames_raw = atlas.get("frames", {})
        # lowercase keys
        frames = {k.lower(): v for k, v in frames_raw.items()}
        # drawOrder like MonsterPlayer.kt:118
        nodes = rig["nodes"]
        # filter drawable
        draw_order = []
        for nd in nodes:
            fr = nd.get("frame")
            if fr is None:
                continue
            if fr.lower() not in frames:
                continue
            draw_order.append(nd)
        draw_order.sort(key=lambda n: ((n.get("order") or 0), n["i"]))

        if not draw_order:
            result["error"] = "no drawable parts"
            return result

        clips_bundle = clips.get(art_id) or {}
        idle = clips_bundle.get("idle")
        attack = clips_bundle.get("attack")
        # poses for bounds: restPose + 12 samples across idle or attack
        clip_for_bounds = idle or attack
        poses = []
        mats0, alpha0, vis0 = pose_at(rig, idle, 0.0)
        poses.append((mats0, alpha0, vis0))
        if clip_for_bounds and clip_for_bounds.get("duration", 0) > 0:
            dur = clip_for_bounds["duration"]
            for i in range(1, 13):
                mt, at, vt = pose_at(rig, clip_for_bounds, dur * i / 12.0)
                poses.append((mt, at, vt))
        # also sample rest without clip if idle is None? already have mats0 as pose at 0 with idle, or raw if idle None
        # compute bounds
        min_x = float("inf"); min_y = float("inf"); max_x = float("-inf"); max_y = float("-inf")
        for mats, alpha, vis in poses:
            for nd in draw_order:
                idx = nd["i"]
                if not vis[idx]:
                    continue
                if alpha[idx] <= 0.004:
                    continue
                fr_key = nd["frame"].lower()
                fr_data = frames.get(fr_key)
                if fr_data is None:
                    continue
                fr_rect = fr_data["frame"]
                q = quad_of(fr_rect, nd.get("align"), unit)
                m = mats[idx]
                corners = [(q[0], q[1]), (q[0]+q[2], q[1]), (q[0]+q[2], q[1]-q[3]), (q[0], q[1]-q[3])]
                for cx, cy in corners:
                    wx = m[0]*cx + m[1]*cy + m[2]
                    wy = m[3]*cx + m[4]*cy + m[5]
                    if wx < min_x: min_x = wx
                    if wx > max_x: max_x = wx
                    if wy < min_y: min_y = wy
                    if wy > max_y: max_y = wy
        if min_x == float("inf"):
            result["error"] = "bounds empty"
            return result
        box_w = max_x - min_x
        box_h = max_y - min_y
        if box_w < 1e-6: box_w = 1.0
        if box_h < 1e-6: box_h = 1.0

        pad = 8
        k = (detail_max - pad * 2) / max(box_w, box_h)
        # tightly cropped canvas
        canvas_w = int(box_w * k + pad * 2)
        canvas_h = int(box_h * k + pad * 2)
        if canvas_w < 1: canvas_w = 1
        if canvas_h < 1: canvas_h = 1
        ox = -min_x * k + pad
        oy = max_y * k + pad

        canvas = Image.new("RGBA", (canvas_w, canvas_h), (0, 0, 0, 0))

        # Use rest pose for actual drawing (like website's card)
        mats, alpha, vis = mats0, alpha0, vis0

        for nd in draw_order:
            idx = nd["i"]
            if not vis[idx]:
                continue
            a = alpha[idx]
            if a <= 0.004:
                continue
            fr_key = nd["frame"].lower()
            fr_data = frames.get(fr_key)
            if fr_data is None:
                continue
            r = fr_data["frame"]
            # handle rotated (rare)
            rotated = fr_data.get("rotated", False)
            # crop
            crop = sheet.crop((r["x"], r["y"], r["x"] + r["w"], r["y"] + r["h"]))
            if rotated:
                crop = crop.rotate(-90, expand=True)
                # swap w/h for quad already? atlas rotated means frame w/h is as stored, but spriteSourceSize swapped; we keep simple rotate
            w_px, h_px = crop.size
            # quad
            q = quad_of(r, nd.get("align"), unit)
            m = mats[idx]
            # forward affine
            # x = originX + k*unit*(m0*u - m1*v)
            # y = originY + k*unit*(-m3*u + m4*v)
            # origin
            origin_x = ox + k * (m[0]*q[0] + m[1]*q[1] + m[2])
            origin_y = oy - k * (m[3]*q[0] + m[4]*q[1] + m[5])
            a_f = k * unit * m[0]
            b_f = -k * unit * m[1]
            c_f = origin_x
            d_f = -k * unit * m[3]
            e_f = k * unit * m[4]
            f_f = origin_y
            det = a_f * e_f - b_f * d_f
            if abs(det) < 1e-8:
                continue
            inv_a = e_f / det
            inv_b = -b_f / det
            inv_c = (b_f * f_f - e_f * c_f) / det
            inv_d = -d_f / det
            inv_e = a_f / det
            inv_f_ = (d_f * c_f - a_f * f_f) / det
            resample = Image.NEAREST if (k * unit) > 1.5 else Image.BICUBIC
            warped = crop.transform((canvas_w, canvas_h), Image.AFFINE, (inv_a, inv_b, inv_c, inv_d, inv_e, inv_f_), resample=resample)
            # apply alpha (per-node) – globalAlpha in website is pose.alpha
            if a < 0.999:
                # multiply warped alpha channel
                # split and multiply
                wa = warped.split()[3]
                # scale alpha
                # use point
                wa = wa.point(lambda p: int(p * a))
                warped.putalpha(wa)
            canvas.alpha_composite(warped)

        # detail already sized with cap; ensure max dimension not exceed detail_max due to pad rounding?
        # Thumb: scale down canvas
        out_path = Path(out_dir)
        detail_dir = out_path / "detail"
        thumb_dir = out_path / "thumb"
        detail_dir.mkdir(parents=True, exist_ok=True)
        thumb_dir.mkdir(parents=True, exist_ok=True)
        # detail: if still > detail_max due to pad, downscale
        if max(canvas.size) > detail_max:
            ratio = detail_max / max(canvas.size)
            canvas = canvas.resize((max(1, int(canvas.width * ratio)), max(1, int(canvas.height * ratio))), Image.LANCZOS)
        canvas.save(detail_dir / f"{stage}.webp", "WEBP", quality=90, method=4)
        ratio = thumb_size / max(canvas.size) if max(canvas.size) > 0 else 1.0
        if ratio < 1.0:
            thumb = canvas.resize((max(1, int(canvas.width * ratio)), max(1, int(canvas.height * ratio))), Image.LANCZOS)
        else:
            thumb = canvas
        thumb.save(thumb_dir / f"{stage}.webp", "WEBP", quality=85, method=4)
        result.update(ok=True, size=list(canvas.size))
    except Exception as e:
        import traceback
        result["error"] = f"{type(e).__name__}: {e} {traceback.format_exc()[:500]}"
    return result

def main() -> int:
    args = parse_args()
    catalog_path = Path(args.catalog)
    if not catalog_path.exists():
        print(f"catalog not found: {catalog_path}", file=sys.stderr)
        return 1
    catalog = json.loads(catalog_path.read_text())
    entries = catalog.get("entries", [])
    only = {s.strip() for s in args.only.split(",") if s.strip()}
    if only:
        entries = [e for e in entries if e["id"] in only]
    else:
        # only those with art
        entries = [e for e in entries if e.get("sheet") and e.get("rig") and e.get("atlas")]
    print(f"rendering {len(entries)} stages with {args.workers} workers (shard+sheet mode)", flush=True)
    jobs = [(e, str(catalog_path), args.shards, args.sheets, args.out, args.thumb, args.detail_max) for e in entries]

    ok_count = fail = 0
    failures = []
    with ProcessPoolExecutor(max_workers=args.workers) as pool:
        futures = [pool.submit(compose_entry, *job) for job in jobs]
        for i, fut in enumerate(as_completed(futures), 1):
            r = fut.result()
            if r["ok"]:
                ok_count += 1
            else:
                fail += 1
                failures.append(f"{r['stage']}: {r['error']}")
            if i % 100 == 0 or i == len(jobs):
                print(f"  {i}/{len(jobs)} ok={ok_count} fail={fail}", flush=True)
                if failures:
                    print(f"    last fail: {failures[-1][:200]}", flush=True)
    if failures:
        (Path(args.out) / "failures.txt").write_text("\n".join(failures))
        print(f"failures written to {args.out}/failures.txt")
    print(f"DONE ok={ok_count} fail={fail}")
    return 0

if __name__ == "__main__":
    sys.exit(main())
