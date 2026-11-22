# Neo Monsters 网站内容更新手册

游戏服务器推送新资源后，把新内容同步到图鉴网站的完整流程。
所有步骤幂等：游戏没更新时重复执行是廉价 no-op。

## 日常操作（三条命令）

```bash
python3 tools/live/fetch_updates.py --dry-run   # 看看服务器有什么新东西
bash tools/run/update_site.sh                  # 全链路：拉取→提取→重建→部署
# 或者只构建不部署：
bash tools/run/update_site.sh --no-deploy
```

## 大版本 APK 更新（3.6 实操）

线上 CDN 与 APK 是两条独立的数据源：CDN 只给贴图/动画，`Monsters/Jobs/
Abilities.xml`、语言表和 atlas 仍在 APK 里。拿到新 `.apks` 后：

```bash
# 1. .apks -> base.apk -> data.unity3d
mkdir -p /tmp/opencode/apk36 && unzip -o "ref_apk/Neo Monsters_3.6(1).apks" -d /tmp/opencode/apk36
cd /tmp/opencode/apk36 && unzip -o base.apk assets/bin/Data/data.unity3d

# 2. 数据表/语言表/atlas（增量覆盖，不删除旧资产）
python3 tools/extract/extract_text_assets.py --data /tmp/opencode/apk35/assets/bin/Data/data.unity3d

# 3. 先提到临时目录，和 tools/data/rigs 逐个 diff，人工拦下已知陷阱后再应用
python3 tools/extract/extract_rigs.py --data /tmp/opencode/apk35/assets/bin/Data/data.unity3d --out /tmp/opencode/rigs35

# 4. 重提 clip 到临时目录，按 rig 校验路径后再挑选应用
python3 tools/extract/extract_clips.py --data /tmp/opencode/apk35/assets/bin/Data/data.unity3d --out /tmp/opencode/clips35

# 5. 重建 + 部署
python3 tools/build/build_pedia.py && python3 tools/build/prepare_site.py && bash tools/run/deploy.sh
```

要点：

* **不要直接 `rm -rf tools/data/rigs` 再全量覆盖**：新 APK 会删掉一些重复 atlas
  （如 3.5 删除了 436 个 `Foo04.json`，内容与 `Foo03.json` 相同），而旧 rig
  仍指向它们；`extract_text_assets.py` 的增量策略正是为此保留旧文件。
* **新 04 形态**：若 APK 不再提供 `Foo04.json`，把该 rig 的 `atlas` 指向
  `Foo03.json`、`canvas` 用 03 的尺寸，并校验 04 的所有帧名都在 03 atlas 里。
* **clip 也要按 rig 校验**：`extract_clips.py` 按名字取曲线最多的 clip，
  但 3.5 有少量名字互换/错挂（如 `Giraffegirl02/03`、`Giraffegirl04`、
  `Jerbo*`）。把 clip 的 `paths` 和 rig 的 `path` 集合求差，未匹配比例高的
  宁可保留旧 clip。
* **APK 版本同时是服务器版本**：升级后把
  `tools/live/pull_lore_analysis.py` 的 `GAME_VERSION` 改成新版本号，否则
  lore/analysis 注册会一直收到 `old`（见 `docs/server-lore-protocol.md`）。

### 3.6 实测记录（2026-11-14）

* 数据表增量：`new=13 changed=63`；新怪 `Cyberdragonlord01-04`、
  `Mummygirl01-04`、`Hydrangeaghostpurple01-04`（各 4 形态），另有
  `Earthangel*` / `Waterangel*` / `Silverdemon*` / `Hybriddino*` 的 atlas 和
  clip，但 APK 里没有对应 prefab，`extract_rigs` 不会产出 rig，站点暂不收录。
* `extract_rigs` 全量 diff 只有 28 个文件变化：12 个新 rig + 16 个改动的旧
  rig。其中：
  * `Acornmonster01` 新帧名（`bodynut/nuttop/eyesnut`）仍不在 atlas 里 → 保留旧 rig。
  * `Airangel04` / `ButterflygirlS04` / `Furrycutie04` / `Hornetgirl04` /
    `Icephoenix04` / `Pyramidgolemlord04` 新 rig 的 `atlas` 为空 → 保留旧的
    “03 atlas + 03 canvas”手工配置；`Airangel04` 额外补上 3.6 prefab 声明的
    `Airangel03.png` sheet（尺寸与 canvas 一致，已验证可渲染）。
  * `Catbride04` / `Placeholdermonstera03` / `Bossarcaneur04` 的 sheet 指向
    `.bytes`/兄弟图但缺 atlas 或属 ppp 陷阱 → 保留旧 rig。
  * `Robotbunny04`、`Stardemon04`：3.6 的 04 atlas 已等于 03（帧名齐全），
    新 rig 的 `sheet=03.png` 尺寸校验通过 → 采用新 rig。
  * `Hydrangeaghostpurple04`、`Mummygirl04` 的 04 atlas 缺失 → 按上条规则
    指向 03 atlas、canvas 用 03 尺寸（帧名 100% 命中）。
