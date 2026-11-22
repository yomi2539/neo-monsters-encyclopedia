#!/usr/bin/env python3
"""Live-verified client for the Neo Monsters master server (master.php).

Protocol reverse-engineered from libil2cpp.so 3.2.2 via Ghidra (tools/re/ghidra)
and verified against the live server:

  URL:  ServerURL + ContentURL  (GameSettings.plist; see extract in tools/)
        https://prd.neomonstersserver.com/master/neomon_release/hisland_unity/master.php
  GET   ?data=<EscapeURL(ToBase64ServerString(EncryptedBytesForFetchDictionary(args)))>

  args (exact field set/casing, from Utils$$EncryptedBytesForFetchDictionary +
       NetworkFetcher$$_PerformFetch_d__13 MoveNext):
        file      - e.g. "config/MonsterLoreList"      (caller)
        playerId  - PlayerPrefs "playerId"             (capital I!)
        sname     - UserSavedData.serverName           (only when non-empty)
        fname     - UserSavedData.friendName           (only when non-empty)
        ver       - GameSettings.appVersion            (always)
        la        - Localization.language              (always)
        msgindex  - monotonic counter, sent as STRING. The shard remembers the
                    highest value per account and rejects older ones with
                    Error:Bad Message:<n>; we use wall-clock seconds so reused
                    identities stay ahead (the live shard accepts this).

  Crypto: ZigZaJson.jsonEncode -> Rijndael-256-CBC (32B blocks, IV||ct, PKCS7)
          -> base64 -> ToBase64ServerString char-swap at position len-5.

  Response: base64 -> inverse swap -> CBC decrypt -> zlib (compressed=True).
            A transient plain `old` reply is retried; real config replies are
            validated as <msgindex>|<plist> before being returned.
"""
from __future__ import annotations

import argparse
import base64
import json
import os
import ssl
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import zlib
from pathlib import Path

try:
    from py3rijndael import Rijndael
except ImportError:
    Rijndael = None  # type: ignore[assignment]

ROOT = Path(__file__).resolve().parents[2]

KEY_HEX = "c0af34985a199845a24397d558f90c1bc0afa4983a199845b24397d758f9091b"
BLOCK = 32
BASE = "https://prd.neomonstersserver.com/master/neomon_release/hisland_unity/master.php"
UA = "UnityWebRequest/1.0"
SSL_CTX = ssl.create_default_context()
SSL_CTX.check_hostname = False
SSL_CTX.verify_mode = ssl.CERT_NONE

# The server can take >20s per config request under load (observed 2026-10-22,
# during the emergency PHP maintenance). 25s was too close to the wire.
DEFAULT_TIMEOUT = 60
RETRY_ATTEMPTS = 3
RETRY_DELAY = 3.0
GAME_VERSION = "3.6"

LOR_PATH = ROOT / "tools/data/pedia/monster_lore.json"
ANA_PATH = ROOT / "tools/data/pedia/monster_analysis.json"

# Identity written by register_and_fetch.py after a successful live registration.
# Contains: playerId, idfa, sname, fname, serverURL (the SHARD all config fetches go to).
IDENTITY_PATH = ROOT / "tools/data/pedia/server_identity.json"


def _load_identity() -> dict:
    """Return the registered identity dict, or {} when never registered."""
    try:
        if IDENTITY_PATH.exists():
            return json.loads(IDENTITY_PATH.read_text(encoding="utf-8"))
    except Exception:
        pass
    return {}


def _load_credentials() -> tuple[str, str, str, int]:
    """Return (playerId, sname, fname, last_msgindex) from the registered identity."""
    ident = _load_identity()
    pid = str(ident.get("playerId", ""))
    sname = str(ident.get("sname", ""))
    fname = str(ident.get("fname", ""))
    try:
        msgindex = int(ident.get("msgindex") or 0)
    except (TypeError, ValueError):
        msgindex = 0
    return pid, sname, fname, msgindex


