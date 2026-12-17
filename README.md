# Cisco TRex Traffic Generator Setup & Automation

This repository provides a complete enterprise automation package to deploy, configure, and run **Cisco TRex Stateless Traffic Generator** on **Rocky Linux (8/9/10)** and **Ubuntu/Debian** platforms.

---

## 🛠️ Components & Architecture

| # | Component | Purpose |
|---|-----------|---------|
| 1 | `install_trex.sh` | Multi-distro installer (Rocky/RHEL + Ubuntu/Debian): hugepages, IOMMU, NIC binding, TRex deployment |
| 2 | `trex_gen_cfg.sh` | NUMA/PCI topology auto-configuration for `/etc/trex_cfg.yaml` |
| 3 | `trex_smoke_test.py` | Stateless + stateful testing, PCAP replay, VLAN, field randomization, JSON/JUnit output |
| 4 | `trex_stress_test.py` | Bottleneck detection via PPS ramping and packet loss analysis |
| 5 | `trex_api.py` | Clean Pythonic wrapper with context manager and `run_test()` convenience |
| 6 | `trex_l7_templates.py` | L7 application templates: HTTP GET/POST, DNS query/amplification, SIP INVITE, MQTT publish |
| 7 | `trex_validate_hw.py` | Pre-flight hardware validator (CPU, RAM, NICs, hugepages, IOMMU, NUMA, kernel params) |
| 8 | `trex_auto_tune.py` | Auto-tuning tool: binary search for max sustainable PPS before packet loss threshold |
| 9 | `trex_fuzz.py` | Security/fuzz testing: malformed headers, truncated/oversized frames, random mutations |
| 10 | `trex_exporter.py` | Prometheus metrics exporter (port 8000) |
| 11 | `trex_rest_api.py` | Flask-based REST control plane for remote TRex test orchestration |
| 12 | `trex_results_db.py` | SQLite results database for trend analysis and regression detection |
| 13 | `conftest.py` + `test_smoke.py` | pytest fixtures and example tests for CI integration |
| 14 | `ansible/deploy.yml` | Fleet-wide Ansible deployment playbook |
| 15 | `docker/Dockerfile` | Containerized management tools |
| 16 | `grafana/trex_dashboard.json` | Ready-to-import Grafana dashboard |
| 17 | `k8s/crds/trexcluster_crd.yaml` | Kubernetes CRD for TRex clusters |
| 18 | `k8s/operator/trex_operator.py` | Kopf-based Kubernetes operator for TRex |
| 19 | `k8s/rbac/` | Kubernetes RBAC (roles, bindings, namespaces) |
| 20 | `k8s/examples/` | Example TrexCluster resources |
| 21 | `web/dashboard.py` | Flask web UI for test orchestration and tenant management |
| 22 | `terraform/` | Terraform modules for AWS VPC and TRex EC2 provisioning |
| 23 | `mtls/scripts/generate_certs.sh` | mTLS certificate generator for zero-trust architecture |
| 24 | `trex_alerting.py` | Multi-channel enterprise alerting (Slack, PagerDuty, Webhooks) |

---

## ☸️ Kubernetes Operator

The TRex operator manages `TrexCluster` custom resources, automatically deploying TRex DaemonSets and Services across your cluster.

### Install the Operator

```bash
# 1. Install operator dependencies
pip install -r k8s/operator/requirements.txt

# 2. Apply RBAC and namespaces
kubectl apply -f k8s/rbac/namespaces.yaml
kubectl apply -f k8s/rbac/operator_rbac.yaml

# 3. Apply the CRD
kubectl apply -f k8s/crds/trexcluster_crd.yaml

# 4. Deploy the operator
kubectl apply -f k8s/operator/operator_deployment.yaml

# 5. Run the operator locally (for development)
python3 k8s/operator/trex_operator.py
```

### Create a TrexCluster

```bash
kubectl apply -f k8s/examples/trexcluster_prod.yaml
```

This creates a DaemonSet running TRex on selected nodes, plus a Service for RPC access.

### Example TrexCluster Spec

```yaml
apiVersion: trex.dramitsinghindia.io/v1
kind: TrexCluster
metadata:
  name: trex-prod
  namespace: trex-tenant-a
spec:
  trexVersion: "v3.05"
  replicas: 3
  txPorts: [0]
  rxPorts: [1]
  pps: 1000000
  duration: 30
  hugepages: "1G=8"
  nicBindings:
    - "0000:03:00.0"
    - "0000:03:00.1"
  resources:
    limits:
      cpu: "8"
      memory: "16Gi"
```

