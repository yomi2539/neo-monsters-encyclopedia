#!/usr/bin/env python3
"""One-shot live pipeline: register a fresh server account, fetch ALL lore/review.

Reuses the crypto/request primitives from pull_lore_analysis.py — this file only
contains the registration step and orchestration.

Usage:
  python3 tools/live/register_and_fetch.py                 # register + fetch both lists
  python3 tools/live/register_and_fetch.py --keep-identity # reuse saved identity (no re-register)
  python3 tools/live/register_and_fetch.py --skip-fetch    # only register

After it finishes, run the converter and rebuild the site:
  python3 tools/live/convert_lore_review.py
  python3 tools/build/build_pedia.py && python3 tools/build/prepare_site.py
"""
from __future__ import annotations

import argparse
import base64
import datetime
import json
import sys
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import pull_lore_analysis as P  # noqa: E402

IDENTITY_PATH = P.IDENTITY_PATH
OUT_DIR = P.ROOT / "tools/data/pedia"


def register(timeout: int = P.DEFAULT_TIMEOUT) -> dict:
    """Register a fresh account exactly like the game's first launch.

    Reply format:  -9|<sname>|<fname>|<shard ServerURL>
    The shard URL is where ALL later config fetches (incl. MonsterLoreList) go.
    """
    player_id = uuid.uuid4().hex[:16]
    idfa = uuid.uuid4().hex[:32].upper()
    sd = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d %z")
    device = base64.b64encode(b"Handheld - SM-G991B").decode()
    params = {
        "idfa": idfa,
        "platform": "Android",
        "sd": sd,
        "device": device,
        "startPoint": "FreshUser",
        "reg": "Registration",
        "playerId": player_id,
        "msg": "2",
        "ver": P.GAME_VERSION,
        "la": "English",
    }
    reply = P.fetch_master(params, timeout=timeout)
    parts = reply.strip().split("|")
    if len(parts) != 4 or not parts[1].isdigit():
        raise RuntimeError(f"unexpected registration reply: {reply!r}")
    identity = {
        "playerId": player_id,
        "idfa": idfa,
        "sname": parts[1],
        "fname": parts[2],
        "serverURL": parts[3],
    }
    IDENTITY_PATH.write_text(json.dumps(identity, indent=2))
    print(f"[register] sname={identity['sname']} fname={identity['fname']}")
    print(f"[register] shard ServerURL={identity['serverURL']}")
    return identity


def fetch_from_shard(identity: dict, file_value: str, msgindex: int,
                     timeout: int = P.DEFAULT_TIMEOUT) -> str:
    """Fetch one config file from the registered shard server."""
    url = identity["serverURL"] + "content/content.php"
    params = {
        "file": file_value,
        "playerId": identity["playerId"],
        "sname": identity["sname"],
        "fname": identity["fname"],
        "ver": P.GAME_VERSION,
        "la": "English",
        "msgindex": str(msgindex),
    }
    text = P.fetch_url(url, params, timeout=timeout)
    if not P.looks_like_plist(text):
        raise RuntimeError(f"unexpected reply: {text[:160]!r}")
    return text

def main() -> int:
    ap = argparse.ArgumentParser(description="Register fresh account + fetch lore/review lists")
    ap.add_argument("--keep-identity", action="store_true",
                    help="reuse tools/data/pedia/server_identity.json instead of re-registering")
    ap.add_argument("--skip-fetch", action="store_true", help="only register, do not fetch")
    ap.add_argument("--probe", action="store_true", help="print replies, write no files")
    ap.add_argument("--timeout", type=int, default=P.DEFAULT_TIMEOUT)
    args = ap.parse_args()

    identity = None
    if args.keep_identity and IDENTITY_PATH.exists():
        identity = json.loads(IDENTITY_PATH.read_text(encoding="utf-8"))
        print(f"[identity] reusing sname={identity['sname']} shard={identity['serverURL']}")
    else:
        identity = register(args.timeout)

    if args.skip_fetch:
        return 0

    files = ["config/MonsterLoreList", "config/MonsterReviewList"]
    ok = True
    for i, f in enumerate(files):
        try:
            # Wall-clock msgindex: always ahead of any counter this account used
            # before, so --keep-identity cannot fall behind the shard.
            msgindex = P.next_msgindex(0, 1 + i)
            text = fetch_from_shard(identity, f, msgindex, timeout=args.timeout)
            out = OUT_DIR / (f.rsplit("/", 1)[-1] + ".response.txt")
            if not args.probe:
                out.write_text(text, encoding="utf-8")
                print(f"[fetch] {f} -> {out} ({len(text)} chars)")
            else:
                print(f"[fetch] {f} OK ({len(text)} chars); head: {text[:200]}")
        except Exception as e:  # noqa: BLE001
            print(f"[fetch] {f} FAILED: {e}")
            ok = False

    if ok and not args.probe:
        print("[done] Next: python3 tools/live/convert_lore_review.py && python3 tools/build/build_pedia.py")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
