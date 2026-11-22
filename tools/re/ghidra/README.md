# libil2cpp.so 反编译环境（Neo Monsters 3.2.2）

用 Ghidra 12.1.3 无头模式 + Il2CppDumper 输出的符号，把
`extracted/re/il2cpp_dump/bin/lib/arm64-v8a/libil2cpp.so`（ARM64, stripped）
反编译成伪 C++ 代码。

反编译产物统一放在本目录的 `decompiled/` 下，不再散落到 `extracted/`。

## 目录结构

```mermaid
flowchart LR
    C[libil2cpp.so] -->|run_import.sh<br/>analyzeHeadless -import| B[projects/NeoMonsters.rep]
    S[script.json<br/>Il2CppDumper] -->|run_restore.sh<br/>Il2CppRestore.java| B
    B -->|run_decomp.sh<br/>Il2CppDecomp.java| D["decompiled/save-network/*.c<br/>存档 / 网络 / 战斗数值"]
    B -->|run_decomp.sh<br/>Il2CppDecomp.java| E["decompiled/main/*.c<br/>其余核心类"]
```

- `scripts/TuneAnalyzers.java` — 关闭超慢分析器（Decompiler Parameter ID 等）
- `scripts/Il2CppRestore.java` — 读 `script.json`：创建函数、按 IL2CPP 命名重命名
  （`Class$$Method`）、标注字符串字面量。可选 `--sig` 应用函数签名（需先导入 il2cpp.h 类型）
- `scripts/Il2CppDecomp.java` — 按名字模式批量反编译，按类分文件输出伪 C++
- `projects/` — Ghidra 工程（`NeoMonsters.rep` + 0 字节 `NeoMonsters.gpr` 标记文件，
  数 GB，勿提交 git）
- `decompiled/save-network/` — 存档加解密、AssetBundle 下载、Buff/伤害计算等
  `docs/` 引用的证据代码
- `decompiled/main/` — 其余核心类（图鉴、战斗流程等）
- `logs/` — 导入/恢复/反编译的历史日志
- `run_import.sh` — 首次导入 + 分析（一次性，耗时约 1~3 小时）
- `run_restore.sh` — 在已分析工程上恢复 IL2CPP 符号（导入之后单独跑）
- `run_decomp.sh` — 之后随时批量导出反编译代码（每次几分钟）

## 用法

已完成导入与分析后，直接：

```bash
cd tools/re/ghidra

# 看有哪些匹配（不反编译）
./run_decomp.sh decompiled/save-network damage -list

# 反编译所有名字含 damage / elemental 的函数 → decompiled/save-network/*.c
./run_decomp.sh decompiled/save-network damage elemental

# 核心数值公式
./run_decomp.sh decompiled/main calculatestatmaxvalue maxvalueforstat
```

模式是**大小写无关的子串匹配**，匹配对象是恢复后的函数名
（如 `Monster$$CalculateStatMaxValue`、`DamageDealingAbilityComponent$$ApplyDamage`）。
输出按 `$` 前面的类名分组，一个类一个 `.c` 文件，外加 `_index.txt` 清单。

## 从零重建（换机器/删库后）

```bash
./run_import.sh          # tmux 里跑，tail -f logs/import_analyze.log 盯进度
./run_restore.sh         # 导入完成后再恢复符号
```

## 注意

- 得到的是 **Ghidra 生成的伪 C**，不是原始 C++/C# 源码；参数名/类型要靠
  `--sig` + il2cpp.h 类型导入才完整（当前默认只恢复名字，可读性已足够定位逻辑）。
- 类结构和方法签名直接看 `extracted/re/il2cpp_dump/dump.cs`（18MB 文本）更快。
- 分析日志里的 `LSDACallSiteTable ERROR` 是 stripped ELF 的已知噪音，无害。
- `projects/*.gpr` 是 Ghidra 工程标记文件（0 字节），与 `.rep` 目录必须同级；
  只搬 `.rep` 会导致工程打不开。
