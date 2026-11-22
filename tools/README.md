# tools/ —— 数据生产与逆向工具链

这里放**脚本 + 生成数据 + 逆向工程**，没有网站前端代码。整棵 `tools/`
（以及 `extracted/`、`files/`、`build/`）都通过 `.git/info/exclude` 排除，
所以不会进 git 提交，但**脚本里的相对路径是按现有层级写死的**，移动目录
必须同步改脚本。

## 目录职责

| 目录 | 内容 | 说明 |
|---|---|---|
| `extract/` | `extract_text_assets` `extract_rigs` `extract_clips` `extract_cache_sheets` `extract_ui_sprites` | 从 APK / `extracted/unitycache` 里抽原始数据 |
| `build/` | `build_pedia` `prepare_site` `render_portraits` `sync_terms` | 生成图鉴 JSON、组装 `build/site` |
| `live/` | `fetch_updates` `register_and_fetch` `pull_lore_analysis` `convert_lore_review` | CDN 更新与官方服务器（故事/评测）抓取 |
| `save/` | `decrypt_save` `edit_save` | 个人存档解密/修改（依赖 `py3rijndael`） |
| `run/` | `update_site.sh` `update_lore.sh` `deploy.sh` | 一键编排与 Cloudflare Pages 部署 |
| `data/rigs/` | 3687 个 `<Monster>.json` | 部件层级、局部变换、帧名、贴图 sheet 指针 |
| `data/clips/` | 7413 个 `<Monster>.json` | idle / attack 关键帧曲线 |
| `data/pedia/` | `catalog.json`、`entries/`、`monster_lore.json`、`monster_analysis.json`、`terms.json`、服务器原始响应 | 站点数据源 |
| `re/ghidra/` | Ghidra 工程、反编译脚本、`decompiled/*.c` | 见 `re/ghidra/README.md` |

## 数据流

```mermaid
flowchart LR
    APK["ref_apk/*.apk<br/>data.unity3d"] -->|extract_text_assets| GD["extracted/game_data"]
    APK -->|extract_rigs / extract_clips| RIGS["tools/data/rigs<br/>tools/data/clips"]
    CDN["官方 CDN"] -->|fetch_updates| UC["extracted/unitycache"]
    UC -->|extract_cache_sheets| SH["extracted/sheets"]
    SH -->|回填 sheet 指针| RIGS
    SERVER["官方 master.php"] -->|register_and_fetch| PEDIA["tools/data/pedia"]
    GD -->|build_pedia| PEDIA
    RIGS -->|build_pedia| PEDIA
    PEDIA -->|prepare_site| SITE["build/site"]
    RIGS -->|prepare_site| SITE
    SH -->|prepare_site| SITE
    SITE -->|deploy.sh| CF["Cloudflare Pages"]
```

日常只有一条主线：`fetch_updates → extract_cache_sheets → build_pedia →
prepare_site → deploy`，即 `bash tools/run/update_site.sh`。

## 常用命令

```bash
# 日常内容更新（拉取→提取→重建→部署）
bash tools/run/update_site.sh
bash tools/run/update_site.sh --no-deploy

# 故事/评测刷新（注册新身份→抓取→转换→重建）
bash tools/run/update_lore.sh

# 只重建站点
python3 tools/build/build_pedia.py && python3 tools/build/prepare_site.py

# 本地预览
python3 -m http.server -d build/site 8000
```

完整说明见 `docs/site-update.md`、`docs/rig-pipeline.md`、
`docs/server-lore-protocol.md`、`docs/save-decrypt.md`。

## 约定

- 脚本一律用 `pathlib` / `__file__` 推算仓库根，不要假设当前工作目录；
  `run/*.sh` 会先 `cd` 到仓库根再调用。
- `data/` 下的 JSON 是生成物，不要手改（`rigs` 里的 `sheet`/`atlas`
  路径由 `extract_rigs` / `extract_cache_sheets` 维护）。
- 旧版 `clips/`、`skeletons/`（`extract_animations.py` / `extract_skeletons.py`
  的产物）已被 `data/clips` + `data/rigs` 取代，已删除。
