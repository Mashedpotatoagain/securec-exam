#!/usr/bin/env bash
# A throwaway Ubuntu 24.04 virtual machine on an Ubuntu host with KVM, without root.
#
#   scripts/sandbox/dev-vm.sh setup                 QEMU (unpacked, not installed) and the Ubuntu image
#   scripts/sandbox/dev-vm.sh create NAME [options] a new machine: --cpus N --memory MB --disk GB --ssh-port P --forward HOST:GUEST ...
#   scripts/sandbox/dev-vm.sh start NAME | stop NAME | status [NAME] | destroy NAME
#   scripts/sandbox/dev-vm.sh ssh NAME [command...] a shell, or one command, as the machine's administrator
#   scripts/sandbox/dev-vm.sh push NAME DIRECTORY   unpack a tar stream from standard input into DIRECTORY in the machine
#
# Why: the isolate sandbox and the container deployment need root and a host that
# may be reconfigured (swap off, sysctl, setuid programs, a container runtime).
# A virtual machine gives that without touching the host, and its kernel is the
# real Ubuntu kernel, which a container on the host would not give.
#
# What it does to the host: nothing outside $SECUREC_VM_HOME and a few small
# files under /dev/shm. No package is installed (QEMU's packages are downloaded
# by apt, which verifies them, and unpacked into a directory); no service, no
# network bridge. The machine reaches the Internet through QEMU's user-mode
# network and is reachable only from 127.0.0.1 on the host, on the forwarded
# ports. The host user must be able to open /dev/kvm.
#
# The machine's administrator is "securec" with passwordless sudo and one SSH
# key that is generated here and never leaves the host.

set -euo pipefail

ROOT="${SECUREC_VM_HOME:-$HOME/securec-vm}"
STATE="/dev/shm/securec-vm-$(id -un)"      # keys and pid files: a file system with real permissions
QEMU_PREFIX="$ROOT/qemu"
IMAGE_SERIES=noble
IMAGE_NAME="$IMAGE_SERIES-server-cloudimg-amd64.img"
IMAGE_URL="https://cloud-images.ubuntu.com/$IMAGE_SERIES/current"
IMAGE_KEYRING=/usr/share/keyrings/ubuntu-cloudimage-keyring.gpg
QEMU_PACKAGES=(qemu-system-x86 qemu-utils)

say() { printf '%s\n' "$*"; }
die() { printf 'error: %s\n' "$*" >&2; exit 1; }
need() { for tool in "$@"; do command -v "$tool" >/dev/null || die "$tool is required and was not found"; done; }

qemu_env() {
  local libs="$QEMU_PREFIX/usr/lib/x86_64-linux-gnu:$QEMU_PREFIX/lib/x86_64-linux-gnu"
  env LD_LIBRARY_PATH="$libs${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}" QEMU_MODULE_DIR="$QEMU_PREFIX/usr/lib/x86_64-linux-gnu/qemu" "$@"
}
qemu() { qemu_env "$QEMU_PREFIX/usr/bin/qemu-system-x86_64" "$@"; }
qemu_img() { qemu_env "$QEMU_PREFIX/usr/bin/qemu-img" "$@"; }

state_dir() {
  mkdir -p "$STATE" && chmod 700 "$STATE"
  # The key is kept beside the machines too, because /dev/shm does not survive a reboot.
  if [ ! -s "$STATE/id_ed25519" ]; then
    if [ -s "$ROOT/keys/id_ed25519" ]; then
      cp "$ROOT/keys/id_ed25519" "$ROOT/keys/id_ed25519.pub" "$STATE/"
    else
      ssh-keygen -q -t ed25519 -N '' -C "securec-vm" -f "$STATE/id_ed25519"
      mkdir -p "$ROOT/keys" && cp "$STATE/id_ed25519" "$STATE/id_ed25519.pub" "$ROOT/keys/"
    fi
    chmod 600 "$STATE/id_ed25519"
  fi
}

vm_dir() { printf '%s/vms/%s' "$ROOT" "$1"; }
vm_conf() { local dir; dir="$(vm_dir "$1")"; [ -f "$dir/vm.conf" ] || die "no machine named $1 (create it first)"; . "$dir/vm.conf"; }
vm_pid() { local file="$STATE/$1.pid"; [ -s "$file" ] && kill -0 "$(cat "$file")" 2>/dev/null && cat "$file"; }

# ----- setup ----------------------------------------------------------------------

