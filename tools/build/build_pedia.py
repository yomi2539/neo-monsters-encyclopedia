#!/usr/bin/env python3
"""Build the monster pedia dataset from the game's own data tables.

Sources (all under extracted/game_data/, Apple-plist XML unless noted):
  Monsters.xml    per-stage stats: dex index, element, type/tribe, cost, stars,
                  evolution chain, hideInPedia
  Jobs.xml        monster -> job -> jobAbilities (the skill list), with an
                  inheritance chain that must be merged parent-first
  Abilities.xml   ability definitions (kept for the class/slot metadata)
  Localizable_<Lang>.{txt,bytes}   iOS .strings tables, 16k+ keys per language

Key facts this encodes, all verified against the shipped data:
  * A monster's display name is 'Renderable<Stage>NameKey'.
  * Description macros '{Token}' resolve to 'Renderable<Token>NameKey' and are
    RECURSIVE ({MediumTo1} -> "... {MediumDamage} ..." -> "medium damage").
  * `index` is the DEX NUMBER and is shared by every stage that occupies the
    same pedia slot. Exactly one entry per index has hideInPedia unset - that is
    the canonical one the game shows. So e.g. Cannonbeast03 (hidden) and
    Cannonbeast04 (canonical) are ONE pedia entry, not two stages.
  * When the canonical entry's sprite sheet was never downloaded, a hidden
    sibling sharing its dex index usually has art; we render that instead.

Output:
  <site>/catalog.json              list-page manifest, one entry per pedia slot
  <assets>/data/pedia/<id>.json    detail payload (stats + skills + evolution)
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import xml.etree.ElementTree as ET
from collections import defaultdict
from pathlib import Path

TEXT_ASSETS = Path("extracted/game_data")

LANGS = {
    "zh": "Localizable_ChineseSimplified.bytes",
    "en": "Localizable_English.txt",
}

# ------------------------------------------------------------------ stat formula
# Reverse-engineered from libil2cpp.so 3.2.2 (Ghidra, Monster$$CalculateStatMaxFromFormula
# @0x128590C + Monster.cctor). Values below are the binary's own bytes:
#   * modifier table float[8,3] read from global-metadata.dat
#     fieldAndParameterDefaultValueData via <PrivateImplementationDetails>
#     field 8F500F7B...4385BB (Monster static float[,] indexed [statType][stat])
#   * caps {7200,1440,1440} = MaxValueForStat table at .so RVA 0x6a1090
#   * per-stat starting-training multipliers {1.42,1,1,1} at .so RVA 0x6a0dd0
#   * speed factors + 1.3 growth base from the disassembly of the formula itself
# The game displays Attack/Defense at 5x internal value
# (GameTypes$$LivingStatGetDisplayMultiplier); HP/Speed are shown as-is.
STAT_ROWS = ("HP", "Attack", "Defense")  # MonsterStat MaxHP/Attack/Defense order
# Tuples below are in STAT_ROWS order (HP, Attack, Defense); the binary stores
# each group as [Attack, Defense, MaxHP].
STAT_TYPE_MODS = {
    "Balanced":       (0.0, 0.0, 0.0),
    "MaxAttack":      (0.0, 0.8, -1.2),
    "Attack":         (0.0, 0.4, -0.6),
    "MaxDefense":     (0.0, -0.8, 0.9),
    "Defense":        (0.0, -0.4, 0.45),
    "Suck":           (0.0, -2.0, -2.0),
    "MaxAttackPlus":  (-0.2, 1.2, -1.8),
    "MaxDefensePlus": (0.0, -1.45, 1.2),
}
STAT_CAPS = {"HP": 7200.0, "Attack": 1440.0, "Defense": 1440.0}
STAT_DISPLAY_MULT = {"HP": 1.0, "Attack": 5.0, "Defense": 5.0}
START_PCT_MULT = {"HP": 1.42, "Attack": 1.0, "Defense": 1.0}


def _speed_factor(row: str, speed: float) -> float:
    if row == "HP":
        return 3.8 + 1.2 * (1200.0 - speed) / 1200.0
    if row == "Attack":
        return 1.01 - (1200.0 - speed) / 60000.0
    return 0.99 + (1200.0 - speed) / 60000.0


def _formula_maxes(rec: dict) -> dict[str, int]:
    """Trained-max stats of one stage: min(cap, 100*1.3^(stars+mod)*sf), truncated."""
    stars = rec.get("stars") or 0.0
    mods = STAT_TYPE_MODS.get(rec.get("statType") or "", STAT_TYPE_MODS["Balanced"])
    root = rec.get("rootStats") or {}
    try:
        speed = float(root.get("Speed") or 0.0)
    except (TypeError, ValueError):
        return {}
    out: dict[str, int] = {}
    for i, row in enumerate(STAT_ROWS):
        out[row] = int(min(STAT_CAPS[row],
                           100.0 * 1.3 ** (stars + mods[i]) * _speed_factor(row, speed)))
    return out


def _evolve_terminal(stages: dict[str, dict], start: str) -> str | None:
    seen = set()
    cur = start
    while cur and cur in stages and cur not in seen:
        seen.add(cur)
        nxt = (stages[cur].get("evolveData") or {}).get("newType")
        cur = nxt if isinstance(nxt, str) else None
    return cur


def derived_stats(rec: dict, stages: dict[str, dict], name: str) -> dict[str, int]:
    """Game-displayed trained-max stats (Monster$$MaxValueForStatForMyEvolve):
    blend this stage's formula max with the evolve-chain terminal's using the
    stage's effective starting-training percent; then apply display multiplier."""
    try:
        stp = float(rec.get("startingTrainingPercent") or 0.0)
    except (TypeError, ValueError):
        stp = 0.0
    own = _formula_maxes(rec)
    terminal = _evolve_terminal(stages, name)
    final = _formula_maxes(stages[terminal]) if terminal else own
    if not own or not final:
        return {}
    out: dict[str, int] = {}
    for row in STAT_ROWS:
        eff = min(1.0, stp * START_PCT_MULT[row])
        blended = round(eff * own[row] + (1.0 - eff) * final[row])
        out[row] = int(blended * STAT_DISPLAY_MULT[row])
    return out


