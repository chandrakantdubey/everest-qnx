#!/usr/bin/env bash
# Fetch the pinned EVerest release into upstream/EVerest (ignored by git).
#
#   scripts/fetch-everest.sh
#
# Safe to re-run: if upstream/EVerest already exists at the pinned tag, nothing happens.
# Environment: UPSTREAM_DIR overrides the checkout location (default: <repo>/upstream/EVerest).
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
# shellcheck source=versions.env
source "$ROOT/scripts/versions.env"
UPSTREAM_DIR="${UPSTREAM_DIR:-$ROOT/upstream/EVerest}"

if [[ -d "$UPSTREAM_DIR/.git" ]]; then
  have="$(git -C "$UPSTREAM_DIR" describe --tags --exact-match 2>/dev/null \
          || git -C "$UPSTREAM_DIR" describe --tags --abbrev=0 2>/dev/null || true)"
  if [[ "$have" == "$EVEREST_TAG" ]]; then
    echo "EVerest $EVEREST_TAG already present in $UPSTREAM_DIR"
    exit 0
  fi
  echo "error: $UPSTREAM_DIR is at '${have:-unknown}', expected $EVEREST_TAG." >&2
  echo "       Remove it and run this script again." >&2
  exit 1
fi

mkdir -p "$(dirname "$UPSTREAM_DIR")"
echo "Cloning EVerest $EVEREST_TAG into $UPSTREAM_DIR ..."
git clone --quiet --depth 1 --branch "$EVEREST_TAG" "$EVEREST_REPO" "$UPSTREAM_DIR"
echo "done: $(git -C "$UPSTREAM_DIR" describe --tags) ($(git -C "$UPSTREAM_DIR" rev-parse --short HEAD))"
