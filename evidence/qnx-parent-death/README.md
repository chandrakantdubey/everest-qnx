# Modules stop when the manager dies (patch 0034)

Target: QNX 8.0.0 x86_64 (QEMU), native clang 22. EVerest 2026.10.1 with patches 0001-0034 (guest commit
`0209bed`), one consistent build.

**End to end.** Start mosquitto, the manager and two `DummyTokenValidator` modules; wait for "All modules are
initialized"; `kill -9` the manager; poll every 50 ms for module processes.

| Build | Modules left after `kill -9` of the manager |
|---|---|
| Without 0034 (0001-0030, 6 runs) | 2 of 2 in every run, still running 7 s later |
| With 0034 (10 runs) | 0 in every run, 49-57 ms after the kill |

A module logs `The manager process ended, terminating` and raises `SIGTERM` on itself.

**Mechanism alone** (standalone probe, parent `kill -9`ed): the child gets `_PULSE_CODE_COIDDEATH`
3.6-6.9 ms after the kill, in five runs.

**Unit test** `framework/tests/test_parent_death.cpp`: 12 assertions in 3 test cases on QNX, 10/10 runs;
the Linux part (2 assertions) passes on Linux.

**No regression:** the SIL session (`config/qnx-sil-ac-basic.yaml`) with 0034 finished 2/2 times, manager
exit status 0 on SIGINT, no core files.
