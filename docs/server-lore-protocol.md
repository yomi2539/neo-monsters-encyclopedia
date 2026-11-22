# 怪兽故事 / 怪兽分析：服务器协议与工具链

逆向 + 实测得出的完整结论。游戏客户端（Neo Monsters 3.5, libil2cpp.so）从
ZigZagame 的服务器拉取**怪兽故事**（`config/MonsterLoreList`）和**怪兽分析**
（`config/MonsterReviewList`）；本文记录协议全貌、本地工具链和故障排查。

## 结论速览

| 项 | 值 |
|---|---|
| 注册端点 | `https://prd.neomonstersserver.com/master/neomon_release/hisland_unity/master.php` |
| 配置端点 | 注册返回的 **shard** URL + `content/content.php`（见下） |
| 请求方式 | `GET ?data=<EscapeURL(ToBase64ServerString(EncryptedBytes(args)))>` |
| 加密 | Rijndael-**256-CBC**（32 字节块，非标准 AES），`IV||密文`，PKCS7 |
| 客户端版本 | `ver=3.5`（`pull_lore_analysis.GAME_VERSION`） |
| 超时/重试 | 默认 60s，网络错误或瞬时 `old` 回复重试 3 次（2026-10 维护后单次请求可达 ~50s） |
| 密钥 | `c0af34985a199845a24397d558f90c1bc0afa4983a199845b24397d758f9091b`（hex → 32 字节） |
| 混淆 | base64 之后**倒数第 5 个字符**做一次字符交换（`ToBase64ServerString`） |
| 响应 | base64 → 反交换 → CBC 解密 → zlib 解压 → UTF-8 plist XML |
| 故事数据 | `arguments.monsterLoreList`：90 个怪兽 × 10 语言 |
| 分析数据 | `arguments.monsterReviewList`：591 个怪兽的官方英文评测 |

反编译依据：`tools/re/ghidra/run_decomp.sh`（Ghidra headless）输出在
`tools/re/ghidra/decompiled/main/`；关键类：`RemoteFetcherComponent`、`NetworkFetcher`、
`Utils`（EncryptedBytesForFetchDictionary / ToBase64ServerString）、`EasyAES`、
`DataReporterComponent`（注册）。

## 协议细节

### 1. 注册（首次启动 / 全新账号）

游戏向 **master.php** 发送：

```json
{
  "idfa": "<32位大写hex，每安装一次重新随机>",
  "platform": "Android",
  "sd": "2026-09-03 +0800",           // 首次游玩时间
  "device": "<base64(设备型号)>",      // 如 base64("Handheld - SM-G991B")
  "startPoint": "FreshUser",
  "reg": "Registration",
  "playerId": "<16位hex，安装时随机生成>",
  "msg": "2",
  "ver": "3.5",
  "la": "English"
}
```

成功响应（明文，`|` 分隔）：

```
-9|<sname>|<fname>|https://prd.neomonstersserver.com/shard/neomon_release/hisland_unity/
```

- `sname` / `fname` 是服务器分配的账号 ID（写入存档的 `serverName`/`friendName`）
- **第 4 段是 shard URL** —— 后续所有配置拉取都发到这里，不是 master.php！
  （这是我们最初所有请求失败的根本原因）

### 2. 配置拉取（含 MonsterLoreList / MonsterReviewList）

向 `shardURL + content/content.php` 发送：

```json
{
  "file": "config/MonsterLoreList",    // 或 config/MonsterReviewList
  "playerId": "<注册时的 playerId>",
  "sname": "<注册返回的 sname>",
  "fname": "<注册返回的 fname>",
  "ver": "3.5",
  "la": "English",
  "msgindex": "1792673943"             // 字符串！单调递增（工具用当前 unix 秒）
}
```

**字段名大小写是坑**：是 `playerId`（大写 I），不是 `playerid`。
发错大小写服务器会回复 `Error:something wrong mysqli or sname are empty`。

### 3. 加密/解密流程（与游戏逐字节一致）

```
请求:  jsonEncode(args) → Rijndael256-CBC 加密(IV||ct, PKCS7) → base64 → 末5字符交换 → URL编码
响应:  base64 → 末5字符反交换 → CBC 解密 → zlib 解压 → plist XML
```

字符交换规则（`Utils$$ToBase64ServerString`，作用于 base64 串的 `len-5` 位置）：

