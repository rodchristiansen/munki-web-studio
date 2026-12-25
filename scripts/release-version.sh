#!/bin/sh
# Usage: scripts/release-version.sh <tag>
# A release tag is a date and time, YYYY.MM.DD.HHMM, and pyproject.toml must
# carry the same version.
set -eu
tag=$1
cd "$(dirname "$0")/.."
printf '%s\n' "$tag" | grep -Eqx '20[0-9]{2}\.(0[1-9]|1[0-2])\.(0[1-9]|[12][0-9]|3[01])\.([01][0-9]|2[0-3])[0-5][0-9]' || {
  echo "Tag $tag is not a version, YYYY.MM.DD.HHMM" >&2
  exit 1
}
# Python packaging drops the leading zeros, so compare without them.
plain() { printf '%s\n' "$1" | sed -E 's/(^|\.)0+([0-9])/\1\2/g'; }
version=$(uv version --short)
[ "$(plain "$tag")" = "$(plain "$version")" ] || {
  echo "Tag $tag does not match version $version in pyproject.toml" >&2
  exit 1
}
