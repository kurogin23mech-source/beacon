#!/usr/bin/env bash
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$REPO_ROOT"

PYTHON_VERSION="${PYTHON_VERSION:-3.12}"
PLATFORM="${PLATFORM:-manylinux2014_x86_64}"
PIP="${PIP:-python3 -m pip}"

STAGE_DIR="dist/lambda-stage"
ZIP_PATH="dist/beacon-lambda.zip"
REQUIREMENTS="server/requirements-lambda.txt"

if [ ! -f "$REQUIREMENTS" ]; then
  echo "error: $REQUIREMENTS not found" >&2
  exit 1
fi

echo "→ cleaning $STAGE_DIR and $ZIP_PATH"
rm -rf "$STAGE_DIR" "$ZIP_PATH"
mkdir -p "$STAGE_DIR" dist

echo "→ installing dependencies (python=$PYTHON_VERSION, platform=$PLATFORM)"
$PIP install \
  --target "$STAGE_DIR" \
  --requirement "$REQUIREMENTS" \
  --platform "$PLATFORM" \
  --python-version "$PYTHON_VERSION" \
  --only-binary=:all: \
  --upgrade \
  --quiet

echo "→ copying server/ and lib/"
mkdir -p "$STAGE_DIR/server" "$STAGE_DIR/lib"
cp -R server/. "$STAGE_DIR/server/"
cp -R lib/. "$STAGE_DIR/lib/"

find "$STAGE_DIR" -type d -name "__pycache__" -exec rm -rf {} + 2>/dev/null || true
find "$STAGE_DIR" -type f -name "*.pyc" -delete 2>/dev/null || true

echo "→ creating $ZIP_PATH"
( cd "$STAGE_DIR" && zip -rq "../../$ZIP_PATH" . )

SIZE_BYTES=$(stat -f%z "$ZIP_PATH" 2>/dev/null || stat -c%s "$ZIP_PATH" 2>/dev/null)
SIZE_MB=$(( SIZE_BYTES / 1024 / 1024 ))
echo "✓ built $ZIP_PATH (${SIZE_MB} MB)"
echo ""
echo "next: in beacon-cloud, set lambda_zip_path to this file and apply terraform."
