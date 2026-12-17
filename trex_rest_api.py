#!/usr/bin/env python3
"""
trex_rest_api.py - Multi-Tenant REST Control Plane for TRex

A Flask-based REST API with:
- API key authentication
- Role-Based Access Control (admin, operator, viewer)
- Multi-tenancy (tenant isolation for tests and resources)
- Prometheus-compatible metrics

Roles:
  admin   - Full access to all tenants and resources
  operator - Can run tests and view results within assigned tenants
  viewer   - Read-only access to tests and results within assigned tenants

Tenants:
  Each test is associated with a tenant. Users can only access resources
  belonging to their assigned tenants (admins see all).

Usage:
    export TREX_SERVER=127.0.0.1
    export TREX_DIR=/opt/trex/current
    python3 trex_rest_api.py

Authentication:
    Pass API key via header: X-API-Key: <key>

API keys are configured in the USERS dict below (or load from env/config).
"""
import os
import sys
import json
import uuid
import threading
import logging
import functools
from datetime import datetime, timezone
from flask import Flask, request, jsonify, g

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    handlers=[logging.StreamHandler(sys.stdout)]
)
logger = logging.getLogger("trex_rest_api")

app = Flask(__name__)

# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------
TREX_SERVER = os.environ.get("TREX_SERVER", "127.0.0.1")
TREX_DIR = os.environ.get("TREX_DIR", "/opt/trex/current")
PORT = int(os.environ.get("PORT", 5000))

# ---------------------------------------------------------------------------
# Users & RBAC
# ---------------------------------------------------------------------------
# Format: { api_key: {"role": "admin|operator|viewer", "tenants": ["tenant-a", "*"] } }
# "*" means access to all tenants
USERS = {
    "admin-key-123": {"role": "admin", "tenants": ["*"]},
    "operator-key-456": {"role": "operator", "tenants": ["tenant-a", "tenant-b"]},
    "viewer-key-789": {"role": "viewer", "tenants": ["tenant-a"]},
}

# Default tenant if none specified
DEFAULT_TENANT = "default"


def get_current_user():
    """Return the authenticated user dict or None."""
    return getattr(g, "current_user", None)


def get_current_user_key():
    """Return the current API key."""
    return getattr(g, "api_key", None)


def require_auth(f):
    """Decorator: require valid API key."""

    @functools.wraps(f)
    def decorated(*args, **kwargs):
        api_key = request.headers.get("X-API-Key")
        if not api_key:
            return jsonify({"error": "Missing X-API-Key header"}), 401
        user = USERS.get(api_key)
        if not user:
            return jsonify({"error": "Invalid API key"}), 401
        g.api_key = api_key
        g.current_user = user
        return f(*args, **kwargs)

    return decorated


def require_role(*allowed_roles):
    """Decorator: require one of the specified roles."""

    def decorator(f):
        @functools.wraps(f)
        def decorated(*args, **kwargs):
            user = get_current_user()
            if not user:
                return jsonify({"error": "Authentication required"}), 401
            if user["role"] not in allowed_roles:
                return jsonify({"error": f"Insufficient role. Required: {allowed_roles}"}), 403
            return f(*args, **kwargs)

        return decorated

    return decorator


def require_tenant_access(tenant_param="tenant"):
    """Decorator: require access to the specified tenant."""

    def decorator(f):
        @functools.wraps(f)
        def decorated(*args, **kwargs):
            user = get_current_user()
            if not user:
                return jsonify({"error": "Authentication required"}), 401

            tenant = kwargs.get(tenant_param) or request.args.get(tenant_param) or DEFAULT_TENANT
            if "tenant" in request.json if request.is_json else False:
                tenant = request.json.get("tenant", tenant)

            # Admin with "*" or explicit access
            if user["role"] == "admin" and "*" in user["tenants"]:
                g.current_tenant = tenant
                return f(*args, **kwargs)

            if tenant in user["tenants"]:
                g.current_tenant = tenant
                return f(*args, **kwargs)

            return jsonify({"error": f"No access to tenant '{tenant}'"}), 403

        return decorated

    return decorator


# ---------------------------------------------------------------------------
# In-memory stores
# ---------------------------------------------------------------------------
# TESTS: { test_id: { ... } }
# TENANTS: { tenant_name: { created_at, owner, ... } }
TESTS = {}
TENANTS = {}
TESTS_LOCK = threading.Lock()


def ensure_tenant(tenant):
    """Create tenant record if it doesn't exist."""
    if tenant not in TENANTS:
        TENANTS[tenant] = {
            "name": tenant,
            "created_at": datetime.now(timezone.utc).isoformat(),
            "test_count": 0,
        }


def can_access_tenant(user, tenant):
    """Check if user has access to the given tenant."""
    if user["role"] == "admin" and "*" in user["tenants"]:
        return True
    return tenant in user["tenants"]


