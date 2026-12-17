#!/usr/bin/env bash
# =============================================================================
# trex_gen_cfg.sh - Auto-detect NICs + CPU/NUMA topology and generate trex_cfg.yaml
# =============================================================================
# Usage: trex_gen_cfg.sh [options]
#   -l            List the detected Ethernet NICs and exit
#   -o FILE       Output file (default: /etc/trex_cfg.yaml)
#   -p "PCI ..."  Explicit PCI addresses, space separated (e.g. "03:00.0 03:00.1")
#   -n N          Number of ports to use (default: all eligible of one NIC type, max 8)
#   -c N          Worker cores per port pair / dual_if (default: auto)
#   -b            Bind the selected NICs for DPDK (vfio-pci, persistent via driverctl).
#                 Mellanox/NVIDIA (mlx5/mlx4) stay on their kernel driver by design.
#   -d            Dry run: print the YAML to stdout and change nothing
#   -f            Force: overwrite an existing config and allow NICs that carry an
#                 IP address or the default route (DANGEROUS on remote hosts)
#   -h            Help
#
# Safety: any interface carrying the default route or a global IP address is
# treated as management/in-use and is excluded unless you pass -f.
set -Eeuo pipefail

OUT="/etc/trex_cfg.yaml"
PCI_LIST=""
NUM_PORTS=0
CORES=0
DO_BIND=0
DRY_RUN=0
FORCE=0
LIST_ONLY=0
readonly MAX_PORTS=8
readonly MAX_CORES_PER_DUAL_IF=8

log()  { printf '\033[1;34m[INFO]\033[0m  %s\n' "$*" >&2; }
ok()   { printf '\033[1;32m[ OK ]\033[0m  %s\n' "$*" >&2; }
warn() { printf '\033[1;33m[WARN]\033[0m  %s\n' "$*" >&2; }
die()  { printf '\033[1;31m[FAIL]\033[0m  %s\n' "$*" >&2; exit 1; }
usage() { sed -n '3,22p' "$0" | sed 's/^# \{0,1\}//'; exit "${1:-0}"; }

while getopts ":lo:p:n:c:bdfh" opt; do
  case "$opt" in
    l) LIST_ONLY=1 ;;
    o) OUT="$OPTARG" ;;
    p) PCI_LIST="$OPTARG" ;;
    n) NUM_PORTS="$OPTARG" ;;
    c) CORES="$OPTARG" ;;
    b) DO_BIND=1 ;;
    d) DRY_RUN=1 ;;
    f) FORCE=1 ;;
    h) usage 0 ;;
    *) usage 1 ;;
  esac
done
[[ "$NUM_PORTS" =~ ^[0-9]+$ && "$CORES" =~ ^[0-9]+$ ]] || die "-n and -c take non-negative integers"
if (( ! LIST_ONLY && ! DRY_RUN && EUID != 0 )); then die "Run as root (or use -l / -d)"; fi

# ----------------------------- helpers ---------------------------------------
expand_cpulist() {               # "0-3,8,10-11" -> "0 1 2 3 8 10 11"
  local part a b i out=()
  local -a parts
  IFS=',' read -ra parts <<< "$1"
  for part in "${parts[@]}"; do
    if [[ -z "$part" ]]; then continue; fi
    if [[ "$part" == *-* ]]; then
      a="${part%-*}"; b="${part#*-}"
      for ((i = a; i <= b; i++)); do out+=("$i"); done
    else
      out+=("$part")
    fi
  done
  echo "${out[*]}"
}

normalize_pci() {                # "3:00.0" / "03:00.0" -> "0000:03:00.0"
  local p="${1,,}"
  if [[ ! "$p" =~ ^[0-9a-f]{4}: ]]; then p="0000:$p"; fi
  if [[ "$p" =~ ^([0-9a-f]{4}):([0-9a-f]{1}):(.*)$ ]]; then p="${BASH_REMATCH[1]}:0${BASH_REMATCH[2]}:${BASH_REMATCH[3]}"; fi
  echo "$p"
}

short_pci() {                    # strip the default 0000: domain for readability
  if [[ "$1" == 0000:* ]]; then echo "${1#0000:}"; else echo "$1"; fi
}

