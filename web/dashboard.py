#!/usr/bin/env python3
"""
web/dashboard.py - TRex Traffic Generator Web Dashboard

Flask web UI that connects to the TRex REST API, providing:
- Tenant management
- Test creation and monitoring
- Real-time metrics visualization
- User verification

Requires:
    pip install flask requests

Usage:
    export TREX_API_URL=http://localhost:5000
    export ADMIN_API_KEY=admin-key-123
    python3 web/dashboard.py
"""
import os
import sys
import json
import logging
from flask import Flask, render_template, request, redirect, url_for, session, flash, jsonify
import requests

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    handlers=[logging.StreamHandler(sys.stdout)]
)
logger = logging.getLogger("trex_dashboard")

app = Flask(__name__)
app.secret_key = os.environ.get("DASHBOARD_SECRET_KEY", "dev-secret-change-in-production")

# Configuration
TREX_API_URL = os.environ.get("TREX_API_URL", "http://localhost:5000")
DEFAULT_API_KEY = os.environ.get("DEFAULT_API_KEY", "admin-key-123")


def api_get(path, api_key=None):
    """Make a GET request to the TRex REST API."""
    headers = {}
    if api_key:
        headers["X-API-Key"] = api_key
    try:
        resp = requests.get(f"{TREX_API_URL}{path}", headers=headers, timeout=10)
        return resp.status_code, resp.json() if resp.headers.get("content-type", "").startswith("application/json") else resp.text
    except requests.exceptions.RequestException as e:
        logger.error(f"API GET {path} failed: {e}")
        return None, {"error": str(e)}


def api_post(path, data, api_key=None):
    """Make a POST request to the TRex REST API."""
    headers = {"Content-Type": "application/json"}
    if api_key:
        headers["X-API-Key"] = api_key
    try:
        resp = requests.post(f"{TREX_API_URL}{path}", headers=headers, json=data, timeout=10)
        return resp.status_code, resp.json() if resp.headers.get("content-type", "").startswith("application/json") else resp.text
    except requests.exceptions.RequestException as e:
        logger.error(f"API POST {path} failed: {e}")
        return None, {"error": str(e)}


def api_delete(path, api_key=None):
    """Make a DELETE request to the TRex REST API."""
    headers = {}
    if api_key:
        headers["X-API-Key"] = api_key
    try:
        resp = requests.delete(f"{TREX_API_URL}{path}", headers=headers, timeout=10)
        return resp.status_code, resp.json() if resp.headers.get("content-type", "").startswith("application/json") else resp.text
    except requests.exceptions.RequestException as e:
        logger.error(f"API DELETE {path} failed: {e}")
        return None, {"error": str(e)}


def get_api_key():
    """Get API key from session or default."""
    return session.get("api_key", DEFAULT_API_KEY)


# ---------------------------------------------------------------------------
# Auth helpers
# ---------------------------------------------------------------------------
def require_api_key(f):
    """Decorator: ensure API key is available."""
    from functools import wraps

    @wraps(f)
    def decorated(*args, **kwargs):
        if not get_api_key():
            flash("No API key configured. Please set DEFAULT_API_KEY or log in.", "warning")
        return f(*args, **kwargs)

    return decorated


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------
@app.route("/")
@require_api_key
def index():
    """Dashboard home: overview of tests and tenants."""
    status, tenants = api_get("/v1/tenants", get_api_key())
    status_tests, tests_data = api_get("/v1/tests", get_api_key())

    tenant_list = tenants if isinstance(tenants, list) else []
    tests = tests_data.get("tests", []) if isinstance(tests_data, dict) else []

    # Summary stats
    total_tests = len(tests)
    running_tests = sum(1 for t in tests if t.get("status") == "running")
    completed_tests = sum(1 for t in tests if t.get("status") == "completed")
    failed_tests = sum(1 for t in tests if t.get("status") == "failed")

    return render_template(
        "dashboard.html",
        tenants=tenant_list,
        tests=tests[:10],  # Show latest 10
        total_tests=total_tests,
        running_tests=running_tests,
        completed_tests=completed_tests,
        failed_tests=failed_tests,
    )


@app.route("/login", methods=["GET", "POST"])
def login():
    """Simple API key login."""
    if request.method == "POST":
        api_key = request.form.get("api_key", "").strip()
        if not api_key:
            flash("API key is required", "error")
            return render_template("login.html")
        # Verify the key works
        status, user_info = api_get("/v1/auth/verify", api_key)
        if status == 200:
            session["api_key"] = api_key
            flash(f"Logged in as {user_info.get('role', 'user')}", "success")
            return redirect(url_for("index"))
        else:
            flash("Invalid API key", "error")
            return render_template("login.html")
    return render_template("login.html")


@app.route("/logout")
def logout():
    session.pop("api_key", None)
    flash("Logged out", "info")
    return redirect(url_for("login"))


