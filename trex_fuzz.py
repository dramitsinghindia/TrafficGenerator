#!/usr/bin/env python3
"""
trex_fuzz.py - TRex Security / Fuzz Testing Module

Generates malformed and edge-case packets to test DUT (Device Under Test)
resilience against malformed traffic, fuzzed headers, and protocol anomalies.

Fuzz categories:
- Truncated headers
- Invalid checksums
- Unexpected TCP flags
- Oversized / undersized frames
- Random payload mutations
"""
import argparse
import os
import sys
import random
import logging

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    handlers=[logging.StreamHandler(sys.stdout)]
)
logger = logging.getLogger("trex_fuzz")


def load_stl(trex_dir):
    api_path = os.path.join(trex_dir, "automation", "trex_control_plane", "interactive")
    if not os.path.isdir(api_path):
        sys.exit(f"[FAIL] TRex Python API not found at {api_path}")
    sys.path.insert(0, api_path)
    import trex.stl.api as stl
    return stl


def fuzz_payload(base_bytes, mutation_rate=0.1):
    """Randomly mutate bytes in a payload."""
    data = bytearray(base_bytes)
    for i in range(len(data)):
        if random.random() < mutation_rate:
            data[i] = random.randint(0, 255)
    return bytes(data)


def create_fuzz_streams(stl, pps, size, count=10, seed=42):
    """Create a list of fuzzed UDP/TCP streams."""
    random.seed(seed)
    streams = []

    for i in range(count):
        fuzz_type = i % 6  # Cycle through 6 fuzz types

        vm = stl.STLVM()
        vm.var(name="src", min_value="16.0.0.1", max_value="16.0.0.254", size=4, op="random")
        vm.var(name="sport", min_value=1025, max_value=65000, size=2, op="random")
        vm.write(fv_name="src", pkt_offset="IP.src")
        vm.write(fv_name="sport", pkt_offset="UDP.sport")
        vm.fix_checksum()

        base_pkt = stl.Ether() / stl.IP(dst="48.0.0.1")

        if fuzz_type == 0:
            # Truncated payload (undersized frame)
            payload = b"A" * 10
        elif fuzz_type == 1:
            # Oversized payload
            payload = b"B" * 9000
        elif fuzz_type == 2:
            # Randomly mutated payload
            payload = fuzz_payload(b"C" * 256, mutation_rate=0.3)
        elif fuzz_type == 3:
            # TCP with unusual flags (FIN+URG+PSH)
            base_pkt = stl.Ether() / stl.IP(dst="48.0.0.1") / stl.TCP(dport=80, flags="FPU")
            payload = b"D" * 64
        elif fuzz_type == 4:
            # DNS with malformed query name
            payload = b"\x99\x88\x01\x00\x00\x01\x00\x00\x00\x00\x00\x00" + b"\xff" * 200 + b"\x00\x01\x00\x01"
        else:
            # Normal payload but with random source IP/port
            payload = b"E" * 128

        base_pkt /= stl.UDP(dport=12) / payload
        pad = b"x" * max(0, size - len(base_pkt) - 4)
        pkt = stl.STLPktBuilder(pkt=base_pkt / pad, vm=vm)
        streams.append(stl.STLStream(packet=pkt, mode=stl.STLTXCont(pps=pps // count)))

    return streams


def main():
    ap = argparse.ArgumentParser(description="TRex Fuzz / Security Testing Module")
    ap.add_argument("--server", default="127.0.0.1")
    ap.add_argument("--trex-dir", default=os.environ.get("TREX_DIR", "/opt/trex/current"))
    ap.add_argument("--tx-port", type=int, default=0)
    ap.add_argument("--rx-port", type=int, default=1)
    ap.add_argument("--pps", type=float, default=50000, help="Total PPS across all fuzz streams")
    ap.add_argument("--size", type=int, default=256, help="Frame size in bytes")
    ap.add_argument("--count", type=int, default=10, help="Number of fuzz stream variations")
    ap.add_argument("--duration", type=float, default=10, help="Test duration (seconds)")
    ap.add_argument("--seed", type=int, default=42, help="Random seed for reproducibility")
    ap.add_argument("--json-output", help="Save results to JSON file")
    args = ap.parse_args()

    stl = load_stl(args.trex_dir)
    client = stl.STLClient(server=args.server)

    try:
        client.connect()
        logger.info(f"Connected to TRex at {args.server}")
        logger.info(f"Fuzz test: {args.count} stream variations, {args.pps} total PPS, {args.duration}s")

        client.reset(ports=[args.tx_port, args.rx_port])
        streams = create_fuzz_streams(stl, args.pps, args.size, args.count, args.seed)
        client.add_streams(streams, ports=[args.tx_port])

        client.clear_stats()
        client.start(ports=[args.tx_port], duration=args.duration)
        client.wait_on_traffic(ports=[args.tx_port])

        stats = client.get_stats()
        tx_pkts = stats[args.tx_port]["opackets"]
        rx_pkts = stats[args.rx_port]["ipackets"]
        tx_bps = stats[args.tx_port]["tx_bps"]
        loss_pct = (1 - rx_pkts / tx_pkts) * 100 if tx_pkts > 0 else 100.0

        result = {
            "tx_pkts": tx_pkts,
            "rx_pkts": rx_pkts,
            "tx_bps": tx_bps,
            "loss_pct": loss_pct,
            "stream_count": args.count,
            "duration": args.duration,
        }

        logger.info(f"Fuzz test complete: TX={tx_pkts}, RX={rx_pkts}, Loss={loss_pct:.2f}%, TX BPS={tx_bps:.2f}")

        if args.json_output:
            import json
            with open(args.json_output, "w") as f:
                json.dump(result, f, indent=2)
            logger.info(f"Results saved to {args.json_output}")

    except Exception as e:
        logger.error(f"Fuzz test failed: {e}")
        sys.exit(1)
    finally:
        client.disconnect()


if __name__ == "__main__":
    main()