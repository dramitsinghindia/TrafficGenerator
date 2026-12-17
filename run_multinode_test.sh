#!/usr/bin/env bash
# =============================================================================
# run_multinode_test.sh - Orchestrate TRex tests across remote hosts
# =============================================================================
set -euo pipefail

# List of remote TRex nodes (IP or hostname)
NODES=("192.168.1.50" "192.168.1.51")
SSH_USER="root"
DURATION=10
PPS=100000

echo "[INFO] Starting Multi-Node TRex Orchestration..."

for NODE in "${NODES[@]}"; do
    echo "[INFO] Triggering test on node: ${NODE}"
    ssh -o StrictHostKeyChecking=no "${SSH_USER}@${NODE}" \
        "trex-smoke-test --pps ${PPS} --duration ${DURATION} --proto udp" &
done

wait
echo "[INFO] Multi-Node tests completed."
