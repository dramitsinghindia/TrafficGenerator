#!/usr/bin/env bash
# =============================================================================
# install_trex.sh - Idempotent Cisco TRex installer for Rocky Linux (x86_64)
# =============================================================================
# Targets Rocky Linux 10.x (10.2) and 9.x (9.8). Rocky 8.10 works on a best-effort
# basis. RHEL/AlmaLinux are accepted with a warning. Ubuntu 22.04/24.04 support included.
#
# Every step is safe to re-run. In order, the script:
#   1. Runs pre-flight checks: root, x86_64, Rocky 8/9/10, and SSE4.2.
#      On Rocky 10 it also checks for the x86-64-v3 CPU baseline (AVX2/BMI2/FMA).
#   2. Enables CRB (9/10) or PowerTools (8) and installs build/runtime packages
#   3. Detects hardware: bare metal vs VM, CPU vendor, NUMA layout, 1G-page
#      support, IOMMU state, Secure Boot, and a NIC inventory
#   4. Sets kernel args via grubby: IOMMU, plus 1G hugepages on bare metal.
#      On VMs, or CPUs without pdpe1gb, it uses 2M hugepages via sysctl.
#   5. Loads and persists vfio-pci. Inside VMs without a vIOMMU it enables
#      vfio no-IOMMU mode.
#   6. Downloads and unpacks TRex to /opt/trex/<version> and links
#      /opt/trex/current to it
#   7. Checks the TRex binary's shared libraries, then finds a Python
#      interpreter that can actually load the bundled TRex API. Rocky 10 ships
#      Python 3.12, which some TRex releases may not support. The interpreter
#      that works is saved to /etc/trex/python.env and used by the wrappers.
#   8. Reports on SELinux and firewalld, optionally opens ports, and generates
#      /etc/trex_cfg.yaml with trex_gen_cfg.sh (which must sit next to this script)
#
# Usage:   sudo ./install_trex.sh
#
# Tunables (environment variables):
#   TREX_VERSION=latest         Release to install, e.g. v3.06 (pin this in labs)
#   TREX_UPDATE=0               1 = with TREX_VERSION=latest, fetch again even if installed
#   TREX_BASE=/opt/trex         Install root
#   TREX_TARBALL=/path/x.tgz    Use a local tarball (air-gapped hosts)
#   HUGEPAGE_GB_PER_NODE=4      Hugepage memory to reserve per NUMA node
#   HUGEPAGE_MAX_PCT=50         Never reserve more than this % of RAM
#   OPEN_FIREWALL=0             1 = open TRex RPC ports 4500-4501/tcp in firewalld
#   GEN_CFG=1                   1 = generate /etc/trex_cfg.yaml after install
#   BIND_NICS=0                 1 = also bind the selected NICs to vfio-pci
#   ALLOW_INSECURE_DL=0         1 = retry the download without TLS verification
# =============================================================================
set -Eeuo pipefail

# ----------------------------- tunables --------------------------------------
TREX_VERSION="${TREX_VERSION:-latest}"
TREX_UPDATE="${TREX_UPDATE:-0}"
TREX_BASE="${TREX_BASE:-/opt/trex}"
TREX_URL_BASE="${TREX_URL_BASE:-https://trex-tgn.cisco.com/trex/release}"
TREX_TARBALL="${TREX_TARBALL:-}"
HUGEPAGE_GB_PER_NODE="${HUGEPAGE_GB_PER_NODE:-4}"
HUGEPAGE_MAX_PCT="${HUGEPAGE_MAX_PCT:-50}"
OPEN_FIREWALL="${OPEN_FIREWALL:-0}"
GEN_CFG="${GEN_CFG:-1}"
BIND_NICS="${BIND_NICS:-0}"
ALLOW_INSECURE_DL="${ALLOW_INSECURE_DL:-0}"
TREX_CFG="${TREX_CFG:-/etc/trex_cfg.yaml}"

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
readonly SCRIPT_DIR
readonly LOG_FILE="/var/log/trex-install.log"
readonly PY_ENV_FILE="/etc/trex/python.env"
REBOOT_REQUIRED=0
REBOOT_REASONS=()
TREX_DIR=""
TREX_PYTHON=""

