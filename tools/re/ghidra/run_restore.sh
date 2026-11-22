#!/usr/bin/env bash
# PHASE 2/2: restore IL2CPP symbols into the ALREADY-ANALYZED libil2cpp.so.
# Requires phase 1 (run_import.sh) to have completed.
# Usage: ./run_restore.sh
set -u
PROJ_DIR="$(cd "$(dirname "$0")" && pwd)"
REPO="$(cd "$PROJ_DIR/../../.." && pwd)"
GHIDRA="${GHIDRA:-/home/yomi2539/.local/share/ghidra_12.1.3_PUBLIC/support/analyzeHeadless}"
JSON="$REPO/extracted/re/il2cpp_dump/script.json"

export _JAVA_OPTIONS="-Xmx2200m -Xms512m"

mkdir -p "$PROJ_DIR/projects" "$PROJ_DIR/logs"

exec "$GHIDRA" "$PROJ_DIR/projects" NeoMonsters \
	-process libil2cpp.so \
	-noanalysis \
	-scriptPath "$PROJ_DIR/scripts" \
	-postScript Il2CppRestore.java "$JSON" \
	>> "$PROJ_DIR/logs/import_analyze.log" 2>&1
