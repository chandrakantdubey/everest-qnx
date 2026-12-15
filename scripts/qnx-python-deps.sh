#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
# Build rpds-py and install EVerest's ev-cli on a native QNX 8.0 x86_64 guest.
#
# Usage:
#   scripts/qnx-python-deps.sh [everest-checkout] [venv-directory]
#
# The guest needs rust, python3-maturin, maturin, python3-setuptools-rust, git,
# and Python 3 with venv support. The script deliberately leaves downloaded
# sources and Cargo.lock in its work directory as build evidence.
set -euo pipefail

EVEREST_DIR="${1:-${EVEREST_DIR:-$HOME/work/EVerest}}"
VENV_DIR="${2:-${VENV_DIR:-$HOME/venv-qnx-ev-cli}}"
WORK_DIR="${WORK_DIR:-$HOME/work/qnx-python-deps}"
PYTHON_BIN="${PYTHON_BIN:-python3}"

RPDS_VERSION="2026.9.1"
TARGET_LEXICON_VERSION="0.13.5"
TARGET_LEXICON_REV="c187b2988dde31b3aad13985f482335f6f4f8968"
LIBC_VERSION="0.2.190"

die() {
    echo "error: $*" >&2
    exit 1
}

for tool in cargo rustc maturin git tar; do
    command -v "$tool" >/dev/null 2>&1 || die "$tool is required; install the QNX guest build packages first"
done
command -v "$PYTHON_BIN" >/dev/null 2>&1 || die "$PYTHON_BIN not found"

[[ -d "$EVEREST_DIR/applications/utils/ev-dev-tools" ]] \
    || die "ev-dev-tools not found under $EVEREST_DIR/applications/utils/ev-dev-tools"
[[ ! -e "$VENV_DIR" ]] || die "$VENV_DIR already exists; choose a new VENV_DIR for a fresh environment"
[[ -r /proc/boot/libfsnotify.so.1 ]] \
    || die "QNX runtime library /proc/boot/libfsnotify.so.1 is missing"

RUST_HOST="$(rustc -vV | sed -n 's/^host: //p')"
[[ "$RUST_HOST" == "x86_64-pc-qnx" ]] \
    || die "expected the native x86_64-pc-qnx Rust toolchain, found '$RUST_HOST'"

mkdir -p "$WORK_DIR"
BUILD_DIR="$(mktemp -d "$WORK_DIR/rpds-py.XXXXXX")"
LINK_LIB_DIR="$BUILD_DIR/link-libs"
mkdir -p "$LINK_LIB_DIR"

"$PYTHON_BIN" -m venv --system-site-packages "$VENV_DIR"
VENV_PY="$VENV_DIR/bin/python"

# Force pip to use the source distribution; --no-build-isolation makes the
# guest's system maturin visible to the package's PEP 517 build.
"$VENV_PY" -m pip download \
    --no-build-isolation --no-deps --no-binary=:all: \
    --dest "$BUILD_DIR" "rpds-py==$RPDS_VERSION"

SDIST="$BUILD_DIR/rpds_py-$RPDS_VERSION.tar.gz"
[[ -f "$SDIST" ]] || die "pip did not download the expected source distribution: $SDIST"
tar -xzf "$SDIST" -C "$BUILD_DIR"
RPDS_SOURCE="$BUILD_DIR/rpds_py-$RPDS_VERSION"

if grep -Fq '[patch.crates-io]' "$RPDS_SOURCE/Cargo.toml"; then
    die "unexpected [patch.crates-io] section in the rpds-py source manifest"
fi
cat >>"$RPDS_SOURCE/Cargo.toml" <<EOF

[patch.crates-io]
target-lexicon = { git = "https://github.com/qnx-ports/target-lexicon", rev = "$TARGET_LEXICON_REV" }
EOF

# The fork is 0.13.5 while rpds-py's lockfile selects upstream 0.13.3, so
# Cargo must refresh that entry. libc 0.2.177 in the original lockfile lacks
# declarations needed for QNX 8; 0.2.190 builds with this target.
(
    cd "$RPDS_SOURCE"
    cargo update -p target-lexicon --precise "$TARGET_LEXICON_VERSION"
    cargo update -p libc --precise "$LIBC_VERSION"
)

# Rust's QNX target adds -lfsnotify. The QSTI image contains the runtime
# versioned library, while the linker expects the unversioned development
# name. Add a user-local search directory without modifying the system image.
ln -s /proc/boot/libfsnotify.so.1 "$LINK_LIB_DIR/libfsnotify.so"
export RUSTFLAGS="${RUSTFLAGS:+$RUSTFLAGS }-L native=$LINK_LIB_DIR"

"$VENV_PY" -m pip install --no-build-isolation --no-deps "$RPDS_SOURCE"
"$VENV_PY" -c 'import rpds.rpds; print("rpds-py import passed")'

"$VENV_PY" -m pip install --no-build-isolation \
    "$EVEREST_DIR/applications/utils/ev-dev-tools"
"$VENV_DIR/bin/ev-cli" --help

echo "Installed ev-cli in $VENV_DIR"
echo "rpds-py: $RPDS_VERSION"
echo "target-lexicon: $TARGET_LEXICON_VERSION ($TARGET_LEXICON_REV)"
echo "libc: $LIBC_VERSION"
echo "$(rustc --version)"
echo "$(maturin --version)"
echo "$("$PYTHON_BIN" --version 2>&1)"
