# Neo Monsters 存档解密（3.2.2）

## 结论速览

| 项 | 值 |
|---|---|
| 存档位置 | `files/Saves/Save1/sv_%d`（`UserSavedData.SAVE_FILE_PLIST = "sv_%d"`） |
| 文件布局 | `[32B IV][Rijndael-256-CBC-PKCS7 密文]` |
| 算法 | Rijndael，**块长 256 bit**（非标准 AES！AES 固定 128 位块），密钥 256 bit，CBC，PKCS7 |
| 密钥 | `c0af34985a199845a24397d558f90c1bc0afa4983a199845b24397d758f9091b`（hex → 32 字节） |
| 明文结构 | zlib 压缩的 **UTF-16LE** JSON 字符串 |

解密工具：`tools/save/decrypt_save.py`（依赖 `pip install py3rijndael`）

```bash
# 解密全部存档到 tools/local/saves/
python3 tools/save/decrypt_save.py --all

# 单个存档打印到终端
python3 tools/save/decrypt_save.py files/Saves/Save1/sv_580
```

修改工具：`tools/save/edit_save.py`

```bash
python3 tools/save/edit_save.py info sv_60                     # 概要（含是否注册过服务器）
python3 tools/save/edit_save.py search duskdragon              # 搜怪物名

# 一键: 最终形态+满训练（自动沿进化链解析，四维取图鉴值，age=60）
python3 tools/save/edit_save.py add sv_60 --name Duskdragon01 --final-trained --lineup Lineup1

# 一键: 最终形态+满训练+强化+9（重复怪增强拉满）
python3 tools/save/edit_save.py add sv_60 --name 蓝腹龙 --final-maxed --lineup Lineup1

# 手动模式
python3 tools/save/edit_save.py add sv_60 --name Dragon.Duskdragon02 \
    --age 30 --atk 5200 --def 4100 --speed 4700 --maxhp 6300 \
    --count 2 --lineup Lineup1

# 银币/训练XP（SAFE_STORE 层）
python3 tools/save/edit_save.py currency sv_60 --silver 9999999

# 批量设置现有怪的强化数(0-9)
python3 tools/save/edit_save.py powerups sv_60 9 --name-contains Duskdragon

# 全图鉴: 所有玩家可获取的最终形态各+1只(age=60满训练, 自动填图鉴)
python3 tools/save/edit_save.py fulldex sv_522                # -> sv_522.fulldex
python3 tools/save/edit_save.py fulldex sv_522 --with-powerups  # 额外全部+9强化
```

### fulldex 的"可正常获取"过滤规则

| 排除 | 依据 |
|---|---|
| Tutorial 怪 (6) | dex 9000 段教程专用 |
| `*firstone` 内部怪 (6) | dex 9060–9090 |
| Boss 前缀 (24) | NPC 战专用形态 |
| Placeholder* (30) | dex 15000+ 占位符 |
| 无立绘且 Monsters.xml 无正常定义 (约54) | 数据残留未实装（如 Clionesuper01） |
| hideInPedia 形态 (如 Duskdragon03) | 不在 pedia entries，天然排除；其链尾取最后可见形态 |

实测：图鉴 3101 条 → 可获取 2976 → 排除未觉醒次形态 6 → 终端形态 **1413** 只新增（已有物种跳过）。

### 六七星"终极进化"平行链与 HP 缺一截的真相

六七星存在**终极进化平行链**：普通链 `Clione01→02→03` 与觉醒链 `Clionesuper01→02→03→04`
在数据上**无任何字段连接**（evolveTo/megaEvolve/ultraEvolve 均不指向对方），
靠命名配对（`{stem}superNN`）。涉及 6 条线：
Clione / Deathpanther / Lavaslime / Octoplant / Snowmonster / Wingedsnake。

`Monster$$MaxValueForStatForMyEvolve` 反编译：

```csharp
训练上限 = stp × 当前形态公式值 + (1 - stp) × 终极进化上限
// stp = EffectiveStartingTrainingPercent, 可进化怪 < 1
```

⇒ **未觉醒的准七星（6.7x星）训练上限天然含未达成项**——血条缺一截是游戏设计行为
（提示该怪还未终极进化），不是数据错误。fulldex 已跳过这 6 只次形态，
只保留觉醒后的真终端（super04, 7.51星），HP 即为满格。