---

## 🔐 Multi-Tenancy & RBAC (REST API)

The REST API now supports API key authentication, role-based access control, and tenant isolation.

### Roles

| Role | Permissions |
|------|-------------|
| `admin` | Full access to all tenants and resources |
| `operator` | Run tests and view results within assigned tenants |
| `viewer` | Read-only access to tests and results within assigned tenants |

### Quickstart

```bash
# Install dependencies
pip install -r requirements.txt

# Start the API server
TREX_SERVER=127.0.0.1 python3 trex_rest_api.py
```

### Authentication

Pass your API key via the `X-API-Key` header:

```bash
curl -H "X-API-Key: admin-key-123" http://localhost:5000/v1/auth/verify
```

### Create a Tenant (Admin Only)

```bash
curl -X POST http://localhost:5000/v1/tenants \
  -H "X-API-Key: admin-key-123" \
  -H "Content-Type: application/json" \
  -d '{"name": "team-alpha"}'
```

### Run a Test Within a Tenant

```bash
curl -X POST http://localhost:5000/v1/tests \
  -H "X-API-Key: operator-key-456" \
  -H "Content-Type: application/json" \
  -d '{
    "tenant": "team-alpha",
    "pps": 10000,
    "size": 64,
    "proto": "udp",
    "duration": 5
  }'
```

### List Tests (Tenant-Scoped)

```bash
# Viewer can only see their assigned tenant
curl -H "X-API-Key: viewer-key-789" \
  "http://localhost:5000/v1/tests?tenant=team-alpha"

# Admin sees all tenants
curl -H "X-API-Key: admin-key-123" \
  "http://localhost:5000/v1/tests"
```

### Prometheus Metrics

```bash
curl -H "X-API-Key: admin-key-123" \
  "http://localhost:5000/v1/metrics"
```

---

## 🌐 Web Dashboard (`web/`)

A Flask-based web UI connecting to the TRex REST API for interactive test orchestration.

### Run the Dashboard
```bash
pip install -r web/requirements.txt
export TREX_API_URL=http://localhost:5000
export DEFAULT_API_KEY=admin-key-123
python3 web/dashboard.py
```
Open `http://localhost:8080` in your browser.

---

## ☁️ Terraform Infrastructure as Code (`terraform/`)

Provision TRex-ready AWS VPCs, security groups, and EC2 instances with hugepages and DPDK bindings.

### Deploy Infrastructure
```bash
cd terraform
terraform init
terraform apply -var-file="examples/dev.tfvars"
```

---

## 🔒 mTLS Zero-Trust & Alerting (`mtls/`, `trex_alerting.py`)

### Generate mTLS Certificates
```bash
cd mtls/scripts
./generate_certs.sh 3650 365 ../certs
```

### Multi-Channel Alerting (Slack / PagerDuty / Webhook)
```python
from trex_alerting import AlertManager

alert = AlertManager(slack_webhook="https://hooks.slack.com/services/...")
alert.send_alert("TRex Test Failed", "High packet loss detected", severity="error")
```

---


## 🚀 Quickstart Guide

### 0. Pre-Flight Hardware Validation
Before deploying, validate the host meets TRex requirements:
```bash
sudo python3 trex_validate_hw.py --min-ram 4 --json hw_report.json
```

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

### 3. Basic Smoke Test
```bash
trex-smoke-test --tx-port 0 --rx-port 1 --pps 500000 --proto udp --vlan 100 --junit-xml results.xml
```

### 4. Traffic Replay (PCAP)
Replay real-world network captures:
```bash
trex-smoke-test --pcap /path/to/trace.pcap --tx-port 0 --rx-port 1 --pps 1000000
```

### 5. Stateful Traffic Testing (CAP Profile)
Run stateful L4-L7 simulation:
```bash
trex-smoke-test --stateful --cap-file /path/to/profile.cap --tx-port 0 --rx-port 1 --duration 30
```

### 6. L7 Application Templates (Python)
```python
from trex_l7_templates import L7Templates
import trex.stl.api as stl

templates = L7Templates(stl)
http_stream = templates.http_get(pps=10000, size=512)
dns_stream  = templates.dns_query(pps=5000, size=256)
sip_stream  = templates.sip_invite(pps=1000, size=600)
mqtt_stream = templates.mqtt_publish(pps=2000, size=256)
```