# ---------------------------------------------------------------- plist loading

_plist_cache: dict[str, object] = {}


def _inject_files(txt: str) -> str:
    """The tables use a custom <file>Name</file> include directive."""
    def rep(m: re.Match) -> str:
        name = m.group(1).split("/")[-1]
        p = TEXT_ASSETS / f"{name}.xml"
        if p.exists():
            return p.read_text(encoding="utf-8", errors="replace")
        return "<array/>"
    return re.sub(r"<file>([^<]*)</file>", rep, txt)


def _conv(e: ET.Element):
    t = e.tag
    if t == "dict":
        out: dict = {}
        kids = list(e)
        i = 0
        while i < len(kids):
            if kids[i].tag == "key":
                k = kids[i].text or ""
                if i + 1 < len(kids) and kids[i + 1].tag != "key":
                    out[k] = _conv(kids[i + 1])
                    i += 2
                else:
                    out[k] = None          # <key/> with no value is legal here
                    i += 1
            else:
                i += 1
        return out
    if t == "array":
        return [_conv(c) for c in e]
    if t == "string":
        return e.text or ""
    if t == "integer":
        return int((e.text or "0").strip())
    if t == "real":
        return float((e.text or "0").strip())
    if t == "true":
        return True
    if t == "false":
        return False
    return e.text


def load_plist(name: str):
    if name in _plist_cache:
        return _plist_cache[name]
    txt = (TEXT_ASSETS / f"{name}.xml").read_text(encoding="utf-8", errors="replace")
    txt = re.sub(r"<!--.*?-->", "", txt, flags=re.S)
    txt = _inject_files(txt)
    txt = re.sub(r"<!DOCTYPE[^>]*>", "", txt)
    root = ET.fromstring(txt)
    val = _conv(root[0] if root.tag == "plist" else root)
    _plist_cache[name] = val
    return val


# ------------------------------------------------------------------ localization

STRINGS_RE = re.compile(r"""^["']([^"'\n]+)["']\s*=\s*"(.*)"\s*;\s*$""", re.M)


def load_strings(filename: str) -> dict[str, str]:
    raw = (TEXT_ASSETS / filename).read_bytes().decode("utf-8", "replace")
    raw = re.sub(r"/\*.*?\*/", "", raw, flags=re.S)
    return dict(STRINGS_RE.findall(raw))


MACRO_RE = re.compile(r"\{([A-Za-z0-9_]+)\}")


def expand(text: str, strings: dict[str, str], depth: int = 0) -> str:
    """Recursively substitute {Token} -> Renderable<Token>NameKey."""
    if not text or depth > 6 or "{" not in text:
        return text or ""

    def rep(m: re.Match) -> str:
        val = strings.get(f"Renderable{m.group(1)}NameKey")
        return expand(val, strings, depth + 1) if val is not None else m.group(0)

    return MACRO_RE.sub(rep, text)


# ------------------------------------------------------------------------ skills

def build_job_index(jobs: dict) -> dict[str, str]:
    """monster stage name -> its job path (e.g. 'Archetype.LegendCannon.0')."""
    out: dict[str, str] = {}
    for group, entries in jobs.items():
        if group in ("RootJob", "Archetype") or not isinstance(entries, dict):
            continue
        for name, node in entries.items():
            if isinstance(node, dict) and "parent" in node:
                out[name] = node["parent"]
    return out


def resolve_path(path: str, tree: dict):
    cur = tree
    for part in path.split("."):
        if isinstance(cur, dict) and part in cur:
            cur = cur[part]
        else:
            return None
    return cur


