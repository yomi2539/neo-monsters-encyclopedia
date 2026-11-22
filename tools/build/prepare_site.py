#!/usr/bin/env python3
"""Assemble the static site under build/site.

Layout (all public, served from Cloudflare Pages):
  build/site/
    index.html, styles.css, neo-monsters.js   (Kotlin/JS bundle, copied by caller)
    catalog.json                              list-page manifest (one entry per dex slot)
    data/shard_<n>.json                       consolidated bundles: per shard, a dict with
                                            pedia{id}, rigs{art}, atlas{art}, clips{art}
                                            (idle/attack). 256 shards keep the per-file
                                            count inside Cloudflare Pages' free limit.
    sheets/<stage>.png                        atlas images (one file per stage, kept as-is)

The manifest comes from tools/build/build_pedia.py, which keys the roster by the
game's own dex `index` rather than by rig filename. That collapses the stage
pairs that share a pedia slot (e.g. Cannonbeast03 hidden + Cannonbeast04
canonical are ONE entry) and lets an entry borrow art from a sibling stage when
its own sheet was never downloaded.
"""
from __future__ import annotations

import argparse
import json
import shutil
import sys
from pathlib import Path

EXTRACTED = Path("extracted")


def parse_args() -> argparse.Namespace:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--pedia", default="tools/data/pedia",
                    help="Output of tools/build/build_pedia.py (catalog.json + entries/)")
    ap.add_argument("--rigs", default="tools/data/rigs")
    ap.add_argument("--clips", default="tools/data/clips")
    ap.add_argument("--site", default="build/site",
                    help="Output root: catalog.json, robots.txt, and the assets too")
    ap.add_argument("--assets", default="build/site",
                    help="Where assets (data/, sheets/) are written. Defaults to build/site "
                         "so everything is served from Pages in the static deploy")
    return ap.parse_args()


