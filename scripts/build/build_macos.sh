#!/usr/bin/env bash
set -euo pipefail

ENVIRONMENT="${1:-production}"
ARCH="${2:-aarch64-apple-darwin}"
REQUIRE_SIGNED="${REQUIRE_SIGNED:-false}"

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
cd "$REPO_ROOT"

echo "==> Verifying contracts parity"
python3 packages/contracts/scripts/generate_contracts.py --check

echo "==> Building frozen macOS sidecar ($ARCH)"
python3 scripts/build/build_sidecar.py --target "$ARCH"

if [[ "$ENVIRONMENT" == "staging" ]]; then
  CONFIG_OVERLAY="src-tauri/tauri.staging.conf.json"
else
  CONFIG_OVERLAY="src-tauri/tauri.bundle.conf.json"
fi

echo "==> Building Ivy Desktop ($ENVIRONMENT / $ARCH) via Tauri"
pnpm --filter @ivy/desktop tauri build --target "$ARCH" --config "$CONFIG_OVERLAY" --bundles dmg,app

BUNDLE_DIR="$REPO_ROOT/apps/desktop/src-tauri/target/$ARCH/release/bundle"
OUT_DIR="$REPO_ROOT/dist-release/macos-$ARCH"
mkdir -p "$OUT_DIR"

DMG_FILE="$(find "$BUNDLE_DIR/dmg" -maxdepth 1 -name '*.dmg' | head -n 1 || true)"
if [[ -z "$DMG_FILE" ]]; then
  echo "ERROR: No .dmg artifact produced under $BUNDLE_DIR/dmg" >&2
  exit 1
fi

cp -f "$DMG_FILE" "$OUT_DIR/"
STAGE_DMG="$OUT_DIR/$(basename "$DMG_FILE")"

if [[ -n "${APPLE_SIGNING_IDENTITY:-}" ]]; then
  echo "==> Signing DMG and verifying Gatekeeper assessment"
  codesign --force --sign "$APPLE_SIGNING_IDENTITY" --timestamp "$STAGE_DMG"
  if [[ -n "${APPLE_NOTARY_KEYCHAIN_PROFILE:-}" ]]; then
    xcrun notarytool submit "$STAGE_DMG" --keychain-profile "$APPLE_NOTARY_KEYCHAIN_PROFILE" --wait
    xcrun stapler staple "$STAGE_DMG"
  elif [[ "$REQUIRE_SIGNED" == "true" ]]; then
    echo "ERROR: APPLE_NOTARY_KEYCHAIN_PROFILE required when REQUIRE_SIGNED=true" >&2
    exit 1
  fi
  spctl --assess --type open --context context:primary-signature --verbose "$STAGE_DMG"
elif [[ "$REQUIRE_SIGNED" == "true" ]]; then
  echo "ERROR: APPLE_SIGNING_IDENTITY is missing for signed production build" >&2
  exit 1
fi

(cd "$OUT_DIR" && shasum -a 256 *.dmg > SHA256SUMS.txt)
echo "==> macOS release artifacts written to $OUT_DIR"