`add` 自动处理：进化链解析（图鉴优先、Monsters.xml 兜底续链）、persistanceIDCounter、
monstersOwned、阵容引用、属性/强化 Mistify 加密、整档重加密并回读自检。

## 关键数据位置速查

| 数据 | 存储位置 | 格式 |
|---|---|---|
| 怪物阶段 | `properties.age` | 明文 int，0–60（MAX_AGE） |
| 进化形态 | `savedMonsters[].name` | "Group.SpeciesNN"，链在 Monsters.xml `evolveData.newType` |
| **阶段↔age 映射** | — | **形态 X 的自然 age = 前驱 `evolveData.evolveAtPercent` × 60**（`Monster$$EvolveAge` 反编译确认）；链首=0，最终形态养满=60 |
| 训练度 MAX | `properties.fullyTrained` | 明文 float；**=1.0 时 TrainedValueForStat 直接返回上限** |
| 四维基础值 | `properties.atk/def/speed/maxHP` | Mistify(数字串)；**每阶段初始值不同**（图鉴 rootStats 即各阶段初始值） |
| **增强药剂(+9)** | `properties.powerups / powerupsSpeed / powerupsSkill` | Mistify(数字串)，MAX_POWERUPS=9 |
| 银币(Silver) | `SAFE_STORE.silver` | Mistify；镜像同步到 `props.lastSeenServerCurrency.Silver` |
| 训练XP | `SAFE_STORE.trainingXP` | Mistify |
| 金币(Gold)/Orbs/Tickets | **不在本地存档** | 服务器权威，本地只有 lastSeenServerCurrency 镜像 |

工具的默认值策略（无风险对齐）：`add` 的 age 由 name 自动推导（进入该阶段的阈值年龄，
链首为 0），四维自动取该阶段自己的图鉴初始值；隐藏形态（如 Duskdragon03，
XML 无完整四维）显式标注继承来源；`--final-*` 模式 age=60 表示最终形态养满。

## 服务器检测风险矩阵

上传机制：每次本地保存后若 `NeedServerSave=true`，整个存档 JSON 上传
`reportSave.php`；银币/金币变动另有实时上报（`type=localsilver/localgold`，
离线不上报，金币 key 上报有 30s 节流）；`HandleFetchResults` 有 fileVer 比对与
`blocked`/`checkValueOnline` 分支。

| 改动项 | 本地生效 | 检测风险 | 说明 |
|---|---|---|---|
| 加怪/属性/训练/强化 | ✅ | **低** | 无签名校验；服务器收到的是客户端自己算好的整档 JSON，无独立复核迹象 |
| 阶段(age) | ✅ | 低 | 同上 |
| 银币 | ✅ | **中低** | 变动会实时上报；离线改则完全静默。跳变幅度过大理论上可被服务器审计，但 3.2.2 客户端未见对应校验逻辑 |
| 增强药剂(+9) | ✅ | 低 | 与怪物属性同层存储，随档上传 |
| 金币/Orbs/Tickets | ❌ | —（不可行） | 余额在服务器，本地仅镜像；改镜像只影响 UI 显示，下次联网即被覆盖 |

结论：单机向改动（怪、训练、药剂、离线银币）实际不可检测；在线货币体系（Gold/Orbs/Tickets）
不在本地存档内，无法通过改档获得。

## 服务器注册 vs 未注册：修改有效性分析

实测特征差异（sv_60 未注册 vs sv_580 已注册）：

| 字段 | 未注册 | 已注册 |
|---|---|---|
| `serverName` | 无 | "35515860" |
| `myGameName` | null | "eam" |
| `RestoreCode` | 无 | "cz70rf5ds0tw" |

逆向到的服务器同步机制：

1. **上行（本地→服务器，已证实）**：`UserSavedData$$SaveToFile` 尾部——每次本地保存后，
   若 `NeedServerSave` 标志为真则调 `Player$$SaveToServer()`，把整个存档 JSON
   （zlib+Base64）POST 到 `https://prd.neomonstersserver.com/master/neomon_release/reportSave.php`
   （`SingletonComponent.ReportSaveFile` 协程，字段 `data`/`msg`）。
   ⇒ **本地改动会被原样同步上去**，服务器不校验内容。
