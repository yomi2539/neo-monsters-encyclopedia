#!/usr/bin/env python3
"""Auto-fetch Neo Monsters online-asset updates into extracted/unitycache.

Replaces the manual "play the game, then copy the app's data folder" step.
Everything here is reverse-engineered from libil2cpp.so (see
tools/re/ghidra/decompiled/save-network/AssetBundleDownloader.c and docs below).

How the game updates its assets (AssetBundleDownloader, 3.2.2):
  * CDN base      https://prd.neomonstersserver.com/event/neomon_release/AssetBundles/
  * manifest URL  {base}{platform}/{platform}      e.g. .../Android/Android
    -> a standard Unity AssetBundleManifest bundle: per-bundle Hash128 + deps
  * bundle URL    {base}{platform}/{bundleName}    (no file extension)
  * each request pins Hash128.Parse(hashesToUse[bundleName]), so Unity's cache
    stores it as  <persistentDataPath>/UnityCache/Shared/<bundleName>/<hash128hex>/
    with two files: __info (text metadata) and __data (raw bundle bytes).
  * __info format observed on-device (4 lines):
        -1
        <unix download timestamp>
        1
        __data

So an update check is:
  1. download the platform manifest bundle, parse AssetBundleManifest (UnityPy)
  2. for every bundle name compare manifest Hash128 vs local extracted/unitycache
  3. fetch bundles that are new or whose hash changed; rewrite their cache dirs

Examples:
  python3 tools/live/fetch_updates.py --dry-run          # show what would change
  python3 tools/live/fetch_updates.py                    # apply everything
  python3 tools/live/fetch_updates.py --only monsterspritesheets,onlineassets
  python3 tools/live/fetch_updates.py --skip-missing     # only update existing names

Requires: UnityPy (manifest parsing). Downloads use urllib from the stdlib.
"""
from __future__ import annotations

import argparse
import concurrent.futures as futures
import json
import shutil
import sys
import time
import urllib.request
from pathlib import Path

CDN = "https://prd.neomonstersserver.com/event/neomon_release/AssetBundles"
# The game caps concurrent size checks at 6 (MAX_CONCURRENT_SIZE_REQUESTS).
CONCURRENCY = 6
TIMEOUT = 120


def parse_args() -> argparse.Namespace:
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--cache", default="extracted/unitycache",
                    help="Unity asset-bundle cache root (default: extracted/unitycache)")
    ap.add_argument("--platform", default="Android",
                    help="asset bundle platform folder (default: Android)")
    ap.add_argument("--dry-run", action="store_true",
                    help="only print what would be downloaded")
    ap.add_argument("--only", default="",
                    help="comma-separated substrings; only touch matching bundle names")
    ap.add_argument("--skip-missing", action="store_true",
                    help="do not download bundle names absent from the local cache "
                         "(only refresh ones already there)")
    ap.add_argument("--keep-old", action="store_true",
                    help="keep superseded hash dirs instead of deleting them "
                         "(the game deletes them via CleanOrCreatePath)")
    return ap.parse_args()


def http_get(url: str) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": "UnityWebRequest/1.0"})
    with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
        return r.read()


def load_manifest(platform: str) -> tuple[dict[str, str], dict[str, list[str]]]:
    """Download {CDN}/{platform}/{platform} and parse the AssetBundleManifest.

    Returns ({bundleName: hash128hex}, {bundleName: [dependency names]}).
    """
    import UnityPy

    url = f"{CDN}/{platform}/{platform}"
    raw = http_get(url)
    env = UnityPy.load(raw)
    mf = next(o.read_typetree() for o in env.objects
              if o.type.name == "AssetBundleManifest")
    hashes: dict[str, str] = {}
    deps: dict[str, list[str]] = {}
    # Both lists are parallel (index, value) pairs.
    by_idx_n = dict(mf["AssetBundleNames"])
    by_idx_i = dict(mf["AssetBundleInfos"])
    for idx, name in by_idx_n.items():
        info = by_idx_i[idx]
        b = info["AssetBundleHash"]
        hexstr = "".join(f"{b[f'bytes[{k}]']:02x}" for k in range(16))
        hashes[name] = hexstr
        deps[name] = list(info.get("AssetBundleDependencies") or [])
    if len(hashes) != len(by_idx_n):
        sys.exit("error: manifest name/info count mismatch")
    return hashes, deps


