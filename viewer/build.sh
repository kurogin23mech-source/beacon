#!/usr/bin/env bash
set -euo pipefail

cd "$(dirname "$0")"
OUT="${OUT:-dist}"
NAME="beacon-view"

VERSION="$(sed -n 's/^__version__ = "\(.*\)"$/\1/p' ../lib/commands.py | head -1)"

FLAGS=(-trimpath "-ldflags=-s -w -X main.viewerVersion=${VERSION:-dev}")

targets=(
  "windows amd64"
  "windows arm64"
  "darwin  amd64"
  "darwin  arm64"
  "linux   amd64"
  "linux   arm64"
)

want="${1:-}"
mkdir -p "$OUT"

for t in "${targets[@]}"; do
  read -r os arch <<<"$t"
  if [ -n "$want" ] && [ "$want" != "$os" ]; then continue; fi

  ext=""
  [ "$os" = "windows" ] && ext=".exe"
  file="$OUT/$NAME-$os-$arch$ext"

  printf '%-16s' "$os/$arch"
  CGO_ENABLED=0 GOOS="$os" GOARCH="$arch" go build "${FLAGS[@]}" -o "$file" ./...
  size=$(du -h "$file" | cut -f1)
  echo "→ $file ($size)"
done

echo
echo "組み立てました。受け取った人は、この 1 ファイルを置いて動かすだけです"
echo "(Go も Python も beacon も要りません)。"