2. **下行（服务器→本地，风险点）**：`Player$$HandleFetchResults` 处理 restore 响应，
   存在 `fileVer` / `lastLocalFileVer` 版本比对与 `OldSaveFileRetoreNeeded`、
   `blocked` 分支——当判定服务器版本较新时用服务器数据覆盖本地。
   `fileVer` 是协议层字段，不存在于本地存档 JSON。
3. **RestoreCode 流程**：换机恢复为显式操作（`codenotfound`/`codeused`/`wrongSafeCode`/`ok`）。

结论：

- **未注册档（如 sv_60）：完全有效。** 不存在服务器副本，无任何东西能覆盖它；
  首次上线注册时会把当前（已改的）本地档作为初始数据上传，改动直接"转正"。
- **已注册档：有效但有回滚窗口。** 断网状态下改动必然生效且会在下次保存时同步上服务器；
  联网启动瞬间若客户端判定服务器 fileVer 更新（例如另一台设备刚保存过），可能触发恢复覆盖。
  实务建议：单设备玩家改完即玩即可；多设备/换机玩家避免在旧设备上改档。

## 逆向依据

调用链（Ghidra 反编译产物在 `tools/re/ghidra/decompiled/main/`）：

```mermaid
flowchart LR
    A["sv_%d 文件"] --> B["Utils$$ReadFromEncryptedFile"]
    B --> C["Utils$$DecryptWithIVHeader(bytes, uncompress=true)"]
    C --> D["EasyAES: RijndaelManaged<br/>KeySize=256 BlockSize=256 CBC PKCS7"]
    D --> E["Ionic.Zlib.UncompressBuffer"]
    E --> F["Encoding.Unicode.GetString<br/>UTF-16LE"]
    F --> G["ZigZaJson.jsonDecode"]
```

关键反编译函数：

- `tools/re/ghidra/decompiled/main/UserSavedData.c` — `LoadFromFileWithIndex` / `SaveToFile`，
  路径规则 `PathToSaveFileForSlotIndex(slot, index)` = `<Saves>/Save<slot>/sv_<index>`
- `tools/re/ghidra/decompiled/main/Utils.c` — `DecryptWithIVHeader`：IV 取文件前 `keyHex==null ? 0x20 : len/2`
  字节；默认密钥来自字符串字面量 `StringLiteral_11233`；`uncompress=true` 时解压 zlib
- `tools/re/ghidra/decompiled/main/EasyAES.c` — `.ctor(keyHex, ivHex)`：
  `KeySize = key.Length*8`、`BlockSize = iv.Length*8`（32B IV ⇒ 256 位块）、底层 `RijndaelManaged`

密钥来源：`extracted/re/il2cpp_dump/stringliteral.json` 下标 11232（Ghidra 标签从 1 计数即
`StringLiteral_11233`），是全文件唯一 64 位 hex 字符串。

> ⚠️ 注意：伪 C 里 vtable 偏移推断出的 Mode/Padding 不可靠（曾误判为 ECB）。
> 最终参数以实测为准——CBC 解出合法 zlib 头 `78 DA` 即为铁证。

## 存档 JSON 结构（顶层）

- `playerData.savedMonsters[]` — 全部怪物实例；`name` 如 `"Dragon.Duskdragon02"`，
  `customSaveData.entitySaveData.properties` 内含 `age / atk / def / speed / maxHP` 等
  （四维为 Base64 混淆串，游戏内另有防篡改处理）
- `playerData.savedLineupMonsters` — 阵容，按 persistanceID 引用怪物
- `props.monstersOwned` / `monstersSeen` — 图鉴（拥有/见过）
- `flags`、`options`、`poiData` 等

## 已知坑

