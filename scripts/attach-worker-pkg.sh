#!/bin/sh
# Build the Mac worker installer on this Mac and add it to a published release.
# Usage: scripts/attach-worker-pkg.sh <tag>
set -eu
tag=$1
cd "$(dirname "$0")/.."
scripts/release-version.sh "$tag"
[ "$(git describe --tags --exact-match 2>/dev/null)" = "$tag" ] || { echo "HEAD is not $tag" >&2; exit 1; }
pkg=$(packaging/macos/build-worker-pkg.sh | tail -1)
gh release upload "$tag" "$pkg" --clobber
echo "Attached $(basename "$pkg") to $tag"