| 原字符 | 换成 |
|---|---|
| `+` (0x2B) | `9` (0x39)（请求方向） / `/` (0x2F)（响应方向） |
| `/` (0x2F) | `+`（请求方向） / `A` (0x41)（响应方向） |
| `0` (0x30) | `z` (0x7A) |
| `z` (0x7A) | `0` |
| 其他 | ASCII -1（请求）/ +1（响应） |

### 4. 设备绑定（Error:blockOld 的由来）

服务器把账号绑定到**注册时的 idfa + playerId 组合**。用存档里的
`sname/fname` 配一个不匹配的 `playerId` 请求，服务器回复：

```
Error:blockOld
```

游戏内弹窗文案即「检测到你在不同设备上游玩」。**解法：不冒充旧账号，
直接像游戏全新安装那样注册一个新账号**（`register_and_fetch.py` 干的事）。

### 5. `old` 回复（2026-10 维护后观察到，3.5 升级后复现）

有两种含义：①服务器瞬时繁忙/状态未就绪；②**客户端版本过期**。2026-10-23
3.5 上线后，仍用 `ver=3.4` 注册会稳定返回加密的 `old`——把
`pull_lore_analysis.GAME_VERSION` 改成 `3.5` 后立即恢复。无论哪种情况，
`old` 都不是配置内容，绝不能写进 `*.response.txt`。
`pull_lore_analysis` 现在会把它当作可重试的瞬时错误（3 次、指数退避），
并在保存前校验回复必须是 `<msgindex>|<?xml ... <plist>`。

## 本地工具链

```mermaid
flowchart LR
    REG["register_and_fetch.py<br/>注册新账号→shard→拉取两个 plist"] --> RESP["tools/data/pedia/*.response.txt<br/>(MonsterLoreList / MonsterReviewList)"]
    RESP --> CV["convert_lore_review.py<br/>plist→JSON，占位符展开，多语言映射"]
    CV --> LORE["monster_lore.json<br/>87 条 × 10 语言"]
    CV --> ANA["monster_analysis.json<br/>591 条官方评测"]
    LORE --> BP["build_pedia.py<br/>并入每个图鉴条目详情"]
    ANA --> BP
    BP --> PS["prepare_site.py → build/site/data/shard_*.json"]
    US["update_lore.sh<br/>一键编排 1→4"] -.-> REG
    US -.-> CV
    US -.-> BP
```

| 工具 | 作用 | 备注 |
|---|---|---|
| `tools/live/pull_lore_analysis.py` | 协议实现库：加密、交换、请求、解密 | 被 `register_and_fetch.py` import；也可单独 `--probe` |
| `tools/live/register_and_fetch.py` | 注册新账号 + 从 shard 拉取两个 plist | 输出 `tools/data/pedia/*.response.txt` + `server_identity.json` |
| `tools/live/convert_lore_review.py` | plist → JSON；`{Placeholder}` 经 `Renderable*NameKey` 展开为可读名 | 故事与分析都无条件用服务器数据覆盖 |
| `tools/build/build_pedia.py` | 把 lore/analysis 并入图鉴条目 | 自动尝试 `lore[语言]` 兜底 `zh`/`en`；无官方评测则不显示分析 |
| `tools/build/prepare_site.py` | 组装 `build/site/` | |
| `tools/run/update_lore.sh` | 上述全部的一键编排 | `--deploy` 加部署，`--no-fetch` 跳网络 |

### 常用命令

```bash
# 全量刷新（默认每次注册全新身份 → 拉取 → 转换 → 重建站点）
bash tools/run/update_lore.sh

# 只想用现有 response.txt 重建（不打服务器）
bash tools/run/update_lore.sh --no-fetch

# 复用上次身份（省一次注册；身份过期报 Bad Message 时去掉此参数重跑）
bash tools/run/update_lore.sh --keep-identity

# 预览 / 部署
wrangler pages dev
```

> **为什么默认每次都注册新身份**：服务器给每个账号记录了一个消息计数器，
> 旧版本跨会话复用身份会收到 `Error:Bad Message:<n>`。现在 `msgindex` 改用
> unix 秒（单调递增），`--keep-identity` 也能正常工作；默认仍注册新身份，
> 与游戏全新安装的行为一致，同时可绕开设备绑定。

### 数据文件

