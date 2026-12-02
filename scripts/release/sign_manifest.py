#!/usr/bin/env python3
"""Generate and Ed25519-sign Ivy's latest.json update manifest for release artifacts."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

RUNTIME_ROOT = Path(__file__).resolve().parents[2] / "services" / "agent-runtime"
sys.path.insert(0, str(RUNTIME_ROOT))

from ivy.updates.manager import sign_manifest_payload  # noqa: E402


def _sha256(path: Path) -> tuple[str, int]:
    data = path.read_bytes()
    return hashlib.sha256(data).hexdigest(), len(data)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--version", required=True, help="SemVer release version (e.g. 0.1.0)")
    parser.add_argument("--channel", choices=["staging", "stable"], default="stable")
    parser.add_argument("--base-url", required=True, help="HTTPS base URL hosting artifacts")
    parser.add_argument("--release-notes", required=True, help="Release notes summary")
    parser.add_argument("--windows-exe", type=Path, default=None)
    parser.add_argument("--macos-arm64-dmg", type=Path, default=None)
    parser.add_argument("--macos-x64-dmg", type=Path, default=None)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()

    priv_key = os.getenv("IVY_UPDATE_SIGNING_PRIVATE_KEY", "").strip()
    if not priv_key:
        raise RuntimeError("IVY_UPDATE_SIGNING_PRIVATE_KEY environment variable is required.")
    if not args.base_url.startswith("https://"):
        raise ValueError("Update artifact base URL must use https://")

    platforms: dict[str, dict[str, Any]] = {}
    base = args.base_url.rstrip("/")

    if args.windows_exe and args.windows_exe.is_file():
        digest, size = _sha256(args.windows_exe)
        platforms["windows-x86_64"] = {
            "url": f"{base}/{args.windows_exe.name}",
            "sha256": digest,
            "size_bytes": size,
            "installer_kind": "nsis",
            "artifact_signature_b64": None,
        }

    if args.macos_arm64_dmg and args.macos_arm64_dmg.is_file():
        digest, size = _sha256(args.macos_arm64_dmg)
        platforms["macos-aarch64"] = {
            "url": f"{base}/{args.macos_arm64_dmg.name}",
            "sha256": digest,
            "size_bytes": size,
            "installer_kind": "dmg",
            "artifact_signature_b64": None,
        }

    if args.macos_x64_dmg and args.macos_x64_dmg.is_file():
        digest, size = _sha256(args.macos_x64_dmg)
        platforms["macos-x86_64"] = {
            "url": f"{base}/{args.macos_x64_dmg.name}",
            "sha256": digest,
            "size_bytes": size,
            "installer_kind": "dmg",
            "artifact_signature_b64": None,
        }

    if not platforms:
        raise RuntimeError("At least one platform installer file must exist to build manifest.")

    payload: dict[str, Any] = {
        "schema_version": "1.0.0",
        "version": args.version.lstrip("v"),
        "channel": args.channel,
        "published_at": datetime.now(UTC).isoformat(),
        "release_notes": args.release_notes,
        "platforms": platforms,
    }
    payload["signature_b64"] = sign_manifest_payload(payload, priv_key)

    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    print(f"Wrote signed update manifest -> {args.output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