# ---------------------------------------------------------------------------
# TRex API helper
# ---------------------------------------------------------------------------
def load_stl():
    api_path = os.path.join(TREX_DIR, "automation", "trex_control_plane", "interactive")
    if not os.path.isdir(api_path):
        raise FileNotFoundError(f"TRex API not found at {api_path}")
    sys.path.insert(0, api_path)
    import trex.stl.api as stl
    return stl


def run_smoke_test_async(test_id, tenant, pps, size, proto, duration, tx_port, rx_port):
    """Background worker for smoke tests."""
    stl = load_stl()
    client = stl.STLClient(server=TREX_SERVER)
    try:
        client.connect()
        client.reset(ports=[tx_port, rx_port])

        vm = stl.STLVM()
        vm.var(name="src", min_value="16.0.0.1", max_value="16.0.0.254", size=4, op="random")
        vm.var(name="sport", min_value=1025, max_value=65000, size=2, op="random")
        vm.write(fv_name="src", pkt_offset="IP.src")
        vm.write(fv_name="sport", pkt_offset=f"{proto.upper()}.sport")
        vm.fix_checksum()

        base_pkt = stl.Ether() / stl.IP(dst="48.0.0.1")
        if proto.lower() == "tcp":
            base_pkt /= stl.TCP(dport=80, flags="S")
        else:
            base_pkt /= stl.UDP(dport=12)

        pad = b"x" * max(0, size - len(base_pkt) - 4)
        pkt = stl.STLPktBuilder(pkt=base_pkt / pad, vm=vm)
        stream = stl.STLStream(packet=pkt, mode=stl.STLTXCont(pps=pps))

        client.add_streams(stream, ports=[tx_port])
        client.clear_stats()
        client.start(ports=[tx_port], duration=duration)
        client.wait_on_traffic(ports=[tx_port])

        stats = client.get_stats()
        tx_pkts = stats[tx_port]["opackets"]
        rx_pkts = stats[rx_port]["ipackets"]
        tx_bps = stats[tx_port]["tx_bps"]
        ratio = rx_pkts / tx_pkts if tx_pkts > 0 else 0

        with TESTS_LOCK:
            TESTS[test_id].update({
                "status": "completed",
                "finished_at": datetime.now(timezone.utc).isoformat(),
                "result": {
                    "tx_pkts": tx_pkts,
                    "rx_pkts": rx_pkts,
                    "tx_bps": tx_bps,
                    "ratio": ratio,
                    "passed": tx_pkts > 0 and ratio > 0.99,
                },
            })
            if tenant in TENANTS:
                TENANTS[tenant]["test_count"] = TENANTS[tenant].get("test_count", 0) + 1

        logger.info(f"Test {test_id} (tenant={tenant}) completed: ratio={ratio:.4f}")
    except Exception as e:
        logger.error(f"Test {test_id} failed: {e}")
        with TESTS_LOCK:
            TESTS[test_id].update({
                "status": "failed",
                "finished_at": datetime.now(timezone.utc).isoformat(),
                "error": str(e),
            })
    finally:
        client.disconnect()


# ---------------------------------------------------------------------------
# API Routes
# ---------------------------------------------------------------------------
@app.route("/v1/tenants", methods=["GET"])
@require_auth
@require_role("admin")
def list_tenants():
    """List all tenants (admin only)."""
    return jsonify({"tenants": list(TENANTS.values())})


@app.route("/v1/tenants", methods=["POST"])
@require_auth
@require_role("admin")
def create_tenant():
    """Create a new tenant (admin only)."""
    data = request.get_json(silent=True) or {}
    tenant = data.get("name")
    if not tenant:
        return jsonify({"error": "Missing 'name' field"}), 400
    if tenant in TENANTS:
        return jsonify({"error": f"Tenant '{tenant}' already exists"}), 409
    ensure_tenant(tenant)
    return jsonify(TENANTS[tenant]), 201


@app.route("/v1/tenants/<tenant>", methods=["GET"])
@require_auth
@require_tenant_access(tenant_param="tenant")
def get_tenant(tenant):
    """Get tenant details."""
    if tenant not in TENANTS:
        return jsonify({"error": f"Tenant '{tenant}' not found"}), 404
    return jsonify(TENANTS[tenant])


@app.route("/v1/tests", methods=["POST"])
@require_auth
@require_role("admin", "operator")
def create_test():
    """Trigger a smoke test within a tenant."""
    data = request.get_json(silent=True) or {}
    tenant = data.get("tenant", DEFAULT_TENANT)

    user = get_current_user()
    if not can_access_tenant(user, tenant):
        return jsonify({"error": f"No access to tenant '{tenant}'"}), 403

    ensure_tenant(tenant)

    test_id = str(uuid.uuid4())
    with TESTS_LOCK:
        TESTS[test_id] = {
            "test_id": test_id,
            "tenant": tenant,
            "type": "smoke",
            "status": "running",
            "created_at": datetime.now(timezone.utc).isoformat(),
            "params": data,
            "owner": g.api_key,
        }

    thread = threading.Thread(
        target=run_smoke_test_async,
        args=(
            test_id,
            tenant,
            float(data.get("pps", 10000)),
            int(data.get("size", 64)),
            data.get("proto", "udp"),
            float(data.get("duration", 10)),
            int(data.get("tx_port", 0)),
            int(data.get("rx_port", 1)),
        ),
        daemon=True,
    )
    thread.start()

    return jsonify({"test_id": test_id, "tenant": tenant, "status": "running"}), 202


