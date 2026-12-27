#!/bin/sh
# Run with sh, or pipe to sh -s -- nightly [--no-reload].
set -eu
case "$(uname -s)-$(uname -m)" in
  Darwin-arm64) asset=elide-rex-macos-arm64.tar.gz ;;
  *) echo "This preview requires Apple Silicon macOS." >&2; exit 1 ;;
esac
tag=${1:-nightly}
if [ "$#" -gt 0 ]; then shift; fi
case "$tag" in
  *[!A-Za-z0-9._-]*|.|..) echo 'Invalid release tag' >&2; exit 1 ;;
esac
command -v rex >/dev/null || { echo 'Install Rex and put rex on PATH first.' >&2; exit 1; }
tmp=$(mktemp -d)
trap 'rm -r "$tmp"' EXIT
base="https://github.com/elide-dev/rex/releases/download/$tag"
(
  cd "$tmp"
  for file in "$asset" SHA256SUMS; do
    curl --fail --silent --show-error --location --proto '=https' --retry 3 "$base/$file" -o "$file"
  done
  hash=$(awk -v file="$asset" '$2 == file {print $1}' SHA256SUMS)
  [ "${#hash}" = 64 ] && [ "$hash" = "$(shasum -a 256 "$asset" | cut -d' ' -f1)" ] || {
    echo "Release checksum mismatch. Try again after publication completes." >&2; exit 1;
  }
  tar -xzf "$asset"
  ./elide-rex/elide-rex setup "$@"
)
