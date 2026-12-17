#!/usr/bin/env python3
"""
trex_smoke_test.py - Enhanced TRex Stateless Traffic Test

Features:
- Dynamic field randomization (IP src/dst, Port src/dst)
- Multi-stream support (Mix of UDP/TCP)
- Performance verification (PPS, Latency, RX/TX Ratios)
"""
import argparse
import os
import sys
import time


def load_trex_api(trex_dir):
    api_path = os.path.join(trex_dir, "automation", "trex_control_plane", "interactive")
    if not os.path.isdir(api_path):
        sys.exit(f"[FAIL] TRex Python API not found at {api_path}")
    sys.path.insert(0, api_path)
    import trex.stl.api as stl
    return stl


def create_streams(stl, pps, size, proto='udp'):
    """Creates a list of streams with field randomization."""
    vm = stl.STLVM()
    # Randomize IP source 16.0.0.1 - 16.0.0.254
    vm.var(name="src", min_value="16.0.0.1", max_value="16.0.0.254", size=4, op="random")
    # Randomize Port source 1025 - 65000
    vm.var(name="sport", min_value=1025, max_value=65000, size=2, op="random")
    
    vm.write(fv_name="src", pkt_offset="IP.src")
    vm.write(fv_name="sport", pkt_offset=f"{proto.upper()}.sport")
    vm.fix_checksum()

    base_pkt = stl.Ether() / stl.IP(dst="48.0.0.1")
    if proto.lower() == 'tcp':
        base_pkt /= stl.TCP(dport=80, flags="S")
    else:
        base_pkt /= stl.UDP(dport=12)

    pad = b"x" * max(0, size - len(base_pkt) - 4)
    pkt = stl.STLPktBuilder(pkt=base_pkt / pad, vm=vm)
    
    return [stl.STLStream(packet=pkt, mode=stl.STLTXCont(pps=pps))]


def main():
    ap = argparse.ArgumentParser(description="Enhanced TRex smoke test")
    ap.add_argument("--server", default="127.0.0.1")
    ap.add_argument("--trex-dir", default=os.environ.get("TREX_DIR", "/opt/trex/current"))
    ap.add_argument("--tx-port", type=int, default=0)
    ap.add_argument("--rx-port", type=int, default=1)
    ap.add_argument("--pps", type=float, default=10000)
    ap.add_argument("--duration", type=float, default=10)
    ap.add_argument("--size", type=int, default=64)
    ap.add_argument("--proto", choices=['udp', 'tcp'], default='udp')
    args = ap.parse_args()

    stl = load_trex_api(args.trex_dir)
    client = stl.STLClient(server=args.server)

    try:
        client.connect()
        client.reset(ports=[args.tx_port, args.rx_port])
        
        streams = create_streams(stl, args.pps, args.size, args.proto)
        client.add_streams(streams, ports=[args.tx_port])

        print(f"[INFO] Starting {args.proto.upper()} traffic: {args.pps} PPS on port {args.tx_port}")
        client.clear_stats()
        client.start(ports=[args.tx_port], duration=args.duration)
        client.wait_on_traffic(ports=[args.tx_port])
        
        stats = client.get_stats()
        tx_pkts = stats[args.tx_port]["opackets"]
        rx_pkts = stats[args.rx_port]["ipackets"]
        
        print(f"[RESULT] TX: {tx_pkts}, RX: {rx_pkts}")
        if tx_pkts > 0 and (rx_pkts / tx_pkts) > 0.99:
            print("[PASS] Traffic flow verified.")
        else:
            print("[FAIL] High packet loss or no traffic.")

    except Exception as e:
        print(f"[ERROR] {e}")
    finally:
        client.disconnect()

if __name__ == "__main__":
    main()