def job_abilities(path: str, jobs: dict, depth: int = 0) -> dict:
    """Merge jobAbilities down the parent chain. A '-slot' key removes a slot."""
    node = resolve_path(path, jobs)
    if node is None or depth > 12:
        return {}
    merged: dict = {}
    parent = node.get("parent")
    if parent and parent != "RootJob":
        merged = job_abilities(parent, jobs, depth + 1)
    for slot, val in (node.get("jobAbilities") or {}).items():
        if slot.startswith("-"):
            merged.pop(slot[1:], None)
            continue
        if slot.startswith("!"):
            target = slot[1:]
            if target in merged and isinstance(merged[target], dict) and isinstance(val, dict):
                base = dict(merged[target])
                for k, v in val.items():
                    if k == "arguments" and isinstance(v, dict) and isinstance(base.get(k), dict):
                        merged_args = dict(base[k])
                        for ak, av in v.items():
                            if ak.startswith("!"):
                                merged_args.pop(ak[1:], None)
                                merged_args[ak[1:]] = av
                            else:
                                merged_args[ak] = av
                        base[k] = merged_args
                    elif k.startswith("!"):
                        base.pop(k[1:], None)
                        base[k[1:]] = v
                    else:
                        base[k] = v
                merged[target] = base
            else:
                merged[target] = val
            continue
        else:
            if slot in merged and isinstance(merged[slot], dict) and isinstance(val, dict):
                # Deep merge: child overrides parent's fields, but inherits missing ones.
                # This is needed for activationLength-only overrides (e.g. Monkeygirl line)
                base = dict(merged[slot])
                # Merge top-level keys (type etc) – child wins if present
                for k, v in val.items():
                    if k == "arguments" and isinstance(v, dict) and isinstance(base.get(k), dict):
                        # Merge arguments dict (e.g. activationLength override keeps instanceName)
                        merged_args = dict(base[k])
                        # Handle '!' prefixed removals inside arguments
                        for ak, av in v.items():
                            if ak.startswith("!"):
                                merged_args.pop(ak[1:], None)
                                # '!key' without value means override with new key?
                                # Actual pattern: '!relatedMonstersList' means replace
                                new_key = ak[1:]
                                merged_args[new_key] = av
                            else:
                                merged_args[ak] = av
                        base[k] = merged_args
                    elif k.startswith("!"):
                        base.pop(k[1:], None)
                        base[k[1:]] = v
                    else:
                        base[k] = v
                merged[slot] = base
            else:
                merged[slot] = val
    return merged


SLOT_ORDER_RE = re.compile(r"^usable(\d+)$")
AI_VARIANT_RE = re.compile(r"^!usable([1-4])$")
SECRET_SLOT_RE = re.compile(r"^!usable5$")

# TU (activation length) resolution, reverse-engineered from the shipped binary
# (libil2cpp.so, UsableAbility.SetupWithNameDictionaryArguments):
#   * the XML value may be an int  -> used as-is
#   * or a "{N}" macro             -> category lookup, table at 0x6a1b4c:
#     {1}=50 {2}=70 {3}=100 {4}=130 {5}=160 {6}=200 {7}=250
#   * or absent                    -> COMMON_ABILITY_ACTIVATION_LENGTH = 100
CATEGORY_TU = {1: 50, 2: 70, 3: 100, 4: 130, 5: 160, 6: 200, 7: 250}
DEFAULT_TU = 100

ACTIVATION_RE = re.compile(r"^\{(\d+)\}$")


def activation_length_of(value) -> int | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, float) and value.is_integer():
        return int(value)
    if isinstance(value, str):
        m = ACTIVATION_RE.match(value.strip())
        if m:
            return CATEGORY_TU.get(int(m.group(1)), DEFAULT_TU)
    return None


def _ability_activation_length(typ: str, abilities: dict) -> int | None:
    """Ability defs inherit `activationLength` down their `parent` chain."""
    node = resolve_path(typ, abilities) if typ else None
    chain: list[dict] = []
    depth = 0
    while isinstance(node, dict) and depth <= 12:
        chain.append(node)
        parent = node.get("parent")
        node = resolve_path(parent, abilities) if parent else None
        depth += 1
    for n in reversed(chain):
        tu = activation_length_of(n.get("activationLength"))
        if tu is not None:
            return tu
    return None


def _parse_use_limit(value) -> int | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value if value > 0 else None
    if isinstance(value, float) and value.is_integer():
        iv = int(value)
        return iv if iv > 0 else None
    if isinstance(value, str):
        s = value.strip()
        if s.isdigit():
            iv = int(s)
            return iv if iv > 0 else None
    return None


def _ability_use_limit(typ: str, abilities: dict) -> int | None:
    """Ability defs inherit `useLimit` down their `parent` chain.
    Handles both `useLimit` and `!useLimit` override keys."""
    node = resolve_path(typ, abilities) if typ else None
    chain: list[dict] = []
    depth = 0
    while isinstance(node, dict) and depth <= 12:
        chain.append(node)
        parent = node.get("parent")
        node = resolve_path(parent, abilities) if parent else None
        depth += 1
    for n in reversed(chain):
        # "!useLimit" is an override marker in Abilities.xml
        raw = n.get("useLimit")
        if raw is None:
            raw = n.get("!useLimit")
        ul = _parse_use_limit(raw)
        if ul is not None:
            return ul
    return None


