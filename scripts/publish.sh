#!/bin/bash
set -euo pipefail
tag=${1:?Expected release tag}
repo=elide-dev/rex
sha=$(git rev-parse HEAD)
cd dist/release
shasum -a 256 -c SHA256SUMS
files=(elide-rex-macos-arm64.tar.gz SHA256SUMS)
notes="Apple Silicon macOS build from $sha. Requires Rex and Elide. See [installation instructions](https://github.com/$repo/blob/$sha/README.md)."
if [[ "$tag" == nightly ]] && gh release view nightly -R "$repo" >/dev/null 2>&1; then
  gh release upload nightly -R "$repo" "${files[@]}" --clobber
  gh api -X PATCH "repos/$repo/git/refs/tags/nightly" -f sha="$sha" -F force=true >/dev/null
  gh release edit nightly -R "$repo" --prerelease --notes "$notes" --title Nightly
else
  args=()
  if [[ "$tag" == nightly || "$tag" == *-* ]]; then args=(--prerelease --latest=false); fi
  gh release create "$tag" -R "$repo" --target "$sha" --title "Elide for Rex · $tag" --notes "$notes" "${args[@]}" "${files[@]}"
fi