### 7. Stress & Bottleneck Testing
Find performance limits by ramping PPS:
```bash
trex-stress-test --pps-start 10000 --pps-end 1000000 --pps-step 100000 --duration 5
```

### 8. Auto-Tuning (Binary Search for Max PPS)
```bash
trex-auto-tune --pps-min 10000 --pps-max 5000000 --size 64 --proto udp --json-output tune_report.json
```

### 9. Fuzz / Security Testing
Test DUT resilience against malformed traffic:
```bash
trex-fuzz --pps 50000 --count 10 --duration 10 --json-output fuzz_report.json
```

### 10. Using the Python API Wrapper
```python
from trex_api import TrexAPI

with TrexAPI(server="127.0.0.1") as trex:
    result = trex.run_test(pps=50000, size=64, proto="udp", duration=5)
    print(result)
```

### 11. REST Control Plane
Start the Flask API server:
```bash
TREX_SERVER=127.0.0.1 python3 trex_rest_api.py
# Then trigger tests via HTTP:
curl -X POST http://localhost:5000/tests/smoke -H "Content-Type: application/json" \
  -d '{"pps": 10000, "size": 64, "proto": "udp", "duration": 5}'
```

### 12. pytest Integration
Run CI tests with pytest:
```bash
pip install -r requirements.txt
TREX_SERVER=127.0.0.1 pytest test_smoke.py -v
```

---

## 📊 CLI Options Reference

### trex_smoke_test.py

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
| `--json-output` | Save metrics to JSON file | `None` |
| `--junit-xml` | Save test result to JUnit XML | `None` |

### trex_stress_test.py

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
| `--json-output` | Save results to JSON file | `None` |
| `--junit-xml` | Save results to JUnit XML | `None` |

### trex_auto_tune.py

| Argument | Description | Default |
| :--- | :--- | :--- |
| `--server` | TRex Server IP / Hostname | `127.0.0.1` |
| `--tx-port` | Port index emitting traffic | `0` |
| `--rx-port` | Port index receiving traffic | `1` |
| `--pps-min` | Minimum PPS to probe | `10000` |
| `--pps-max` | Maximum PPS to probe | `5000000` |
| `--size` | Packet size in bytes | `64` |
| `--proto` | Protocol layers (`udp` / `tcp`) | `udp` |
| `--duration` | Duration per probe (seconds) | `5` |
| `--loss-threshold` | Max acceptable loss % | `1.0` |
| `--json-output` | Save tuning report to JSON | `None` |

### trex_fuzz.py

| Argument | Description | Default |
| :--- | :--- | :--- |
| `--server` | TRex Server IP / Hostname | `127.0.0.1` |
| `--tx-port` | Port index emitting traffic | `0` |
| `--rx-port` | Port index receiving traffic | `1` |
| `--pps` | Total PPS across all fuzz streams | `50000` |
| `--size` | Frame size in bytes | `256` |
| `--count` | Number of fuzz stream variations | `10` |
| `--duration` | Test duration (seconds) | `10` |
| `--seed` | Random seed for reproducibility | `42` |
| `--json-output` | Save results to JSON | `None` |

### trex_validate_hw.py

| Argument | Description | Default |
| :--- | :--- | :--- |
| `--min-ram` | Minimum RAM in GB | `4` |
| `--json` | Save validation report to JSON | `None` |

---

## 📈 Observability & CI/CD

- **Prometheus**: Run `trex_exporter.py` and scrape `http://<host>:8000/metrics`
- **Grafana**: Import `grafana/trex_dashboard.json` for throughput and packet rate panels
- **REST API**: `trex_rest_api.py` provides HTTP endpoints for remote test orchestration
- **Results DB**: `trex_results_db.py` stores test history for trend analysis and regression detection
- **pytest**: `conftest.py` + `test_smoke.py` provide CI-ready test fixtures
- **GitHub Actions**: `.github/workflows/lint.yml` runs shellcheck and flake8 on every push

---

## 📦 Requirements

```bash
pip install -r requirements.txt
# Flask>=2.3.0
# pytest>=7.0.0
```

---

## 👥 Contributors

### Maintainers

| Name | GitHub | Role |
|------|--------|------|
| dramitsinghindia | [@dramitsinghindia](https://github.com/dramitsinghindia) | Project Creator & Maintainer |

See [`CONTRIBUTORS.md`](CONTRIBUTORS.md) for contribution guidelines and how to join the project.