# ----------------------------- helpers ---------------------------------------
log()  { printf '\033[1;34m[INFO]\033[0m  %s\n' "$*"; }
ok()   { printf '\033[1;32m[ OK ]\033[0m  %s\n' "$*"; }
warn() { printf '\033[1;33m[WARN]\033[0m  %s\n' "$*" >&2; }
die()  { printf '\033[1;31m[FAIL]\033[0m  %s\n' "$*" >&2; exit 1; }
trap 'die "Unexpected error at line ${LINENO}: ${BASH_COMMAND}"' ERR

# Write content ($2) to a file ($1) only if it differs.
# Returns 0 if the file changed, 1 if not. Always call it inside an `if`.
write_if_changed() {
  local file="$1" content="$2"
  if [[ -f "$file" ]] && [[ "$(cat "$file")" == "$content" ]]; then
    return 1
  fi
  mkdir -p "$(dirname "$file")"
  printf '%s\n' "$content" > "$file"
  return 0
}

need_reboot() { REBOOT_REQUIRED=1; REBOOT_REASONS+=("$1"); }

# ----------------------------- 1. pre-flight ---------------------------------
preflight() {
  [[ "$(uname -m)" == "x86_64" ]] || die "TRex release binaries are x86_64 only (found $(uname -m))"
  # shellcheck disable=SC1091
  . /etc/os-release
  OS_ID="$ID"
  OS_VER="$VERSION_ID"
  OS_MAJOR="${VERSION_ID%%.*}"
  case "$OS_ID" in
    rocky) ;;
    ubuntu|debian) log "Ubuntu/Debian detected. Proceeding with apt-based installation." ;;
    rhel|almalinux|centos|ol) warn "This script targets Rocky Linux; '$OS_ID' is binary-compatible, so continuing" ;;
    *) die "Unsupported distribution '$OS_ID' (expected Rocky or Ubuntu)" ;;
  esac
  case "$OS_MAJOR" in
    10|9) ;;
    8) warn "Rocky 8.10 receives security fixes only. Rocky 9.x or 10.x is recommended for new TRex hosts." ;;
    *) die "Only Rocky Linux 8/9/10 are supported (found: $PRETTY_NAME)" ;;
  esac

  grep -qw sse4_2 /proc/cpuinfo || die "CPU lacks SSE4.2, which DPDK requires"
  if [[ "$OS_MAJOR" == "10" ]]; then
    # Rocky 10 is built for x86-64-v3. Without these flags, glibc refuses to start programs.
    local f missing=()
    for f in avx avx2 bmi1 bmi2 fma movbe; do
      grep -qw "$f" /proc/cpuinfo || missing+=("$f")
    done
    if (( ${#missing[@]} )); then
      die "Rocky 10 requires an x86-64-v3 CPU (Haswell / Excavator or newer). Missing flags: ${missing[*]}. In a VM, use the 'host-passthrough' CPU model or a v3-capable model. Otherwise, install Rocky 9."
    fi
    ok "CPU meets the x86-64-v3 baseline required by Rocky 10"
  fi
  log "OS: $PRETTY_NAME | kernel $(uname -r)"
}

# ----------------------------- 2. packages -----------------------------------
enable_extra_repos() {
  dnf -y -q install dnf-plugins-core
  local repo="crb"
  if [[ "$OS_MAJOR" == "8" ]]; then repo="powertools"; fi
  if dnf config-manager --set-enabled "$repo" >/dev/null 2>&1; then
    ok "Repository '$repo' enabled"
  elif [[ "$OS_ID" == "rhel" ]] && command -v subscription-manager >/dev/null 2>&1 \
       && subscription-manager repos --enable "codeready-builder-for-rhel-${OS_MAJOR}-x86_64-rpms" >/dev/null 2>&1; then
    ok "CodeReady Builder repository enabled"
  else
    warn "Could not enable '$repo'. Some optional -devel packages may be skipped."
  fi
}

install_packages() {
  if [[ "$OS_ID" == "ubuntu" || "$OS_ID" == "debian" ]]; then
    log "Installing packages via apt"
    apt-get update
    apt-get install -y pciutils dmidecode numactl ethtool iproute2 kmod grub-common \
      tar gzip curl findutils python3 python3-pip gcc g++ make zlib1g-dev \
      libelf-dev rdma-core libibverbs1 libibverbs-dev driverctl lshw
    return 0
  fi
  local required=(
    pciutils dmidecode numactl ethtool iproute kmod grubby tuned
    tar gzip curl which findutils python3
    gcc gcc-c++ make zlib-devel elfutils-libelf-devel
    rdma-core libibverbs            # needed by Mellanox/NVIDIA ConnectX (mlx5) PMD
  )
  local optional=(
    driverctl                       # persistent vfio-pci overrides (generator falls back to sysfs)
    dpdk dpdk-tools                 # dpdk-devbind.py, dpdk-testpmd for diagnostics
    hwloc numactl-devel kernel-headers "kernel-devel-$(uname -r)"
    libibverbs-utils                # ibv_devinfo for Mellanox checks
    mokutil                         # Secure Boot state
    policycoreutils-python-utils    # semanage / audit2allow for SELinux triage
    python3-pip python3-setuptools  # setuptools provides a distutils shim on Python >= 3.12
    lshw
  )
  # Extra interpreters for the TRex client API, if the platform Python cannot load it.
  case "$OS_MAJOR" in
    8) optional+=(python3.11 python39) ;;   # the platform python3 on Rocky 8 is 3.6
    9) optional+=(python3.11 python3.12) ;;
  esac

  log "Installing required packages"
  dnf -y install "${required[@]}"
  log "Installing optional packages (unavailable ones are skipped)"
  dnf -y --setopt=strict=0 install "${optional[@]}" || warn "Some optional packages could not be installed"
  if ! rpm -q "kernel-devel-$(uname -r)" >/dev/null 2>&1; then
    warn "kernel-devel for the running kernel ($(uname -r)) is not installed. It is only needed to build igb_uio. Fix: 'dnf -y update kernel && reboot', then re-run."
  fi
  ok "Packages installed"
}