def next_msgindex(previous: int, delta: int = 1) -> int:
    """Return a message index that is guaranteed to move forward.

    The shard remembers the highest msgindex it has seen for an account and
    rejects older values with `Error:Bad Message:<n>`. Wall-clock seconds are
    accepted by the server (verified against the live shard) and keep working
    even when an identity is reused, which the old hard-coded 1 did not.
    """
    return max(int(time.time()), previous + 1) + delta


def looks_like_plist(text: str) -> bool:
    """True when a config reply is a real `<msgindex>|<plist>` response.

    Transient server replies such as the plain `old` seen during the PHP
    maintenance must never be written to *.response.txt.
    """
    if not text or text.startswith(("error", "Error")):
        return False
    body = text.split("|", 1)[1] if "|" in text else text
    return "<?xml" in body[:200] and "<plist" in body[:1000]


# ------------------------------------------------------------------ crypto (game-identical)

def _xor(a: bytes, b: bytes) -> bytes:
    return bytes(x ^ y for x, y in zip(a, b))


def _encrypt_add_iv(plain: bytes, compress: bool = False) -> bytes:
    if compress:
        plain = zlib.compress(plain)
    key = bytes.fromhex(KEY_HEX)
    assert len(key) == BLOCK
    iv = os.urandom(BLOCK)
    pad = BLOCK - (len(plain) % BLOCK)
    padded = plain + bytes([pad]) * pad
    c = Rijndael(key, block_size=BLOCK)
    out: list[bytes] = []
    prev = iv
    for i in range(0, len(padded), BLOCK):
        enc = c.encrypt(_xor(padded[i : i + BLOCK], prev))
        out.append(enc)
        prev = enc
    return iv + b"".join(out)


def _decrypt_add_iv(data: bytes) -> bytes:
    key = bytes.fromhex(KEY_HEX)
    iv, ct = data[:BLOCK], data[BLOCK:]
    c = Rijndael(key, block_size=BLOCK)
    out: list[bytes] = []
    prev = iv
    for i in range(0, len(ct), BLOCK):
        out.append(_xor(c.decrypt(ct[i : i + BLOCK]), prev))
        prev = ct[i : i + BLOCK]
    p = b"".join(out)
    if p and 0 < p[-1] <= BLOCK and p[-p[-1] :] == bytes([p[-1]]) * p[-1]:
        p = p[: -p[-1]]
    return p


def _to_b64_server(data: bytes) -> str:
    b64 = base64.b64encode(data).decode()
    if len(b64) > 4:
        pos = len(b64) - 5
        o = ord(b64[pos])
        if o < 0x30:
            if o == 0x2B:
                o = 0x39
            elif o == 0x2F:
                o = 0x2B
            else:
                o -= 1
        elif o == 0x30:
            o = 0x7A
        elif o == 0x41:
            o = 0x2F
        elif o != 0x7A:
            o -= 1
        b64 = b64[:pos] + chr(o) + b64[pos + 1 :]
    return b64


def _from_b64_server(s: str) -> str:
    if len(s) > 4:
        pos = len(s) - 5
        o = ord(s[pos])
        if o == 0x2B:
            o = 0x2F
        elif o == 0x2F:
            o = 0x41
        elif o == 0x39:
            o = 0x2B
        elif o == 0x7A:
            o = 0x30
        else:
            o += 1
        s = s[:pos] + chr(o) + s[pos + 1 :]
    return s


# ------------------------------------------------------------------ fetch

def _decode_reply(raw: str) -> str:
    if raw.startswith(("error ", "Error ")):
        # plain-text error before crypto path ("error bad data: ..." echoes parsed args)
        return raw
    plain = _decrypt_add_iv(base64.b64decode(_from_b64_server(raw)))
    try:
        plain = zlib.decompress(plain)
    except zlib.error:
        pass
    return plain.decode("utf-8", errors="replace")