* clip 的坑与 3.5 相同且更明显：3.6 里 `Giraffegirl02/03/04`、`Starmonster01`
  （实为 Stardemon）、`Jerbogun01`/`Jerbosuit01`/`Jerbovisor01`（实为
  Catagent 家族）都发生了名字错挂，按 rig `path` 求交集后全部保留旧 clip。
  **但 alias 步骤依赖 `tools/data/rigs`**：新 rig 必须先落盘再重跑
  `extract_clips.py`，否则 `Cyberdragonlord04`、`Hydrangeaghostpurple04`、
  `Mummygirl04` 这类只能靠 prefab alias 生成的 clip 会缺失。
* CDN 更新包：`localization`、`monsterspritesheets92`（只含
  `ButterflygirlS01-03`）、`onlineassets9`、`onlineassetsgacha4`、
  `onlineassetshisland4`。当时新怪贴图尚未下发，`Cyberdragonlord01/02/04`、
  `Mummygirl01/02/04`、`Hydrangeaghostpurple04` 显示“素材未下载”；
  `Hydrangeaghostpurple01/02` 的 prefab 直接引用粉色同族贴图（atlas 与 pink
  完全相同），属正常现象。
* 2026-11-19 追加包：`monsterspritesheets92` 补发 `Cyberdragonlord01-03`
  贴图（04 自动沿用 03 图，尺寸与 canvas 完全一致），加上
  `onlineassetsgacha3` / `localization` 小更新。刷新后 art missing 14 → 11，
  `Cyberdragonlord01/02/04` 已上线；`Mummygirl01/02/04` 和
  `Hydrangeaghostpurple04` 仍缺贴图。

## 数据流总览

```mermaid
flowchart TD
    CDN["Neo Monsters CDN<br/>prd.neomonstersserver.com/event/neomon_release"] -->|"fetch_updates.py<br/>AssetBundles/Android/*"| FILES["extracted/unitycache/&lt;bundle&gt;/&lt;hash128&gt;/<br/>__data + __info"]
    APK["ref_apk/*.apk data.unity3d<br/>（一次性，已完成）"] --> RIGS["tools/data/rigs/*.json + tools/data/clips/*.json<br/>骨骼/动画/帧名（全量）"]
    APK --> TEXT["extracted/game_data/<br/>Monsters/Jobs/Abilities.xml + 语言表"]
    FILES -->|"extract_cache_sheets.py<br/>TextAsset PNG 导出"| CACHE["extracted/sheets/&lt;bundle&gt;/&lt;Stage&gt;.png"]
    CACHE -->|"补 null sheet 指针"| RIGS
    RIGS --> BP["build_pedia.py"]
    TEXT --> BP
    CLIPS["tools/data/clips/*.json<br/>待机/攻击动画"] --> BP
    BP --> PEDIA["tools/data/pedia/<br/>catalog.json + entries/"]
    PEDIA --> PS["prepare_site.py"]
    RIGS --> PS
    CACHE --> PS
    PS --> SITE["build/site/<br/>catalog.json + data/shard_*.json + sheets/ + JS bundle"]
    SITE -->|"deploy.sh (wrangler)"| CF["Cloudflare Pages<br/>neo-monsters.pages.dev"]
```

## 怪兽故事 / 怪兽分析刷新

故事（lore）与分析（analysis）不在 APK/CDN 里，由游戏服务器实时下发，
协议与工具链详见 **`docs/server-lore-protocol.md`**。日常刷新：

```bash
bash tools/run/update_lore.sh              # 注册新身份→拉取→转换→重建站点
bash tools/run/update_lore.sh --deploy     # 顺带部署
```

游戏上新怪物后，官方的故事/评测可能要过几天才写好——重跑一次
`update_lore.sh` 即可拿到最新版（脚本幂等，直接覆盖本地 JSON）。

## 各工具职责

