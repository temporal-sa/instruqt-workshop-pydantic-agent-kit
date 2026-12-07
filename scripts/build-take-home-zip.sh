#!/bin/bash
# Build the clean take-home workshop zip archive served by the Instruqt Download tab (port 8000).
#
# Usage:
#   ./scripts/build-take-home-zip.sh [OUTPUT_DIR] [SOURCE_ROOT]
#
# Defaults:
#   OUTPUT_DIR  = <SOURCE_ROOT>/dist
#   SOURCE_ROOT = repository root (parent of scripts/)
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SOURCE_ROOT="${2:-$(cd "${SCRIPT_DIR}/.." && pwd)}"
SOURCE_ROOT="$(cd "${SOURCE_ROOT}" && pwd)"
OUTPUT_DIR="${1:-${SOURCE_ROOT}/dist}"
mkdir -p "${OUTPUT_DIR}"
OUTPUT_DIR="$(cd "${OUTPUT_DIR}" && pwd)"

ZIP_NAME="vendorgate-workshop.zip"
STAGE_ROOT="$(mktemp -d)"
cleanup() {
    rm -rf "${STAGE_ROOT}"
}
trap cleanup EXIT

STAGE_DIR="${STAGE_ROOT}/vendorgate-workshop"
mkdir -p "${STAGE_DIR}" "${OUTPUT_DIR}"

for item in pyproject.toml uv.lock .python-version README.md vendorgate exercises tests; do
    if [ ! -e "${SOURCE_ROOT}/${item}" ]; then
        echo "ERROR: Required take-home item missing: ${SOURCE_ROOT}/${item}" >&2
        exit 1
    fi
    cp -R "${SOURCE_ROOT}/${item}" "${STAGE_DIR}/"
done

# Strip any Python bytecode or pytest caches so the archive is pristine
find "${STAGE_DIR}" \( -name "__pycache__" -o -name ".pytest_cache" \) -type d -exec rm -rf {} +
find "${STAGE_DIR}" -name "*.pyc" -type f -delete

rm -f "${OUTPUT_DIR}/${ZIP_NAME}"
(
    cd "${STAGE_ROOT}"
    zip -qr "${OUTPUT_DIR}/${ZIP_NAME}" vendorgate-workshop
)

if [ -f "${SOURCE_ROOT}/downloads/index.html" ]; then
    cp "${SOURCE_ROOT}/downloads/index.html" "${OUTPUT_DIR}/index.html"
fi

echo "Built take-home archive: ${OUTPUT_DIR}/${ZIP_NAME}"
