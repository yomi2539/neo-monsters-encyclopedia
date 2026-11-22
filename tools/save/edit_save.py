#!/usr/bin/env python3
"""Neo Monsters 存档修改工具：添加指定怪物（解密 -> 修改 -> 重加密回写）。

格式结论（逆向依据见 docs/save-decrypt.md）：
  文件层: [32B IV][Rijndael-256-CBC-PKCS7( zlib( UTF-16LE( JSON文本) ) )]
  属性层: 属性值 = Base64( [32B IV] + Rijndael-256-CBC-PKCS7( UTF8(数字串) ) )   # Utils.Mistify
  两层同一把密钥。

依赖: pip install py3rijndael   （与 tools/save/decrypt_save.py 相同）

子命令:
  info    <save>                       查看存档概要（是否注册过服务器/怪物数等）
  search  <keyword>                    在 Monsters.xml 中模糊搜索怪物全名
  add     <save> --name <Group.Name>   添加怪物并写出到 <save>.edited（默认）
          [--age N] [--atk N] [--def N] [--speed N] [--maxhp N]
          [--count N] [--lineup Lineup1] [-o out]
  mistify <number-string>              数字 -> 存档属性值格式
  demistify <base64>                   存档属性值 -> 明文数字
  fulldex <save>                       全图鉴：所有可获取“进化链终端”各1只

示例:
  python3 tools/save/edit_save.py info /home/x/sv_60
  python3 tools/save/edit_save.py search duskdragon
  python3 tools/save/edit_save.py add /home/x/sv_60 --name Dragon.Duskdragon02 \\
      --age 30 --atk 5000 --def 4000 --speed 4500 --maxhp 6000 --lineup Lineup1
  python3 tools/save/edit_save.py fulldex /home/x/sv_522 --with-powerups
"""
import argparse
import base64
import json
import os
import re
import sys
import zlib

from py3rijndael import Rijndael

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from decrypt_save import (DEFAULT_KEY_HEX, BLOCK_SIZE, read_save,
                          rijndael256_cbc_decrypt, _xor)

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
MONSTERS_XML = os.path.join(REPO, "extracted", "game_data", "Monsters.xml")
PEDIA_ENTRIES = os.path.join(REPO, "tools", "data", "pedia", "entries")


# ---------------------------------------------------------------------------
# 加密原语（decrypt_save.py 的镜像）
# ---------------------------------------------------------------------------

def pkcs7_pad(data: bytes, block_size: int = BLOCK_SIZE) -> bytes:
    n = block_size - len(data) % block_size
    return data + bytes([n]) * n


def rijndael256_cbc_encrypt(key: bytes, iv: bytes, plain: bytes) -> bytes:
    """PKCS7 填充 + CBC 加密（与 RijndaelManaged PaddingMode.PKCS7 一致）"""
    padded = pkcs7_pad(plain)
    cipher = Rijndael(key, block_size=BLOCK_SIZE)
    out = []
    prev = iv
    for i in range(0, len(padded), BLOCK_SIZE):
        enc = cipher.encrypt(_xor(padded[i:i + BLOCK_SIZE], prev))
        out.append(enc)
        prev = enc
    return b"".join(out)


def encrypt_with_iv_header(data: bytes, key_hex: str = DEFAULT_KEY_HEX) -> bytes:
    """Utils$$EncryptBytesAddIVHeader 复现: 随机32B IV 前置"""
    iv = os.urandom(BLOCK_SIZE)
    cipher = rijndael256_cbc_encrypt(bytes.fromhex(key_hex), iv, data)
    return iv + cipher


def write_save(path: str, json_text: str) -> None:
    """Utils$$ReadFromEncryptedFile 的逆过程"""
    raw = json_text.encode("utf-16-le")
    open(path, "wb").write(encrypt_with_iv_header(zlib.compress(raw)))


# ---------------------------------------------------------------------------
# 属性值混淆 (Utils.Mistify / Demistify)
# ---------------------------------------------------------------------------

def mistify(value: str, key_hex: str = DEFAULT_KEY_HEX) -> str:
    return base64.b64encode(encrypt_with_iv_header(str(value).encode("utf-8"), key_hex)).decode()


