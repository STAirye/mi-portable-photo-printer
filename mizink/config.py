"""Resolve the printer address and secret (token or keystream) from CLI/env/config file.

Precedence: explicit argument > environment variable > config file. The config file is
`$MIZINK_CONFIG` or `~/.config/mizink/config.json`::

    {"address": "F0:13:C1:3F:63:94", "token": "0123...."}

`token` is your printer's 12-byte miio token (24 hex chars); alternatively `keystream_file`
points to a file of >=928 raw keystream bytes recovered from a capture. Never commit either.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

from .crypto import Cipher

ENV_ADDRESS = "MIZINK_ADDRESS"
ENV_TOKEN = "MIZINK_TOKEN"
ENV_KEYSTREAM = "MIZINK_KEYSTREAM"
ENV_PORT = "MIZINK_PORT"


def _config_path() -> Path:
    return Path(os.environ.get("MIZINK_CONFIG",
                               Path.home() / ".config" / "mizink" / "config.json"))


def _load_file() -> dict:
    p = _config_path()
    if not p.is_file():
        return {}
    try:
        # utf-8-sig strips a UTF-8 BOM (Notepad) and pins UTF-8, never the locale
        # encoding. A broken config must be loud, not silently treated as missing:
        # "no key material" would send the user to GET_KEY.md when the real
        # problem is a typo or an encoding/BOM issue (F-12).
        data = json.loads(p.read_text(encoding="utf-8-sig"))
    except (ValueError, OSError) as e:
        raise SystemExit(f"invalid config at {p}: {e}") from e
    if not isinstance(data, dict):
        raise SystemExit(
            f"invalid config at {p}: expected a JSON object, got {type(data).__name__}"
        )
    return data


def resolve_address(cli_address: str | None = None) -> str:
    addr = cli_address or os.environ.get(ENV_ADDRESS) or _load_file().get("address")
    if not addr:
        raise SystemExit("no printer address: pass --address, set MIZINK_ADDRESS, or add it to the config file")
    return addr


def resolve_port(cli_port: str | None = None) -> str | None:
    """Serial port override for the Windows/Linux transport (else discovered from the MAC)."""
    return cli_port or os.environ.get(ENV_PORT) or _load_file().get("port") or None


def _cipher_from_token(token) -> Cipher:
    """Build the cipher from a token, failing cleanly on a malformed value."""
    if not isinstance(token, str) or len(token) != 24 or any(
        c not in "0123456789abcdefABCDEF" for c in token
    ):
        raise SystemExit("invalid token: must be exactly 24 hex characters")
    return Cipher.from_token(token)


def _cipher_from_keystream(ks_path) -> Cipher:
    """Build the cipher from a keystream file, failing cleanly if it is missing/short."""
    p = Path(ks_path).expanduser()
    if not p.is_file():
        raise SystemExit(f"keystream file not found: {ks_path}")
    data = p.read_bytes()
    if len(data) < 928:
        raise SystemExit(f"keystream file too short: {len(data)} bytes (need at least 928)")
    return Cipher.from_keystream(data)


def resolve_cipher(cli_token: str | None = None, cli_keystream: str | None = None) -> Cipher:
    fileconf = _load_file()
    token = cli_token or os.environ.get(ENV_TOKEN) or fileconf.get("token")
    if token:
        return _cipher_from_token(token)
    ks_path = cli_keystream or os.environ.get(ENV_KEYSTREAM) or fileconf.get("keystream_file")
    if ks_path:
        return _cipher_from_keystream(ks_path)
    raise SystemExit(
        "no key material: provide --token (see docs/GET_KEY.md), MIZINK_TOKEN, "
        "or a --keystream file recovered from a capture")