@app.route("/v1/tests", methods=["GET"])
@require_auth
def list_tests():
    """List tests, filtered by tenant access."""
    user = get_current_user()
    tenant_filter = request.args.get("tenant")

    with TESTS_LOCK:
        results = []
        for t in TESTS.values():
            t_tenant = t.get("tenant", DEFAULT_TENANT)
            # Apply tenant filter
            if tenant_filter and t_tenant != tenant_filter:
                continue
            # Apply RBAC: user can only see their allowed tenants
            if not can_access_tenant(user, t_tenant):
                continue
            results.append(t)

    return jsonify({"tests": results, "count": len(results)})


@app.route("/v1/tests/<test_id>", methods=["GET"])
@require_auth
def get_test(test_id):
    """Retrieve test status and results."""
    user = get_current_user()
    with TESTS_LOCK:
        t = TESTS.get(test_id)
    if not t:
        return jsonify({"error": "Test not found"}), 404

    t_tenant = t.get("tenant", DEFAULT_TENANT)
    if not can_access_tenant(user, t_tenant):
        return jsonify({"error": "Access denied to this test"}), 403

    return jsonify(t)


@app.route("/v1/tests/<test_id>", methods=["DELETE"])
@require_auth
@require_role("admin", "operator")
def delete_test(test_id):
    """Delete a test record."""
    user = get_current_user()
    with TESTS_LOCK:
        t = TESTS.get(test_id)
    if not t:
        return jsonify({"error": "Test not found"}), 404

    t_tenant = t.get("tenant", DEFAULT_TENANT)
    if not can_access_tenant(user, t_tenant):
        return jsonify({"error": "Access denied to this test"}), 403

    with TESTS_LOCK:
        del TESTS[test_id]
    return jsonify({"status": "deleted"})


@app.route("/v1/metrics", methods=["GET"])
@require_auth
def metrics():
    """Prometheus-compatible metrics (tenant-filtered)."""
    user = get_current_user()
    tenant_filter = request.args.get("tenant")

    lines = []
    with TESTS_LOCK:
        for tid, t in TESTS.items():
            t_tenant = t.get("tenant", DEFAULT_TENANT)
            if tenant_filter and t_tenant != tenant_filter:
                continue
            if not can_access_tenant(user, t_tenant):
                continue
            if t.get("status") == "completed" and "result" in t:
                r = t["result"]
                safe_tid = tid.replace("-", "_")
                safe_tenant = t_tenant.replace("-", "_")
                lines.append(f'trex_test_tx_pkts{{test_id="{safe_tid}",tenant="{safe_tenant}"}} {r.get("tx_pkts", 0)}')
                lines.append(f'trex_test_rx_pkts{{test_id="{safe_tid}",tenant="{safe_tenant}"}} {r.get("rx_pkts", 0)}')
                lines.append(f'trex_test_tx_bps{{test_id="{safe_tid}",tenant="{safe_tenant}"}} {r.get("tx_bps", 0)}')
                lines.append(f'trex_test_ratio{{test_id="{safe_tid}",tenant="{safe_tenant}"}} {r.get("ratio", 0)}')

    return "\n".join(lines) + "\n", 200, {"Content-Type": "text/plain"}


@app.route("/v1/auth/verify", methods=["GET"])
@require_auth
def verify():
    """Verify the current API key and return user info."""
    user = get_current_user()
    return jsonify({
        "api_key": g.api_key[:4] + "***",
        "role": user["role"],
        "tenants": user["tenants"],
        "current_tenant": getattr(g, "current_tenant", DEFAULT_TENANT),
    })


# ---------------------------------------------------------------------------
# Error handlers
# ---------------------------------------------------------------------------
@app.errorhandler(404)
def not_found(e):
    return jsonify({"error": "Not found"}), 404


@app.errorhandler(500)
def server_error(e):
    logger.error(f"Internal server error: {e}")
    return jsonify({"error": "Internal server error"}), 500


# ---------------------------------------------------------------------------
# Entrypoint
# ---------------------------------------------------------------------------
if __name__ == "__main__":
    logger.info(f"Starting TRex Multi-Tenant REST API on 0.0.0.0:{PORT}")
    logger.info(f"TRex server: {TREX_SERVER}")
    logger.info(f"Configured users: {list(USERS.keys())}")
    app.run(host="0.0.0.0", port=PORT, threaded=True)