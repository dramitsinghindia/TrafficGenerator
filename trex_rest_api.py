#!/usr/bin/env python3
"""
trex_rest_api.py - REST Control Plane for TRex

A lightweight Flask service exposing TRex control over HTTP:
- GET  /status              - TRex server status
- POST /tests/smoke         - Run a smoke test
- POST /tests/stress        - Run a stress test
- GET  /tests/{test_id}     - Get test status/results
- GET  /metrics             - Prometheus-style metrics

Requires: pip install flask
"""
import os
import sys
import json
import uuid
import threading
import logging
from datetime import datetime
from flask import Flask, request, jsonify

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    handlers=[logging.StreamHandler(sys.stdout)]
)
logger = logging.getLogger("trex_rest_api")

app = Flask(__name__)

# In-memory test store (replace with DB in production)
TESTS = {}
TREX_DIR = os.environ.get("TREX_DIR", "/opt/trex/current")
TREX_SERVER = os.environ.get("TREX_SERVER", "127.0.0.1")


def load_stl():
    api_path = os.path.join(TREX_DIR, "automation", "trex_control_plane", "interactive")
    if not os.path.isdir(api_path):
        raise FileNotFoundError(f"TRex API not found at {api_path}")
    sys.path.insert(0, api_path)
    import trex.stl.api as stl
    return stl


def run_smoke_test_async(test_id, pps, size, proto, duration, tx_port, rx_port):
    """Background worker for smoke tests."""
    stl = load_stl()
    client = stl.STLClient(server=TREX_SERVER)
    try:
        client.connect()
        client.reset(ports=[tx_port, rx_port])

        # Build stream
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

        TESTS[test_id].update({
            "status": "completed",
            "finished_at": datetime.utcnow().isoformat(),
            "result": {
                "tx_pkts": tx_pkts,
                "rx_pkts": rx_pkts,
                "tx_bps": tx_bps,
                "ratio": ratio,
                "passed": tx_pkts > 0 and ratio > 0.99,
            }
        })
        logger.info(f"Test {test_id} completed: ratio={ratio:.4f}")
    except Exception as e:
        logger.error(f"Test {test_id} failed: {e}")
        TESTS[test_id].update({
            "status": "failed",
            "finished_at": datetime.utcnow().isoformat(),
            "error": str(e)
        })
    finally:
        client.disconnect()


@app.route("/status", methods=["GET"])
def status():
    """Return TRex server connectivity status."""
    try:
        stl = load_stl()
        client = stl.STLClient(server=TREX_SERVER)
        client.connect()
        client.disconnect()
        return jsonify({"server": TREX_SERVER, "reachable": True})
    except Exception as e:
        return jsonify({"server": TREX_SERVER, "reachable": False, "error": str(e)}), 503


@app.route("/tests/smoke", methods=["POST"])
def smoke_test():
    """Trigger a smoke test. Returns a test ID for polling."""
    data = request.get_json(silent=True) or {}
    test_id = str(uuid.uuid4())

    TESTS[test_id] = {
        "test_id": test_id,
        "type": "smoke",
        "status": "running",
        "created_at": datetime.utcnow().isoformat(),
        "params": data,
    }

    thread = threading.Thread(
        target=run_smoke_test_async,
        args=(
            test_id,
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

    return jsonify({"test_id": test_id, "status": "running"}), 202


@app.route("/tests/<test_id>", methods=["GET"])
def get_test(test_id):
    """Retrieve test status and results."""
    if test_id not in TESTS:
        return jsonify({"error": "test not found"}), 404
    return jsonify(TESTS[test_id])


@app.route("/metrics", methods=["GET"])
def metrics():
    """Prometheus-compatible metrics endpoint."""
    lines = []
    for tid, t in TESTS.items():
        if t.get("status") == "completed" and "result" in t:
            r = t["result"]
            lines.append(f'trex_test_tx_pkts{{test_id="{tid}"}} {r.get("tx_pkts", 0)}')
            lines.append(f'trex_test_rx_pkts{{test_id="{tid}"}} {r.get("rx_pkts", 0)}')
            lines.append(f'trex_test_tx_bps{{test_id="{tid}"}} {r.get("tx_bps", 0)}')
            lines.append(f'trex_test_ratio{{test_id="{tid}"}} {r.get("ratio", 0)}')
    return "\n".join(lines) + "\n", 200, {"Content-Type": "text/plain"}


if __name__ == "__main__":
    port = int(os.environ.get("PORT", 5000))
    logger.info(f"Starting TRex REST API on 0.0.0.0:{port}")
    app.run(host="0.0.0.0", port=port, threaded=True)