def demistify(b64: str, key_hex: str = DEFAULT_KEY_HEX) -> str:
    raw = base64.b64decode(b64)
    plain = rijndael256_cbc_decrypt(bytes.fromhex(key_hex), raw[:BLOCK_SIZE], raw[BLOCK_SIZE:])
    return plain[:-plain[-1]].decode("utf-8")  # 去 PKCS7


# ---------------------------------------------------------------------------
# Monsters.xml 索引
# ---------------------------------------------------------------------------

_monster_index_cache = None
_pedia_cache = None
_id2entry_cache = None

def pedia_index() -> dict:
    """tools/data/pedia/entries/*.json -> {id: entry}，含 evolveTo/rootStats/group/中文名"""
    global _pedia_cache, _id2entry_cache
    if _pedia_cache is not None:
        return _pedia_cache
    idx = {}
    id2 = {}
    for fn in os.listdir(PEDIA_ENTRIES):
        if not fn.endswith(".json"):
            continue
        try:
            e = json.load(open(os.path.join(PEDIA_ENTRIES, fn)))
            idx[e["id"]] = e
            for m in e.get("members", [e["id"]]):
                id2[m] = e
        except Exception:
            continue
    _pedia_cache = idx
    _id2entry_cache = id2
    return idx


def id2entry_map() -> dict:
    if _id2entry_cache is not None:
        return _id2entry_cache
    pedia_index()
    return _id2entry_cache or {}


def resolve_pedia(name: str) -> dict:
    """'Dragon.Duskdragon02' / 'Duskdragon02' / 中文名 -> pedia entry"""
    idx = pedia_index()
    bare = name.split(".")[-1]
    if bare in idx:
        return idx[bare]
    hits = [e for e in idx.values() if name in (e.get("names", {}).get("zh"), e.get("name"))]
    if len(hits) == 1:
        return hits[0]
    if not hits:
        raise SystemExit(f"[!] 图鉴中找不到: {name}（用 search 子命令查）")
    raise SystemExit(f"[!] 名字歧义 {name}: {[h['id'] for h in hits[:8]]}")


def monster_index() -> dict:
    """返回 {裸名: [Group.全名, ...]}。Monsters.xml 顶层按 Group 分组。"""
    global _monster_index_cache
    if _monster_index_cache is not None:
        return _monster_index_cache
    txt = open(MONSTERS_XML, encoding="utf-8", errors="replace").read()
    idx = {}
    for m in re.finditer(r"<key>([A-Za-z][A-Za-z0-9_]*)</key>\s*<dict>", txt):
        name = m.group(1)
        idx.setdefault(name, [])
    groups = ["Beast", "Bird", "Bug", "Dragon", "Insect", "Monster", "Predator",
              "Reptile", "Spirit", "Demon", "Undead", "Plant", "Aquatic"]
    for g in groups:
        gpos = txt.find("<key>%s</key>" % g)
        if gpos < 0:
            continue
        nxt = min((txt.find("<key>%s</key>" % h, gpos + 10) for h in groups
                   if txt.find("<key>%s</key>" % h, gpos + 10) > 0), default=len(txt))
        scope = txt[gpos:nxt]
        for m in re.finditer(r"<key>([A-Za-z][A-Za-z0-9_]*\d)</key>\s*<dict>", scope):
            full = f"{g}.{m.group(1)}"
            idx.setdefault(m.group(1), []).append(full)
    _monster_index_cache = idx
    return idx


def resolve_monster_name(name: str) -> str:
    """输入任意阶段名/中文名，返回 'Group.SpeciesNN' 全名（图鉴缺条目时用 XML 的 type 字段）"""
    bare = name.split(".")[-1]
    e = pedia_index().get(bare)
    if e:
        group = e.get("group") or e.get("tribe")
        return f"{group}.{e['id']}" if group else e["id"]
    blk = xml_definition(bare) or ""
    m = re.search(r"<key>type</key>\s*<string>(\w+)</string>", blk)
    if m:
        return f"{m.group(1)}.{bare}"
    raise SystemExit(f"[!] 图鉴与 Monsters.xml 均找不到: {name}")