| 工具 | 作用 | 输入 → 输出 |
|---|---|---|
| `tools/live/fetch_updates.py` | 从 CDN 拉取更新/新增的资源包 | `extracted/unitycache` 自更新 |
| `tools/extract/extract_cache_sheets.py` | 解包 UnityCache 里的 PNG；把 `tools/data/rigs` 里 `"sheet": null` 的条目指向新出现的贴图（仅当 PNG 尺寸与 atlas 画布一致） | `extracted/unitycache` → `extracted/sheets/` |
| `tools/extract/extract_text_assets.py` | 从 APK 的 `data.unity3d` 导出全部 TextAsset（数据表/语言表/atlas，增量覆盖） | `data.unity3d` → `extracted/game_data/` |
| `tools/extract/extract_rigs.py` | 从 `data.unity3d` 重提骨骼/atlas/sheet 指针 | → `tools/data/rigs/` |
| `tools/extract/extract_clips.py` | 从 `data.unity3d` + 动画 bundle 重提 idle/attack clip | → `tools/data/clips/` |
| `tools/build/build_pedia.py` | 从游戏数据表生成图鉴目录与详情（技能、进化、属性） | `extracted/game_data` + `tools/data/rigs` + `tools/data/clips` → `tools/data/pedia/` |
| `tools/build/render_portraits.py` | 合成立绘 WebP | ⚠️ 当前**前端未使用**（见下），更新流程可跳过 |
| `tools/build/prepare_site.py` | 组装静态站点（分片、catalog、sheets 拷贝） | → `build/site/` |
| `tools/run/deploy.sh` | Kotlin/JS 构建 + prepare_site + Cloudflare Pages 部署 | → 线上 |
| `tools/run/update_site.sh` | 上述 1→2→3→4 的一键编排 | — |
| `tools/run/update_lore.sh` | 故事/分析服务器刷新的一键编排 | 见 `docs/server-lore-protocol.md` |

## 更新机制逆向结论（libil2cpp.so / AssetBundleDownloader）

详见 `tools/re/ghidra/decompiled/save-network/AssetBundleDownloader*.c`（Ghidra 反编译，
用 `tools/re/ghidra/run_decomp.sh` 可随时重出）。

* **CDN 根**：`https://prd.neomonstersserver.com/event/neomon_release/AssetBundles`
* **清单**：`{CDN}/Android/Android` —— 标准 Unity AssetBundleManifest 包，
  内含全部 73 个 bundle 的 Hash128 与依赖关系
* **资源包**：`{CDN}/Android/<bundleName>`（无扩展名）
* **版本判定**：bundle 名 → 清单中的 Hash128 十六进制串
* **本地布局**：`extracted/unitycache/<bundleName>/<Hash128hex>/`（原设备布局为
  `UnityCache/Shared/...`，已整体迁入 `extracted/`），
  `__data` 为原始包字节，`__info` 为 4 行文本元数据：
  `-1\n<下载时刻 unix 秒>\n1\n__data\n`
* 游戏行为参考：同一 bundle 出现新 hash 时旧目录会被清掉
  （`CleanOrCreatePath`），`fetch_updates.py` 默认照做（`--keep-old` 可保留）

## 判定"这次更新有什么新内容"

方法一：直接看 fetch 输出的 `[new]` / `[updated]` 行。

方法二（历史对照，已被 fetch_updates 取代但仍然可用）：

```bash
diff -rq extracted/unitycache <另一份设备拷贝>/UnityCache/Shared | grep -v "__info"
```

只有 `__data` 差异和新增目录才算内容变化，`__info` 只是时间戳。

## 已知事项与坑

* **ART OFFLINE 的语义**：骨骼动画数据随 APK 全量分发（3629 个 stage 全有），
  但贴图按需下载。`artId: null` 的条目 = 该贴图从未被任何客户端下载过，
  只存在于 CDN。等游戏里出现该怪物后再跑本流程即可点亮。
* **属性横线显示 "—"**：上游 `Monsters.xml` 本身只录入了部分属性
  （如刚放出的怪只有 Speed）。不是流水线的 bug。
* **localization 包是增量补丁**：`extracted/unitycache/localization` 里的
  `Localizable_*.txt/.bytes` 每个只有几百字节，是服务器下发的少量新增/覆盖
  key（iOS .strings 格式）。`build_pedia.py` 目前读的是 APK 内的完整语言表
  （`extracted/game_data/`），**没有消费这个增量**——若某次更新改了技能文案，
  需要把增量 merge 进完整表后重跑 build_pedia（尚未实现自动化）。
