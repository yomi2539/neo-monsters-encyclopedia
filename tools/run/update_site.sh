#!/usr/bin/env bash
# One-shot site content update: game CDN -> extracted/unitycache -> extracted/sheets -> build/site.
#
# Chains every step needed after a game content update:
#   1. tools/live/fetch_updates.py         download changed/new bundles from the CDN
#                                     into extracted/unitycache (skips you playing
#                                     the game + copying the data dir)
#   2. tools/extract/extract_cache_sheets.py  dump new PNG sheets into extracted/sheets/
#                                     and fill null "sheet" fields in
#                                     tools/data/rigs/*.json
#   3. tools/build/build_pedia.py           rebuild catalog.json + per-entry details
#                                     (artId flips from null once art exists)
#   4. bash tools/run/deploy.sh           kotlin bundle + prepare_site.py +
#                                     Cloudflare Pages deploy
#                                     (skipped with --no-deploy)
#
# Every step is idempotent, so re-running on an unchanged game is a cheap no-op.
#
# Usage:
#   bash tools/run/update_site.sh                 # full update + deploy
#   bash tools/run/update_site.sh --no-deploy     # stop before deploying
#   bash tools/run/update_site.sh --only monsterspritesheets      # forwarded to both
#   bash tools/run/update_site.sh --dry-run       # fetch step does a dry run
# Everything after a standalone '--' is forwarded verbatim to the python steps:
#   bash tools/run/update_site.sh -- --skip-missing --keep-old
set -euo pipefail
cd "$(dirname "$0")/../.."

DEPLOY=1
PASS_ARGS=()
while [ $# -gt 0 ]; do
	case "$1" in
	--no-deploy) DEPLOY=0 ;;
	--) shift
		while [ $# -gt 0 ]; do PASS_ARGS+=("$1"); shift; done
		break ;;
	*) PASS_ARGS+=("$1") ;;
	esac
	shift
done

echo "== 1/4 fetch game updates from CDN =="
python3 tools/live/fetch_updates.py "${PASS_ARGS[@]}"

echo "== 2/4 extract sheets + patch rig sheet pointers =="
python3 tools/extract/extract_cache_sheets.py "${PASS_ARGS[@]}"

echo "== 3/4 rebuild pedia catalog =="
python3 tools/build/build_pedia.py

if [ "$DEPLOY" -eq 1 ]; then
	echo "== 4/4 assemble site + deploy =="
	bash tools/run/deploy.sh
else
	echo "== 4/4 skipped (--no-deploy); to preview locally:"
	echo "   python3 tools/build/prepare_site.py && python3 -m http.server -d build/site 8000"
fi

echo "== update complete =="