_xml_txt_cache = None

def _xml_text() -> str:
    global _xml_txt_cache
    if _xml_txt_cache is None:
        _xml_txt_cache = open(MONSTERS_XML, encoding="utf-8", errors="replace").read()
    return _xml_txt_cache


def xml_definition(bare: str) -> str | None:
    """顶层定义块: 以 4 空格缩进的 <key> 为界（内层 dict 键缩进 6+ 空格）"""
    txt = _xml_text()
    m = re.search(rf"^    <key>{bare}</key>", txt, re.M)
    if not m:
        return None
    nxt = re.search(r"^    <key>[A-Za-z]", txt[m.end():], re.M)
    return txt[m.start(): m.end() + nxt.start()] if nxt else txt[m.start():]


def xml_evolve_to(bare: str) -> str | None:
    blk = xml_definition(bare)
    if not blk:
        return None
    m = re.search(r"<key>evolveData</key>\s*<dict>\s*<key>newType</key>\s*<string>(\w+)</string>", blk)
    return m.group(1) if m else None


def xml_evolve_percent(bare: str) -> float | None:
    blk = xml_definition(bare)
    if not blk:
        return None
    m = re.search(r"<key>evolveData</key>\s*<dict>.*?<key>evolveAtPercent</key>\s*<real>([\d.]+)</real>",
                  blk, re.S)
    return float(m.group(1)) if m else None


def _prev_in_chain(bare: str) -> str | None:
    """沿 devolveTo 或全库 evolveTo 反查前一形态（通过 members 映射解析隐藏形态）"""
    ent = id2entry_map().get(bare) or pedia_index().get(bare)
    if ent and ent.get("devolveTo"):
        return ent["devolveTo"]
    target = id2entry_map().get(bare)
    if not target:
        return None
    for cand in pedia_index().values():
        nxt = cand.get("evolveTo")
        if nxt and id2entry_map().get(nxt) is target and cand["id"] != target["id"]:
            return cand["id"]
    return None


def natural_age_of(name: str) -> int | None:
    """形态 X 的自然 age = 进入 X 的进化阈值(evolveAtPercent*60)；链首=0。

    依据: Monster$$EvolveAge => (int)(evolveAtPercent * 60), CanEvolve => Age>=EvolveAge 触发。
    """
    bare = name.split(".")[-1]
    if bare not in pedia_index():
        prev = _prev_in_chain(bare)
        pct = xml_evolve_percent(prev) if prev else None
        return int(pct * MAX_AGE) if pct is not None else None
    e = resolve_pedia(name)
    chain, cur = [e["id"]], e["id"]
    for _ in range(10):
        prev = _prev_in_chain(cur)
        if not prev or prev in chain:
            break
        chain.insert(0, prev)
        cur = prev
    idx = chain.index(e["id"])
    if idx == 0:
        return 0
    pct = xml_evolve_percent(chain[idx - 1])
    return int(pct * MAX_AGE) if pct is not None else None


def xml_root_stats(bare: str) -> dict | None:
    blk = xml_definition(bare)
    if not blk:
        return None
    out = {}
    for xml_key, our_key in (("Attack", "atk"), ("Defense", "def"),
                             ("Speed", "speed"), ("HP", "maxHP")):
        m = re.search(rf"<key>{xml_key}</key>\s*<real>([\d.]+)</real>", blk)
        if not m:
            m = re.search(rf"<key>{xml_key}</key>\s*<integer>(-?\d+)</integer>", blk)
        if m:
            out[our_key] = int(float(m.group(1)))
    return out if len(out) == 4 else None