vendor_name() {
  case "$1" in
    0x8086) echo "Intel" ;;        0x15b3) echo "Mellanox/NVIDIA" ;;
    0x1af4) echo "Virtio" ;;       0x15ad) echo "VMware" ;;
    0x1d0f) echo "AWS-ENA" ;;      0x14e4) echo "Broadcom" ;;
    0x1077) echo "QLogic" ;;       0x1924) echo "Solarflare" ;;
    0x10ec) echo "Realtek" ;;      *)      echo "$1" ;;
  esac
}

# Print "<support>|<bind-mode>" for a NIC.
#   support   : supported | experimental | unsupported (by TRex/DPDK)
#   bind-mode : vfio   -> move to vfio-pci
#               kernel -> bifurcated PMD; leave on the kernel driver (Mellanox)
#               bound  -> already on a DPDK-compatible driver
classify() {
  local drv="$1" vendor="$2"
  case "$drv" in
    mlx5_core|mlx4_core)                          echo "supported|kernel" ;;
    ixgbe|i40e|ice|igb|ixgbevf|iavf|i40evf|e1000) echo "supported|vfio" ;;
    virtio-pci|virtio_pci|vmxnet3)                echo "supported|vfio" ;;
    bnxt_en|igc|e1000e|ena|qede|sfc)              echo "experimental|vfio" ;;
    vfio-pci|uio_pci_generic|igb_uio)             echo "supported|bound" ;;
    none)
      if [[ "$vendor" == "0x15b3" ]]; then echo "supported|kernel"; else echo "experimental|vfio"; fi ;;
    *)                                            echo "unsupported|vfio" ;;
  esac
}

# ----------------------------- discovery -------------------------------------
declare -A INUSE=()
build_inuse() {
  local dev
  while read -r dev; do
    if [[ -n "$dev" ]]; then INUSE["$dev"]="default-route"; fi
  done < <( { ip -o -4 route show default; ip -o -6 route show default; } 2>/dev/null \
            | awk '{for (i = 1; i < NF; i++) if ($i == "dev") print $(i+1)}' | sort -u )
  while read -r dev; do
    if [[ -n "$dev" && -z "${INUSE[$dev]:-}" ]]; then INUSE["$dev"]="has-ip"; fi
  done < <(ip -o addr show scope global 2>/dev/null | awk '{print $2}' | sort -u)
}

PCI=(); VEN=(); DEV=(); DRV=(); IFN=(); NODE=(); SPEED=(); LINK=(); MODEL=(); SUP=(); BIND=(); USE=()
scan_nics() {
  local d pci cls drv ifn n node spd lnk model cl vendor
  for d in /sys/bus/pci/devices/*; do
    cls="$(cat "$d/class" 2>/dev/null || true)"
    if [[ "$cls" != 0x0200* ]]; then continue; fi           # Ethernet controllers only
    pci="${d##*/}"
    vendor="$(cat "$d/vendor")"
    drv="none"
    if [[ -e "$d/driver" ]]; then drv="$(basename "$(readlink -f "$d/driver")")"; fi
    ifn="-"
    for n in "$d"/net/*; do
      if [[ -e "$n" ]]; then ifn="${n##*/}"; fi
      break
    done
    node="$(cat "$d/numa_node" 2>/dev/null || echo -1)"
    if (( node < 0 )); then node=0; fi
    spd="-"; lnk="-"
    if [[ "$ifn" != "-" ]]; then
      lnk="$(cat "/sys/class/net/$ifn/operstate" 2>/dev/null || echo '?')"
      spd="$(cat "/sys/class/net/$ifn/speed" 2>/dev/null || echo '?')"
      if [[ "$spd" == "-1" ]]; then spd="?"; fi
    fi
    model="$(lspci -s "$pci" 2>/dev/null | sed -E 's/^[^ ]+ [^:]+: //' | cut -c1-48 || true)"
    cl="$(classify "$drv" "$vendor")"
    PCI+=("$pci"); VEN+=("$vendor"); DEV+=("$(cat "$d/device")"); DRV+=("$drv")
    IFN+=("$ifn"); NODE+=("$node"); SPEED+=("$spd"); LINK+=("$lnk"); MODEL+=("${model:-unknown}")
    SUP+=("${cl%%|*}"); BIND+=("${cl##*|}"); USE+=("${INUSE[$ifn]:-}")
  done
}