| 文件 | 内容 |
|---|---|
| `tools/data/pedia/MonsterLoreList.response.txt` | 服务器原始 plist（1.0 MB，加密响应已解） |
| `tools/data/pedia/MonsterReviewList.response.txt` | 服务器原始 plist（0.6 MB） |
| `tools/data/pedia/server_identity.json` | 最近一次注册的身份（playerId/sname/fname/shard URL） |
| `tools/data/pedia/monster_lore.json` | 87 条 × {en, zh, Japanese, ...}，**100% 服务器官方文本**（转换脚本无条件覆盖，不保留任何手写内容） |
| `tools/data/pedia/monster_analysis.json` | 591 官方 + 生成条目 |

## 故障排查

| 现象 | 原因 | 解法 |
|---|---|---|
| `Error:something wrong mysqli or sname are empty` | 字段名 `playerid`（小写）或没带 `sname/fname` | 用 `pull_lore_analysis.fetch_url`，字段照抄本文 §2 |
| `Error:blockOld` | 身份与注册时不匹配（服务器设备绑定） | 重跑 `register_and_fetch.py` 注册新身份 |
| `error bad data: ...`（回显参数） | 加密后参数 PHP 解析失败（字段序/值非法） | 检查 JSON 是否多余字段（如把注册字段混进配置请求） |
| `Error:Bad Message:<n>` | msgindex 必须大于服务器记录值（每账号一个计数器，服务器记住上次的值） | 工具已改用 unix 秒；仍失败时用全新身份（`update_lore.sh` 默认行为） |
| 解密后只有 `old` | 客户端版本过期（APK 升级后服务器拒绝旧 `ver`），或服务器瞬时繁忙/状态未就绪 | 先把 `pull_lore_analysis.GAME_VERSION` 改成新 APK 的版本（3.4→3.5 就是这样修的）；版本正确时再手动重跑。切勿把 `old` 当 plist 保存 |
| 请求超时 | 维护后单次请求偶发 30–50s | 默认超时已提高到 60s；仍超时可 `--timeout 120` |
| 解密失败 / 乱码 | 交换方向用错（请求 vs 响应规则不同） | 用 `_to_b64_server` / `_from_b64_server`，别手写 |
| `py3rijndael not installed` | 缺依赖 | `pip install py3rijndael` |

## 覆盖率现状（2026-10-22 维护后复验）

- **接口未变**：`master.php` 注册、shard `content/content.php` 配置拉取、
  加密/字符交换、请求字段全部照旧；PHP 紧急维护后仅观察到**请求变慢**
  （单次 7–50s）和极偶发的瞬时 `old` 回复。
- **数据未变**：服务器仍为 87 条故事、591 条官方评测；与维护前本地快照
  逐字节一致。
- **怪兽故事**：87 条 × 10 语言（英/简中/繁中/日/韩/法/德/意/西）
  → 网站图鉴 87 个条目 100% 覆盖。文本**全部来自服务器官方数据**。
- **怪兽分析**：服务器官方评测 591 条全量应用；没有官方评测的怪兽
  不显示分析区块（不再生成占位文本）。
- 网站前端语言回退：`lore[当前语言] → zh → en`；
  分析 `analysis[当前语言] → en`（英文时显示 `EN` 徽标）

## 反编译定位索引

| 关注点 | 位置 |
|---|---|
| 配置拉取入口 | `RemoteFetcherComponent$$UpdateConfigurationIfOutOfDate`（tools/re/ghidra/decompiled/main/RemoteFetcherComponent.c ~5843） |
| lore/review 的 file 值 | 同文件 ~3670-3835（StringLiteral 11478/11479 → `config/MonsterLoreList` / `config/MonsterReviewList`） |
| 请求字段集合 | `Utils$$EncryptedBytesForFetchDictionary` + `NetworkFetcher$$_PerformFetch_d__13` MoveNext（sname/fname 仅在非空时加入） |
| 加密/交换 | `Utils$$ToBase64ServerString`、`EasyAES$$EncryptBytes/DecryptBytes`（Rijndael blocksize=32） |
| 注册流程 | `DataReporterComponent$$HandleFetchResults`（idfa/platform/se/devtype → reportSave.php → `-9|sname|fname|shardURL`） |
| 设备绑定判定 | 服务器端；客户端表现为 `blockOld` 弹窗（「不同设备」文案在语言表） |
