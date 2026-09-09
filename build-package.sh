#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
VERSION="$(tr -d '[:space:]' < "$SCRIPT_DIR/VERSION")"
OUTPUT="${1:-$SCRIPT_DIR/dist/uu-pi-remote-${VERSION}.tar.gz}"
TMP_DIR="$(mktemp -d "${TMPDIR:-/tmp}/uu-pi-package.XXXXXX")"
trap 'rm -rf "$TMP_DIR"' EXIT

PACKAGE_FILES=(
    VERSION
    pi-bridge.py
    com.uu.pi-bridge.plist.in
    install-remote.sh
    install-client.sh
    uu-task.py
    uu-flow.py
    configs/README.md
    configs/targets.controller.json
    configs/targets.lz-mini.json
    configs/targets.en-air.json
    configs/targets.zh-air.json
)

mkdir -p "$(dirname "$OUTPUT")"
for file in "${PACKAGE_FILES[@]}"; do
    mkdir -p "$TMP_DIR/$(dirname "$file")"
    cp "$SCRIPT_DIR/$file" "$TMP_DIR/$file"
done
chmod 755 "$TMP_DIR/install-remote.sh" "$TMP_DIR/install-client.sh" "$TMP_DIR/pi-bridge.py" "$TMP_DIR/uu-task.py" "$TMP_DIR/uu-flow.py"
(cd "$TMP_DIR" && shasum -a 256 "${PACKAGE_FILES[@]}" > manifest.sha256)
COPYFILE_DISABLE=1 tar -czf "$OUTPUT" -C "$TMP_DIR" "${PACKAGE_FILES[@]}" manifest.sha256

echo "PACKAGE=$OUTPUT"
echo "VERSION=$VERSION"
shasum -a 256 "$OUTPUT"
