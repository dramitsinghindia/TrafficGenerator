#!/usr/bin/env python3
"""
trex_exporter.py - Simple Prometheus Exporter for TRex Statistics
Polls TRex via JSON-RPC and exposes metrics via HTTP.
"""
from http.server import BaseHTTPRequestHandler, HTTPServer
import os
import sys
import time
import json
import threading

# Add TRex API path
TREX_DIR = os.environ.get("TREX_DIR", "/opt/trex/current")
API_PATH = os.path.join(TREX_DIR, "automation", "trex_control_plane", "interactive")
sys.path.insert(0, API_PATH)
import trex.stl.api as stl

# Global metrics storage
METRICS = {"tx_bps": 0.0, "rx_bps": 0.0, "tx_pps": 0.0, "rx_pps": 0.0}

class MetricsHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.send_header('Content-type', 'text/plain')
        self.end_headers()
        output = (
            f"trex_tx_bps {METRICS['tx_bps']}\n"
            f"trex_rx_bps {METRICS['rx_bps']}\n"
            f"trex_tx_pps {METRICS['tx_pps']}\n"
            f"trex_rx_pps {METRICS['rx_pps']}\n"
        )
        self.wfile.write(output.encode())

def poll_trex():
    client = stl.STLClient()
    try:
        client.connect()
        while True:
            stats = client.get_stats()
            # Aggregate stats from all ports
            tx_bps, rx_bps, tx_pps, rx_pps = 0.0, 0.0, 0.0, 0.0
            for port, data in stats.items():
                if isinstance(port, int):
                    tx_bps += data.get('tx_bps', 0)
                    rx_bps += data.get('rx_bps', 0)
                    tx_pps += data.get('tx_pps', 0)
                    rx_pps += data.get('rx_pps', 0)
            
            METRICS.update({"tx_bps": tx_bps, "rx_bps": rx_bps, "tx_pps": tx_pps, "rx_pps": rx_pps})
            time.sleep(2)
    except Exception as e:
        print(f"Exporter error: {e}")
    finally:
        client.disconnect()

if __name__ == "__main__":
    # Start polling thread
    threading.Thread(target=poll_trex, daemon=True).start()
    
    # Start HTTP server
    port = 8000
    server = HTTPServer(('0.0.0.0', port), MetricsHandler)
    print(f"Prometheus exporter running on port {port}")
    server.serve_forever()
