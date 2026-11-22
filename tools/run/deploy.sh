#!/usr/bin/env bash
# Static deploy to Cloudflare Pages (no R2; assets served from Pages).
#
# Steps:
#   1. build the Kotlin/JS bundle
#   2. assemble catalog.json + assets into build/site (all public)
#   3. copy the bundle + static resources into build/site
#   4. deploy build/site to Cloudflare Pages
set -euo pipefail
cd "$(dirname "$0")/../.."

SKIP_DEPLOY=0
for arg in "$@"; do
  case "$arg" in
    --no-deploy|--local)
      SKIP_DEPLOY=1
      ;;
    -h|--help)
      echo "Usage: $0 [--no-deploy|--local]"
      echo "  Skip step 4 (wrangler pages deploy), only build + assemble site."
      exit 0
      ;;
    *)
      echo "Unknown argument: $arg" >&2
      exit 1
      ;;
  esac
done

echo "== build kotlin/js =="
./gradlew jsBrowserProductionWebpack

echo "== assemble site =="
python tools/build/prepare_site.py

echo "== copy bundle + resources into build/site =="
# neo-monsters.js is the webpack production bundle; index.html/styles.css are the
# static resources (kept in sync with src/jsMain/resources).
BUNDLE=build/kotlin-webpack/js/productionExecutable
RES=src/jsMain/resources
cp "$BUNDLE/neo-monsters.js" build/site/
cp "$RES/index.html" "$RES/styles.css" "$RES/app_icon.png" build/site/

if [ "$SKIP_DEPLOY" -eq 1 ]; then
  echo "== skip deploy to Cloudflare Pages (--skip-deploy) =="
else
  echo "== deploy to Cloudflare Pages =="
  # This host's IPv6 route to Cloudflare often black-holes; wrangler otherwise
  # spends 10s per address and fails auth with ConnectTimeout.
  NODE_OPTIONS="${NODE_OPTIONS:+$NODE_OPTIONS }--dns-result-order=ipv4first" \
    wrangler pages deploy build/site --project-name neo-monsters --branch=main
fi

echo "== done =="