def main() -> int:
    args = parse_args()
    site = Path(args.site)
    assets = Path(args.assets)
    pedia = Path(args.pedia)
    catalog_src = pedia / "catalog.json"
    if not catalog_src.exists():
        print(f"error: {catalog_src} missing — run tools/build/build_pedia.py first", file=sys.stderr)
        return 2

    (assets / "data").mkdir(parents=True, exist_ok=True)
    (assets / "sheets").mkdir(parents=True, exist_ok=True)
    # Drop stale per-file asset dirs from a previous layout so re-runs stay
    # within Cloudflare Pages' per-deploy file limit.
    for stale in ("pedia", "clips", "rigs", "atlas"):
        d = assets / "data" / stale
        if d.exists():
            shutil.rmtree(d)

    SHARDS = 256

    def _bucket(key: str) -> int:
        h = 0
        for ch in key.encode("utf-8"):
            h = (h * 31 + ch) & 0xFFFFFFFF
        return h % SHARDS

    shards = {b: {"pedia": {}, "rigs": {}, "atlas": {}, "clips": {}} for b in range(SHARDS)}

    rigs_dir = Path(args.rigs)
    clips_dir = Path(args.clips)
    catalog_src_data = json.loads(catalog_src.read_text())
    entries = catalog_src_data["entries"]
    stat_max = catalog_src_data.get("statMax", {})
    factions = catalog_src_data.get("factions", [])

    with_art = no_art = n_idle = n_attack = 0
    copied_sheets: set[str] = set()

    for entry in entries:
        b = _bucket(entry["id"])
        detail = pedia / "entries" / f"{entry['id']}.json"
        if detail.exists():
            shards[b]["pedia"][entry["id"]] = json.loads(detail.read_text())

        art = entry.get("artId")
        if not art:
            no_art += 1
            for k in ("rig", "atlas", "sheet", "idle", "attack"):
                entry.pop(k, None)
            entry["shard"] = b
            continue

        rig_path = rigs_dir / f"{art}.json"
        rig = json.loads(rig_path.read_text()) if rig_path.exists() else {}
        src_sheet = EXTRACTED / rig["sheet"] if rig.get("sheet") else None
        src_atlas = EXTRACTED / rig["atlas"] if rig.get("atlas") else None
        if not (src_sheet and src_atlas and src_sheet.exists() and src_atlas.exists()):
            no_art += 1
            entry["artId"] = None
            for k in ("rig", "atlas", "sheet", "idle", "attack"):
                entry.pop(k, None)
            entry["shard"] = b
            continue

        if art not in copied_sheets:
            shutil.copy2(src_sheet, assets / "sheets" / f"{art}.png")
            copied_sheets.add(art)
        entry["rig"] = art
        entry["atlas"] = art
        entry["sheet"] = f"sheets/{art}.png"
        entry["ppp"] = rig.get("ppp", 1.0)
        entry["parts"] = sum(1 for n in rig.get("nodes", []) if n.get("frame"))
        shards[b]["rigs"][art] = rig
        shards[b]["atlas"][art] = json.loads(src_atlas.read_text())
        with_art += 1

        clip: dict = {}
        # Clips often share art across forms:
        #   * Ninetailfox04 reuses 03's PNG and animation (same dex, shared sheet)
        #   * Wingedsnakesuper04 reuses Wingedsnake04's clip (super chain has
        #     no own AnimationClip; the game's clip is named after the base form
        #     without "super", e.g. super04 -> base 04). Similar for Clione etc.
        # If art's own clip is missing, fall back in order:
        #   1) sibling members sharing the same dex
        #   2) base name with "super" stripped (super04 -> 04)
        #   3) case-insensitive variants
        # 0) 显式跨怪复用：prefab Animation 直接引用别怪 clip
        #    （data.unity3d 实测：Stardemon01->Starmonster01，
        #    Stardemon02->Starmonster02，Stardemon03/04->Starmonster03；
        #    Handsnakeleft01/02/03->Handsnake01/02/03（左手版无独立 clip）；
        #    Jerbosuit01->Catagent01，Jerbovisor01->Catagent02，
        #    Jerbogun01->Catagent03，SacredbirdeggS01->Acanebottle01；
        #    Starmonsterur01->Starmonster01 由下方的 ur 兜底覆盖）
        _SHARED_CLIPS = {
            "stardemon01": "Starmonster01",
            "stardemon02": "Starmonster02",
            "stardemon03": "Starmonster03",
            "stardemon04": "Starmonster03",
            "handsnakeleft01": "Handsnake01",
            "handsnakeleft02": "Handsnake02",
            "handsnakeleft03": "Handsnake03",
            "jerbosuit01": "Catagent01",
            "jerbovisor01": "Catagent02",
            "jerbogun01": "Catagent03",
            "sacredbirdeggs01": "Acanebottle01",
        }
        def _find_clip(base: str, suffix: str) -> Path | None:
            p = clips_dir / f"{base}{suffix}.json"
            if p.exists():
                return p
            shared = _SHARED_CLIPS.get(base.lower())
            if shared:
                p0 = clips_dir / f"{shared}{suffix}.json"
                if p0.exists():
                    return p0
            for m in entry.get("members", []):
                if m == base:
                    continue
                q = clips_dir / f"{m}{suffix}.json"
                if q.exists():
                    return q
            # Super-chain fallback: strip "super" (case-insensitive) from art.
            # e.g. Wingedsnakesuper04 -> Wingedsnake04, Clionesuper04 -> Clione04
            low = base.lower()
            if "super" in low:
                import re
                stripped = re.sub(r"(?i)super", "", base)
                # also handle trailing 'x' variants like Lavaslimesuperx04
                # try both with and without trailing x
                candidates = [stripped]
                # if original ended with xNN, also try without x
                # e.g. Lavaslimesuperx04 -> Lavaslime04
                if stripped.lower().endswith("x04") or stripped.lower().endswith("x03"):
                    # keep as is plus also try removing the x
                    candidates.append(re.sub(r"(?i)x(?=\d+$)", "", stripped))
                for cand in candidates:
                    q2 = clips_dir / f"{cand}{suffix}.json"
                    if q2.exists():
                        return q2
                    # also try case-insensitive for stripped
                    lower2 = f"{cand}{suffix}".lower() + ".json"
                    for f in clips_dir.glob("*.json"):
                        if f.name.lower() == lower2:
                            return f
                # also try swapping the number when base has no explicit 04 stage
                # (super04 often maps to base04 even when base04 has no monster entry)
                # already covered by stripped; the file existence check will succeed
                # if e.g. Clione04 exists as a clip even though no Clione04 monster
            # last resort: try case-insensitive match
            lower = f"{base}{suffix}".lower() + ".json"
            for f in clips_dir.glob("*.json"):
                if f.name.lower() == lower:
                    return f
            for m in entry.get("members", []):
                lower_m = f"{m}{suffix}".lower() + ".json"
                for f in clips_dir.glob("*.json"):
                    if f.name.lower() == lower_m:
                        return f
            # also case-insensitive for super-stripped siblings
            if "super" in low:
                import re
                stripped = re.sub(r"(?i)super", "", base)
                for cand in [stripped, re.sub(r"(?i)x(?=\d+$)", "", stripped)]:
                    lower_c = f"{cand}{suffix}".lower() + ".json"
                    for f in clips_dir.glob("*.json"):
                        if f.name.lower() == lower_c:
                            return f
                    for m in entry.get("members", []):
                        # members may also be super; try their base too
                        m_stripped = re.sub(r"(?i)super", "", m)
                        for cand2 in [m_stripped, re.sub(r"(?i)x(?=\d+$)", "", m_stripped)]:
                            lower_m2 = f"{cand2}{suffix}".lower() + ".json"
                            for f in clips_dir.glob("*.json"):
                                if f.name.lower() == lower_m2:
                                    return f
            # 4) 进化链复用：同族无独立 clip 时复用最近前驱（如 Dragonfruitdragon04→03），而非首形态
            import re as _re
            m = _re.match(r"^(.*?)(\d+)$", base)
            if m:
                stem, _num = m.groups()
                try:
                    base_num = int(_num)
                except:
                    base_num = None
                # 收集同 stem 且有对应 clip 的候选
                cands = []
                for f in clips_dir.glob("*.json"):
                    fm = _re.match(r"^(.*?)(\d+)(_attack)?\.json$", f.name)
                    if not fm:
                        continue
                    fstem, fnum, fatt = fm.groups()
                    if fstem.lower() != stem.lower():
                        continue
                    if (suffix == "" and fatt is None) or (suffix == "_attack" and fatt == "_attack"):
                        try:
                            cands.append((int(fnum), f))
                        except:
                            pass
                if cands:
                    if base_num is not None:
                        # 优先最近的前驱（最大且 < base_num），如 04 优先 03 其次 02
                        preds = [p for p in cands if p[0] < base_num]
                        if preds:
                            preds.sort(key=lambda x: -x[0])
                            return preds[0][1]
                    cands.sort(key=lambda x: x[0])
                    return cands[0][1]
            # 5) 阵营同模复用：星光水母等同骨骼换色怪复用同族基准动画
            #    Demonjellyfishyellow03 -> Demonjellyfishred03, Fleshrobotpink02 -> Fleshrobot02
            #    以及 Shiny 的 ur 后缀：Woodwolfur03 -> Woodwolf03
            low_base = base.lower()
            # Demonjellyfish 颜色分支：游戏内仅 red 有独立 Clip，其余 7 色共用
            if low_base.startswith("demonjellyfish"):
                dm = _re.match(r"^(demonjellyfish)(?:red|yellow|green|orange|blue|purple|black|white)(\d+)$", low_base)
                if dm:
                    num = dm.group(2)
                    # 优先红形态同 numbered，再兜底红 03
                    for cand in [f"demonjellyfishred{num}", "demonjellyfishred03", "demonjellyfishred01"]:
                        for f in clips_dir.glob("*.json"):
                            if f.name.lower() == f"{cand}{suffix}.json".lower():
                                return f
            # 通用换色复用：去掉颜色词后回退到基础形态
            # e.g. Fleshrobotyellow03 -> Fleshrobot03, Fleshrobotpink01 -> Fleshrobot01
            color_words = ["red","yellow","green","orange","blue","purple","black","white","pink","gold","silver"]
            for color in color_words:
                if color in low_base:
                    stripped = _re.sub(rf"(?i){color}", "", base)
                    # 去掉后可能留下多余大小写，直接大小写不敏感匹配
                    p2 = clips_dir / f"{stripped}{suffix}.json"
                    if p2.exists():
                        return p2
                    # 大小写不敏感兜底
                    lower_target = f"{stripped}{suffix}.json".lower()
                    for f in clips_dir.glob("*.json"):
                        if f.name.lower() == lower_target:
                            return f
                    # 对换色基础再做进化链兜底（取最小 numbered）
                    sm = _re.match(r"^(.*?)(\d+)$", stripped)
                    if sm:
                        stem2 = sm.group(1)
                        cands2 = []
                        for f in clips_dir.glob("*.json"):
                            fm = _re.match(r"^(.*?)(\d+)(_attack)?\.json$", f.name)
                            if not fm:
                                continue
                            fstem, fnum, fatt = fm.groups()
                            if fstem.lower() != stem2.lower():
                                continue
                            if (suffix == "" and fatt is None) or (suffix == "_attack" and fatt == "_attack"):
                                try:
                                    cands2.append((int(fnum), f))
                                except:
                                    pass
                        if cands2:
                            cands2.sort(key=lambda x: x[0])
                            return cands2[0][1]
            # Shiny 等 ur 后缀：Dragonknightur01 -> Dragonknight01, Woodwolfur -> Woodwolf
            if low_base.endswith("ur01") or low_base.endswith("ur02") or low_base.endswith("ur03") or low_base.endswith("ur"):
                # 去掉末尾 ur 再试
                stripped_ur = _re.sub(r"(?i)ur(?=\d+$)", "", base)
                # Woodwolfur01 的 members 含 Mimicgirlchest02，兜底也要试
                for cand_base in [stripped_ur, _re.sub(r"(?i)ur$", "", base)]:
                    p2 = clips_dir / f"{cand_base}{suffix}.json"
                    if p2.exists():
                        return p2
                    lower_target = f"{cand_base}{suffix}.json".lower()
                    for f in clips_dir.glob("*.json"):
                        if f.name.lower() == lower_target:
                            return f
                    # 极少数 Shiny 的基础在另一个族（如 Mimicgirlchest02），已由进化链覆盖不到，这里再试同数字
                    # 尝试同数字最小形态
                    sm = _re.match(r"^(.*?)(\d+)$", cand_base)
                    if sm:
                        stem2 = sm.group(1)
                        cands2 = []
                        for f in clips_dir.glob("*.json"):
                            fm = _re.match(r"^(.*?)(\d+)(_attack)?\.json$", f.name)
                            if not fm:
                                continue
                            fstem, fnum, fatt = fm.groups()
                            if fstem.lower() != stem2.lower():
                                continue
                            if (suffix == "" and fatt is None) or (suffix == "_attack" and fatt == "_attack"):
                                try:
                                    cands2.append((int(fnum), f))
                                except:
                                    pass
                        if cands2:
                            cands2.sort(key=lambda x: x[0])
                            return cands2[0][1]
            return None
        for kind, suffix in (("idle", ""), ("attack", "_attack")):
            cp = _find_clip(art, suffix)
            if cp is not None:
                clip[kind] = json.loads(cp.read_text())
                entry[kind] = art
                if kind == "idle":
                    n_idle += 1
                else:
                    n_attack += 1
            else:
                entry.pop(kind, None)
        if clip:
            shards[b]["clips"][art] = clip
        entry["shard"] = b

    # Same-slot forms (e.g. Dreadmoth green/purple/red/yellow) share a dex slot
    # but can have their own rig/atlas/sheet, and differ in element and stats.
    # Pack each form's art so the detail page can switch the portrait when its
    # form tab changes. Forms without downloaded art keep the canonical art.
    n_member_art = 0
    for data in shards.values():
        for detail in data["pedia"].values():
            for member in detail.get("memberEntries", {}).values():
                art = member.get("artId")
                if not art:
                    continue
                b = _bucket(art)
                member["shard"] = b
                rig_path = rigs_dir / f"{art}.json"
                rig = json.loads(rig_path.read_text()) if rig_path.exists() else {}
                src_sheet = EXTRACTED / rig["sheet"] if rig.get("sheet") else None
                src_atlas = EXTRACTED / rig["atlas"] if rig.get("atlas") else None
                if not (src_sheet and src_atlas and src_sheet.exists() and src_atlas.exists()):
                    member.pop("artId", None)
                    for k in ("rig", "atlas", "sheet", "idle", "attack"):
                        member.pop(k, None)
                    continue
                if art not in shards[b]["atlas"]:
                    if art not in copied_sheets:
                        shutil.copy2(src_sheet, assets / "sheets" / f"{art}.png")
                        copied_sheets.add(art)
                    shards[b]["rigs"][art] = rig
                    shards[b]["atlas"][art] = json.loads(src_atlas.read_text())
                    clip: dict = {}
                    for kind, suffix in (("idle", ""), ("attack", "_attack")):
                        cp = clips_dir / f"{art}{suffix}.json"
                        if cp.exists():
                            clip[kind] = json.loads(cp.read_text())
                    if clip:
                        shards[b]["clips"][art] = clip
                    n_member_art += 1
                member["rig"] = art
                member["atlas"] = art
                member["sheet"] = f"sheets/{art}.png"
                member["ppp"] = rig.get("ppp", 1.0)
                member["parts"] = sum(1 for n in rig.get("nodes", []) if n.get("frame"))
                if (clips_dir / f"{art}.json").exists():
                    member["idle"] = art
                if (clips_dir / f"{art}_attack.json").exists():
                    member["attack"] = art

    for b, data in shards.items():
        (assets / "data" / f"shard_{b}.json").write_text(
            json.dumps(data, ensure_ascii=False, separators=(",", ":"))
        )

    entries.sort(key=lambda e: e["dex"])
    (site / "catalog.json").write_text(json.dumps(
        {"generated": "neo-monsters-pedia", "entries": entries, "statMax": stat_max, "factions": factions},
        ensure_ascii=False, separators=(",", ":")))

    (site / "robots.txt").write_text("User-agent: *\nAllow: /\n")

    # deploy runtime icons: public/assets/* -> build/site/assets/* (Cloudflare Pages serves build/site)
    # portraits webp 未使用不部署（6858 个，省 Pages 文件数）；kanban webp 需要保留
    for src_root in (Path("public/assets"), Path("src/jsMain/resources/assets")):
        if not src_root.exists():
            continue
        for src in src_root.rglob("*"):
            if src.is_dir():
                continue
            if src.name == ".gitkeep":
                continue
            # webp 未使用：跳过 portraits；但 kanban 立绘必须保留
            if "portraits" in src.parts:
                continue
            if src.suffix == ".webp" and "kanban" not in src.parts:
                continue
            rel = src.relative_to(src_root)
            # avoid overwriting game sheets/critical assets already in build/site (defer to src resources)
            dst = site / "assets" / rel
            if dst.exists() and src_root.as_posix().startswith("public"):
                # public is fallback; prefer src resources if conflict
                continue
            dst.parent.mkdir(parents=True, exist_ok=True)
            if not dst.exists():
                shutil.copy2(src, dst)
            else:
                # prefer newer
                if src.stat().st_mtime > dst.stat().st_mtime:
                    shutil.copy2(src, dst)

    print(f"site            : {site}")
    print(f"pedia entries   : {len(entries)}")
    print(f"  with art      : {with_art}")
    print(f"  art missing   : {no_art}  (never downloaded by the game client)")
    print(f"  idle clips    : {n_idle}")
    print(f"  attack clips  : {n_attack}")
    print(f"  sheets copied : {len(copied_sheets)}")
    print(f"  form art      : {n_member_art}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
