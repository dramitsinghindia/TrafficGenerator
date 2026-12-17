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
   - Supports **dynamic field randomization**, **VLAN tagging**, **PCAP Replay**, and **stateful CAP profiles**.
   - Exports results in **JSON** and **JUnit XML** for CI/CD pipelines.

4. **`trex_exporter.py`**
   - Prometheus metrics exporter polling TRex via JSON-RPC and exposing performance metrics on port `8000`.

5. **`trex_stress_test.py`**
   - Stress & bottleneck detection suite: ramps PPS across ranges to find performance limits.
   - Detects packet loss thresholds and reports bottleneck PPS.

6. **`trex_api.py`**
   - Clean, Pythonic wrapper around the TRex control-plane API.
   - Context manager support (`with TrexAPI() as trex:`), stream building, and one-shot `run_test()` convenience.

7. **Ansible Playbook & Docker Support**
   - Automated fleet deployment via Ansible (`ansible/deploy.yml`).
   - Management containerization via `docker/Dockerfile`.

8. **Grafana Dashboards**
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

### 4. Stateful Traffic Testing (CAP Profile)
To run stateful L4-L7 traffic simulation:
```bash
trex-smoke-test --stateful --cap-file /path/to/profile.cap --tx-port 0 --rx-port 1 --duration 30
```

### 5. Stress & Bottleneck Testing
To find performance limits by ramping PPS:
```bash
trex-stress-test --pps-start 10000 --pps-end 1000000 --pps-step 100000 --duration 5
```

### 6. Using the Python API Wrapper
```python
from trex_api import TrexAPI

with TrexAPI(server="127.0.0.1") as trex:
    result = trex.run_test(pps=50000, size=64, proto="udp", duration=5)
    print(result)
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
| `--stateful` | Run stateful CAP profile test | `False` |
| `--cap-file` | Path to TRex CAP profile file | `None` |
| `--size` | L2 Frame size (bytes) | `64` |
| `--duration` | Burst length (seconds) | `10` |
| `--json-output`| Save metrics to JSON file | `None` |
| `--junit-xml` | Save test result to JUnit XML | `None` |

---

## 📊 Stress Test Options

| Argument | Description | Default |
| :--- | :--- | :--- |
| `--server` | TRex Server IP / Hostname | `127.0.0.1` |
| `--tx-port` | Port index emitting traffic | `0` |
| `--rx-port` | Port index receiving traffic | `1` |
| `--pps-start` | Starting PPS | `10000` |
| `--pps-end` | Ending PPS | `1000000` |
| `--pps-step` | PPS increment step | `100000` |
| `--size` | Packet size in bytes | `64` |
| `--proto` | Protocol layers (`udp` / `tcp`) | `udp` |
| `--duration` | Duration per cycle (seconds) | `5` |
| `--json-output`| Save results to JSON file | `None` |
| `--junit-xml` | Save results to JUnit XML | `None` |