@app.route("/tenants")
@require_api_key
def tenants():
    """List all tenants."""
    status, data = api_get("/v1/tenants", get_api_key())
    tenant_list = data if isinstance(data, list) else []
    return render_template("tenants.html", tenants=tenant_list)


@app.route("/tenants/create", methods=["GET", "POST"])
@require_api_key
def create_tenant():
    """Create a new tenant."""
    if request.method == "POST":
        name = request.form.get("name", "").strip()
        if not name:
            flash("Tenant name is required", "error")
            return render_template("create_tenant.html")
        status, data = api_post("/v1/tenants", {"name": name}, get_api_key())
        if status == 201:
            flash(f"Tenant '{name}' created", "success")
            return redirect(url_for("tenants"))
        else:
            msg = data.get("error", "Unknown error") if isinstance(data, dict) else str(data)
            flash(f"Failed to create tenant: {msg}", "error")
    return render_template("create_tenant.html")


@app.route("/tests")
@require_api_key
def tests():
    """List all tests."""
    tenant_filter = request.args.get("tenant")
    path = "/v1/tests"
    if tenant_filter:
        path += f"?tenant={tenant_filter}"
    status, data = api_get(path, get_api_key())
    test_list = data.get("tests", []) if isinstance(data, dict) else []
    return render_template("tests.html", tests=test_list, tenant_filter=tenant_filter)


@app.route("/tests/create", methods=["GET", "POST"])
@require_api_key
def create_test():
    """Create a new smoke test."""
    # Get tenants for dropdown
    status, tenants_data = api_get("/v1/tenants", get_api_key())
    tenant_list = tenants_data if isinstance(tenants_data, list) else []

    if request.method == "POST":
        data = {
            "tenant": request.form.get("tenant", "default"),
            "pps": float(request.form.get("pps", 10000)),
            "size": int(request.form.get("size", 64)),
            "proto": request.form.get("proto", "udp"),
            "duration": float(request.form.get("duration", 5)),
            "tx_port": int(request.form.get("tx_port", 0)),
            "rx_port": int(request.form.get("rx_port", 1)),
        }
        status, result = api_post("/v1/tests", data, get_api_key())
        if status == 202:
            flash(f"Test started: {result.get('test_id', 'unknown')}", "success")
            return redirect(url_for("tests"))
        else:
            msg = result.get("error", "Unknown error") if isinstance(result, dict) else str(result)
            flash(f"Failed to start test: {msg}", "error")

    return render_template("create_test.html", tenants=tenant_list)


@app.route("/tests/<test_id>")
@require_api_key
def test_detail(test_id):
    """View test details and results."""
    status, data = api_get(f"/v1/tests/{test_id}", get_api_key())
    if status == 404:
        flash("Test not found", "error")
        return redirect(url_for("tests"))
    return render_template("test_detail.html", test=data)


@app.route("/tests/<test_id>/delete", methods=["POST"])
@require_api_key
def delete_test(test_id):
    """Delete a test."""
    status, data = api_delete(f"/v1/tests/{test_id}", get_api_key())
    if status in (200, 204):
        flash("Test deleted", "success")
    else:
        msg = data.get("error", "Unknown error") if isinstance(data, dict) else str(data)
        flash(f"Failed to delete test: {msg}", "error")
    return redirect(url_for("tests"))


@app.route("/metrics")
@require_api_key
def metrics():
    """View Prometheus metrics."""
    tenant = request.args.get("tenant")
    path = "/v1/metrics"
    if tenant:
        path += f"?tenant={tenant}"
    status, data = api_get(path, get_api_key())
    metrics_text = data if isinstance(data, str) else json.dumps(data, indent=2)
    return render_template("metrics.html", metrics=metrics_text, tenant=tenant)


@app.route("/api/proxy/<path:subpath>")
@require_api_key
def api_proxy(subpath):
    """Proxy API calls from the frontend (avoids CORS issues)."""
    method = request.method
    api_key = get_api_key()
    headers = {"X-API-Key": api_key} if api_key else {}

    if method == "GET":
        status, data = api_get(f"/v1/{subpath}", api_key)
    elif method == "POST":
        status, data = api_post(f"/v1/{subpath}", request.get_json(silent=True) or {}, api_key)
    elif method == "DELETE":
        status, data = api_delete(f"/v1/{subpath}", api_key)
    else:
        return jsonify({"error": "Method not allowed"}), 405

    return jsonify(data), status or 500


if __name__ == "__main__":
    port = int(os.environ.get("PORT", 8080))
    logger.info(f"Starting TRex Web Dashboard on 0.0.0.0:{port}")
    logger.info(f"TRex API URL: {TREX_API_URL}")
    app.run(host="0.0.0.0", port=port, debug=True)