def skills_for(stage: str, jobs: dict, m2j: dict[str, str],
               strings: dict[str, str], abilities: dict | None = None) -> list[dict]:
    path = m2j.get(stage)
    if not path:
        return []
    merged = job_abilities(path, jobs)
    # Slot 5 is the Secret Skill slot; a child job's !usable5 supersedes the
    # parent's plain usable5 (same position, e.g. JellyfishdragonC04 re-declares
    # the very same ability under both keys).
    if "!usable5" in merged:
        merged.pop("usable5", None)
    out: list[dict] = []
    for slot, val in merged.items():
        if not isinstance(val, dict):
            continue
        if AI_VARIANT_RE.match(slot):
            continue
        typ = val.get("type") or ""
        args = val.get("arguments") or {}
        if args.get("hiddenAbility") is True:
            continue
        inst = args.get("instanceName")
        if not inst:
            # Behaviours granted by slot name alone (empty arguments), e.g.
            # Passive.NekoFieldBuff on Catbride03/04 or
            # Passive.StunCounterSelfPassive on 60+ older stages: the game
            # still shows them, addressed as Renderable<Slot>NameKey.
            # AI/secret override slots ("!...") never resolve this way, and
            # without a name key there is nothing displayable.
            if slot.startswith("!"):
                continue
            if f"Renderable{slot}NameKey" not in strings:
                continue
            inst = slot
        name = strings.get(f"Renderable{inst}NameKey")
        desc = strings.get(f"{inst}InfoDescriptionKey") or strings.get(f"{inst}DescriptionKey")
        help_key = args.get("helpTextKey") or f"{inst}HelpTextKey"
        helptext = strings.get(help_key)
        m = SLOT_ORDER_RE.match(slot)
        secret = bool(SECRET_SLOT_RE.match(slot)) or slot == "usable5"
        passive = typ.startswith("Passive")
        if not m and not secret:
            passive = True
        # TU cost: per-slot override beats the ability definition's own value;
        # passives never have one.
        tu: int | None = None
        tu_text: str | None = None
        if not passive:
            raw = args.get("activationLength")
            tu = activation_length_of(raw)
            if tu is None and abilities:
                tu = _ability_activation_length(typ, abilities)
            if tu is None:
                tu = DEFAULT_TU
            override_key = args.get("tuTextOverrideKey")
            if override_key:
                overridden = strings.get(override_key)
                if overridden:
                    tu_text = expand(overridden, strings) or None
                    # 防御：克隆变体通过 !usable4 覆盖继承了牺牲TU文本（如 Monkeygirlx04/Monkeygirly04 的超强力一击/超痛痛一击）。
                    # 仅当技能本身是牺牲类时才保留 TuTextOverrideForSacSkillsKey 这类文本。
                    if tu_text and any(
                        kw in tu_text
                        for kw in (
                            "自我牺牲",
                            "自我犧牲",
                            "Sacrifice Self",
                            "Sacrifice",
                            "犠牲",
                            "Selbstopferung",
                            "Se sacrifier",
                            "Sacrifica",
                            "Auto Sacrificio",
                        )
                    ):
                        inst_name = args.get("instanceName") or ""
                        # 牺牲技能的 instance 必然含 Sacrifice，且类型多为 Utility.AddMonster
                        is_sac = "Sacrifice" in inst_name or typ in (
                            "Utility.AddMonster",
                            "Utility.Sacrifice",
                        )
                        if not is_sac:
                            # 再以描述兜底，避免误判特殊命名
                            d = desc or ""
                            if "牺牲使用者" not in d and "Sacrifices" not in d:
                                tu_text = None
        use_limit: int | None = None
        raw_ul = args.get("useLimit")
        if raw_ul is None:
            raw_ul = args.get("!useLimit")
        use_limit = _parse_use_limit(raw_ul)
        if use_limit is None and abilities and not passive:
            use_limit = _ability_use_limit(typ, abilities)
        out.append({
            "slot": slot,
            "order": int(m.group(1)) if m else (5 if secret else 0),
            "passive": passive,
            "secret": secret,
            "kind": typ.split(".")[0] if typ else "",
            "type": typ,
            "name": expand(name, strings) if name else inst,
            "desc": expand(desc, strings) if desc else None,
            "help": expand(helptext, strings) if helptext else None,
            "tu": tu,
            "tuText": tu_text,
            "useLimit": use_limit,
        })
    out.sort(key=lambda s: (s["passive"], s["secret"], s["order"], s["slot"]))
    return out


# -------------------------------------------------------------------- monsters

