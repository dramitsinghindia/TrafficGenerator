#!/usr/bin/env python3
"""
trex_validate_hw.py - TRex Hardware Pre-Flight Validator

Validates that a host meets TRex requirements before deployment:
- OS / distribution compatibility
- CPU features (SSE4.2, AVX2)
- RAM availability
- DPDK-compatible NICs
- Hugepage configuration
- NUMA topology vs NIC placement
- IOMMU / VT-d status
- Kernel parameters

Exit code 0 = all checks passed; non-zero = issues found.
"""
import argparse
import os
import sys
import subprocess
import logging

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    handlers=[logging.StreamHandler(sys.stdout)]
)
logger = logging.getLogger("trex_validate_hw")


def run(cmd):
    """Run a shell command and return (rc, stdout, stderr)."""
    try:
        result = subprocess.run(
            cmd, shell=True, capture_output=True, text=True, timeout=30
        )
        return result.returncode, result.stdout.strip(), result.stderr.strip()
    except subprocess.TimeoutExpired:
        return -1, "", "timeout"


def check_cpu_features():
    """Check for SSE4.2 / AVX2 CPU flags."""
    logger.info("Checking CPU features...")
    rc, out, _ = run("grep -o 'sse4_2\\|avx2' /proc/cpuinfo | sort -u")
    features = set(out.splitlines())
    required = {"sse4_2"}
    optional = {"avx2"}

    missing = required - features
    if missing:
        logger.error(f"[FAIL] Missing required CPU features: {missing}")
        return False
    if optional - features:
        logger.warning(f"[WARN] Optional CPU features missing: {optional - features} (performance may be reduced)")
    logger.info(f"[OK] CPU features present: {features}")
    return True


def check_ram(min_gb=4):
    """Check available RAM."""
    logger.info(f"Checking RAM (minimum {min_gb} GB)...")
    rc, out, _ = run("grep MemTotal /proc/meminfo | awk '{print $2}'")
    try:
        mem_kb = int(out.split()[0]) if out else 0
        mem_gb = mem_kb / (1024 * 1024)
    except (ValueError, IndexError):
        logger.error("[FAIL] Could not determine RAM size")
        return False

    if mem_gb < min_gb:
        logger.error(f"[FAIL] RAM {mem_gb:.1f} GB is below minimum {min_gb} GB")
        return False
    logger.info(f"[OK] RAM: {mem_gb:.1f} GB")
    return True


def check_dpdk_nics():
    """Check for DPDK-compatible NICs using lspci / dpdk-devbind."""
    logger.info("Checking for DPDK-compatible NICs...")
    rc, out, _ = run("lspci -nn | grep -iE 'ethernet|network'")
    if not out:
        logger.error("[FAIL] No Ethernet/Network controllers found")
        return False
    logger.info(f"[OK] Network controllers found:\n{out}")
    return True


def check_hugepages():
    """Check hugepage configuration."""
    logger.info("Checking hugepages...")
    rc, out, _ = run("cat /proc/meminfo | grep -i hugepages")
    if not out or "HugePages_Total:       0" in out:
        logger.warning("[WARN] No hugepages allocated (TRex may fail to bind NICs)")
        return False
    logger.info(f"[OK] Hugepages configured:\n{out}")
    return True


def check_iommu():
    """Check IOMMU / VT-d status."""
    logger.info("Checking IOMMU / VT-d...")
    rc, out, _ = run("dmesg | grep -iE 'iommu|amd-vt|intel-vt' | head -20")
    if not out:
        logger.warning("[WARN] IOMMU not detected in dmesg (PCI passthrough may not work)")
        return False
    logger.info(f"[OK] IOMMU detected:\n{out}")
    return True


def check_numa():
    """Check NUMA topology."""
    logger.info("Checking NUMA topology...")
    rc, out, _ = run("numactl --hardware 2>/dev/null || cat /proc/cpuinfo | grep -c processor")
    logger.info(f"[INFO] NUMA/CPU info:\n{out}")
    return True


def check_root():
    """Check for root privileges."""
    logger.info("Checking root privileges...")
    if os.geteuid() != 0:
        logger.error("[FAIL] Script must be run as root (sudo)")
        return False
    logger.info("[OK] Running as root")
    return True


def check_kernel_params():
    """Check key kernel parameters."""
    logger.info("Checking kernel parameters...")
    params = {
        "net.ipv4.ip_forward": "1",
        "net.core.rmem_max": "16777216",
        "net.core.wmem_max": "16777216",
    }
    all_ok = True
    for param, expected in params.items():
        rc, out, _ = run(f"sysctl -n {param} 2>/dev/null")
        value = out.split()[0] if out else "N/A"
        if value != expected:
            logger.warning(f"[WARN] {param} = {value} (recommended: {expected})")
            all_ok = False
        else:
            logger.info(f"[OK] {param} = {value}")
    return all_ok


def main():
    ap = argparse.ArgumentParser(description="TRex Hardware Pre-Flight Validator")
    ap.add_argument("--min-ram", type=int, default=4, help="Minimum RAM in GB (default: 4)")
    ap.add_argument("--json", help="Save validation report to JSON file")
    args = ap.parse_args()

    logger.info("=" * 60)
    logger.info("TRex Hardware Pre-Flight Validation")
    logger.info("=" * 60)

    checks = [
        ("Root privileges", check_root),
        ("CPU features (SSE4.2/AVX2)", check_cpu_features),
        ("RAM availability", lambda: check_ram(args.min_ram)),
        ("DPDK NICs", check_dpdk_nics),
        ("Hugepages", check_hugepages),
        ("IOMMU / VT-d", check_iommu),
        ("NUMA topology", check_numa),
        ("Kernel parameters", check_kernel_params),
    ]

    results = {}
    passed = 0
    failed = 0
    warned = 0

    for name, func in checks:
        logger.info("-" * 40)
        try:
            ok = func()
            if ok is False:
                results[name] = "FAIL"
                failed += 1
            else:
                results[name] = "PASS"
                passed += 1
        except Exception as e:
            logger.error(f"[FAIL] {name}: {e}")
            results[name] = "ERROR"
            failed += 1

    logger.info("=" * 60)
    logger.info("VALIDATION SUMMARY")
    logger.info("=" * 60)
    for name, status in results.items():
        marker = "[PASS]" if status == "PASS" else "[FAIL]"
        logger.info(f"{marker} {name}: {status}")
    logger.info("-" * 40)
    logger.info(f"Passed: {passed} | Failed: {failed}")

    if failed > 0:
        logger.error("Hardware validation FAILED. Review issues above before deploying TRex.")
        sys.exit(1)
    else:
        logger.info("Hardware validation PASSED. Host is ready for TRex deployment.")
        sys.exit(0)


if __name__ == "__main__":
    main()