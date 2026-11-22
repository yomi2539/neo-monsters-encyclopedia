#!/usr/bin/env bash
# PHASE 1/2: import libil2cpp.so into Ghidra + auto-analysis (tuned, low-RAM).
# Symbol restore is a separate phase: run_restore.sh
set -u
PROJ_DIR="$(cd "$(dirname "$0")" && pwd)"
REPO="$(cd "$PROJ_DIR/../../.." && pwd)"
GHIDRA="${GHIDRA:-/home/yomi2539/.local/share/ghidra_12.1.3_PUBLIC/support/analyzeHeadless}"
SO="$REPO/extracted/re/il2cpp_dump/bin/lib/arm64-v8a/libil2cpp.so"

export _JAVA_OPTIONS="-Xmx2200m -Xms512m"

mkdir -p "$PROJ_DIR/projects" "$PROJ_DIR/logs"

exec "$GHIDRA" "$PROJ_DIR/projects" NeoMonsters \
	-import "$SO" \
	-scriptPath "$PROJ_DIR/scripts" \
	-preScript TuneAnalyzers.java \
	>> "$PROJ_DIR/logs/import_analyze.log" 2>&1