def final_form_entry(name: str) -> dict:
    """沿进化链走到最终形态（通过 members 映射解析隐藏形态）"""
    e = resolve_pedia(name)
    cur_id, group = e["id"], (e.get("group") or e.get("tribe"))
    seen = {cur_id}
    last_full = e if sum(root_stats_of(e).values()) > 0 else None
    while True:
        nxt_id = e.get("evolveTo") if isinstance(e, dict) and "evolveTo" in e else None
        if not nxt_id:
            nxt_id = xml_evolve_to(cur_id.split(".")[-1])
        if not nxt_id or nxt_id in seen:
            break
        seen.add(nxt_id)
        nxt_ent = id2entry_map().get(nxt_id) or pedia_index().get(nxt_id)
        if nxt_ent is not None:
            e = nxt_ent
            cur_id = f"{e.get('group') or e.get('tribe')}.{e['id']}"
            if sum(root_stats_of(e).values()) > 0:
                last_full = e
            continue
        rs = xml_root_stats(nxt_id) or {}
        e = {"id": nxt_id, "group": group, "names": {"zh": nxt_id},
             "evolveTo": None, "rootStats": {
                 "Attack": rs.get("atk", 0), "Defense": rs.get("def", 0),
                 "Speed": rs.get("speed", 0), "HP": rs.get("maxHP", 0)}}
        cur_id = f"{group}.{nxt_id}"
    if sum(root_stats_of(e).values()) == 0 and last_full is not None:
        merged = dict(last_full["rootStats"])
        merged["Speed"] = root_stats_of(e)["speed"] or merged["Speed"]
        e["rootStats"] = merged
        e["_statsFrom"] = last_full["id"]
    return e


def root_stats_of(entry: dict) -> dict:
    """pedia rootStats -> 存档四维 {atk, def, speed, maxHP}"""
    rs = entry.get("rootStats", {})
    return {
        "atk": int(rs.get("Attack", 0)),
        "def": int(rs.get("Defense", 0)),
        "speed": int(rs.get("Speed", 0)),
        "maxHP": int(rs.get("HP", 0)),
    }


def stats_with_fallback(name: str) -> tuple[dict, str | None]:
    """当前形态四维；XML-only/隐藏形态(如仅Speed)沿进化链向前继承最近完整值"""
    bare = name.split(".")[-1]
    if bare in pedia_index():
        st = root_stats_of(pedia_index()[bare])
    else:
        rs = xml_root_stats(bare) or {}
        st = {"atk": rs.get("atk", 0), "def": rs.get("def", 0),
              "speed": rs.get("speed", 0), "maxHP": rs.get("maxHP", 0)}
    if sum(st.values()) > 0:
        return st, None
    cur, src = bare, None
    for _ in range(10):
        prev = _prev_in_chain(cur)
        if not prev:
            break
        if prev in pedia_index():
            cand = root_stats_of(pedia_index()[prev])
            if sum(cand.values()) > 0:
                return cand, prev
        cur = prev
    return st, src


# ---------------------------------------------------------------------------
# 存档操作
# ---------------------------------------------------------------------------

STAT_KEYS = ("atk", "def", "speed", "maxHP")
POWERUP_KEYS = ("powerups", "powerupsSpeed", "powerupsSkill")  # MAX_POWERUPS = 9
MAX_AGE = 60  # Monster.MAX_AGE

def load_save_dict(path: str) -> dict:
    return json.loads(read_save(path))


def player_data(d: dict) -> dict:
    pd = d.get("playerData")
    if not isinstance(pd, dict):
        raise SystemExit("[!] 存档缺少 playerData")
    return pd


def next_persistance_id(d: dict) -> int:
    counter = int(d.get("persistanceIDCounter", 100))
    d["persistanceIDCounter"] = counter + 1
    return counter


def make_monster_entry(full_name: str, pid: int, stats: dict, age: int,
                       fully_trained: bool, powerups: int) -> dict:
    props: dict = {"age": max(0, min(age, MAX_AGE))}
    for k in STAT_KEYS:
        props[k] = mistify(stats[k])
    if fully_trained:
        props["fullyTrained"] = 1.0
    if powerups > 0:
        for k in POWERUP_KEYS:
            props[k] = mistify(str(min(powerups, 9)))
    return {
        "name": full_name,
        "customSaveData": {"entitySaveData": {"properties": props}},
        "creationFile": "Monsters.plist",
        "creationArguments": {"persistanceIDKey": pid},
        "additionalChildren": [],
    }


