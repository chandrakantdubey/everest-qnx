# QNX Python dependencies: rpds-py and ev-cli

`scripts/qnx-python-deps.sh` builds `rpds-py` from its source distribution on a
QNX 8.0 x86_64 guest, installs EVerest's `ev-dev-tools` into a fresh virtual
environment, and checks that `ev-cli --help` runs.

## Guest setup

Use a QNX 8.0 x86_64 guest with the native Rust toolchain and these packages:
`rust`, `python3-maturin`, `maturin`, and `python3-setuptools-rust`. The guest
also needs Python 3 with venv support, `git`, and outbound access to PyPI and
GitHub. Clone EVerest into `~/work/EVerest`, or pass its checkout path as the
first argument.

Run the recipe as the regular guest user:

```sh
scripts/qnx-python-deps.sh
```

It creates `~/venv-qnx-ev-cli` and stores the sdist, patched manifest, and
updated Cargo lockfile under `~/work/qnx-python-deps/`. For another checkout or
venv path, pass both arguments:

```sh
scripts/qnx-python-deps.sh /path/to/EVerest /path/to/new-venv
```

The script refuses to reuse an existing venv so the result starts clean. It
does not install OS packages or remove prior build directories.

## QNX-specific build details

- The test used `rpds-py 2026.9.1`. Its sdist locks `target-lexicon 0.13.3`,
  which panics on `x86_64-pc-qnx`. The recipe patches Cargo to
  `qnx-ports/target-lexicon` commit
  `c187b2988dde31b3aad13985f482335f6f4f8968` (version 0.13.5) and updates the
  lockfile to use it.
- Updating `target-lexicon` alone gets past the target-name panic, but the
  locked `libc 0.2.177` then fails to compile due to missing QNX type
  definitions. The recipe updates the lockfile to `libc 0.2.190`.
- The QNX Rust target passes `-lfsnotify` to the linker. The QSTI image has
  `/proc/boot/libfsnotify.so.1`, but no unversioned linker name. The recipe
  creates a symlink in its temporary build directory and adds it to
  `RUSTFLAGS`; it does not change the guest system image.

## Verified versions

The successful run used:

| Component | Version |
|---|---|
| QNX guest | QNX 8.0.0, x86_64 |
| Python | 3.14.11 |
| Rust | 1.99.1 (`4f5840a023f16cdf48996ba3dcf7810b097fdc37`) |
| Cargo | 1.99.1 (`b0b8a5042f4f4e73eb0ead3928a9fae6b2c37892`) |
| maturin | 1.16.0 |
| rpds-py | 2026.9.1 |
| target-lexicon | 0.13.5, commit `c187b2988dde31b3aad13985f482335f6f4f8968` |
| libc | 0.2.190 |
| ev-dev-tools | 0.8.1 |

The guest reported `QNX qnxqemu 8.0.0 2026/06/05-16:26:03EDT x86pc x86_64`.
The exact guest invocation used a newly created venv:

```sh
/data/home/qnxuser/work/qnx-python-deps.sh \
  /data/home/qnxuser/work/EVerest \
  /data/home/qnxuser/venv-rpds-clean-test
```

Trimmed output:

```text
Successfully built rpds-py
Successfully installed rpds-py-2026.9.1
rpds-py import passed
Successfully installed ... ev-dev-tools-0.8.1 ...
usage: ev-cli [-h] [--version] <command> ...
Installed ev-cli in /data/home/qnxuser/venv-rpds-clean-test
```
