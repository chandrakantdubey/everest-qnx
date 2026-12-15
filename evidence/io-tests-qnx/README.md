# EVerest io unit tests on QNX 8.0

Target: QNX 8.0.0 x86_64 (QEMU), native clang 22. EVerest 2026.10.1 with patches 0001-0032 (guest commit
`4144aa3`). Build: `-DEVEREST_PACKAGES=base -DEVEREST_TEST_PACKAGES=base -DBUILD_TESTING=ON`, then
`ninja everest_io_tests`.

```
./everest_io_tests --gtest_brief=1
[==========] 213 tests from 25 test suites ran. (12727 ms total)
[  PASSED  ] 180 tests.
[  SKIPPED ] 1 test.
32 FAILED
```
Full output: `everest_io_tests.log`. The run completes; no test crashes or hangs (before patch 0030 was
amended, `fd_event_handler_test` crashed in `sync_client_outliving_its_handler_is_inert`).

The skipped test needs Linux user and network namespaces.

## Failures by cause (first reading, not yet fixed)

| Suite | Count | First reading |
|---|---|---|
| `endpoint_test`, `udp_unconnected_socket_test` (iface tests) | 3 | The tests look up the loopback by the name `lo`; QNX calls it `lo0`, so `if_nametoindex("lo")` is 0. Test assumption. |
| `udp_unconnected_socket_test` (port range) | 1 | Reads `/proc/sys/net/ipv4/ip_local_port_range`, which QNX does not have. Test assumption. |
| `tcp_bind_options_test` | 4 | Device bind to `lo` (as above) and source-port-range walking on refused connects. |
| `client_connect_error_test` | 4 | Connect to an unreachable peer fails at once on QNX (about 100 ms) instead of timing out, and a different errno is reported. Behaviour difference to look at. |
| `fd_event_client_*`, `consume_poll_error_test` | 15 | Socket error reporting: `SO_ERROR` after a reset or refused connect is not what the Linux-derived tests expect (codes empty, or a peer cannot start). Needs a closer look; may be real differences in io-sock. |
| `pty_handler_test` | 3 | Retry versus error on a PTY with nothing pending. QNX PTY behaviour. |
| `fd_event_handler_test.register_reports_false_when_epoll_add_fails` | 1 | QNX epoll accepts the descriptor the test expects it to reject. |
| `fd_event_client_rx_pause_test` | 1 | Peer close while paused not reported (no `EPOLLRDHUP` on QNX, patch 0001). |