def add_monsters(d: dict, full_name: str, count: int, stats: dict, age: int,
                 lineup: str | None, fully_trained: bool = False,
                 powerups: int = 0) -> list[int]:
    pd = player_data(d)
    sm = pd.setdefault("savedMonsters", [])
    species = full_name.split(".")[-1]
    owned: dict = d["props"].setdefault("monstersOwned", {})
    owned[species] = True

    new_ids = []
    for _ in range(count):
        pid = next_persistance_id(d)
        sm.append(make_monster_entry(full_name, pid, stats, age, fully_trained, powerups))
        new_ids.append(pid)
        if lineup:
            lineups = pd.setdefault("savedLineupMonsters", {})
            lineups.setdefault(lineup, []).append(pid)
    return new_ids


# --- 全图鉴：可获取过滤与终端识别 -----------------------------------------

# 六七星平行觉醒链：普通链与 super 觉醒链在数据上无 evolveTo 连接，靠命名配对。
# 若 super 终端存在，则跳过普通链终端（未觉醒次形态），只保留觉醒后真终端。
SUPER_BASE_PREFIXES = ["Clione", "Deathpanther", "Lavaslime", "Octoplant", "Snowmonster", "Wingedsnake"]

def obtainable_entries() -> dict:
    """玩家当前可正常获取的图鉴条目过滤:

    排除:
      - Tutorial/Boss/Placeholder（含大小写变体）
      - dex >= 4000 内部段（Tutorial 9000、firstone 9060+、测试段 15000+）
      - 无立绘且 Monsters.xml 无正常定义的未实装条目（sheet 缺失且 parent 缺失）
    hideInPedia 形态本就不在 pedia entries 中, 天然排除。
    另：firstone 系 dex 9060 段，已被 dex>=4000 覆盖；Boss 含 Bossevent/Bosslife 等 24+。
    """
    keep = {}
    for mid, e in pedia_index().items():
        dex = e.get("dex") or 0
        low = mid.lower()
        if "tutorial" in low or mid.startswith("Boss") or "placeholder" in low:
            continue
        if dex >= 4000:
            continue
        if not e.get("sheet"):
            blk = xml_definition(mid)
            if not blk or "<key>parent</key>" not in blk:
                continue
        keep[mid] = e
    return keep


def _terminal_ids(keep: dict) -> tuple[list[str], list[str]]:
    """在 keep 范围内找出所有进化链“终端”id。

    终端定义：evolveTo 为空，或 evolveTo 经 members 映射后不在 keep 中，或自指。
    对隐藏形态通过 id2entry_map 解析，确保 Cannonbeast02->03(共享dex) 被正确识别为非终端。

    额外：若 super 觉醒链终端存在，则排除其普通链对应的未觉醒次形态（6条线）。
    返回 (terminals, excluded_super_bases)。
    """
    id2 = id2entry_map()
    terminals_raw: list[str] = []
    for eid, e in keep.items():
        nxt = e.get("evolveTo")
        nxt_ent = id2.get(nxt) if nxt else None
        if nxt_ent is None or nxt_ent["id"] == eid or nxt_ent["id"] not in keep:
            terminals_raw.append(eid)
    terminals_raw.sort()

    # super 觉醒链去重：保留 super 终端，排除普通链终端
    super_terminals = [t for t in terminals_raw if "super" in t.lower()]
    to_exclude: set[str] = set()
    for sup in super_terminals:
        # sup 如 Clionesuper04 -> 去掉 super 后得到 clione04 -> 前缀 clione
        stem = sup.lower().replace("super", "")
        m = re.match(r"^([a-z]+)", stem)
        prefix = m.group(1) if m else stem
        # 在普通链终端中找同前缀的匹配项
        for cand in terminals_raw:
            if "super" in cand.lower():
                continue
            if cand.lower().startswith(prefix) and re.match(rf"^{prefix}\d+$", cand.lower()):
                to_exclude.add(cand)
        # 兜底：硬编码前缀精确匹配（防止 super 变体命名微差）
        for base in SUPER_BASE_PREFIXES:
            if sup.lower().startswith(base.lower() + "super"):
                for cand in terminals_raw:
                    if cand.lower().startswith(base.lower()) and "super" not in cand.lower():
                        if cand in terminals_raw and cand not in super_terminals:
                            # 只排除该 base 的终端形态（通常 1 个）
                            if cand.lower().startswith(base.lower()):
                                to_exclude.add(cand)

    terminals = [t for t in terminals_raw if t not in to_exclude]
    return terminals, sorted(to_exclude)