# ----------------------------- 3. hardware detection -------------------------
detect_hardware() {
  VIRT="$(systemd-detect-virt 2>/dev/null || true)"; VIRT="${VIRT:-none}"
  CPU_VENDOR="$(awk -F': ' '/^vendor_id/{print $2; exit}' /proc/cpuinfo)"
  CPU_MODEL="$(awk -F': ' '/^model name/{print $2; exit}' /proc/cpuinfo)"
  CPU_COUNT="$(nproc --all)"
  NUMA_NODES="$(find /sys/devices/system/node -maxdepth 1 -name 'node[0-9]*' | wc -l)"
  if (( NUMA_NODES < 1 )); then NUMA_NODES=1; fi
  MEM_GB="$(awk '/^MemTotal/{printf "%d", $2/1024/1024}' /proc/meminfo)"
  HAS_1G=0;       if grep -qw pdpe1gb /proc/cpuinfo; then HAS_1G=1; fi
  IOMMU_ACTIVE=0; if [[ -n "$(ls -A /sys/kernel/iommu_groups 2>/dev/null)" ]]; then IOMMU_ACTIVE=1; fi
  SECURE_BOOT="unknown"
  if command -v mokutil >/dev/null 2>&1; then
    if mokutil --sb-state 2>/dev/null | grep -qi enabled; then SECURE_BOOT="enabled"; else SECURE_BOOT="disabled"; fi
  fi
  SYS_VENDOR="$(cat /sys/class/dmi/id/sys_vendor 2>/dev/null || echo unknown)"
  SYS_PRODUCT="$(cat /sys/class/dmi/id/product_name 2>/dev/null || echo unknown)"

  log "---------------- Hardware ----------------"
  log "Board/system  : $SYS_VENDOR $SYS_PRODUCT"
  log "Virtualization: $VIRT"
  log "CPU           : $CPU_MODEL ($CPU_VENDOR, $CPU_COUNT logical CPUs, $NUMA_NODES NUMA node(s))"
  log "Memory        : ${MEM_GB} GiB | 1G pages supported: $([[ $HAS_1G == 1 ]] && echo yes || echo no)"
  log "IOMMU active  : $([[ $IOMMU_ACTIVE == 1 ]] && echo yes || echo no) | Secure Boot: $SECURE_BOOT"

  if [[ -f "$SCRIPT_DIR/trex_gen_cfg.sh" ]]; then
    bash "$SCRIPT_DIR/trex_gen_cfg.sh" -l || warn "NIC inventory failed"
  else
    lspci -Dnn | grep -Ei 'ethernet controller' || warn "No Ethernet controllers found by lspci"
  fi
}

