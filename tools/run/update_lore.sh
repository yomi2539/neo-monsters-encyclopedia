#!/usr/bin/env bash
# One-shot lore/review refresh: live server -> JSON -> pedia -> build/site.
#
# Chains every step needed to (re)pull 怪兽故事 (MonsterLoreList) and
# 怪兽分析 (MonsterReviewList) from the live game servers and apply them
# to the site. Idempotent: re-running refreshes the data in place.
#
# Usage:
#   bash tools/run/update_lore.sh                 # full refresh + rebuild site (no deploy)
#   bash tools/run/update_lore.sh --deploy        # refresh + rebuild + deploy (deploy.sh)
#   bash tools/run/update_lore.sh --keep-identity # reuse saved identity (may fail with Bad
#                                             #   Message once the server counter moves on;
#                                             #   default re-registers, which always works)
#   bash tools/run/update_lore.sh --no-fetch      # skip network; reconvert existing .response.txt
#
# Note: the server tracks a per-account message counter. A reused identity can
# hit 'Error:Bad Message:<n>' — just re-run without --keep-identity to mint a
# fresh account (registration is free and instant).
set -euo pipefail
cd "$(dirname "$0")/../.."

DEPLOY=0
KEEP=0
NOFETCH=0
for arg in "$@"; do
  case "$arg" in
    --deploy) DEPLOY=1 ;;
    --keep-identity) KEEP=1 ;;
    --no-fetch) NOFETCH=1 ;;
    *) echo "unknown option: $arg"; exit 2 ;;
  esac
done

if [ "$NOFETCH" -eq 0 ]; then
  echo "== 1/4 register (fresh identity) + fetch lore/review from live servers =="
  EXTRA=""
  if [ "$KEEP" -eq 1 ]; then EXTRA="--keep-identity"; fi
  python3 tools/live/register_and_fetch.py $EXTRA
else
  echo "== 1/4 skipped (--no-fetch) =="
fi

echo "== 2/3 convert server plists -> monster_lore.json / monster_analysis.json =="
python3 tools/live/convert_lore_review.py

echo "== 3/3 rebuild pedia + site =="
python3 tools/build/build_pedia.py
python3 tools/build/prepare_site.py

if [ "$DEPLOY" -eq 1 ]; then
  echo "== deploy =="
  bash tools/run/deploy.sh
else
  echo "== done. preview: python3 -m http.server -d build/site 8000   deploy: bash tools/run/deploy.sh =="
fi