def add_fulldex(d: dict, fully_trained: bool = True) -> tuple[list[str], int, list[str]]:
    """为所有可获取终端形态各添加一只（默认满训练，age=60）。

    - 按图鉴 pedia 的 evolveTo 链，以 members 映射解析隐藏形态，正确识别进化链终端。
    - 自动跳过 6 条 super 平行链的未觉醒次形态，仅保留觉醒后真终端。
    - 每个终端在图鉴上仅对应一个 pedia 条目，故“每个进化最末端”即每个终端。

    返回 (新增全名列表, 跳过已有数, 被排除的未觉醒形态列表)
    """
    keep = obtainable_entries()
    terminals, excluded = _terminal_ids(keep)

    pd = player_data(d)
    sm = pd.setdefault("savedMonsters", [])
    existing_names = {m.get("name") for m in sm}
    owned: dict = d["props"].setdefault("monstersOwned", {})
    seen: dict = d["props"].setdefault("monstersSeen", {})
    added, skipped = [], 0
    for fid in terminals:
        e = keep[fid]
        full = f"{e['group']}.{fid}" if e.get("group") else fid
        if full in existing_names:
            skipped += 1
            continue
        stats, _ = stats_with_fallback(fid)
        # 全图鉴统一 age=60 满训练，确保进化完成且训练上限已拉满
        age = MAX_AGE
        pid = next_persistance_id(d)
        sm.append(make_monster_entry(full, pid, stats, age, fully_trained, 0))
        owned[fid] = True
        seen[fid] = True
        added.append(full)
    return added, skipped, excluded


def set_currency(d: dict, silver: int | None = None, training_xp: int | None = None) -> None:
    """设置本地货币。

    安全提示：Silver/TrainingXP 变动在联网时会实时上报服务器(type=localsilver)，
    本函数同步更新 lastSeenServerCurrency 镜像以保持一致。
    """
    ss: dict = d.setdefault("SAFE_STORE", {})
    if silver is not None:
        ss["silver"] = mistify(str(silver))
        d.setdefault("props", {}).setdefault("lastSeenServerCurrency", {})["Silver"] = silver
    if training_xp is not None:
        ss["trainingXP"] = mistify(str(training_xp))
        d.setdefault("props", {}).setdefault("lastSeenServerCurrency", {})["TrainingXP"] = training_xp


def set_powerups_all(d: dict, powerups: int, name_filter: str | None = None) -> int:
    """给现有怪物批量设置强化数（0-9）。name_filter 为子串匹配（大小写无关），None=全部"""
    pu = str(max(0, min(powerups, 9)))
    n = 0
    for m in player_data(d).get("savedMonsters", []):
        if name_filter and name_filter.lower() not in m.get("name", "").lower():
            continue
        props = m.setdefault("customSaveData", {}).setdefault("entitySaveData", {}).setdefault("properties", {})
        for k in POWERUP_KEYS:
            props[k] = mistify(pu)
        n += 1
    return n


def save_summary(d: dict) -> str:
    registered = bool(d.get("serverName") or d.get("RestoreCode"))
    pd = d.get("playerData", {})
    lines = [
        f"saveSlotIndex      : {d.get('saveSlotIndex')}",
        f"persistanceIDCounter: {d.get('persistanceIDCounter')}",
        f"服务器注册痕迹      : serverName={d.get('serverName')!r} "
        f"myGameName={d.get('myGameName')!r} RestoreCode={'有' if d.get('RestoreCode') else '无'}",
        f"结论               : {'已注册(有回滚风险)' if registered else '未注册(本地改动完全有效)'}",
        f"玩家怪物数         : {len(pd.get('savedMonsters', []))}",
        f"图鉴拥有           : {len(d.get('props', {}).get('monstersOwned', {}))}",
        f"可获取终端(过滤后)  : {len(_terminal_ids(obtainable_entries())[0])}",
    ]
    return "\n".join(lines)


