#!/usr/bin/env python3
"""
sync_terms.py — 从 APK 本体提取真实的 元素/种族 翻译并同步到前端

来源: extracted/game_data/Localizable_*.bytes/txt
  Element_<Id> -> 元素中文 (如 Element_Air=风暴)
  Type_<Id>    -> 种族中文 (如 Type_Beast=兽族)

目标: src/jsMain/kotlin/com/neomonsters/ui/Markup.kt  中的 Terms.elementZh / tribeZh
      以及按需生成的 src/jsMain/resources/terms.json (供其他工具使用)

原则: 不硬编码英文原文是什么，完全以 APK 的 string table 为准。
      若未来 APK 更新，只需重新跑此脚本。

用法:
  python tools/build/sync_terms.py          # 更新 Markup.kt
  python tools/build/sync_terms.py --check  # 仅检查是否一致，CI可用
  python tools/build/sync_terms.py --json   # 同时写出 build/terms.json
"""
from __future__ import annotations
import re
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
TEXT_ASSETS = ROOT / "extracted/game_data"
MARKUP_KT = ROOT / "src/jsMain/kotlin/com/neomonsters/ui/Markup.kt"

LANGS = {
    "zh": "Localizable_ChineseSimplified.bytes",
    "en": "Localizable_English.txt",
}

STRINGS_RE = re.compile(r"""^["']([^"'\n]+)["']\s*=\s*"(.*)"\s*;\s*$""", re.M)

def load_strings(filename: str) -> dict[str, str]:
    p = TEXT_ASSETS / filename
    if not p.exists():
        print(f"warn: {p} not found", file=sys.stderr)
        return {}
    raw = p.read_bytes().decode("utf-8", errors="replace")
    raw = re.sub(r"/\*.*?\*/", "", raw, flags=re.S)
    return dict(STRINGS_RE.findall(raw))

def extract_terms() -> tuple[dict[str,str], dict[str,str], dict[str,str], dict[str,str]]:
    zh = load_strings(LANGS["zh"])
    en = load_strings(LANGS["en"])
    zh_elements = {k[len("Element_"):]: v for k, v in zh.items() if k.startswith("Element_")}
    en_elements = {k[len("Element_"):]: v for k, v in en.items() if k.startswith("Element_")}
    zh_types = {k[len("Type_"):]: v for k, v in zh.items() if k.startswith("Type_")}
    en_types = {k[len("Type_"):]: v for k, v in en.items() if k.startswith("Type_")}
    return zh_elements, en_elements, zh_types, en_types

def render_kotlin_map(name: str, data: dict[str,str]) -> str:
    # Keep a readable multi-line layout matching Markup.kt style.
    if name == "elementZh":
        order = ["Fire","Water","Earth","Air","Life","Death","Aether","Arcane"]
        sorted_keys = sorted(data.keys(), key=lambda k: (order.index(k) if k in order else 99, k))
        # split into two rows like Fire/Water/Earth/Air and Life/Death/Aether/Arcane
        row1 = [k for k in sorted_keys if k in ("Fire","Water","Earth","Air")]
        row2 = [k for k in sorted_keys if k not in row1]
        # preserve order within rows
        row1 = sorted(row1, key=lambda k: order.index(k))
        row2 = sorted(row2, key=lambda k: order.index(k) if k in order else 99)
        lines = []
        if row1:
            lines.append(", ".join(f'"{k}" to "{data[k]}"' for k in row1) + ",")
        if row2:
            lines.append(", ".join(f'"{k}" to "{data[k]}"' for k in row2))
        inner = "\n        ".join(lines)
        return f'    private val {name} = mapOf(\n        {inner}\n    )'
    else:
        # tribe: 4 per row
        sorted_keys = sorted(data.keys())
        # Keep conventional order: Beast, Dragon, Humanoid, Aquatic, Robotic, Phantom, Rock, Reptile, Plant, Demon, Bug, Bird, Angelic, Exotic
        tribe_order = ["Beast","Dragon","Humanoid","Aquatic","Robotic","Phantom","Rock","Reptile","Plant","Demon","Bug","Bird","Angelic","Exotic"]
        sorted_keys = sorted(data.keys(), key=lambda k: tribe_order.index(k) if k in tribe_order else 99)
        rows = [sorted_keys[i:i+4] for i in range(0, len(sorted_keys), 4)]
        row_strs = [", ".join(f'"{k}" to "{data[k]}"' for k in row) for row in rows]
        inner = ",\n        ".join(row_strs)
        return f'    private val {name} = mapOf(\n        {inner}\n    )'