def local_state(cache_dir: Path) -> dict[str, set[str]]:
    """Map bundleName -> set of hash dirs present under the cache root."""
    shared = cache_dir
    out: dict[str, set[str]] = {}
    if not shared.is_dir():
        return out
    for d in shared.iterdir():
        if d.is_dir():
            out[d.name] = {h.name for h in d.iterdir()
                           if h.is_dir() and (h / "__data").exists()}
    return out


def write_cache_entry(entry_dir: Path, data: bytes) -> None:
    """Write one Unity cache entry: __data (raw bundle) + __info (metadata)."""
    entry_dir.mkdir(parents=True, exist_ok=True)
    (entry_dir / "__data").write_bytes(data)
    ts = int(time.time())
    (entry_dir / "__info").write_text(f"-1\n{ts}\n1\n__data\n")


def main() -> int:
    args = parse_args()
    shared = Path(args.cache)

    only = [s for s in args.only.split(",") if s]
    def wanted(name: str) -> bool:
        return not only or any(s.lower() in name.lower() for s in only)

    print(f"fetching manifest {CDN}/{args.platform}/{args.platform} ...")
    remote, deps = load_manifest(args.platform)
    local = local_state(shared)
    print(f"manifest bundles : {len(remote)}")

    to_fetch: list[tuple[str, str, str]] = []   # (name, hash, reason)
    unchanged = 0
    for name, h in sorted(remote.items()):
        if not wanted(name):
            continue
        have = local.get(name, set())
        if h in have:
            unchanged += 1
            continue
        if not have and args.skip_missing:
            continue
        reason = "new" if not have else "updated"
        to_fetch.append((name, h, reason))

    skipped_missing = sum(1 for n in remote
                          if wanted(n) and not local.get(n) and args.skip_missing)
    untouched = sum(1 for n in remote if not wanted(n))

    total = 0
    print(f"up-to-date       : {unchanged}")
    print(f"to download      : {len(to_fetch)}"
          + (f"  (skipped missing: {skipped_missing})" if skipped_missing else "")
          + (f"  (filtered out: {untouched})" if untouched else ""))
    if args.dry_run or not to_fetch:
        for name, h, why in to_fetch:
            print(f"  [{why:7s}] {name} -> {h}")
        if args.dry_run:
            print("dry run: nothing written")
        return 0

    def fetch(job: tuple[str, str, str]) -> tuple[str, str, bool, str]:
        name, h, why = job
        url = f"{CDN}/{args.platform}/{name}"
        try:
            data = http_get(url)
        except Exception as e:  # noqa: BLE001
            return name, h, False, f"{type(e).__name__}: {e}"
        entry = shared / name / h
        tmp = shared / name / f".tmp-{h}"
        shutil.rmtree(tmp, ignore_errors=True)
        write_cache_entry(tmp, data)
        tmp.rename(entry)
        # Drop superseded entries for this bundle unless asked not to.
        if not args.keep_old:
            for old in (shared / name).iterdir():
                if old.is_dir() and old.name != h and not old.name.startswith("."):
                    shutil.rmtree(old, ignore_errors=True)
            for stale in (shared / name).glob(".tmp-*"):
                shutil.rmtree(stale, ignore_errors=True)
        mb = len(data) / 1e6
        return name, h, True, f"[{why}] {mb:.1f} MB"

    ok = fail = 0
    with futures.ThreadPoolExecutor(max_workers=CONCURRENCY) as pool:
        for name, h, good, msg in pool.map(fetch, to_fetch):
            if good:
                ok += 1
                print(f"  ok  {name}  {msg}")
            else:
                fail += 1
                print(f"  FAIL {name} ({h}): {msg}", file=sys.stderr)

    print(f"done: {ok} downloaded, {fail} failed, cache at {shared}")
    return 1 if fail else 0


if __name__ == "__main__":
    sys.exit(main())
