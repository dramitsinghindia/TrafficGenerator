# Cisco TRex Traffic Generator Setup & Automation

This repository provides a complete enterprise automation package to deploy, configure, and run **Cisco TRex Stateless Traffic Generator** on **Rocky Linux (8/9/10)** and **Ubuntu/Debian** platforms.

---

## 🛠️ Components & Architecture

1. **`install_trex.sh`**
   - Automatically prepares host environments: Hugepages allocation, IOMMU setup, kernel args adjustment via `grubby`/`grub`.
   - Downloads and installs TRex to `/opt/trex/`.
   - Configures `vfio-pci` NIC bindings and Python API shims.

2. **`trex_gen_cfg.sh`**
   - Scans system PCI architecture for compatible DPDK NICs.
   - Analyzes NUMA topology and builds multi-threaded mappings for `/etc/trex_cfg.yaml`.

3. **`trex_smoke_test.py`**
   - Advanced Python automation suite built over TRex STL Python API.
   - Supports **dynamic field randomization**, **VLAN tagging**, and **PCAP Replay**.
   - Exports results in **JSON** and **JUnit XML** for CI/CD pipelines.

4. **`trex_exporter.py`**
   - Prometheus metrics exporter polling TRex via JSON-RPC and exposing performance metrics on port `8000`.

5. **Ansible Playbook & Docker Support**
   - Automated fleet deployment via Ansible (`ansible/deploy.yml`).
   - Management containerization via `docker/Dockerfile`.

6. **Grafana Dashboards**
   - Ready-to-import performance dashboard (`grafana/trex_dashboard.json`).

---

## 🚀 Quickstart Guide

### 1. Fleet Deployment via Ansible
To deploy TRex across your server cluster:
```bash
ansible-playbook -i inventory.ini ansible/deploy.yml
```

### 2. Running Management Tools via Docker
Build and run the management container:
```bash
docker build -t trex-manager -f docker/Dockerfile .
docker run -d -p 8000:8000 trex-manager
```

### 3. Traffic Replay (PCAP)
To replay real-world traffic captures:
```bash
trex-smoke-test --pcap /path/to/trace.pcap --tx-port 0 --rx-port 1 --pps 1000000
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
| `--pcap` | Path to PCAP file for trace replay | `None` |
| `--size` | L2 Frame size (bytes) | `64` |
| `--duration` | Burst length (seconds) | `10` |
| `--json-output`| Save metrics to JSON file | `None` |
| `--junit-xml` | Save test result to JUnit XML | `None` |