def _fetch_once(url: str, params: dict, timeout: int) -> str:
    if Rijndael is None:
        raise RuntimeError("py3rijndael not installed (pip install py3rijndael)")
    body = json.dumps(params, separators=(",", ":"), ensure_ascii=False)
    enc = _to_b64_server(_encrypt_add_iv(body.encode()))
    req = urllib.request.Request(url + "?data=" + urllib.parse.quote(enc, safe=""),
                                 headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=timeout, context=SSL_CTX) as r:
        raw = r.read().decode("utf-8", errors="replace")
    return _decode_reply(raw)


def _fetch_with_retry(url: str, params: dict, timeout: int,
                      attempts: int = RETRY_ATTEMPTS) -> str:
    """Retry network errors and the transient plain `old` reply.

    During the 2026-10 PHP maintenance the shard occasionally answered a
    perfectly valid request with a short plaintext `old` before serving it
    again a moment later. Treat that as transient instead of saving it.
    """
    last_exc: Exception | None = None
    text = ""
    for attempt in range(attempts):
        try:
            text = _fetch_once(url, params, timeout)
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            last_exc = exc
        else:
            if text.strip().lower() != "old":
                return text
            last_exc = None
        if attempt + 1 < attempts:
            time.sleep(RETRY_DELAY * (attempt + 1))
    if last_exc is not None:
        raise last_exc
    raise RuntimeError(f"server kept returning a transient reply: {text[:80]!r}")


def fetch_master(params: dict, timeout: int = DEFAULT_TIMEOUT) -> str:
    """Send one game-identical encrypted request; return the decrypted text."""
    return _fetch_with_retry(BASE, params, timeout)


def fetch_url(url: str, params: dict, timeout: int = DEFAULT_TIMEOUT) -> str:
    """Send one game-identical encrypted request to an arbitrary endpoint
    (master.php or a shard content.php); return the decrypted text."""
    return _fetch_with_retry(url, params, timeout)


def fetch_file(file_value: str, *, msgindex_delta: int = 1,
               timeout: int = DEFAULT_TIMEOUT) -> str:
    """Fetch one config file. Uses the registered shard (server_identity.json) when
    available — the game routes config fetches to ServerURL + ContentURL after
    registration redirects it from master.php to a shard server.

    IMPORTANT: a shard only serves identities registered on it. If you get
    'Error:blockOld', re-run register_and_fetch.py to mint a fresh identity."""
    pid, sname, fname, last_msgindex = _load_credentials()
    if not pid:
        raise RuntimeError("no server_identity.json — run tools/live/register_and_fetch.py first")
    params: dict = {"file": file_value, "playerId": pid, "ver": GAME_VERSION,
                    "la": "English",
                    "msgindex": str(next_msgindex(last_msgindex, msgindex_delta))}
    if sname:
        params["sname"] = sname
    if fname:
        params["fname"] = fname
    ident = _load_identity()
    if ident.get("serverURL"):
        url = ident["serverURL"] + "content/content.php"
        text = fetch_url(url, params, timeout=timeout)
    else:
        text = fetch_master(params, timeout=timeout)
    if not looks_like_plist(text):
        raise RuntimeError(f"unexpected reply for {file_value}: {text[:160]!r}")
    return text


# ------------------------------------------------------------------ main

def main() -> int:
    ap = argparse.ArgumentParser(description="Fetch lore/review lists from the live master server")
    ap.add_argument("files", nargs="*", default=["config/MonsterLoreList", "config/MonsterReviewList"])
    ap.add_argument("--probe", action="store_true", help="print server replies, write nothing")
    ap.add_argument("--timeout", type=int, default=DEFAULT_TIMEOUT)
    args = ap.parse_args()

    for i, f in enumerate(args.files):
        text = fetch_file(f, msgindex_delta=i + 1, timeout=args.timeout)
        out = ROOT / "tools/data/pedia" / (f.rsplit("/", 1)[-1] + ".response.txt")
        if args.probe:
            print(f"===== {f} =====")
            print(text[:3000])
        else:
            out.write_text(text, encoding="utf-8")
            print(f"[pull] {f} -> {out} ({len(text)} chars)")

    if not args.probe:
        print("[pull] done. Next: python3 tools/build/build_pedia.py && python3 tools/build/prepare_site.py")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