print_inventory() {
  local i note
  printf '\n%-13s %-16s %-5s %-15s %-10s %-4s %-5s %-6s %-12s %s\n' \
    "PCI" "VENDOR" "DEV" "DRIVER" "IFACE" "NUMA" "LINK" "SPEED" "SUPPORT" "MODEL / NOTE" >&2
  for i in "${!PCI[@]}"; do
    note="${MODEL[$i]}"
    if [[ -n "${USE[$i]}" ]]; then note="IN USE (${USE[$i]}) - excluded unless -f"; fi
    printf '%-13s %-16s %-5s %-15s %-10s %-4s %-5s %-6s %-12s %s\n' \
      "$(short_pci "${PCI[$i]}")" "$(vendor_name "${VEN[$i]}")" "${DEV[$i]#0x}" "${DRV[$i]}" \
      "${IFN[$i]}" "${NODE[$i]}" "${LINK[$i]}" "${SPEED[$i]}" "${SUP[$i]}" "$note" >&2
  done
  echo >&2
}

index_of() {
  local i
  for i in "${!PCI[@]}"; do
    if [[ "${PCI[$i]}" == "$1" ]]; then echo "$i"; return 0; fi
  done
  return 1
}

# ----------------------------- port selection --------------------------------
SEL=(); USE_DUMMY=0
select_ports() {
  local i p idx key best="" bestn=0
  if [[ -n "$PCI_LIST" ]]; then
    for p in $PCI_LIST; do
      p="$(normalize_pci "$p")"
      idx="$(index_of "$p")" || die "PCI $p is not a detected Ethernet device (see: $0 -l)"
      if [[ -n "${USE[$idx]}" && $FORCE -eq 0 ]]; then
        die "$p (${IFN[$idx]}) is in use (${USE[$idx]}). Binding it would cut connectivity. Use -f to override."
      fi
      if [[ "${SUP[$idx]}" == "unsupported" ]]; then warn "$p uses driver ${DRV[$idx]} - not a TRex-supported NIC"; fi
      SEL+=("$idx")
    done
  else
    declare -A grp=()
    local -a elig=()
    for i in "${!PCI[@]}"; do
      if [[ "${SUP[$i]}" == "unsupported" ]]; then continue; fi
      if [[ -n "${USE[$i]}" && $FORCE -eq 0 ]]; then continue; fi
      elig+=("$i")
      key="${VEN[$i]}:${DEV[$i]}"
      grp[$key]=$(( ${grp[$key]:-0} + 1 ))
    done
    (( ${#elig[@]} )) || die "No eligible NICs found (all are unsupported or in use). Inspect with -l and pass -p explicitly."
    for key in "${!grp[@]}"; do
      if (( grp[$key] > bestn )); then best="$key"; bestn=${grp[$key]}; fi
    done
    if (( ${#grp[@]} > 1 )); then
      warn "Several NIC models found. A TRex instance must use a single NIC type, so using $best ($bestn port(s)). Override with -p."
    fi
    # Order by NUMA node, then by PCI address, so pairs stay NUMA-local.
    mapfile -t SEL < <(
      for i in "${elig[@]}"; do
        if [[ "${VEN[$i]}:${DEV[$i]}" == "$best" ]]; then echo "${NODE[$i]} ${PCI[$i]} $i"; fi
      done | sort -k1,1n -k2,2 | awk '{print $3}'
    )
  fi

  local n=${#SEL[@]} want=$NUM_PORTS
  if (( want == 0 )); then
    want=$n
    if (( want > MAX_PORTS )); then want=$MAX_PORTS; fi
  fi
  if (( want > n )); then die "Requested $want ports but only $n are eligible"; fi
  SEL=("${SEL[@]:0:want}")
  if (( want % 2 == 1 )); then
    if (( want == 1 )); then
      USE_DUMMY=1
      warn "Only one port is available - pairing it with 'dummy' (TX-only testing)"
    else
      SEL=("${SEL[@]:0:want-1}")
      warn "Odd number of ports - using $((want - 1)) (TRex works in port pairs)"
    fi
  fi

  local nodes_used
  nodes_used="$(for i in "${SEL[@]}"; do echo "${NODE[$i]}"; done | sort -u | wc -l)"
  if (( nodes_used > 1 )); then log "Selected ports span $nodes_used NUMA nodes - cores will be assigned per node"; fi
  for i in "${SEL[@]}"; do
    if [[ "${SUP[$i]}" == "experimental" ]]; then
      warn "$(short_pci "${PCI[$i]}") (${DRV[$i]}) has limited/experimental TRex support - check the release notes"
    fi
  done
}

# ----------------------------- CPU planning ----------------------------------
declare -A POOL=()
PLATFORM=1; MASTER=0; LATENCY=1; C=1; NDUAL=0
DUAL_SOCK=(); DUAL_THREADS=()
plan_cpus() {
  local nd s k per c_auto=999
  if compgen -G "/sys/devices/system/node/node[0-9]*" >/dev/null; then
    for nd in /sys/devices/system/node/node[0-9]*; do
      POOL[${nd##*node}]="$(expand_cpulist "$(cat "$nd/cpulist")")"
    done
  else
    POOL[0]="$(expand_cpulist "$(cat /sys/devices/system/cpu/online)")"
  fi

  # Put the master and latency threads on the NUMA node of the first port.
  local mnode=${NODE[${SEL[0]}]}
  local -a cpus
  read -ra cpus <<< "${POOL[$mnode]:-}"
  if (( ${#cpus[@]} < 3 )); then
    PLATFORM=0
  else
    MASTER=${cpus[0]}; LATENCY=${cpus[1]}
    POOL[$mnode]="${cpus[*]:2}"
  fi

  NDUAL=$(( (${#SEL[@]} + USE_DUMMY) / 2 ))
  declare -A need=()
  for ((k = 0; k < NDUAL; k++)); do
    s=${NODE[${SEL[$((2 * k))]}]}
    DUAL_SOCK[k]=$s
    need[$s]=$(( ${need[$s]:-0} + 1 ))
  done
  for s in "${!need[@]}"; do
    read -ra cpus <<< "${POOL[$s]:-}"
    per=$(( ${#cpus[@]} / need[$s] ))
    if (( per < c_auto )); then c_auto=$per; fi
  done
  if (( c_auto > MAX_CORES_PER_DUAL_IF )); then c_auto=$MAX_CORES_PER_DUAL_IF; fi

  if (( CORES > 0 )); then
    if (( CORES > c_auto )); then
      warn "-c $CORES exceeds the free cores per pair ($c_auto) - using $c_auto"
      C=$c_auto
    else
      C=$CORES
    fi
  else
    C=$c_auto
  fi

  if (( PLATFORM == 0 || C < 1 )); then
    PLATFORM=0; C=1
    warn "Too few CPUs for a dedicated 'platform' section - TRex will auto-assign cores (c: 1)"
    return 0
  fi

  for ((k = 0; k < NDUAL; k++)); do
    s=${DUAL_SOCK[$k]}
    read -ra cpus <<< "${POOL[$s]}"
    DUAL_THREADS[k]="$(IFS=,; echo "${cpus[*]:0:C}" | sed 's/,/, /g')"
    POOL[$s]="${cpus[*]:C}"
  done
}

# ----------------------------- YAML ------------------------------------------
build_yaml() {
  local i p pair ip gw ifaces=() joined nic_type virt
  for i in "${SEL[@]}"; do ifaces+=("'$(short_pci "${PCI[$i]}")'"); done
  if (( USE_DUMMY )); then ifaces+=("'dummy'"); fi
  joined="$(IFS=,; echo "${ifaces[*]}")"; joined="${joined//,/, }"
  nic_type="$(vendor_name "${VEN[${SEL[0]}]}") ${DEV[${SEL[0]}]#0x} (${DRV[${SEL[0]}]})"
  virt="$(systemd-detect-virt 2>/dev/null || true)"

  echo "### Generated by trex_gen_cfg.sh on $(date -Is) for host $(hostname)"
  echo "### Platform: virt=${virt:-none} | NIC: ${nic_type}"
  echo "### Port pairs (dual_if) are (0,1), (2,3), ... Cable or route each pair through the DUT."
  echo "### port_info below assumes a back-to-back/loopback cable per pair; edit ip/default_gw for a real DUT."
  echo "- version: 2"
  echo "  interfaces: [${joined}]"
  echo "  port_limit: ${#ifaces[@]}"
  echo "  c: ${C}"
  echo "  # zmq_pub_port: 4500       # async event channel (default)"
  echo "  # zmq_rpc_port: 4501       # JSON-RPC for console / Python API (default)"
  echo "  port_info:"
  for ((p = 0; p < ${#ifaces[@]}; p++)); do
    pair=$((p / 2))
    if (( p % 2 == 0 )); then ip="10.${pair}.0.1"; gw="10.${pair}.0.2"; else ip="10.${pair}.0.2"; gw="10.${pair}.0.1"; fi
    echo "    - ip: ${ip}"
    echo "      default_gw: ${gw}"
  done
  if (( PLATFORM )); then
    echo "  platform:"
    echo "    master_thread_id: ${MASTER}"
    echo "    latency_thread_id: ${LATENCY}"
    echo "    dual_if:"
    for ((p = 0; p < NDUAL; p++)); do
      echo "      - socket: ${DUAL_SOCK[$p]}"
      echo "        threads: [${DUAL_THREADS[$p]}]"
    done
  fi
}

write_config() {
  local yaml="$1"
  if (( DRY_RUN )); then printf '%s\n' "$yaml"; return 0; fi
  mkdir -p "$(dirname "$OUT")"
  if [[ -f "$OUT" && $FORCE -eq 0 ]]; then
    printf '%s\n' "$yaml" > "${OUT}.new"
    if diff -q <(grep -v '^###' "$OUT") <(grep -v '^###' "${OUT}.new") >/dev/null; then
      ok "$OUT is already up to date"
      rm -f "${OUT}.new"
    else
      warn "$OUT exists and differs - NOT overwritten. Proposed config: ${OUT}.new (use -f to replace)"
      diff -u <(grep -v '^###' "$OUT") <(grep -v '^###' "${OUT}.new") >&2 || true
    fi
    return 0
  fi
  if [[ -f "$OUT" ]]; then cp -p "$OUT" "${OUT}.bak.$(date +%Y%m%d%H%M%S)"; fi
  printf '%s\n' "$yaml" > "$OUT"
  chmod 0644 "$OUT"
  ok "Wrote $OUT"
}

# ----------------------------- binding ---------------------------------------
set_nm_unmanaged() {
  if [[ "$1" == "-" ]]; then return 0; fi
  if systemctl is-active --quiet NetworkManager 2>/dev/null; then
    nmcli device set "$1" managed no >/dev/null 2>&1 || true
  fi
}

persist_nm_unmanaged() {
  if (( $# == 0 )); then return 0; fi
  if ! systemctl is-active --quiet NetworkManager 2>/dev/null; then return 0; fi
  local conf=/etc/NetworkManager/conf.d/99-trex-unmanaged.conf existing="" list m
  if [[ -f "$conf" ]]; then existing="$(sed -n 's/^unmanaged-devices=//p' "$conf")"; fi
  list="$( { tr ';' '\n' <<< "$existing"; for m in "$@"; do echo "mac:$m"; done; } | grep -v '^$' | sort -u | paste -sd';')"
  printf '# Managed by trex_gen_cfg.sh - keep NetworkManager away from TRex ports\n[keyfile]\nunmanaged-devices=%s\n' "$list" > "$conf"
  nmcli general reload conf >/dev/null 2>&1 || systemctl reload NetworkManager || true
  ok "NetworkManager will ignore TRex ports (persistent: $conf)"
}

check_iommu_group() {
  local pci="$1" g other cls
  if [[ ! -d "/sys/bus/pci/devices/$pci/iommu_group/devices" ]]; then return 0; fi
  for g in "/sys/bus/pci/devices/$pci/iommu_group/devices/"*; do
    other="${g##*/}"
    if [[ "$other" == "$pci" ]]; then continue; fi
    cls="$(cat "$g/class" 2>/dev/null || true)"
    if [[ "$cls" == 0x0604* ]]; then continue; fi        # PCI bridges are fine
    warn "$pci shares IOMMU group $(basename "$(readlink -f "/sys/bus/pci/devices/$pci/iommu_group")") with $other - every non-bridge device in the group must be bound to vfio-pci (or unbound)"
  done
}

bind_ports() {
  local i pci ifn target now noiommu macs=()
  modprobe vfio-pci 2>/dev/null || warn "Could not load vfio-pci"
  noiommu="$(cat /sys/module/vfio/parameters/enable_unsafe_noiommu_mode 2>/dev/null || echo N)"
  for i in "${SEL[@]}"; do
    pci="${PCI[$i]}"; ifn="${IFN[$i]}"
    if [[ "$ifn" != "-" ]]; then macs+=("$(cat "/sys/class/net/$ifn/address")"); fi
    case "${BIND[$i]}" in
      bound)
        ok "$(short_pci "$pci") already on DPDK driver ${DRV[$i]}"
        continue ;;
      kernel)
        set_nm_unmanaged "$ifn"
        if [[ "$ifn" != "-" ]]; then ip link set dev "$ifn" up || warn "Could not bring $ifn up"; fi
        ok "$(short_pci "$pci") (${DRV[$i]}) stays on its kernel driver (bifurcated PMD); link set up"
        continue ;;
    esac

    target="vfio-pci"
    if [[ ! -e "/sys/bus/pci/devices/$pci/iommu_group" && "$noiommu" != "Y" ]]; then
      if modprobe uio_pci_generic 2>/dev/null; then
        target="uio_pci_generic"
        warn "$(short_pci "$pci"): no IOMMU group and vfio no-IOMMU mode is off - falling back to uio_pci_generic"
      else
        die "$(short_pci "$pci"): IOMMU inactive (enable VT-d/AMD-Vi, intel_iommu=on, then reboot) and uio_pci_generic is unavailable"
      fi
    fi
    check_iommu_group "$pci"
    set_nm_unmanaged "$ifn"
    if [[ "$ifn" != "-" ]]; then ip link set dev "$ifn" down 2>/dev/null || true; fi

    if command -v driverctl >/dev/null 2>&1; then
      driverctl set-override "$pci" "$target"                 # persistent across reboots
    else
      echo "$target" > "/sys/bus/pci/devices/$pci/driver_override"
      if [[ -e "/sys/bus/pci/devices/$pci/driver" ]]; then echo "$pci" > "/sys/bus/pci/devices/$pci/driver/unbind"; fi
      echo "$pci" > /sys/bus/pci/drivers_probe
      warn "driverctl not installed - binding for $(short_pci "$pci") will NOT survive a reboot"
    fi

    now="none"
    if [[ -e "/sys/bus/pci/devices/$pci/driver" ]]; then now="$(basename "$(readlink -f "/sys/bus/pci/devices/$pci/driver")")"; fi
    if [[ "$now" == "$target" ]]; then
      ok "$(short_pci "$pci") -> $target"
    else
      die "Binding $(short_pci "$pci") to $target failed (current: $now). Check: dmesg | tail -20"
    fi
  done
  persist_nm_unmanaged "${macs[@]}"
}

# ----------------------------- main ------------------------------------------
main() {
  build_inuse
  scan_nics
  (( ${#PCI[@]} )) || die "No Ethernet PCI devices found"
  print_inventory
  if (( LIST_ONLY )); then return 0; fi

  select_ports
  plan_cpus

  local i
  log "Selected ports (in TRex port order):"
  for i in "${!SEL[@]}"; do
    log "  port $i: $(short_pci "${PCI[${SEL[$i]}]}")  ${DRV[${SEL[$i]}]}  NUMA ${NODE[${SEL[$i]}]}  iface ${IFN[${SEL[$i]}]}"
  done
  if (( USE_DUMMY )); then log "  port ${#SEL[@]}: dummy"; fi
  if (( PLATFORM )); then log "Cores: master=$MASTER latency=$LATENCY, $C worker(s) per pair"; fi

  write_config "$(build_yaml)"

  if (( DO_BIND && ! DRY_RUN )); then
    bind_ports
  elif (( ! DRY_RUN )); then
    log "NICs not bound (run again with -b, or TRex will attempt binding at startup)"
  fi
}

main "$@"