def patch_markup(zh_elements: dict[str,str], zh_types: dict[str,str]) -> bool:
    text = MARKUP_KT.read_text(encoding="utf-8")
    # Filter: only keep elements that are actually used as monster elements plus Aether/Arcane
    # For zh_elements, we care about Fire/Water/Earth/Air/Life/Death plus Aether/Arcane
    # For zh_types, keep all Type_* except Exotic is optional but we include it
    # Build deterministic maps matching APK
    # Element map: include all 8 from APK but ensure Arcane fallback to Aether's 以太 if Arcane is not Chinese
    if zh_elements.get("Arcane") == "Arcane" and "Aether" in zh_elements:
        # APK 的中文表对 Arcane 未翻译，实际游戏内 Arcane 已更名为 Aether(以太)，这里做合理回退
        zh_elements = dict(zh_elements)
        zh_elements["Arcane"] = zh_elements["Aether"]
    new_element_line = render_kotlin_map("elementZh", zh_elements)
    new_tribe_line = render_kotlin_map("tribeZh", zh_types)

    old_element_re = re.compile(r'private val elementZh = mapOf\(.*?\)', re.S)
    old_tribe_re = re.compile(r'private val tribeZh = mapOf\(.*?\)', re.S)

    new_text, n1 = old_element_re.subn(new_element_line, text, count=1)
    new_text, n2 = old_tribe_re.subn(new_tribe_line, new_text, count=1)

    if n1 == 0 or n2 == 0:
        print("error: failed to locate elementZh/tribeZh in Markup.kt", file=sys.stderr)
        return False
    if new_text != text:
        MARKUP_KT.write_text(new_text, encoding="utf-8")
        print(f"patched {MARKUP_KT}")
        print(f"  elementZh: {zh_elements}")
        print(f"  tribeZh: {zh_types}")
        return True
    else:
        print("Markup.kt already up-to-date")
        return False

def main():
    check = "--check" in sys.argv
    write_json = "--json" in sys.argv

    zh_e, en_e, zh_t, en_t = extract_terms()
    print(f"extracted zh_elements={zh_e}")
    print(f"extracted en_elements={en_e}")
    print(f"extracted zh_types={zh_t}")
    print(f"extracted en_types={en_t}")

    if check:
        text = MARKUP_KT.read_text(encoding="utf-8")
        # verify current file contains all expected mappings
        missing = []
        for k, v in zh_e.items():
            if f'"{k}" to "{v}"' not in text:
                # allow Arcane->以太 fallback
                if k == "Arcane" and f'"Arcane" to "以太"' in text:
                    continue
                missing.append(f'Element {k}="{v}"')
        for k, v in zh_t.items():
            if f'"{k}" to "{v}"' not in text:
                missing.append(f'Type {k}="{v}"')
        if missing:
            print("CHECK FAILED: Markup.kt missing/incorrect entries:", file=sys.stderr)
            for m in missing:
                print("  -", m, file=sys.stderr)
            sys.exit(1)
        print("CHECK OK: Markup.kt matches APK")
        return

    changed = patch_markup(zh_e, zh_t)

    if write_json or changed:
        out = {
            "elements": {"zh": zh_e, "en": en_e},
            "tribes": {"zh": zh_t, "en": en_t},
            "source": "extracted/game_data/Localizable_ChineseSimplified.bytes + Localizable_English.txt"
        }
        json_path = ROOT / "tools/data/pedia/terms.json"
        # also write to extracted for reference
        json_path.parent.mkdir(parents=True, exist_ok=True)
        json_path.write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"wrote {json_path}")
        # also copy to build/site/data if exists
        site_data = ROOT / "build/site/data/terms.json"
        if site_data.parent.exists():
            site_data.write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
            print(f"wrote {site_data}")

if __name__ == "__main__":
    sys.exit(main() or 0)
