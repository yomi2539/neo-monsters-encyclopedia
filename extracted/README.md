# extracted/ —— 从游戏包体拆出的原始数据

按**来源和用途**分层：APK 原包、游戏数据表、CDN 图集、逆向工程、参考素材。
整个目录不进 git（`.git/info/exclude`），可以随时删掉后用 `tools/extract/`
重新生成（`re/` 除外，重新导入 Ghidra 很慢）。

## 目录结构

| 目录 | 大小 | 内容 | 谁读它 |
|---|---|---|---|
| `game_data/` | 111M | `Monsters.xml`、`Jobs.xml`、`Abilities.xml`、各语言 `Localizable_*`、TexturePacker 图集元数据 | `build_pedia`、`extract_cache_sheets`、`extract_rigs` |
| `sheets/` | 1.7G | 从 `unitycache/` 拆出的 PNG 图集：怪物 spritesheet、背景、音乐、onlineassets、本地化 | `prepare_site`（站点美术的唯一来源） |
| `unitycache/` | 899M | 游戏下载缓存原包：`<bundle>/<hash128>/__data`（Unity AssetBundle，压缩）+ `__info`；含动画、图集、localization 增量 | `extract_cache_sheets`、`extract_clips`、`fetch_updates` 自更新 |
| `apk_raw/` | 213M | APK 原包拆出的未处理文件：`data_unity3d.bin`、`libil2cpp-33.so`、`global-metadata-33.dat`、`resources.resource`、`sharedassets0.resource`、`GameSettings.plist` | 无（重新提取时的输入） |
| `re/il2cpp_dump/` | 162M | Il2CppDumper 输出：`dump.cs`、`il2cpp.h`、`script.json`、`stringliteral.json`、`DummyDll/`、`bin/.../libil2cpp.so` | Ghidra 符号恢复、查方法签名 |
| `reference/` | 106M | 参考素材：`buff_icons/`、`ui_sprites/`、`buff_defs_with_icons.*` | 无（人工参考，站点不用） |

## 数据流

```mermaid
flowchart LR
    APK["ref_apk/*.apk"] -->|extract_text_assets| GD["game_data/"]
    APK -->|解包| RAW["apk_raw/"]
    RAW -->|Il2CppDumper| RE["re/il2cpp_dump/"]
    RE -->|Ghidra| GH["tools/re/ghidra/decompiled/"]
    UC["unitycache/"] -->|extract_cache_sheets| SH["sheets/"]
    GD --> PEDIA["tools/data/pedia"]
    SH --> SITE["build/site"]
```

## 注意

- `game_data/` 不能整个删掉重提取：新 APK 可能删掉旧 atlas，而旧 rig 仍指向
  它们，`extract_text_assets.py` 的增量覆盖策略正是为此保留旧文件
  （见 `docs/site-update.md`）。
- `sheets/` 与 `game_data/` 里的路径会被写进 `tools/data/rigs/*.json`
  的 `sheet` / `atlas` 字段，改名必须同步改 rig 数据。
- `unitycache/` 与 `sheets/` 是同一批美术的两个阶段：前者是压缩原包（含动画包、
  localization 增量），后者是从中拆出的 PNG。**站点构建只读 `sheets/`**，但
  `unitycache/` 是离线重抽的唯一来源（CDN 只服务当前在架的 hash），不要随手删。
- `re/il2cpp_dump/` 与 `tools/re/ghidra/projects/` 是配套的：工程里已恢复的
  符号来自这里的 `script.json`，换版本时两者要一起换。
- Ghidra 用法、反编译产物说明见 `tools/re/ghidra/README.md`。
