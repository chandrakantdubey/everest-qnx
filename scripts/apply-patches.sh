#!/usr/bin/env bash
# Apply patches/everest/series on top of the pinned EVerest checkout.
#
#   scripts/apply-patches.sh            apply the series (no-op if already applied)
#   scripts/apply-patches.sh --reset    discard local changes in upstream/EVerest and re-apply
#
# The series file lists one patch file name per line, in order. Blank lines and lines starting
# with '#' are ignored. Patches are plain `git format-patch` output and are applied with `git am`,
# so each one becomes a commit on the branch "everest-qnx" in upstream/EVerest.
#
# Environment: UPSTREAM_DIR (default <repo>/upstream/EVerest), PATCH_DIR (default <repo>/patches/everest).
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
# shellcheck source=versions.env
source "$ROOT/scripts/versions.env"
UPSTREAM_DIR="${UPSTREAM_DIR:-$ROOT/upstream/EVerest}"
PATCH_DIR="${PATCH_DIR:-$ROOT/patches/everest}"
SERIES="$PATCH_DIR/series"
BRANCH=everest-qnx

die() { echo "error: $*" >&2; exit 1; }

[[ -d "$UPSTREAM_DIR/.git" ]] || die "$UPSTREAM_DIR not found. Run scripts/fetch-everest.sh first."
[[ -f "$SERIES" ]] || die "$SERIES not found"

git_u() { git -C "$UPSTREAM_DIR" -c user.name="everest-qnx" -c user.email="noreply@invalid" "$@"; }

# Read the series.
patches=()
while IFS= read -r line; do
  line="${line%%#*}"; line="${line//[$'\t\r ']/}"
  [[ -n "$line" ]] && patches+=("$line")
done <"$SERIES"
for p in "${patches[@]}"; do [[ -f "$PATCH_DIR/$p" ]] || die "listed in series but missing: $PATCH_DIR/$p"; done

# The base commit is the pinned tag.
base="$(git_u rev-parse --verify --quiet "refs/tags/$EVEREST_TAG^{commit}")" \
  || die "tag $EVEREST_TAG not found in $UPSTREAM_DIR"

if [[ "${1:-}" == "--reset" ]]; then
  git_u am --abort >/dev/null 2>&1 || true
  git_u checkout -q -f -B "$BRANCH" "$base"
  git_u clean -q -fd
elif [[ "$(git_u rev-parse --abbrev-ref HEAD)" != "$BRANCH" ]]; then
  if [[ -n "$(git_u status --porcelain)" ]]; then
    die "$UPSTREAM_DIR has uncommitted changes. Commit or discard them, or use --reset."
  fi
  git_u checkout -q -B "$BRANCH" "$base"
fi

ahead="$(git_u rev-list --count "$base..HEAD")"
total="${#patches[@]}"

if (( ahead == total )); then
  # Same count; make sure the subjects match, so a changed series is not silently skipped.
  # Same count; compare the content of each applied commit with its patch file (git patch-id is
  # independent of commit metadata and of how format-patch wraps long subject lines).
  i=0
  for p in "${patches[@]}"; do
    want="$(git_u patch-id --stable <"$PATCH_DIR/$p" | cut -d' ' -f1)"
    have="$(git_u show "HEAD~$((total - 1 - i))" | git_u patch-id --stable | cut -d' ' -f1)"
    [[ -n "$want" && "$want" == "$have" ]] || die "applied patches differ from the series ($p). Run with --reset."
    i=$((i + 1))
  done
  echo "all $total patch(es) already applied"
  exit 0
elif (( ahead != 0 )); then
  die "$ahead patch(es) applied, series has $total. Run with --reset."
fi

if (( total == 0 )); then echo "series is empty; nothing to apply"; exit 0; fi

for p in "${patches[@]}"; do
  echo "applying $p"
  git_u am --quiet --3way "$PATCH_DIR/$p" || { git_u am --abort >/dev/null 2>&1 || true; die "failed to apply $p"; }
done
echo "applied $total patch(es) on branch $BRANCH"