# ----------------------------- 4. kernel cmdline / hugepages -----------------
plan_hugepages() {
  local want_gb=$(( HUGEPAGE_GB_PER_NODE * NUMA_NODES ))
  local cap_gb=$(( MEM_GB * HUGEPAGE_MAX_PCT / 100 ))
  if (( want_gb > cap_gb )); then want_gb=$cap_gb; fi
  if (( want_gb < 1 )); then want_gb=1; fi
  if (( MEM_GB < 4 )); then warn "Only ${MEM_GB} GiB RAM - TRex needs at least ~2 GiB of hugepages to start"; fi

  USE_1G=0
  if [[ $HAS_1G == 1 && "$VIRT" == "none" ]] && (( want_gb >= NUMA_NODES )); then
    USE_1G=1
    HP_COUNT=$want_gb
    log "Hugepage plan: ${HP_COUNT} x 1G (boot-time, spread across $NUMA_NODES node(s))"
  else
    HP_COUNT=$(( want_gb * 512 ))
    log "Hugepage plan: ${HP_COUNT} x 2M (${want_gb} GiB, runtime via sysctl)"
  fi
}

configure_kernel_cmdline() {
  local want=()
  if [[ "$VIRT" == "none" ]]; then
    case "$CPU_VENDOR" in
      GenuineIntel) want+=(intel_iommu=on iommu=pt) ;;
      AuthenticAMD) want+=(amd_iommu=on iommu=pt) ;;
    esac
  fi
  if (( USE_1G )); then
    want+=(default_hugepagesz=1G hugepagesz=1G "hugepages=${HP_COUNT}")
  fi
  if (( ${#want[@]} == 0 )); then
    log "No kernel command-line changes needed for this platform"
    return 0
  fi

  local current tok key a changed=0
  current=" $(grubby --info=DEFAULT | awk -F'"' '/^args=/{print $2}') "
  for a in "${want[@]}"; do
    if [[ "$current" == *" $a "* ]]; then continue; fi
    key="${a%%=*}"
    for tok in $current; do
      if [[ "$tok" == "$key="* ]]; then
        grubby --update-kernel=ALL --remove-args="$tok"
        log "Removed old kernel arg: $tok"
      fi
    done
    grubby --update-kernel=ALL --args="$a"
    log "Added kernel arg: $a"
    changed=1
  done
  if (( changed )); then ok "Kernel command line updated (all installed kernels)"; fi

  local running=" $(cat /proc/cmdline) "
  for a in "${want[@]}"; do
    if [[ "$running" != *" $a "* ]]; then need_reboot "kernel arg '$a' not active yet"; fi
  done
}

configure_hugepages() {
  if ! mountpoint -q /dev/hugepages; then
    mkdir -p /dev/hugepages
    mount -t hugetlbfs nodev /dev/hugepages
  fi

  if (( USE_1G )); then
    local got
    got="$(cat /sys/kernel/mm/hugepages/hugepages-1048576kB/nr_hugepages 2>/dev/null || echo 0)"
    if (( got >= HP_COUNT )); then ok "1G hugepages active: $got"; else need_reboot "1G hugepages ($got/$HP_COUNT allocated)"; fi
    return 0
  fi

  local conf=/etc/sysctl.d/80-trex-hugepages.conf
  if write_if_changed "$conf" "# Managed by install_trex.sh - hugepages for TRex/DPDK
vm.nr_hugepages = ${HP_COUNT}"; then
    log "Wrote $conf"
  fi
  sysctl -q -p "$conf"
  local got
  got="$(awk '/^HugePages_Total/{print $2}' /proc/meminfo)"
  if (( got >= HP_COUNT )); then
    ok "2M hugepages active: $got"
  else
    warn "Only $got/$HP_COUNT 2M hugepages could be allocated (memory fragmentation). A reboot will allocate them all."
    need_reboot "2M hugepages partially allocated"
  fi
}

# ----------------------------- 5. kernel modules -----------------------------
configure_modules() {
  if write_if_changed /etc/modules-load.d/trex-vfio-pci.conf "vfio-pci"; then
    log "vfio-pci set to load at boot"
  fi
  if [[ "$VIRT" != "none" && $IOMMU_ACTIVE -eq 0 ]]; then
    if write_if_changed /etc/modprobe.d/trex-vfio-noiommu.conf "options vfio enable_unsafe_noiommu_mode=1"; then
      warn "VM without vIOMMU detected - vfio no-IOMMU mode enabled persistently"
    fi
  fi

  modprobe vfio-pci || warn "modprobe vfio-pci failed"
  if [[ -f /etc/modprobe.d/trex-vfio-noiommu.conf && -w /sys/module/vfio/parameters/enable_unsafe_noiommu_mode ]]; then
    echo 1 > /sys/module/vfio/parameters/enable_unsafe_noiommu_mode
  fi
  if modprobe uio_pci_generic 2>/dev/null; then
    log "uio_pci_generic available (fallback driver)"
  else
    warn "uio_pci_generic not available in this kernel - vfio-pci will be used exclusively"
  fi
  if [[ "$VIRT" == "none" && $IOMMU_ACTIVE -eq 0 ]]; then
    need_reboot "IOMMU not active (also make sure VT-d / AMD-Vi is enabled in BIOS/UEFI)"
  fi
  ok "Kernel modules configured"
}

report_security() {
  log "SELinux: $(getenforce 2>/dev/null || echo unknown). TRex runs as root and normally works in Enforcing mode; triage denials with: ausearch -m AVC -ts recent"
  if systemctl is-active --quiet firewalld; then
    if [[ "$OPEN_FIREWALL" == "1" ]]; then
      firewall-cmd -q --permanent --add-port=4500-4501/tcp
      firewall-cmd -q --reload
      ok "firewalld: opened 4500-4501/tcp for remote TRex console/API clients"
    else
      log "firewalld active - TRex ports NOT opened (fine for local use). Set OPEN_FIREWALL=1 for remote clients."
    fi
  else
    log "firewalld: inactive"
  fi
  if [[ "$SECURE_BOOT" == "enabled" ]]; then
    warn "Secure Boot is ON: unsigned modules (igb_uio) will NOT load. Use vfio-pci (this script's default)."
  fi
}

# ----------------------------- 6. TRex download ------------------------------
install_trex() {
  mkdir -p "$TREX_BASE"
  if [[ "$TREX_VERSION" == "latest" && -x "$TREX_BASE/current/t-rex-64" && "$TREX_UPDATE" != "1" ]]; then
    TREX_DIR="$(readlink -f "$TREX_BASE/current")"
    ok "TRex already installed at $TREX_DIR (set TREX_UPDATE=1 to fetch the newest release)"
  elif [[ "$TREX_VERSION" != "latest" && -x "$TREX_BASE/$TREX_VERSION/t-rex-64" ]]; then
    TREX_DIR="$TREX_BASE/$TREX_VERSION"
    ok "TRex $TREX_VERSION already installed at $TREX_DIR"
  else
    local tmp tgz url src name
    tmp="$(mktemp -d /tmp/trex-dl.XXXXXX)"
    tgz="$tmp/trex.tar.gz"
    if [[ -n "$TREX_TARBALL" ]]; then
      [[ -f "$TREX_TARBALL" ]] || die "TREX_TARBALL=$TREX_TARBALL not found"
      cp "$TREX_TARBALL" "$tgz"
      log "Using local tarball $TREX_TARBALL"
    else
      url="$TREX_URL_BASE/$TREX_VERSION"
      if [[ "$TREX_VERSION" != "latest" ]]; then url+=".tar.gz"; fi
      log "Downloading $url"
      if ! curl -fSL --retry 3 --connect-timeout 20 -o "$tgz" "$url"; then
        if [[ "$ALLOW_INSECURE_DL" == "1" ]]; then
          warn "Retrying with TLS verification disabled (ALLOW_INSECURE_DL=1)"
          curl -kfSL --retry 3 --connect-timeout 20 -o "$tgz" "$url"
        else
          rm -rf "$tmp"
          die "Download failed: $url. If this is a TLS certificate error, re-run with ALLOW_INSECURE_DL=1; otherwise, download on another host and set TREX_TARBALL=/path/file."
        fi
      fi
    fi
    tar -tzf "$tgz" >/dev/null 2>&1 || { rm -rf "$tmp"; die "Downloaded file is not a valid tar.gz"; }
    tar -xzf "$tgz" -C "$tmp"
    src="$(find "$tmp" -mindepth 2 -maxdepth 2 -name t-rex-64 -printf '%h\n' -quit)"
    [[ -n "$src" ]] || { rm -rf "$tmp"; die "t-rex-64 not found inside tarball"; }
    name="$(basename "$src")"
    TREX_DIR="$TREX_BASE/$name"
    if [[ -d "$TREX_DIR" ]]; then
      log "$TREX_DIR already exists - keeping it"
    else
      mv "$src" "$TREX_DIR"
      ok "TRex $name unpacked to $TREX_DIR"
    fi
    rm -rf "$tmp"
  fi
  ln -sfn "$TREX_DIR" "$TREX_BASE/current"
}

# ----------------------------- 7. verification -------------------------------
verify_libs() {
  local bin="$TREX_DIR/_t-rex-64" missing lib prov
  if [[ ! -f "$bin" ]]; then warn "$bin not found - skipping library check"; return 0; fi
  missing="$(LD_LIBRARY_PATH="$TREX_DIR/so/x86_64:$TREX_DIR/so" ldd "$bin" 2>/dev/null | awk '/not found/{print $1}' | sort -u || true)"
  if [[ -n "$missing" ]]; then
    warn "TRex binary has unresolved libraries:"
    for lib in $missing; do
      prov="$(dnf -q provides "*/$lib" 2>/dev/null | awk 'NR==1{print $1}' || true)"
      warn "  $lib  ->  ${prov:-no package found}"
    done
  else
    ok "All shared libraries for _t-rex-64 resolve"
  fi
}

# Find an interpreter that can import the bundled TRex API AND compile a stock
# stateless profile. This catches Python 3.12 issues (removed distutils/imp)
# on Rocky 10 before you hit them in the console.
select_python() {
  local py out profile="$TREX_DIR/stl/udp_1pkt_simple.py"
  local candidates=(python3 python3.12 python3.11 python3.13 python3.9)
  local probe='import os, sys
d, prof = sys.argv[1], sys.argv[2]
sys.path.insert(0, os.path.join(d, "automation", "trex_control_plane", "interactive"))
from trex.stl.api import STLProfile
if os.path.isfile(prof):
    STLProfile.load(prof)
print(sys.version.split()[0])'

  for py in "${candidates[@]}"; do
    command -v "$py" >/dev/null 2>&1 || continue
    if out="$(cd "$TREX_DIR" && "$py" -c "$probe" "$TREX_DIR" "$profile" 2>&1)"; then
      TREX_PYTHON="$(command -v "$py")"
      ok "TRex Python API works with $py ($(tail -n1 <<< "$out"))"
      break
    else
      warn "$py cannot load the TRex API: $(tail -n1 <<< "$out")"
    fi
  done

  if [[ -z "$TREX_PYTHON" ]]; then
    warn "No installed Python can load this TRex release's API. Options: pin a different release (TREX_VERSION=vX.YY TREX_UPDATE=1),"
    warn "install another python3.x, or run the console/API from a Rocky 9 client host (the server binary may still work)."
    return 0
  fi

  if write_if_changed "$PY_ENV_FILE" "# Managed by install_trex.sh - interpreter verified against $TREX_DIR
PYTHON=$TREX_PYTHON"; then
    log "Saved interpreter choice to $PY_ENV_FILE"
  fi

  # The server-side helper (dpdk_setup_ports.py) runs at every TRex start - check it too.
  if (cd "$TREX_DIR" && timeout 60 "$TREX_PYTHON" ./dpdk_setup_ports.py -s >/dev/null 2>&1); then
    ok "dpdk_setup_ports.py runs under $TREX_PYTHON"
  else
    warn "dpdk_setup_ports.py -s failed under $TREX_PYTHON - run it manually from $TREX_DIR to see the error"
  fi
}

install_wrappers() {
  # The wrappers export PYTHON (from $PY_ENV_FILE). TRex's launcher scripts
  # (trex-console, t-rex-64) use $PYTHON when it is set.
  local preamble="#!/usr/bin/env bash
if [[ -r $PY_ENV_FILE ]]; then . $PY_ENV_FILE; export PYTHON; fi
cd $TREX_BASE/current || exit 1"
  local name changed=0
  if write_if_changed /usr/local/bin/trex-console "$preamble
exec ./trex-console \"\$@\""; then changed=1; fi
  if write_if_changed /usr/local/bin/trex-server "$preamble
exec ./t-rex-64 \"\$@\""; then changed=1; fi
  if [[ -f "$SCRIPT_DIR/trex_smoke_test.py" ]]; then
    install -D -m 0755 "$SCRIPT_DIR/trex_smoke_test.py" /usr/local/libexec/trex_smoke_test.py
    if write_if_changed /usr/local/bin/trex-smoke-test "#!/usr/bin/env bash
if [[ -r $PY_ENV_FILE ]]; then . $PY_ENV_FILE; fi
exec \"\${PYTHON:-python3}\" /usr/local/libexec/trex_smoke_test.py --trex-dir $TREX_BASE/current \"\$@\""; then changed=1; fi
  fi
  for name in trex-console trex-server trex-smoke-test; do
    if [[ -f "/usr/local/bin/$name" ]]; then chmod 0755 "/usr/local/bin/$name"; fi
  done
  if (( changed )); then ok "Wrappers installed: trex-server, trex-console, trex-smoke-test"; fi
}

# ----------------------------- 8. config generation --------------------------
generate_config() {
  local gen="$SCRIPT_DIR/trex_gen_cfg.sh"
  if [[ ! -f "$gen" ]]; then
    warn "trex_gen_cfg.sh not found next to installer - skipping config generation"
    return 0
  fi
  install -m 0755 "$gen" /usr/local/sbin/trex_gen_cfg.sh
  if [[ "$GEN_CFG" != "1" ]]; then log "GEN_CFG=0 - skipping config generation"; return 0; fi
  local args=(-o "$TREX_CFG")
  if [[ "$BIND_NICS" == "1" ]]; then args+=(-b); fi
  if ! /usr/local/sbin/trex_gen_cfg.sh "${args[@]}"; then
    warn "Config generation failed - inspect NICs with: trex_gen_cfg.sh -l"
  fi
}

summary() {
  echo
  log "======================== SUMMARY ========================"
  log "Distribution   : Rocky Linux $OS_VER (kernel $(uname -r))"
  log "TRex directory : $TREX_DIR  (symlink: $TREX_BASE/current)"
  log "Python for API : ${TREX_PYTHON:-NONE WORKING - see warnings above}"
  log "Config file    : $TREX_CFG $([[ -f $TREX_CFG ]] && echo '(present)' || echo '(missing)')"
  log "Hugepages      : $(grep -E '^(HugePages_Total|Hugepagesize)' /proc/meminfo | tr -s ' ' | paste -sd' ')"
  log "Install log    : $LOG_FILE"
  if (( REBOOT_REQUIRED )); then
    warn "REBOOT REQUIRED:"
    local r; for r in "${REBOOT_REASONS[@]}"; do warn "  - $r"; done
    warn "After the reboot, run: sudo trex_gen_cfg.sh -b -f   (binds NICs and refreshes the config)"
  else
    log "Next: sudo trex_gen_cfg.sh -b      # bind NICs (if not done)"
    log "      sudo trex-server -i          # stateless server"
    log "      trex-console  |  trex-smoke-test"
  fi
}

main() {
  [[ $EUID -eq 0 ]] || die "Must run as root: sudo $0"
  exec > >(tee -a "$LOG_FILE") 2>&1
  log "==== TRex installation started $(date -Is) ===="
  preflight
  enable_extra_repos
  install_packages
  detect_hardware
  plan_hugepages
  configure_kernel_cmdline
  configure_hugepages
  configure_modules
  report_security
  install_trex
  verify_libs
  select_python
  install_wrappers
  generate_config
  summary
}

main "$@"