* **数据表（Monsters/Jobs/Abilities.xml）不走 CDN**：它们在 APK 的
  `data.unity3d` 里。全新怪物上架时，即使贴图先到了，dex 编号、技能表也要
  等下一个 APK 版本才会有。
* **portraits 已废弃**：`render_portraits.py` 生成的 WebP 立绘没有被前端
  引用（页面用 rig+atlas+sheet 在 canvas 实时绘制）。`DESIGN.md` 第 8 节
  关于 portraits 的描述已过时，以本文档为准。
* **`--only monsterspritesheets`**：只想快速拿新怪物立绘时用它，
  onlineassets*/idleanimations* 等大包可以之后再说。
* **贴图高清重绘会炸掉共用该图的形态**：CDN 有时会把某张 sheet
  换成精确 2 倍尺寸的重绘版（如 3.4 的 `Bossarcaneur03` 132×1247→264×2494、
  `Ninetailfox03` 509×588→1018×1176）。旧 rig/atlas 照抄旧坐标，
  会跟新图错位导致立绘散架。修法：`extract_cache_sheets.py`
  只填 `sheet: null` 从不覆盖——先用新图覆盖旧路径，再把受影响的
  rig 从新 APK 重提（`extract_rigs.py --data <新data.unity3d> --only …`），
  核对 atlas 画布与 PNG 尺寸一致。
* **注意 `ppp`（Character.pixelsPerPoint）不同的共用形态**：
  `Bossarcaneur04`（ppp=3.0）与 `Bossarcane04`（ppp=1.5）是同一套
  transform 数字，前者必须配 2 倍像素的 HD 图才能拼出同样大小。
  提取器按尺寸匹配 sheet 时可能选中 APK 内低分辨率的 `.bytes`
  （如 `Bossarcane03.bytes`），导致半尺寸零件+原坐标=散架。
  此时应把该 rig 的 `sheet` 置空，让 `build_pedia.py` 走同 dex
  兄弟形态回退（`art via sibling`），用 HD 图渲染。
* **`sheet` 填充有尺寸闸门（2026-10-29）**：`extract_cache_sheets.py` 只在
  PNG 像素尺寸等于 atlas `meta.size`（±1px）时才填 `sheet: null`，否则保留
  null 并打印 `sheet skip: ...`。这是为 `Flowergirlblue04`、`Lifephoenix04`、
  `Ninetailfox04` 加的：它们的 03 贴图是 2x HD 重绘（`Lifephoenix03` 甚至有
  一张同名但完全无关的 `onlineassets` 图），硬填给 04 会让旧帧坐标配新图 →
  立绘散架。**不要手动给这三个 rig/skeleton 填 `sheet`**：它们的 04 atlas 是
  03 的半尺寸画布，仓库里没有尺寸匹配的 04 专用图，正确状态就是
  `sheet: null`，由 `build_pedia.py` 回退到 03 的完整 art。若以后真的下发了
  匹配尺寸的 04 图，闸门会自动放行，不需要改代码。
* **大版本后全量重提 rig 并逐个审计**：`extract_rigs.py`（不带 `--only`）
  重提全部 rig 到临时目录，与 `tools/data/rigs` diff 后逐个过目再应用。
  3.3→3.4 只有 24 个文件变化，其中多数是 `sheet` 重指向（好事），
  但有三类必须人工拦下：①新 rig 引用的帧在旧 atlas 里不存在
  （如 `Acornmonster01` 的 `bodynut.png`、`Robotbunny04`、`Stardemon04`——
  prefab 改了名但 atlas 没跟进，保持旧 rig 才能渲染）；
  ②新 rig 的 `atlas` 为空（如 `Furrycutie04`、`Hornetgirl04`——
  需手动指向兄弟 `03` 的 atlas 并把 `canvas` 补成 atlas 尺寸，
  否则 `prepare_site.py` 会直接剥掉该条目的 art）；
  ③`Bossarcaneur04` 这类 ppp 陷阱（见上条，保持 `sheet` 置空）。
  应用后跑全量校验：每个 `artId` 的 rig/atlas/sheet 文件存在、
  全部帧名在 atlas 里找得到、PNG 尺寸与 atlas 画布一致。

## 相关文档

* `docs/rig-pipeline.md` —— 骨骼装配/动画的完整逆向分析
* `docs/server-lore-protocol.md` —— 怪兽故事/分析的服务器协议 + 工具链
* `tools/re/ghidra/README.md` —— Ghidra 反编译环境用法
* `DESIGN.md` —— 网站设计系统（颜色/组件规范）