1. **不是 AES**：pycryptodome/cryptography 等常规库只能做 128 位块。需要真 Rijndael-256。
   Python 可用 [`py3rijndael`](https://pypi.org/project/py3rijndael/)（裸块原语，CBC 需自行链接）；
   或 .NET 的 `RijndaelManaged`（游戏同款实现）。
2. pip 包名 `rijndael` 是 Python2 代码，装了也 import 不了，别用。
3. 解出的 JSON 是 UTF-16LE 编码的字节流解码而来；写回时需逆序：JSON 文本 → UTF-16LE →
   zlib 压缩 → Rijndael-256-CBC 加密 → 前面拼上随机 32 字节 IV。
4. 服务器存档另有 `NeedServerSave` 相关逻辑，走 `EncryptedBytesForFetchDictionary`
   （Base64 + URL Escape），与本地文件路径不同。

---

# 改档获得怪兽：可行性分析

## 结论：**本地层面完全可行**；主要风险是服务器同步覆盖。

## 第二层混淆已破解：怪物属性（"Mistify"）

存档里怪物四维属性形如 `"atk": "j9abQo4pc7Ah..."`（Base64）。逆向
`Utils$$Demistify / Utils$$Mistify`（tools/re/ghidra/decompiled/main/Utils.c）确认：

```csharp
// Demistify(s): Convert.FromBase64String(s)
//             -> Utils.DecryptWithIVHeader(bytes, uncompress:false)   // 同一把密钥!
//             -> Encoding.UTF8.GetString
// Mistify(s):  反过程 EncryptBytesAddIVHeader + Base64
```

实测 sv_580 全部解开——属性就是明文数字字符串：

```
age: 1          def:    5177344     speed: 5177344
maxHP: 5177344  atk:    5177344     startingTrainingPercent: 0.45 (明文 float)
timesUsed: 2    fifthSkill: false   bond: false
```

即**整个防篡改体系只有一把 Rijndael-256 密钥的两层应用**：文件层 + 属性值层，
均已还原（见 `tools/save/decrypt_save.py` 的 `decrypt_with_iv_header`）。

## 加载链路（无校验）

```mermaid
flowchart LR
    A["playerData.savedMonsters[]"] --> B["Renderable$$RenderableFromSaveDataWithRootParent"]
    B --> C["按 name 从 Monsters.plist 取定义<br/>实例化为 Monster"]
    C --> D["Player.AddMonsterToCollection"]
    E["savedLineupMonsters"] --> F["MonsterFromCollectionWithPersistanceID<br/>+ SetLineup"]
```

关键反编译证据：

- `Player._LoadSavedDataFromDictionary_d__219.c` — 遍历 `savedMonsters` 直接工厂实例化，
  **无任何签名/哈希/合法性检查**
- `Entity.c RestoreCustomSaveDataWithRootParent` — `entitySaveData.properties` 字典原样赋给
  `this.properties`，惰性消费
- `savedHashes` 是 AssetBundleDownloader 的资源校验，与存档无关（排除）
- `Utils.c InitalizeValuesToMonsterStatsFromDictionary` — 四维从 properties 读入 baseStats

## 改档新增一只怪需要做什么

1. 在 `playerData.savedMonsters[]` 追加条目：

   ```json
   {
     "name": "Dragon.Duskdragon02",            // 必须是 Monsters.xml 里的合法定义名
     "creationFile": "Monsters.plist",
     "creationArguments": { "persistanceIDKey": <新ID> },
     "customSaveData": { "entitySaveData": { "properties": {
         "age": 30,
         "atk": "<Mistify('9999999')>", "def": "...", "speed": "...", "maxHP": "..."
     }}},
     "additionalChildren": []
   }
   ```
2. 顶层 `persistanceIDCounter` 同步 +N（ID 冲突会顶掉现有怪）
3. 上阵：把新 ID 加入 `playerData.savedLineupMonsters.Lineup1`
4. 图鉴/拥有表：`props.monstersOwned["SpeciesNameXX"] = true`

怪物定义源：`extracted/game_data/Monsters.xml`（3.2MB，~3500 个形态，
含 element/stars/cost/evolveData/abilities），name 合法则技能、进化树自动生效。

## 风险与对策

| 风险 | 说明 | 对策 |
|---|---|---|
| **服务器存档回滚** | 游戏有 server save / RestoreCode / SAFE_STORE 机制；在线玩法可能用服务器版本覆盖本地 | 改档后先断网验证；或进一步逆向服务器同步协议 |
| 数值合理性 | 四维过大可能触发异常公式（MAX_POWERUPS=9、STAT_RANK_VALUE=115 等上限常量存在） | 参考同星级正常怪数值 |
| PKCS7/zlib 双重自校验 | 改 JSON 后必须完整走 重加密流程，任一字节错都解不开 | 复用 decrypt_save.py 补一个 encrypt 函数即可 |

> 注：以上为对单机本地存档格式的安全研究分析。