setup() {
  [ "$(uname -s)" = Linux ] || die "this script is for Linux"
  [ "$(id -u)" -ne 0 ] || die "do not run this as root"
  need apt-get dpkg-deb curl gpgv sha256sum genisoimage ssh ssh-keygen
  [ -r /dev/kvm ] && [ -w /dev/kvm ] || die "/dev/kvm is not usable by $(id -un): hardware virtualisation is off, or the user lacks access"
  mkdir -p "$ROOT/dl/debs" "$ROOT/images" "$ROOT/vms"

  if [ ! -x "$QEMU_PREFIX/usr/bin/qemu-system-x86_64" ]; then
    # What apt would install, less what the host already has; fetched by apt, so verified by apt.
    local packages
    packages="$(apt-get install --print-uris -y --no-install-recommends "${QEMU_PACKAGES[@]}" 2>/dev/null \
      | grep -oE "^'[^']+' [^ ]+_[^ ]+\.deb" | awk '{ print $2 }' | sed -E 's/_.*//' | sort -u)"
    [ -n "$packages" ] || die "apt does not know how to obtain ${QEMU_PACKAGES[*]} (are they already installed? then this script is not needed)"
    # shellcheck disable=SC2086
    (cd "$ROOT/dl/debs" && apt-get download $packages >/dev/null) || die "could not download the QEMU packages"
    mkdir -p "$QEMU_PREFIX"
    local deb
    for deb in "$ROOT"/dl/debs/*.deb; do dpkg-deb -x "$deb" "$QEMU_PREFIX"; done
    local missing
    missing="$(qemu_env ldd "$QEMU_PREFIX/usr/bin/qemu-system-x86_64" | awk '/not found/ { print $1 }' | sort -u | tr '\n' ' ')"
    [ -z "$missing" ] || die "QEMU still lacks: $missing"
  fi
  say "QEMU: $(qemu --version | head -1)"

  if [ ! -s "$ROOT/images/$IMAGE_NAME" ]; then
    [ -r "$IMAGE_KEYRING" ] || die "$IMAGE_KEYRING is missing: cannot check the image's signature"
    local work="$ROOT/dl/image"
    mkdir -p "$work"
    curl --fail --silent --show-error --location --output "$work/SHA256SUMS" "$IMAGE_URL/SHA256SUMS"
    curl --fail --silent --show-error --location --output "$work/SHA256SUMS.gpg" "$IMAGE_URL/SHA256SUMS.gpg"
    gpgv --keyring "$IMAGE_KEYRING" "$work/SHA256SUMS.gpg" "$work/SHA256SUMS" 2>"$work/gpgv.log" \
      || die "the image checksums are not signed by Ubuntu's cloud image key (see $work/gpgv.log)"
    local expected actual
    expected="$(awk -v f="*$IMAGE_NAME" '$2 == f { print $1 }' "$work/SHA256SUMS")"
    [ -n "$expected" ] || die "the signed checksum list does not name $IMAGE_NAME"
    curl --fail --silent --show-error --location --max-time 3600 --output "$work/$IMAGE_NAME.partial" "$IMAGE_URL/$IMAGE_NAME"
    actual="$(sha256sum "$work/$IMAGE_NAME.partial" | cut -d' ' -f1)"
    [ "$actual" = "$expected" ] || die "image SHA-256 is $actual, the signed list says $expected"
    mv "$work/$IMAGE_NAME.partial" "$ROOT/images/$IMAGE_NAME"
    printf '%s  %s\n' "$expected" "$IMAGE_NAME" > "$ROOT/images/$IMAGE_NAME.sha256"
  fi
  say "image: $IMAGE_NAME (SHA-256 $(cut -d' ' -f1 "$ROOT/images/$IMAGE_NAME.sha256"), signature checked)"
  state_dir
  say "done. Next: $0 create NAME"
}

# ----- one machine ------------------------------------------------------------------

create() {
  local name="$1"; shift
  [[ "$name" =~ ^[a-z][a-z0-9-]{0,30}$ ]] || die "a machine name is lower-case letters, digits and hyphens"
  local cpus=4 memory=4096 disk=30 ssh_port=2222 forwards=()
  while [ $# -gt 0 ]; do
    case "$1" in
      --cpus) cpus="$2"; shift 2 ;;
      --memory) memory="$2"; shift 2 ;;
      --disk) disk="$2"; shift 2 ;;
      --ssh-port) ssh_port="$2"; shift 2 ;;
      --forward) forwards+=("$2"); shift 2 ;;
      *) die "unknown option $1" ;;
    esac
  done
  local dir; dir="$(vm_dir "$name")"
  [ ! -e "$dir" ] || die "$dir already exists (destroy it first)"
  [ -s "$ROOT/images/$IMAGE_NAME" ] || die "run setup first"
  state_dir
  mkdir -p "$dir"
  qemu_img create -q -f qcow2 -F qcow2 -b "$ROOT/images/$IMAGE_NAME" "$dir/disk.qcow2" "${disk}G"

  cat > "$dir/meta-data" <<EOF
instance-id: securec-$name-$(date +%s)
local-hostname: securec-$name
EOF
  cat > "$dir/user-data" <<EOF
#cloud-config
users:
  - name: securec
    gecos: SecureC Exam validation
    shell: /bin/bash
    sudo: "ALL=(ALL) NOPASSWD:ALL"
    lock_passwd: true
    ssh_authorized_keys:
      - $(cat "$STATE/id_ed25519.pub")
ssh_pwauth: false
disable_root: true
package_update: false
package_upgrade: false
EOF
  (cd "$dir" && genisoimage -quiet -output seed.iso -volid cidata -joliet -rock user-data meta-data)
  {
    printf 'CPUS=%q\nMEMORY=%q\nSSH_PORT=%q\n' "$cpus" "$memory" "$ssh_port"
    printf 'FORWARDS=(%s)\n' "${forwards[*]:-}"
  } > "$dir/vm.conf"
  say "created $name: $cpus processors, $memory MB, ${disk} GB disk, SSH on 127.0.0.1:$ssh_port"
}

start() {
  local name="$1" dir; dir="$(vm_dir "$name")"
  vm_conf "$name"; state_dir
  if vm_pid "$name" >/dev/null; then say "$name is already running"; return; fi
  local net="user,model=virtio-net-pci,hostfwd=tcp:127.0.0.1:$SSH_PORT-:22" forward
  for forward in "${FORWARDS[@]:-}"; do
    [ -n "$forward" ] && net+=",hostfwd=tcp:127.0.0.1:${forward%%:*}-:${forward##*:}"
  done
  qemu -name "securec-$name" -machine q35,accel=kvm -cpu host -smp "$CPUS" -m "$MEMORY" \
    -L "$QEMU_PREFIX/usr/share/qemu" -L "$QEMU_PREFIX/usr/share/seabios" -L "$QEMU_PREFIX/usr/lib/ipxe/qemu" \
    -drive "file=$dir/disk.qcow2,if=virtio,format=qcow2,cache=unsafe,discard=unmap" \
    -drive "file=$dir/seed.iso,if=virtio,format=raw,readonly=on" \
    -nic "$net" -device virtio-rng-pci \
    -display none -serial "file:$dir/console.log" -monitor none \
    -daemonize -pidfile "$STATE/$name.pid"
  local tries=0
  until vm_ssh "$name" true 2>/dev/null; do
    tries=$((tries + 1))
    [ "$tries" -lt 90 ] || die "$name did not answer on SSH within three minutes (see $dir/console.log)"
    vm_pid "$name" >/dev/null || die "$name stopped while starting (see $dir/console.log)"
    sleep 2
  done
  vm_ssh "$name" 'cloud-init status --wait >/dev/null 2>&1 || true'
  say "$name is running: $(vm_ssh "$name" '. /etc/os-release; echo "$PRETTY_NAME, kernel $(uname -r)"')"
}

vm_ssh() {
  local name="$1"; shift
  vm_conf "$name"
  ssh -i "$STATE/id_ed25519" -p "$SSH_PORT" -o BatchMode=yes -o ConnectTimeout=5 \
    -o StrictHostKeyChecking=accept-new -o UserKnownHostsFile="$STATE/known_hosts-$name" -o LogLevel=ERROR \
    securec@127.0.0.1 "$@"
}

stop() {
  local name="$1" pid
  pid="$(vm_pid "$name")" || { say "$name is not running"; return; }
  vm_ssh "$name" 'sudo systemctl poweroff' >/dev/null 2>&1 || true
  local tries=0
  while kill -0 "$pid" 2>/dev/null; do
    tries=$((tries + 1))
    if [ "$tries" -ge 60 ]; then kill "$pid" 2>/dev/null || true; break; fi
    sleep 1
  done
  rm -f "$STATE/$name.pid"
  say "$name stopped"
}

status() {
  local name dir
  for dir in "$ROOT"/vms/*/; do
    [ -d "$dir" ] || continue
    name="$(basename "$dir")"
    [ -z "${1:-}" ] || [ "$1" = "$name" ] || continue
    vm_conf "$name"
    if vm_pid "$name" >/dev/null; then say "$name: running (pid $(vm_pid "$name"), SSH 127.0.0.1:$SSH_PORT, $CPUS processors, $MEMORY MB)"; else say "$name: stopped"; fi
  done
}

destroy() {
  local name="$1" dir; dir="$(vm_dir "$name")"
  [ -d "$dir" ] || die "no machine named $name"
  if vm_pid "$name" >/dev/null; then stop "$name"; fi
  rm -rf "$dir" "$STATE/known_hosts-$name"
  say "$name destroyed"
}

case "${1:-}" in
  setup) setup ;;
  create) [ $# -ge 2 ] || die "create NAME [options]"; create "${@:2}" ;;
  start) start "${2:?name}" ;;
  stop) stop "${2:?name}" ;;
  status) status "${2:-}" ;;
  destroy) destroy "${2:?name}" ;;
  ssh) state_dir; vm_ssh "${2:?name}" "${@:3}" ;;
  push) state_dir; vm_ssh "${2:?name}" "mkdir -p '${3:?directory}' && tar -x -C '${3}'" ;;
  *) sed -n '2,9p' "$0" | sed 's/^# \{0,1\}//'; exit 2 ;;
esac
