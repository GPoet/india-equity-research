"""Carry the Grok bot's sign-in between GitHub runs.

Grok swaps its refresh token for a new one every time it refreshes (about every six hours of
use), and the old one stops working. So the bot's sign-in lives in the site's Cloudflare KV
(key "bot-grok-auth", which the site's functions never read): each run pulls it, uses it, and
pushes the refreshed copy back. The first run seeds it from the GROK_AUTH_SEED secret.

Usage: python scripts/grok_auth.py pull|push|expire
("expire" marks the access token as expired, so the next request must refresh: a test.)
Env: CLOUDFLARE_API_TOKEN, CLOUDFLARE_ACCOUNT_ID, RESEARCH_KV_ID, optional GROK_AUTH_SEED.
Never prints the credential.
"""

from __future__ import annotations

import hashlib
import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

KEY = "bot-grok-auth"
AUTH = Path.home() / ".grok" / "auth.json"
MARK = Path.home() / ".grok" / ".pulled-sha"


def _url() -> str:
    return (
        f"https://api.cloudflare.com/client/v4/accounts/{os.environ['CLOUDFLARE_ACCOUNT_ID']}"
        f"/storage/kv/namespaces/{os.environ['RESEARCH_KV_ID']}/values/{urllib.parse.quote(KEY, safe='')}"
    )


def _call(method: str, body: bytes | None = None) -> bytes | None:
    req = urllib.request.Request(
        _url(),
        data=body,
        method=method,
        headers={"Authorization": f"Bearer {os.environ['CLOUDFLARE_API_TOKEN']}"},
    )
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            return resp.read()
    except urllib.error.HTTPError as exc:
        if exc.code == 404 and method == "GET":
            return None
        raise


def _valid(blob: bytes) -> bool:
    try:
        data = json.loads(blob)
    except ValueError:
        return False
    return isinstance(data, dict) and any(
        isinstance(v, dict) and v.get("refresh_token") for v in data.values()
    )


def pull() -> int:
    blob = _call("GET")
    source = "KV"
    if blob is None or not _valid(blob):
        print(
            "KV: no stored sign-in"
            if blob is None
            else f"KV: stored value unreadable ({len(blob)} bytes)"
        )
        seed = os.environ.get("GROK_AUTH_SEED", "").encode()
        if not _valid(seed):
            print("No Grok sign-in stored and no seed: X chatter will be skipped")
            return 0
        blob, source = seed, "seed"
    AUTH.parent.mkdir(parents=True, exist_ok=True)
    AUTH.write_bytes(blob)
    AUTH.chmod(0o600)
    # A copy from the seed is not in KV yet: leave no mark, so push stores it.
    if source == "KV":
        MARK.write_text(hashlib.sha256(blob).hexdigest())
    print(f"Grok sign-in restored from {source}")
    return 0


def push() -> int:
    if not AUTH.exists():
        print("No Grok sign-in on this runner; nothing to store")
        return 0
    blob = AUTH.read_bytes()
    if not _valid(blob):
        print("Grok sign-in on this runner is unreadable; leaving the stored one")
        return 1
    if MARK.exists() and MARK.read_text() == hashlib.sha256(blob).hexdigest():
        print("Grok sign-in unchanged")
        return 0
    _call("PUT", blob)
    print("Refreshed Grok sign-in stored")
    return 0


def expire() -> int:
    data = json.loads(AUTH.read_bytes())
    for v in data.values():
        if isinstance(v, dict) and "expires_at" in v:
            v["expires_at"] = "2000-01-01T00:00:00.000000Z"
    AUTH.write_text(json.dumps(data))
    print("Access token marked expired")
    return 0


if __name__ == "__main__":
    sys.exit({"pull": pull, "push": push, "expire": expire}[sys.argv[1]]())
