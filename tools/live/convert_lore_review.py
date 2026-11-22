#!/usr/bin/env python3
"""Convert the fetched MonsterLoreList / MonsterReviewList plists into
tools/data/pedia/monster_lore.json and monster_analysis.json.

Lore:    arguments.monsterLoreList  {stageId: {default|Japanese|...: text}}  (87 monsters)
Review:  arguments.monsterReviewList {stageId: {default|...: text}}          (591 monsters)

Sourcing policy:
  - monster_lore.json is rebuilt PURELY from the server plist — no hand-written
    entries, no preservation of previous content. Official data is the only source.
  - monster_analysis.json is rebuilt PURELY from the server plist, same as lore.
    Monsters the server has no review for get no entry at all — the website
    hides the analysis section when the text is absent. Nothing is fabricated.
"""
from __future__ import annotations

import json
import re
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))

TEXT_ASSETS = ROOT / "extracted/game_data"
LANGS = {"zh": "Localizable_ChineseSimplified.bytes", "en": "Localizable_English.txt"}

MACRO_RE = re.compile(r"\{([A-Za-z0-9_]+)\}")
STRINGS_RE = re.compile(r"""^["']([^"'\n]+)["']\s*=\s*"(.*)"\s*;\s*$""", re.M)


def parse_val(node: ET.Element):
    tag = node.tag
    if tag == "string":
        return node.text if node.text is not None else ""
    if tag in ("integer", "real"):
        return node.text
    if tag == "true":
        return True
    if tag == "false":
        return False
    if tag == "dict":
        it = list(node)
        return {it[i].text: parse_val(it[i + 1]) for i in range(0, len(it), 2)}
    if tag == "array":
        return [parse_val(c) for c in node]
    return None


def load_plist_response(path: Path) -> dict:
    raw = path.read_text(encoding="utf-8")
    body = raw.split("|", 1)[1].replace("\r", "")
    root = ET.fromstring(body)
    top = root.find("dict")
    it = list(top)
    return {it[i].text: parse_val(it[i + 1]) for i in range(0, len(it), 2)}


def load_strings(name: str) -> dict[str, str]:
    path = TEXT_ASSETS / name
    if not path.exists():
        return {}
    raw = path.read_bytes().decode("utf-8", "replace")
    raw = re.sub(r"/\*.*?\*/", "", raw, flags=re.S)
    return dict(STRINGS_RE.findall(raw))


def make_expander(strings: dict[str, str]):
    def expand_once(text: str) -> str:
        def rep(m: re.Match) -> str:
            val = strings.get(f"Renderable{m.group(1)}NameKey")
            return val if val is not None else m.group(1)

        return MACRO_RE.sub(rep, text) if text else text

    def expand(text: str, depth: int = 0) -> str:
        if not text or depth > 5 or "{" not in text:
            return text or ""
        nxt = expand_once(text)
        return expand(nxt, depth + 1) if nxt != text else nxt

    return expand


def convert(table: dict, expand_fn) -> dict:
    out: dict[str, dict[str, str]] = {}
    for mid, langs in table.items():
        entry = {}
        for lang, text in langs.items():
            if lang == "default":
                lang = "en"
            elif lang == "ChineseSimplified":
                lang = "zh"
            if not isinstance(text, str) or not text.strip():
                continue
            entry[lang] = expand_fn(text).strip()
        if entry:
            out[mid] = entry
    return out


def main() -> int:
    strings = {}
    for lang, fname in LANGS.items():
        strings.update(load_strings(fname))
    print(f"strings loaded: {len(strings)} keys")

    expand = make_expander(strings)

    lore_resp = ROOT / "tools/data/pedia/MonsterLoreList.response.txt"
    rev_resp = ROOT / "tools/data/pedia/MonsterReviewList.response.txt"

    lore_out_path = ROOT / "tools/data/pedia/monster_lore.json"

    if lore_resp.exists():
        mll = load_plist_response(lore_resp)["arguments"]["monsterLoreList"]
        lore = convert(mll, expand)
        # Overwrite unconditionally: lore is 100% official server data.
        lore_out_path.write_text(json.dumps(lore, ensure_ascii=False, indent=1), encoding="utf-8")
        print(f"monster_lore.json: {len(lore)} entries (server-official only)")
    else:
        print("no MonsterLoreList.response.txt — lore untouched")

    if rev_resp.exists():
        mrd = load_plist_response(rev_resp)["arguments"]["monsterReviewList"]
        server = convert(mrd, expand)

        # Overwrite unconditionally: analysis is 100% official server data,
        # same as lore. Monsters without a server review get no entry, and
        # the website hides the analysis section when the text is absent.
        ana_out = ROOT / "tools/data/pedia/monster_analysis.json"
        ana_out.write_text(json.dumps(server, ensure_ascii=False, indent=1), encoding="utf-8")
        print(f"monster_analysis.json: {len(server)} entries (server-official only)")
    else:
        print("no MonsterReviewList.response.txt — analysis untouched")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