def main():
    ap = argparse.ArgumentParser(description="Neo Monsters 存档添加怪物工具")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("info", help="查看存档概要")
    p.add_argument("save")

    p = sub.add_parser("search", help="搜索怪物名")
    p.add_argument("keyword")

    p = sub.add_parser("add", help="添加怪物")
    p.add_argument("save")
    p.add_argument("--name", required=True, help="任意阶段/中文名，如 Duskdragon01 / 蓝腹龙")
    p.add_argument("--age", type=int, default=None, help="默认按进化阶段自动推导(age=阈值*60，链首0)")
    p.add_argument("--atk", type=int, default=None, help="默认取图鉴 rootStats")
    p.add_argument("--def", dest="deff", type=int, default=None)
    p.add_argument("--speed", type=int, default=None)
    p.add_argument("--maxhp", type=int, default=None)
    p.add_argument("--fully-trained", action="store_true", help="训练度 MAX")
    p.add_argument("--powerups", type=int, default=0, help="重复怪强化 0-9")
    p.add_argument("--count", type=int, default=1)
    p.add_argument("--lineup", default=None, help="加入阵容，如 Lineup1")
    p.add_argument("-o", "--out", default=None)
    g = p.add_mutually_exclusive_group()
    g.add_argument("--final-trained", action="store_true",
                   help="一键: 最终形态+满训练(自动沿进化链解析, rootStats四维, age=60 满训练)")
    g.add_argument("--final-maxed", action="store_true",
                   help="一键: 最终形态+满训练+强化+9")

    p = sub.add_parser("currency", help="设置本地货币（银币/训练XP）")
    p.add_argument("save")
    p.add_argument("--silver", type=int, default=None)
    p.add_argument("--training-xp", type=int, default=None)
    p.add_argument("-o", "--out", default=None)

    p = sub.add_parser("powerups", help="给现有怪物批量设置强化数(0-9)")
    p.add_argument("save")
    p.add_argument("value", type=int)
    p.add_argument("--name-contains", default=None, help="只改名字含此子串的怪")
    p.add_argument("-o", "--out", default=None)

    p = sub.add_parser("fulldex", help="全图鉴: 所有可获取终端形态各+1只(最终阶段满训练 age=60)")
    p.add_argument("save")
    p.add_argument("--with-powerups", action="store_true", help="额外全部强化+9")
    p.add_argument("-o", "--out", default=None)

    p = sub.add_parser("mistify", help="数字串 -> 属性值格式")
    p.add_argument("value")
    p = sub.add_parser("demistify", help="属性值 -> 明文")
    p.add_argument("value")

    args = ap.parse_args()

    if args.cmd == "info":
        print(save_summary(load_save_dict(args.save)))

    elif args.cmd == "search":
        kw = args.keyword.lower()
        hits = sorted(full for names in monster_index().values() for full in names
                      if kw in full.lower())
        print("\n".join(hits[:50]) or "(无匹配)")
        print(f"-- 共 {len(hits)} 个")

    elif args.cmd == "mistify":
        print(mistify(args.value))

    elif args.cmd == "demistify":
        print(demistify(args.value))

    elif args.cmd == "add":
        final_mode = args.final_trained or args.final_maxed
        note = ""
        if final_mode:
            entry = final_form_entry(args.name)
            full_name = (f"{entry['group']}.{entry['id']}" if entry.get("group")
                         else entry["id"])
            stats = root_stats_of(entry)
            stats_from = entry.get("_statsFrom")
            age = MAX_AGE
            fully = True
            powerups = 9 if args.final_maxed else args.powerups
            zh = entry.get("names", {}).get("zh")
            note = (f"中文名: {zh} | rootStats={stats}"
                    + (f" (继承自 {stats_from})" if stats_from else "")
                    + f" | age={age} 满训练")
        else:
            full_name = resolve_monster_name(args.name)
            stats, inherited_from = stats_with_fallback(args.name)
            age = args.age if args.age is not None else natural_age_of(full_name)
            if age is None:
                age = 30
            fully = args.fully_trained
            powerups = args.powerups
            if inherited_from:
                note = f"{full_name} 无独立四维, 继承自 {inherited_from}: {stats}"
        if args.atk is not None: stats["atk"] = args.atk
        if args.deff is not None: stats["def"] = args.deff
        if args.speed is not None: stats["speed"] = args.speed
        if args.maxhp is not None: stats["maxHP"] = args.maxhp
        d = load_save_dict(args.save)
        ids = add_monsters(d, full_name, args.count, stats, age,
                           args.lineup, fully, powerups)
        out = args.out or args.save + ".edited"
        write_save(out, json.dumps(d, ensure_ascii=False))
        tags = [f"age={age}"]
        if fully:
            tags.append("满训练")
        if powerups:
            tags.append(f"+{min(powerups, 9)}强化")
        print(f"[OK] 添加 {full_name} x{args.count}, id={ids} [{', '.join(tags)}]")
        if note:
            print(f"     {note}")
        if args.lineup:
            print(f"     已加入阵容 {args.lineup}")
        print(f"     写出: {out}")
        chk = load_save_dict(out)
        got = [m for m in player_data(chk)["savedMonsters"]
               if m["creationArguments"]["persistanceIDKey"] in ids]
        assert len(got) == args.count, "回读校验失败"
        props = got[-1]["customSaveData"]["entitySaveData"]["properties"]
        print(f"     自检: atk={demistify(props['atk'])}"
              + (f", fullyTrained={props.get('fullyTrained')}" if fully else "")
              + (f", powerups={demistify(props['powerups'])}" if powerups else "") + " ✓")

    elif args.cmd == "fulldex":
        import time
        d = load_save_dict(args.save)
        before = len(player_data(d).get("savedMonsters", []))
        keep_n = len(obtainable_entries())
        terminals, excluded = _terminal_ids(obtainable_entries())
        t0 = time.time()
        added, skipped, pre_awaken = add_fulldex(d, fully_trained=True)
        # add_fulldex 内部已做去重与 super 排除，此处复用其返回的 excluded
        pre_awaken = excluded
        if args.with_powerups:
            set_powerups_all(d, 9)
        out = args.out or args.save + ".fulldex"
        write_save(out, json.dumps(d, ensure_ascii=False))
        total = len(player_data(d)["savedMonsters"])
        print(f"[OK] 可获取图鉴 {keep_n} 种, 终端形态新增 {len(added)} 只"
              f"(跳过已有 {skipped}, 排除未觉醒次形态 {len(pre_awaken)}: {', '.join(pre_awaken) if pre_awaken else '无'}), "
              f"怪物总数 {before} -> {total}")
        print(f"     状态: 最终阶段 age={MAX_AGE} 满训练" + (" +9强化" if args.with_powerups else ""))
        print(f"     耗时 {time.time()-t0:.0f}s -> {out}")
        # 回读自检
        chk = load_save_dict(out)
        assert len(player_data(chk)["savedMonsters"]) == total, "回读校验失败"
        print(f"     自检: 回读怪物数 {total} ✓  图鉴拥有 {len(chk.get('props',{}).get('monstersOwned',{}))} ✓")

    elif args.cmd == "currency":
        d = load_save_dict(args.save)
        set_currency(d, silver=args.silver, training_xp=args.training_xp)
        out = args.out or args.save + ".edited"
        write_save(out, json.dumps(d, ensure_ascii=False))
        chk = load_save_dict(out)
        ss = chk["SAFE_STORE"]
        parts = []
        if args.silver is not None:
            parts.append(f"silver={demistify(ss['silver'])}")
        if args.training_xp is not None:
            parts.append(f"trainingXP={demistify(ss['trainingXP'])}")
        print(f"[OK] {' '.join(parts)} -> {out}")

    elif args.cmd == "powerups":
        d = load_save_dict(args.save)
        n = set_powerups_all(d, args.value, args.name_contains)
        out = args.out or args.save + ".edited"
        write_save(out, json.dumps(d, ensure_ascii=False))
        print(f"[OK] 已给 {n} 只怪设置强化 +{args.value} -> {out}")


if __name__ == "__main__":
    main()
