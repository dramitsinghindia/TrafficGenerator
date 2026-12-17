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
   - Isolates in-use network interfaces automatically to prevent loss of remote connectivity.

3. **`trex_smoke_test.py`**
   - High-level Python automation suite built over TRex STL (Stateless) Python API.
   - Generates randomized multi-flow profiles (UDP/TCP, IP dynamic ranges, dynamic L4 ports, **VLAN tagging**).
   - Validates traffic consistency and exports results in **JSON** or **JUnit XML** formats for CI/CD pipelines.

4. **`trex_exporter.py`**
   - Prometheus sidecar metrics exporter polling TRex via JSON-RPC and exposing performance metrics (`tx_bps`, `rx_bps`, `tx_pps`, `rx_pps`) on port `8000`.

5. **`run_multinode_test.sh`**
   - Orchestration utility to execute parallel tests across multiple TRex nodes via SSH.

---

## 🚀 Quickstart Guide

### 1. Requirements
* **OS**: Rocky Linux 8/9/10, RHEL 8/9, Ubuntu 22.04/24.04.
* **Privileges**: Root access (`sudo`).
* **Hardware**: x86_64 CPU (with SSE4.2 / AVX2), ≥ 4GB RAM, dedicated secondary DPDK-compatible NICs.

### 2. Run Installation
```bash
sudo ./install_trex.sh
```

### 3. Generate Hardware Topology (`trex_cfg.yaml`)
```bash
sudo ./trex_gen_cfg.sh -b
```

### 4. Running TRex Server & Metrics Exporter
```bash
sudo trex-server -i
# To run the Prometheus metrics exporter in parallel:
python3 trex_exporter.py &
```

### 5. Validate Traffic (Smoke Test)
```bash
trex-smoke-test --tx-port 0 --rx-port 1 --pps 500000 --proto udp --vlan 100 --junit-xml results.xml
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
| `--vlan` | Optional 802.1Q VLAN ID | `None` |
| `--size` | L2 Frame size (bytes) | `64` |
| `--duration` | Burst length (seconds) | `10` |
| `--json-output`| Save metrics to JSON file | `None` |
| `--junit-xml` | Save test result to JUnit XML | `None` |
