# Neo Monsters 骨骼绑定与模型加载 — 逆向分析与网页复刻

本文记录原版游戏（Unity + il2cpp）如何在运行时组装 2D 骨骼怪物，以及网页端复刻所依据的规则。
所有结论均有出处：`libil2cpp.so` 反汇编、`data.unity3d` 原始字节、或对游戏自带 `BoxCollider2D` 基准的数值拟合。

## 1. 运行时装配链路

怪物预制体是"空壳骨架"——每个部件节点都有 `SpriteRenderer`，但预制体里 `m_Sprite` 是 **NULL**。
贴图完全由 `DataSprite` 在运行时从 TexturePacker 图集赋值。

```mermaid
flowchart TD
    A["Character.Start()"] --> B["把 Character.pixelsPerPoint<br/>写入每个子 DataSprite"]
    B --> C["DataSprite.CheckSprite(false, false)"]
    C --> D["DoCheckAtlas：按 spriteName<br/>取整张图集（TPAtlas）"]
    D --> E["DoCheckSprite：按 fname<br/>在 frames 里精确匹配帧"]
    E --> F["GetUnityRectForFrame<br/>只用 frame 矩形，做 y 轴翻转"]
    F --> G["Utils.GetPivotFromEnum<br/>SpriteAlignment → 归一化 pivot"]
    G --> H["Sprite.Create(tex, rect,<br/>pivot, pixelsPerUnit = ppp)"]
    H --> I["SpriteRenderer 按 m_SortingOrder 绘制"]
    A --> J["LoadAnimations → Animation.Play<br/>legacy clip 覆盖节点 local TRS"]
```

关键点：`Character.Start` 调用的是 `CheckSprite(false, false)`，因此 `AdjustPosition` / `AdjustRotation`
**都不执行**——图集的 `trimmed` / `spriteSourceSize` / `sourceSize` 元数据在运行时被刻意忽略。

## 2. DataSprite 序列化布局

字节级验证：按此布局解析，每条记录的消耗字节数与记录长度**完全相等**（全部 89,280 个实例）。

| 字段 | 类型 | 说明 |
|---|---|---|
| `m_Name` | string | 恒为空 |
| `spritePivot` | int | `UnityEngine.SpriteAlignment` |
| `spriteName` | string | **图集名**（如 `Cannonbeast02`），不是帧名 |
| `selectedFrame` | int | 编辑器下拉索引，运行时不读 |
| `fname` | string | **真正的帧名**（如 `body.png`） |
| `cachedObject` | PPtr + int | 12 字节指针 + `retainCount`（编辑期残留，无意义） |
| `customAlignment` | float × 2 | 仅当 pivot == Custom 时有效 |
| `useMipMapping` … `basePixelsPerPoint` | — | 末尾浮点是 pixelsPerUnit |

### 帧名必须用 `fname`，不能用节点名猜

反例：`Cannonbeast02` 的节点 `Body 1` 对应帧 `canon.png`；`Firecat01` 的节点 `body` 对应 `head.png`。
抽样统计：用 `fname` 解析成功率 **99.87%**，用 `节点名.lower()+".png"` 只有 **74.7%**。

## 3. Pivot 语义

`spritePivot` 就是 `UnityEngine.SpriteAlignment`，`Custom = 9` 时取 `customAlignment`：

| 值 | 名称 | 归一化 pivot (y 从**底边**起算) |
|---|---|---|
| 0 | Center | (0.5, 0.5) |
| 1 / 2 / 3 | TopLeft / TopCenter / TopRight | (0,1) / (0.5,1) / (1,1) |
| 4 / 5 | LeftCenter / RightCenter | (0,0.5) / (1,0.5) |
| 6 / 7 / 8 | BottomLeft / BottomCenter / BottomRight | (0,0) / (0.5,0) / (1,0) |
| 9 | Custom | `customAlignment` 原值 |

全库分布：Custom 占 83,879 个节点（95.4%），预设占 4,051 个（其中 Center 2,440、BottomCenter 868）。

## 4. 部件四边形尺寸 —— 最关键的一条

```
quad_width  = frame.w / pixelsPerPoint
quad_height = frame.h / pixelsPerPoint
left = -ax * quad_width           top = (1 - ay) * quad_height
```

`pixelsPerPoint` 来自 `Character.pixelsPerPoint`（`Character.Start` 会用它覆盖每个 DataSprite 的值）。
全库分布：**0.5 → 2,149 只**、1.5 → 925 只、1.0 → 574 只、0.75 → 8 只。

即超过半数怪物的部件需要放大 **2 倍**。忽略这一项，正是大量怪物"部件尺寸对、但摊得太开"的直接原因。

### 验证方法

45 个预制体带烘焙好的 `BoxCollider2D`，其 size/offset 就是游戏自己 `SetBoxCollider()` 算出的装配包围盒。
以此为基准拟合每只怪物的最佳倍率：

| 假设 | 与最佳拟合倍率的中位偏差 |
|---|---|
| `quad = frame_px` | 0.350 |
| `quad = frame_px / ppp` | **0.033** |

## 5. 层级、动画与绘制顺序

- **变换必须存 local**，由渲染端逐级合成。AnimationClip 的曲线会**替换**节点的 local TRS，
  因此预制体里被 clip 驱动的节点，其静态姿态只是编辑器残留值。
- **Clip 曲线路径相对于挂 `Animation` 组件的节点**，不是根节点。部分 rig 根节点上还有一个
  多余的 `Animator`，必须优先认 legacy `Animation`，否则路径会多出 `Animation/` 前缀。
- **绘制顺序 = `SpriteRenderer.m_SortingOrder`**，并列时用层级前序索引兜底。
  `Character.Start` 给整只怪物加一个统一偏移，所以组内相对顺序就是原始 sortingOrder。
- 无 `m_PPtrCurves`，即游戏没有换帧动画；但 `m_FloatCurves` 里有 `m_Color.a`（淡入淡出）
  和 `m_IsActive`（部件显隐），必须提取，否则该消失的部件会一直显示。

## 6. 数据来源

动画剪辑分布在两处，只读 `data.unity3d` 会漏掉大半：

```mermaid
flowchart LR
    A["data.unity3d"] -->|1,792 clips| C["tools/data/clips"]
    B["extracted/unitycache/<br/>idleanimations*, attackanimations*"] -->|4,375 clips| C
    C --> D["去重后 6,145 个唯一 clip"]
```

## 7. 工具链

| 脚本 | 作用 |
|---|---|
| `tools/extract/extract_rigs.py` | 从 `data.unity3d` 抽取 local 变换骨骼 + 帧名 + pivot + ppp + sortingOrder |
| `tools/extract/extract_clips.py` | 从两个来源抽取全部 clip，含 alpha / 显隐曲线 |
| `tools/build/prepare_site.py` | 组装 `build/site`，生成 catalog |

网页端实现见 `src/jsMain/kotlin/com/neomonsters/anim/MonsterPlayer.kt`。

## 8. 已知限制

- **514 只（14.4%）没有本地美术资源**：其贴图从未被游戏客户端下载，只存在于 CDN。
  骨骼与动画数据完整，站点对这些条目显示 `ART OFFLINE`。
- **3 个 clip 与其 rig 层级对不上**（`Mojifat01`、`Mojipilot01`、`Starmonster01`）：
  源数据本身的偏差，游戏里也是如此。
- `AutoScaleGameObject`（273 个预制体）在运行时按屏幕比例缩放 `Animation` 节点。
  它是均匀缩放，不影响相对装配，网页端按 1.0 处理。