def flatten_monsters(monsters: dict) -> dict[str, dict]:
    """Monsters.xml groups stages under category dicts; flatten to stage->record."""
    out: dict[str, dict] = {}
    for group, entries in monsters.items():
        if not isinstance(entries, dict):
            continue
        for name, node in entries.items():
            if isinstance(node, dict) and "index" in node:
                rec = dict(node)
                rec["_group"] = group
                out[name] = rec
    return out


def load_factions(strings: dict[str, dict[str, str]]) -> tuple[dict[str, str], list[dict]]:
    """Parse Factions.xml into stage->factionId mapping and faction metadata list."""
    try:
        raw = load_plist("Factions")
    except Exception:
        return {}, []
    if not isinstance(raw, list):
        return {}, []
    stage_to_faction: dict[str, str] = {}
    factions: list[dict] = []
    for fac in raw:
        if not isinstance(fac, dict):
            continue
        fid = fac.get("id") or ""
        label_key = fac.get("labelKey") or ""
        inj = fac.get("injectionList")
        members: list[str] = []
        if isinstance(inj, str):
            p = TEXT_ASSETS / f"{inj}.xml"
            if p.exists():
                try:
                    txt = p.read_text(encoding="utf-8", errors="replace")
                    txt = re.sub(r"<!--.*?-->", "", txt, flags=re.S)
                    txt = re.sub(r"<!DOCTYPE[^>]*>", "", txt)
                    root = ET.fromstring(txt)
                    val = _conv(root[0] if root.tag == "plist" else root)
                    if isinstance(val, list):
                        members = [str(x) for x in val if isinstance(x, str)]
                except Exception:
                    members = []
        elif isinstance(inj, list):
            members = [str(x) for x in inj if isinstance(x, str)]
        for m in members:
            if m not in stage_to_faction:
                stage_to_faction[m] = fid
        zh = strings.get("zh", {}).get(label_key) or fid
        en = strings.get("en", {}).get(label_key) or fid
        factions.append({"id": fid, "labelKey": label_key, "name": zh, "nameEn": en})
    factions.sort(key=lambda x: x["id"])
    return stage_to_faction, factions


def _load_lore_analysis_map(path: Path) -> dict[str, dict[str, str]]:
    """Load optional MonsterLoreList / MonsterAnalysisList JSON.
    Expected format: { monsterId: { lang: text, ... } } or { monsterId: text }.
    Search order: explicit path, tools/data/pedia/monster_{lore,analysis}.json, extracted cache.
    Returns empty dict when absent so the pipeline still succeeds (locked UI)."""
    candidates = [path] if path else []
    if not candidates:
        candidates = [
            Path("tools/data/pedia/monster_lore.json"),
            Path("tools/data/pedia/monster_analysis.json"),
            Path("extracted/game_data/MonsterLoreList.json"),
            Path("extracted/game_data/MonsterAnalysisList.json"),
        ]
    for p in candidates:
        if p.exists():
            try:
                raw = json.loads(p.read_text(encoding="utf-8"))
                out: dict[str, dict[str, str]] = {}
                for k, v in raw.items():
                    if isinstance(v, str):
                        out[k] = {"en": v, "zh": v}
                    elif isinstance(v, dict):
                        out[k] = {str(lk): str(lv) for lk, lv in v.items() if isinstance(lv, str)}
                return out
            except Exception:
                return {}
    return {}


def _resolve_lore_analysis_for(canonical: str, members: list[str], table: dict[str, dict[str, str]]) -> dict[str, str]:
    """Lookup canonical first, then any sibling sharing the dex slot (art fallback sibling may own the text)."""
    if canonical in table:
        return table[canonical]
    for m in members:
        if m in table:
            return table[m]
    # also try without trailing digits? keep exact only — server keys are exact stage ids
    return {}


def parse_args() -> argparse.Namespace:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--rigs", default="tools/data/rigs")
    ap.add_argument("--clips", default="tools/data/clips")
    ap.add_argument("--out", default="tools/data/pedia",
                    help="Where per-entry detail JSON is written")
    ap.add_argument("--catalog", default="tools/data/pedia/catalog.json")
    ap.add_argument("--lore", default="",
                    help="Optional MonsterLoreList JSON (monstersLoreData). If omitted, tools/data/pedia/monster_lore.json is tried.")
    ap.add_argument("--analysis", default="",
                    help="Optional MonsterAnalysisList JSON (monstersReviewData / Analysis). If omitted, tools/data/pedia/monster_analysis.json is tried.")
    return ap.parse_args()


