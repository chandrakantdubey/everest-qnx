# DepotReady EVerest module on QNX 8.0

Target: QNX 8.0.0 x86_64 (QEMU), native clang 22. EVerest 2026.10.1 with patches 0001-0033 (guest commit
`a0706a4`).

**Build.** `DepotReady` added to `EVEREST_INCLUDE_MODULES` next to the 8 SIL modules:
```
ninja -j 2 manager Auth DummyTokenProvider DummyTokenValidator EnergyManager EnergyNode EvManager \
  EvseManager YetiSimulator DepotReady
[23/23] Linking CXX executable modules/EnergyManagement/DepotReady/DepotReady     # build exit 0
```
No warnings from the module's sources.

**Mapping tests.** `BUILD_TESTING=ON` cannot be configured on the guest (the Python package
`everest-testing` needs `cryptography`, which does not build there), so `plan_mapping_test.cpp` was
compiled by hand with the sources and include paths of `modules/EnergyManagement/DepotReady/tests/CMakeLists.txt`,
the module's `libdepotready.a` and googletest from source:
```
[ RUN      ] PlanMapping.S2MinuteByMinute
[       OK ] PlanMapping.S2MinuteByMinute (28 ms)
[  PASSED  ] 8 tests.
```
Not yet done on QNX: a live session with the module in a running EVerest (`config/config-depotready-s2.yaml`).
