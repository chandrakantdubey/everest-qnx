#!/usr/bin/env bash
# Start the QNX 8.0 Quick Start Target Image (QSTI) under QEMU/KVM with
# user-mode networking. No root, bridge or firewall changes are needed, and the
# guest has outbound internet access through the host.
#
#   scripts/run-qsti.sh start    boot the VM in the background
#   scripts/run-qsti.sh stop     shut it down
#   scripts/run-qsti.sh status   show whether it is running
#   scripts/run-qsti.sh ssh [cmd...]   run a command on the guest, or open a shell
#   scripts/run-qsti.sh scp <src...> <dest>   copy files; prefix guest paths with "qnx:"
#
# Environment (all optional):
#   QSTI_DIR   unpacked image directory      (default: $HOME/qnx800/images/qemu/qemu)
#   QSTI_MEM   guest RAM                     (default: 3G)
#   QSTI_CPUS  guest CPUs                    (default: 4)
#   QSTI_SSH   host port forwarded to guest 22   (default: 2222)
#   QSTI_FWD   extra host:guest TCP forwards, comma separated (default: 8080:8080,1883:1883)
#   QSTI_USER / QSTI_PASS   guest login      (default: qnxuser / qnxuser, from the QNX image)
#
# Guest console output goes to $QSTI_DIR/output/console.log.
set -euo pipefail

QSTI_DIR="${QSTI_DIR:-$HOME/qnx800/images/qemu/qemu}"
QSTI_MEM="${QSTI_MEM:-3G}"
QSTI_CPUS="${QSTI_CPUS:-4}"
QSTI_SSH="${QSTI_SSH:-2222}"
QSTI_FWD="${QSTI_FWD:-8080:8080,1883:1883}"
QSTI_USER="${QSTI_USER:-qnxuser}"
QSTI_PASS="${QSTI_PASS:-qnxuser}"

OUT="$QSTI_DIR/output"
PIDFILE="$OUT/qemu.pid"
CONSOLE="$OUT/console.log"
# -F /dev/null: ignore the user and system ssh config. Some hosts ship config files that ssh
# rejects inside an agent sandbox ("Bad owner or permissions"), and nothing in them is needed here.
COMMON_OPTS=(-F /dev/null -o StrictHostKeyChecking=no -o UserKnownHostsFile=/dev/null -o LogLevel=ERROR
             -o ConnectTimeout=5 -o PreferredAuthentications=password -o PubkeyAuthentication=no)
SSH_OPTS=("${COMMON_OPTS[@]}" -p "$QSTI_SSH")
SCP_OPTS=("${COMMON_OPTS[@]}" -P "$QSTI_SSH")

die() { echo "error: $*" >&2; exit 1; }

# The QEMU process may be invisible from inside an agent sandbox, so also accept a listening
# SSH port as proof that the guest is up.
running() {
  if [[ -f "$PIDFILE" ]] && kill -0 "$(cat "$PIDFILE")" 2>/dev/null; then return 0; fi
  port_open
}

port_open() { (exec 3<>"/dev/tcp/127.0.0.1/$QSTI_SSH") 2>/dev/null; }

need_sshpass() { command -v sshpass >/dev/null || die "sshpass not found (dnf/apt install sshpass)"; }

cmd_start() {
  [[ -f "$OUT/ifs.bin" && -f "$OUT/disk-qemu.vmdk" ]] \
    || die "no image in $QSTI_DIR/output. Run unpack_qemu_image.sh in ~/qnx800/images/qemu first."
  [[ -r /dev/kvm ]] || die "/dev/kvm is not readable; KVM is required"
  running && { echo "already running (pid $(cat "$PIDFILE"))"; return 0; }

  local fwd="hostfwd=tcp:127.0.0.1:${QSTI_SSH}-:22" pair
  IFS=',' read -ra pairs <<<"$QSTI_FWD"
  for pair in "${pairs[@]}"; do
    [[ -n "$pair" ]] && fwd+=",hostfwd=tcp:127.0.0.1:${pair%%:*}-:${pair##*:}"
  done

  cd "$QSTI_DIR"
  : >"$CONSOLE"
  qemu-system-x86_64 \
    --enable-kvm --cpu host -smp "$QSTI_CPUS" -m "$QSTI_MEM" \
    -drive file=output/disk-qemu.vmdk,if=ide,id=drv0 \
    -netdev "user,id=net0,${fwd}" \
    -device virtio-net-pci,netdev=net0,mac=52:54:00:cf:bf:ed \
    -object rng-random,filename=/dev/urandom,id=rng0 -device virtio-rng-pci,rng=rng0 \
    -kernel output/ifs.bin \
    -display none -vga none -monitor none \
    -serial "file:$CONSOLE" \
    -pidfile "$PIDFILE" -daemonize

  echo "started (pid $(cat "$PIDFILE")). Waiting for SSH on 127.0.0.1:$QSTI_SSH ..."
  need_sshpass
  local i
  for i in $(seq 1 60); do
    if SSHPASS="$QSTI_PASS" sshpass -e ssh "${SSH_OPTS[@]}" "$QSTI_USER@127.0.0.1" true 2>/dev/null; then
      echo "ready after ~$((i * 2))s: ssh -p $QSTI_SSH $QSTI_USER@127.0.0.1 (password: $QSTI_PASS)"
      return 0
    fi
    sleep 2
  done
  die "guest did not accept SSH within 120s; see $CONSOLE"
}

cmd_stop() {
  if ! { [[ -f "$PIDFILE" ]] && kill -0 "$(cat "$PIDFILE")" 2>/dev/null; }; then
    if port_open; then die "the guest answers but its process isn't visible here (agent sandbox?); stop it from a normal terminal"; fi
    echo "not running"; return 0
  fi
  local pid; pid="$(cat "$PIDFILE")"
  kill "$pid"
  for _ in $(seq 1 20); do kill -0 "$pid" 2>/dev/null || { echo "stopped"; return 0; }; sleep 0.5; done
  kill -9 "$pid" 2>/dev/null || true
  echo "stopped (forced)"
}

cmd_status() {
  if [[ -f "$PIDFILE" ]] && kill -0 "$(cat "$PIDFILE")" 2>/dev/null; then
    echo "running (pid $(cat "$PIDFILE")), ssh port $QSTI_SSH"
  elif port_open; then
    echo "running (ssh port $QSTI_SSH answers; process not visible from here)"
  else
    echo "not running"
  fi
}

cmd_ssh() {
  need_sshpass
  SSHPASS="$QSTI_PASS" sshpass -e ssh "${SSH_OPTS[@]}" "$QSTI_USER@127.0.0.1" "$@"
}

cmd_scp() {
  need_sshpass
  local args=() a
  for a in "$@"; do args+=("${a/#qnx:/$QSTI_USER@127.0.0.1:}"); done
  SSHPASS="$QSTI_PASS" sshpass -e scp -r "${SCP_OPTS[@]}" "${args[@]}"
}

case "${1:-}" in
  start)  cmd_start ;;
  stop)   cmd_stop ;;
  status) cmd_status ;;
  ssh)    shift; cmd_ssh "$@" ;;
  scp)    shift; cmd_scp "$@" ;;
  *) sed -n '2,19p' "$0" | sed 's/^# \{0,1\}//'; exit 2 ;;
esac
