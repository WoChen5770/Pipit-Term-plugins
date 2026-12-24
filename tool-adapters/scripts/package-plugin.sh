#!/usr/bin/env bash
set -euo pipefail

TOOL=""
VERSION=""
ARCHITECTURE="$(uname -m)"
SKIP_BUILD=0
OFFLINE=0

while [[ $# -gt 0 ]]; do
    case "$1" in
        --tool)
            TOOL="${2:-}"
            shift 2
            ;;
        --version)
            VERSION="${2:-}"
            shift 2
            ;;
        --architecture)
            ARCHITECTURE="${2:-}"
            shift 2
            ;;
        --skip-build)
            SKIP_BUILD=1
            shift
            ;;
        --offline)
            OFFLINE=1
            shift
            ;;
        *)
            echo "Unknown argument: $1" >&2
            exit 2
            ;;
    esac
done

case "$TOOL" in
    xshell|putty|winscp|filezilla|xftp|securecrt) ;;
    *)
        echo "Invalid or missing plugin tool." >&2
        exit 2
        ;;
esac

case "$ARCHITECTURE" in
    x86_64) ;;
    aarch64|arm64) ARCHITECTURE="aarch64" ;;
    *)
        echo "Unsupported macOS architecture: $ARCHITECTURE" >&2
        exit 2
        ;;
esac

SEMVER='^(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)(-(0|[1-9][0-9]*|[0-9]*[A-Za-z-][0-9A-Za-z-]*)(\.(0|[1-9][0-9]*|[0-9]*[A-Za-z-][0-9A-Za-z-]*))*)?(\+[0-9A-Za-z-]+(\.[0-9A-Za-z-]+)*)?$'
if [[ ! "$VERSION" =~ $SEMVER || ${#VERSION} -gt 64 ]]; then
    echo "Invalid plugin semantic version: $VERSION" >&2
    exit 2
fi

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PLUGIN_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"
TARGET="${ARCHITECTURE}-apple-darwin"
TARGET_DIR="${PLUGIN_ROOT}/target"
BINARY="${TARGET_DIR}/${TARGET}/release/pipit-${TOOL}"

if [[ "$SKIP_BUILD" -eq 0 ]]; then
    export PIPIT_PLUGIN_VERSION="$VERSION"
    CARGO_ARGS=(
        build
        --release
        --locked
        --manifest-path "${PLUGIN_ROOT}/Cargo.toml"
        --target "$TARGET"
        --target-dir "$TARGET_DIR"
        --bin "pipit-${TOOL}"
    )
    if [[ "$OFFLINE" -eq 1 || "${PIPIT_OFFLINE:-0}" == "1" ]]; then
        CARGO_ARGS+=(--offline)
    fi
    cargo "${CARGO_ARGS[@]}"
fi

if [[ ! -f "$BINARY" ]]; then
    echo "Launcher not found: $BINARY" >&2
    exit 1
fi

ARCH_LABEL="$ARCHITECTURE"
if [[ "$ARCHITECTURE" == "aarch64" ]]; then
    ARCH_LABEL="arm64"
fi
OUTPUT="${PLUGIN_ROOT}/dist/plugins/pipit-${TOOL}-${VERSION}-macos-${ARCH_LABEL}.pipit-plugin"
PYTHON_BIN="${PYTHON:-python3}"

"$PYTHON_BIN" "${SCRIPT_DIR}/package-plugin.py" \
    --platform macos \
    --tool "$TOOL" \
    --version "$VERSION" \
    --architecture "$ARCHITECTURE" \
    --executable "$BINARY" \
    --output "$OUTPUT"
