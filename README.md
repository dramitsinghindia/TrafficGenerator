# Cisco TRex Traffic Generator Setup & Automation

This repository provides a complete automation package to deploy, configure, and run **Cisco TRex Stateless Traffic Generator** on **Rocky Linux (8/9/10)** and **Ubuntu/Debian** platforms.

---

## 🛠️ Components

1. **`install_trex.sh`**
   - Automatically prepares the host environment: Hugepages allocation, IOMMU setup, kernel args adjustment via `grubby`/`grub`.
   - Downloads and installs the requested/latest TRex build to `/opt/trex/`.
   - Setup persistence rules for `vfio-pci` NIC bindings.
   - Detects system Python environments to configure TRex control-plane shims.

2. **`trex_gen_cfg.sh`**
   - Scans system PCI architecture for compatible DPDK NICs.
   - Analyzes NUMA topology and builds a multi-threaded mapping for `/etc/trex_cfg.yaml`.
   - Isolates in-use network interfaces (e.g., control/management paths) automatically to prevent loss of remote connectivity.

3. **`trex_smoke_test.py`**
   - High-level Python automation suite built over TRex STL (Stateless) Python API.
   - Generates randomized multi-flow profiles (UDP/TCP, IP dynamic ranges, dynamic L4 ports).
   - Validates traffic consistency (calculates Expected vs Actual packets, PPS, RX/TX ratios).

---

## 🚀 Quickstart Guide

### 1. Requirements
* **OS**: Rocky Linux 8/9/10, RHEL 8/9, Ubuntu 22.04/24.04.
* **Privileges**: Root access (`sudo`).
* **Hardware**: x86_64 CPU (with SSE4.2 / AVX2), ≥ 4GB RAM, dedicated secondary DPDK-compatible NICs (Intel i40e/ixgbe/ice, Mellanox mlx5).

### 2. Run Installation
Execute the automated installer:
```bash
sudo ./install_trex.sh
```
*Optional environment overrides:*
```bash
# Custom release and automatic NIC binding
sudo TREX_VERSION=v3.05 BIND_NICS=1 ./install_trex.sh
```

### 3. Generate Hardware Topology (`trex_cfg.yaml`)
To auto-generate the server topology:
```bash
sudo ./trex_gen_cfg.sh -b
```
View available interfaces:
```bash
./trex_gen_cfg.sh -l
```

### 4. Running TRex Server
Launch TRex in stateless interactive mode:
```bash
sudo trex-server -i
```

### 5. Validate Traffic (Smoke Test)
Run the verification script to transmit flows across ports:
```bash
trex-smoke-test --tx-port 0 --rx-port 1 --pps 500000 --proto udp --duration 10
```

---

## 📊 Smoke Test Options

| Argument | Description | Default |
| :--- | :--- | :--- |
| `--server` | TRex Server IP / Hostname | `127.0.0.1` |
| `--tx-port` | Port index emitting traffic | `0` |
| `--rx-port` | Port index receiving traffic | `1` |
| `--pps` | Packets Per Second rate limit | `10000` |
| `--proto` | Protocol layers (`udp` / `tcp`) | `udp` |
| `--size` | L2 Frame size (bytes) | `64` |
| `--duration` | Burst length (seconds) | `10` |

---

## ⚡ Multi-Node Automation
To orchestrate traffic tests across remote TRex nodes via SSH, use standard SSH execution with `trex-smoke-test`:
```bash
ssh root@node-1 "trex-smoke-test --server 127.0.0.1 --tx-port 0 --rx-port 1 --pps 1000000"
```
