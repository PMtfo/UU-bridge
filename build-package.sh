#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
VERSION="$(tr -d '[:space:]' < "$SCRIPT_DIR/VERSION")"
OUTPUT="${1:-$SCRIPT_DIR/dist/uu-pi-remote-${VERSION}.tar.gz}"
TMP_DIR="$(mktemp -d "${TMPDIR:-/tmp}/uu-pi-package.XXXXXX")"
trap 'rm -rf "$TMP_DIR"' EXIT

mkdir -p "$(dirname "$OUTPUT")"
cp "$SCRIPT_DIR/VERSION" "$TMP_DIR/VERSION"
cp "$SCRIPT_DIR/pi-bridge.py" "$TMP_DIR/pi-bridge.py"
cp "$SCRIPT_DIR/com.uu.pi-bridge.plist.in" "$TMP_DIR/com.uu.pi-bridge.plist.in"
cp "$SCRIPT_DIR/install-remote.sh" "$TMP_DIR/install-remote.sh"
chmod 755 "$TMP_DIR/install-remote.sh" "$TMP_DIR/pi-bridge.py"
(cd "$TMP_DIR" && shasum -a 256 VERSION pi-bridge.py com.uu.pi-bridge.plist.in install-remote.sh > manifest.sha256)
COPYFILE_DISABLE=1 tar -czf "$OUTPUT" -C "$TMP_DIR" VERSION pi-bridge.py com.uu.pi-bridge.plist.in install-remote.sh manifest.sha256

echo "PACKAGE=$OUTPUT"
echo "VERSION=$VERSION"
shasum -a 256 "$OUTPUT"
