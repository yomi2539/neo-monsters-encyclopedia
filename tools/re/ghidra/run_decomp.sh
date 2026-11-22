#!/usr/bin/env bash
# Batch-decompile functions from the analyzed libil2cpp.so into pseudo-C files.
#
# Usage:
#   ./run_decomp.sh <outputDir> <pattern> [<pattern>...] [-list] [-exact]
#
# Patterns are case-insensitive substrings matched against restored function
# names (e.g. "Monster$$CalculateStatMaxValue"). Output is grouped one .c file
# per class into <outputDir>, plus _index.txt.
# With -exact each pattern is an exact class name (trailing "$$" ignored),
# which is what you want when passing a generated class list.
#
# Examples (run from tools/re/ghidra):
#   ./run_decomp.sh decompiled/save-network assetbundledownloader filecache
#   ./run_decomp.sh decompiled/main damage elemental
#   ./run_decomp.sh decompiled/main gacha -list
#   ./run_decomp.sh decompiled/main -exact $(cat classes.txt)
set -euo pipefail
PROJ_DIR="$(cd "$(dirname "$0")" && pwd)"
GHIDRA="${GHIDRA:-/home/yomi2539/.local/share/ghidra_12.1.3_PUBLIC/support/analyzeHeadless}"

export _JAVA_OPTIONS="-Xmx4g"

LOG="$PROJ_DIR/logs/decomp.log"
mkdir -p "$PROJ_DIR/projects" "$PROJ_DIR/logs"

"$GHIDRA" "$PROJ_DIR/projects" NeoMonsters \
	-process libil2cpp.so \
	-noanalysis \
	-scriptPath "$PROJ_DIR/scripts" \
	-postScript Il2CppDecomp.java "$@" >> "$LOG" 2>&1
tail -5 "$LOG" | grep "Il2CppDecomp" || tail -5 "$LOG"
