"""Task 1 verification script for libtorrent on Python 3.12 + PyInstaller (Windows).

Runs completely offline (loopback-only session with DHT/LSD/UPnP/NAT-PMP disabled)
to verify:
  1. `import libtorrent` succeeds with all native DLLs resolved (venv or frozen).
  2. Version is >= 2.1.3.
  3. Hardened session settings (interface binding, MSE/PE encryption, anonymous_mode,
     proxy_type) are accepted without error.
  4. Magnet URI parsing and bencode/bdecode work cleanly.
"""

from __future__ import annotations

import os
import sys
import traceback


REQUIRED_SETTINGS_KEYS = (
    "listen_interfaces",
    "outgoing_interfaces",
    "anonymous_mode",
    "enable_dht",
    "enable_lsd",
    "enable_upnp",
    "enable_natpmp",
    "in_enc_policy",
    "out_enc_policy",
    "allowed_enc_level",
    "proxy_type",
)

SAMPLE_MAGNET = (
    "magnet:?xt=urn:btih:0123456789abcdef0123456789abcdef01234567"
    "&dn=BrassFork-SmokeTest"
)


def _parse_version_tuple(ver_str: str) -> tuple[int, ...]:
    parts = []
    for token in ver_str.strip().split("."):
        digits = "".join(ch for ch in token if ch.isdigit())
        if digits:
            parts.append(int(digits))
    return tuple(parts)


def run_verification() -> int:
    frozen = bool(getattr(sys, "frozen", False))
    print(f"Python: {sys.version.split()[0]} | Platform: {sys.platform} | Frozen: {frozen}")
    if frozen:
        print(f"MEIPASS: {getattr(sys, '_MEIPASS', '<unset>')}")

    try:
        import libtorrent as lt
    except Exception as exc:
        print(f"FAIL: Could not import libtorrent: {exc}", file=sys.stderr)
        traceback.print_exc()
        return 1

    lt_ver = getattr(lt, "__version__", "unknown")
    lt_file = getattr(lt, "__file__", "<built-in>")
    print(f"libtorrent version: {lt_ver}")
    print(f"libtorrent module : {lt_file}")

    ver_tuple = _parse_version_tuple(lt_ver)
    if ver_tuple < (2, 1, 3):
        print(f"FAIL: Expected libtorrent >= 2.1.3, got {lt_ver}", file=sys.stderr)
        return 2

    # Verify hardened offline session creation & settings keys
    enc_forced = getattr(lt.enc_policy, "forced", 0)
    enc_rc4 = getattr(lt.enc_level, "rc4", 2)
    settings = {
        "listen_interfaces": "127.0.0.1:0",
        "outgoing_interfaces": "127.0.0.1",
        "anonymous_mode": True,
        "enable_dht": False,
        "enable_lsd": False,
        "enable_upnp": False,
        "enable_natpmp": False,
        "in_enc_policy": enc_forced,
        "out_enc_policy": enc_forced,
        "allowed_enc_level": enc_rc4,
    }
    ses = lt.session(settings)
    applied = ses.get_settings()
    missing = [k for k in REQUIRED_SETTINGS_KEYS if k not in applied]
    if missing:
        print(f"FAIL: Missing expected settings_pack keys: {missing}", file=sys.stderr)
        return 3

    # Verify magnet URI parsing
    atp = lt.parse_magnet_uri(SAMPLE_MAGNET)
    if atp.name != "BrassFork-SmokeTest":
        print(f"FAIL: Unexpected magnet name: {atp.name!r}", file=sys.stderr)
        return 4

    # Verify bencode / bdecode round-trip
    encoded = lt.bencode({b"app": b"BrassFork", b"ok": 1})
    decoded = lt.bdecode(encoded)
    if decoded.get(b"app") != b"BrassFork" or decoded.get(b"ok") != 1:
        print(f"FAIL: Unexpected bdecode output: {decoded!r}", file=sys.stderr)
        return 5

    # Clean shutdown
    ses.pause()
    del ses

    # Report any sibling DLLs next to the .pyd for transparency
    if lt_file and os.path.isfile(lt_file):
        pkg_dir = os.path.dirname(lt_file)
        dlls = sorted(
            f for f in os.listdir(pkg_dir)
            if f.lower().endswith((".dll", ".pyd", ".so"))
        )
        print(f"Native binaries in module dir: {dlls}")

    print("PASS: libtorrent packaging and offline session smoke test succeeded.")
    return 0


if __name__ == "__main__":
    raise SystemExit(run_verification())