def main() -> int:
    args = parse_args()
    if not TEXT_ASSETS.is_dir():
        print(f"error: {TEXT_ASSETS} not found (run from the repo root)", file=sys.stderr)
        return 2

    print("loading string tables ...", flush=True)
    strings = {lang: load_strings(f) for lang, f in LANGS.items()}
    for lang, tbl in strings.items():
        print(f"  {lang}: {len(tbl)} keys")

    print("loading Monsters.xml / Jobs.xml / Abilities.xml ...", flush=True)
    stages = flatten_monsters(load_plist("Monsters"))  # type: ignore[arg-type]
    jobs = load_plist("Jobs")  # type: ignore[assignment]
    abilities = load_plist("Abilities")  # type: ignore[assignment]
    m2j = build_job_index(jobs)  # type: ignore[arg-type]
    print(f"  stages={len(stages)}  job mappings={len(m2j)}")
    stage_to_faction, factions = load_factions(strings)
    print(f"  factions={len(factions)}  faction mappings={len(stage_to_faction)}")

    # Optional remote data: 怪兽故事 (lore) 与 怪兽分析 (analysis) 并列 — 远端 config/MonsterLoreList & MonsterReviewList
    # 怪兽分析 (analysis) 与 怪兽故事 (lore) 并列，本地统一叫 analysis 以避免与 怪兽评论 混淆
    lore_table: dict[str, dict[str, str]] = {}
    analysis_table: dict[str, dict[str, str]] = {}
    if args.lore:
        lore_table = _load_lore_analysis_map(Path(args.lore))
    else:
        for p in [Path("tools/data/pedia/monster_lore.json"), Path("extracted/game_data/MonsterLoreList.json")]:
            if p.exists():
                lore_table = _load_lore_analysis_map(p)
                break
    analysis_arg = getattr(args, "analysis", "")
    if analysis_arg:
        analysis_table = _load_lore_analysis_map(Path(analysis_arg))
    else:
        for p in [Path("tools/data/pedia/monster_analysis.json"),
                  Path("extracted/game_data/MonsterAnalysisList.json")]:
            if p.exists():
                analysis_table = _load_lore_analysis_map(p)
                break
    print(f"  lore entries   : {len(lore_table)}  (MonsterLoreList)")
    print(f"  analysis entries : {len(analysis_table)}  (MonsterReviewList -> 怪兽分析)")

    rigs_dir = Path(args.rigs)
    clips_dir = Path(args.clips)
    have_rig = {p.stem for p in rigs_dir.glob("*.json")}
    rig_art: dict[str, bool] = {}
    for stage in have_rig:
        rig = json.loads((rigs_dir / f"{stage}.json").read_text())
        sheet = rig.get("sheet")
        rig_art[stage] = bool(sheet and (Path("extracted") / sheet).exists())

    # ---- group stages by dex index; the canonical entry is the unhidden one
    by_index: dict[int, list[str]] = defaultdict(list)
    for name, rec in stages.items():
        by_index[rec["index"]].append(name)

    out_dir = Path(args.out)
    (out_dir / "entries").mkdir(parents=True, exist_ok=True)

    catalog: list[dict] = []
    details: list[dict] = []
    stats = defaultdict(int)

    for index, members in sorted(by_index.items()):
        members.sort()
        visible = [m for m in members if not stages[m].get("hideInPedia")]
        canonical = visible[0] if visible else members[0]
        # 过滤占位怪：id 以 Placeholder 开头（dex 15000+ 的测试怪），不在图鉴展示
        if canonical.lower().startswith("placeholder"):
            continue
        # 同 dex 会混入不同族的怪（如 1590 Lionfishur+Sacredbird、1592 Dodour+Sacredbird），
        # 导致 pedia 每形态显示两个完全不同变体。按 family 归一化后仅保留与 canonical 同族的 members
        def _family_key(n: str) -> str:
            m = re.match(r"^(.*?)(\d+)$", n)
            stem = m.group(1).lower() if m else n.lower()
            # 去掉末尾的 x/y/s/b/c/a/ur 等形态后缀，迭代处理
            # x = 克隆形态，y = 换色/另一个同槽形态（如 Monkeygirly01 与 Monkeygirl01 同槽）
            for _ in range(3):
                changed = False
                for suf in ("ur", "x", "y", "s", "b", "c", "a"):
                    if stem.endswith(suf) and len(stem) > len(suf):
                        stem = stem[:-len(suf)]
                        changed = True
                        break
                if changed:
                    continue
                for col in ("red","yellow","green","orange","blue","purple","black","white","pink","gold","silver"):
                    if stem.endswith(col) and len(stem) > len(col):
                        stem = stem[:-len(col)]
                        changed = True
                        break
                if not changed:
                    break
            return stem
        _cfam = _family_key(canonical)
        members = [m for m in members if _family_key(m) == _cfam]
        # 重新计算 visible
        visible = [m for m in members if not stages[m].get("hideInPedia")]
        if visible:
            canonical = visible[0]
        rec = stages[canonical]

        # art: prefer the canonical stage, else any sibling sharing this dex slot
        art_stage = canonical if rig_art.get(canonical) else next(
            (m for m in members if rig_art.get(m)), None)
        if art_stage == canonical:
            stats["art_canonical"] += 1
        elif art_stage:
            stats["art_fallback"] += 1
        else:
            stats["art_missing"] += 1

        names = {lang: tbl.get(f"Renderable{canonical}NameKey") for lang, tbl in strings.items()}
        faction = stage_to_faction.get(canonical) or next((stage_to_faction.get(m) for m in members if stage_to_faction.get(m)), None)
        is_style = any(stages.get(m, {}).get("StyleCubeForm") for m in members)
        entry = {
            "id": canonical,
            "dex": index,
            "name": names.get("zh") or names.get("en") or canonical,
            "nameEn": names.get("en") or canonical,
            "element": rec.get("element"),
            "tribe": rec.get("type"),
            "cost": rec.get("cost"),
            "stars": round(rec.get("stars") or 0.0, 2),
            "group": rec.get("_group"),
            "faction": faction,
            "artId": art_stage,
            "members": members,
            "style": is_style,
        }
        if art_stage:
            entry["rig"] = f"data/rigs/{art_stage}.json"
            entry["atlas"] = f"data/atlas/{art_stage}.json"
            entry["sheet"] = f"sheets/{art_stage}.png"
            if (clips_dir / f"{art_stage}.json").exists():
                entry["idle"] = f"data/clips/{art_stage}.json"
            if (clips_dir / f"{art_stage}_attack.json").exists():
                entry["attack"] = f"data/clips/{art_stage}_attack.json"
        catalog.append(entry)

        detail = dict(entry)
        detail["names"] = names
        # Normalise stat keys so the UI has a stable set (HP/Attack/Defense/Speed);
        # the game stores HP under "MaxHP". Speed stays the raw XML value; HP/
        # Attack/Defense are the game-displayed trained-max from the reverse-
        # engineered formula above.
        raw_stats = rec.get("rootStats") or {}
        norm_stats = {
            ("HP" if k in ("MaxHP", "HP", "Hp") else k): v
            for k, v in raw_stats.items()
            if k not in ("MaxHP", "Hp")
        }
        norm_stats.update(derived_stats(rec, stages, canonical))
        detail["rootStats"] = norm_stats
        details.append(detail)
        detail["statType"] = rec.get("statType")
        detail["evolveTo"] = (rec.get("evolveData") or {}).get("newType")
        detail["devolveTo"] = rec.get("devolveTo")
        detail["skills"] = {
            lang: skills_for(canonical, jobs, m2j, tbl, abilities)  # type: ignore[arg-type]
            for lang, tbl in strings.items()
        }
        if len(members) > 1:
            # 过滤过渡变体：同一dex内、同一前缀、数字+1存在且当前为 hideInPedia 的中间形态
            # 替代原硬编码 03->04，修复 Earthraptor05/06 等 05->06、02->03 漏网
            member_set = set(members)
            filtered_members = []
            for m in members:
                mo = re.match(r"^(.*?)(\d+)$", m)
                if mo:
                    prefix, num_str = mo.groups()
                    nxt = f"{prefix}{int(num_str) + 1:0{len(num_str)}d}"
                    if nxt in member_set and stages.get(m, {}).get("hideInPedia"):
                        continue
                filtered_members.append(m)
            if len(filtered_members) > 1:
                detail["memberSkills"] = {
                    m: {lang: skills_for(m, jobs, m2j, tbl, abilities)  # type: ignore[arg-type]
                        for lang, tbl in strings.items()}
                    for m in filtered_members
                }
                # Per-form metadata for the detail page tabs. Same-slot forms
                # can change element/stat type/stats (e.g. Dreadmoth colours)
                # and may have their own art. If a form has no downloaded art,
                # fall back to the pedia slot's canonical art.
                member_entries: dict[str, dict] = {}
                for m in filtered_members:
                    rec_m = stages.get(m) or {}
                    raw_m = rec_m.get("rootStats") or {}
                    norm_m = {
                        ("HP" if k in ("MaxHP", "HP", "Hp") else k): v
                        for k, v in raw_m.items()
                        if k not in ("MaxHP", "Hp")
                    }
                    norm_m.update(derived_stats(rec_m, stages, m))
                    names_m = {lang: tbl.get(f"Renderable{m}NameKey") for lang, tbl in strings.items()}
                    art_m = m if rig_art.get(m) else art_stage
                    member = {
                        "id": m,
                        "name": names_m.get("zh") or names.get("zh") or names_m.get("en") or m,
                        "nameEn": names_m.get("en") or names.get("en") or m,
                        "element": rec_m.get("element") or rec.get("element"),
                        "tribe": rec_m.get("type") or rec.get("type"),
                        "cost": rec_m.get("cost", rec.get("cost")),
                        "stars": round(rec_m.get("stars") or rec.get("stars") or 0.0, 2),
                        "statType": rec_m.get("statType") or rec.get("statType"),
                        "rootStats": norm_m or norm_stats,
                        "artId": art_m,
                        "style": bool(rec_m.get("StyleCubeForm")),
                    }
                    if art_m:
                        member["sheet"] = f"sheets/{art_m}.png"
                        member["rig"] = f"data/rigs/{art_m}.json"
                        member["atlas"] = f"data/atlas/{art_m}.json"
                    member_entries[m] = member
                detail["memberEntries"] = member_entries
        detail["lore"] = _resolve_lore_analysis_for(canonical, members, lore_table)
        detail["analysis"] = _resolve_lore_analysis_for(canonical, members, analysis_table)
        (out_dir / "entries" / f"{canonical}.json").write_text(
            json.dumps(detail, ensure_ascii=False, separators=(",", ":")))

    # Secret-skill variants (e.g. Fishsoldierking03 Water -> king04 Fire after
    # unlocking 元素转换) share the same monster and stats but occupy the next
    # dex index. The game treats them as another pedia record, but they are not
    # evolution stages: surface them as extra skill forms of the base entry and
    # mark the variant so the UI keeps it out of the evolution chain.
    details_by_id = {d["id"]: d for d in details}
    stem_groups: dict[str, list[dict]] = {}
    for e in catalog:
        m = re.match(r"^(.*?)(\d+)$", e["id"])
        if m:
            stem_groups.setdefault(m.group(1), []).append(e)

    def _secret_flag(detail: dict) -> bool:
        return any(s.get("secret") for s in (detail.get("skills") or {}).get("zh", []))

    def _member_payload(detail: dict, is_secret: bool) -> dict:
        art = detail.get("artId")
        member = {
            "id": detail["id"],
            "name": detail.get("name") or "",
            "nameEn": detail.get("nameEn") or "",
            "element": detail.get("element"),
            "tribe": detail.get("tribe"),
            "cost": detail.get("cost"),
            "stars": detail.get("stars") or 0.0,
            "statType": detail.get("statType"),
            "rootStats": detail.get("rootStats") or {},
            "artId": art,
            "style": bool(detail.get("style")),
            "secret": is_secret,
        }
        if art:
            member["sheet"] = f"sheets/{art}.png"
            member["rig"] = f"data/rigs/{art}.json"
            member["atlas"] = f"data/atlas/{art}.json"
        return member

    secret_forms = 0
    for group in stem_groups.values():
        group.sort(key=lambda e: int(re.search(r"(\d+)$", e["id"]).group(1)))
        for base, variant in zip(group, group[1:]):
            db = details_by_id.get(base["id"])
            dv = details_by_id.get(variant["id"])
            if not db or not dv or variant.get("variantOf") or db.get("variantOf"):
                continue
            if (base.get("name"), base.get("nameEn"), base.get("tribe"),
                    base.get("cost"), base.get("stars")) != (
                    variant.get("name"), variant.get("nameEn"), variant.get("tribe"),
                    variant.get("cost"), variant.get("stars")):
                continue
            if base.get("element") == variant.get("element"):
                continue
            if db.get("statType") != dv.get("statType"):
                continue
            if (db.get("rootStats") or {}) != (dv.get("rootStats") or {}):
                continue
            if _secret_flag(db) or not _secret_flag(dv):
                continue
            # The variant must be the base skill list plus the secret skill.
            base_skills = {(s.get("slot"), s.get("type"))
                           for s in (db.get("skills") or {}).get("zh", [])}
            variant_skills = {(s.get("slot"), s.get("type"))
                              for s in (dv.get("skills") or {}).get("zh", [])}
            if not base_skills < variant_skills:
                continue
            secret_forms += 1
            variant["variantOf"] = base["id"]
            dv["variantOf"] = base["id"]
            for target in (db, dv):
                member_skills = target.setdefault("memberSkills", {})
                member_entries = target.setdefault("memberEntries", {})
                for detail, is_secret in ((db, False), (dv, True)):
                    member_skills[detail["id"]] = detail.get("skills") or {}
                    member_entries.setdefault(
                        detail["id"], _member_payload(detail, is_secret))
                (out_dir / "entries" / f"{target['id']}.json").write_text(
                    json.dumps(target, ensure_ascii=False, separators=(",", ":")))

    # Catalog-wide maximum per base stat, so the detail page can scale bars.
    stat_max: dict[str, float] = {}
    for d in details:
        for k, v in (d.get("rootStats") or {}).items():
            try:
                fv = float(v)
            except (TypeError, ValueError):
                continue
            if fv > stat_max.get(k, 0.0):
                stat_max[k] = fv

    Path(args.catalog).parent.mkdir(parents=True, exist_ok=True)
    Path(args.catalog).write_text(json.dumps(
        {"generated": "neo-monsters-pedia", "entries": catalog, "statMax": stat_max, "factions": factions},
        ensure_ascii=False, separators=(",", ":")))

    print(f"\npedia entries        : {len(catalog)}")
    print(f"  art on canonical   : {stats['art_canonical']}")
    print(f"  art via sibling    : {stats['art_fallback']}")
    print(f"  no art at all      : {stats['art_missing']}")
    print(f"  secret forms       : {secret_forms}")
    print(f"catalog -> {args.catalog}")
    print(f"details -> {out_dir / 'entries'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
