#!/usr/bin/env python3
"""
trex_auto_tune.py - TRex Auto-Tuning Tool

Automatically sweeps PPS to find:
- Maximum sustainable PPS before packet loss exceeds a threshold
- Optimal frame size vs PPS trade-off curves
- Recommended bottleneck PPS for capacity planning

Exports results in JSON format.
"""
import argparse
import os
import sys
import time
import logging
import json

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    handlers=[logging.StreamHandler(sys.stdout)]
)
logger = logging.getLogger("trex_auto_tune")


def load_stl(trex_dir):
    api_path = os.path.join(trex_dir, "automation", "trex_control_plane", "interactive")
    if not os.path.isdir(api_path):
        sys.exit(f"[FAIL] TRex Python API not found at {api_path}")
    sys.path.insert(0, api_path)
    import trex.stl.api as stl
    return stl


def measure_at_pps(client, stl, tx_port, rx_port, pps, size, proto, duration):
    """Run a single measurement at the given PPS and return metrics."""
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

    client.reset(ports=[tx_port, rx_port])
    client.add_streams(stream, ports=[tx_port])
    client.clear_stats()
    client.start(ports=[tx_port], duration=duration)
    client.wait_on_traffic(ports=[tx_port])

    stats = client.get_stats()
    tx_pkts = stats[tx_port]["opackets"]
    rx_pkts = stats[rx_port]["ipackets"]
    tx_bps = stats[tx_port]["tx_bps"]
    loss_pct = (1 - rx_pkts / tx_pkts) * 100 if tx_pkts > 0 else 100.0

    return {
        "pps": pps,
        "tx_pkts": tx_pkts,
        "rx_pkts": rx_pkts,
        "tx_bps": tx_bps,
        "loss_pct": loss_pct,
    }


def binary_search_max_pps(client, stl, tx_port, rx_port, lo, hi, size, proto, duration,
                          loss_threshold=1.0, step_tolerance=1000):
    """Binary search for the maximum PPS with loss below threshold."""
    logger.info(f"Binary searching max PPS in range [{lo}, {hi}] (loss threshold {loss_threshold}%)")
    best = lo
    while hi - lo > step_tolerance:
        mid = (lo + hi) // 2
        logger.info(f"  Probing PPS={mid}...")
        m = measure_at_pps(client, stl, tx_port, rx_port, mid, size, proto, duration)
        logger.info(f"    loss={m['loss_pct']:.2f}% tx_bps={m['tx_bps']:.2f}")
        if m["loss_pct"] <= loss_threshold:
            best = mid
            lo = mid
        else:
            hi = mid
    return best


def main():
    ap = argparse.ArgumentParser(description="TRex Auto-Tuning Tool")
    ap.add_argument("--server", default="127.0.0.1")
    ap.add_argument("--trex-dir", default=os.environ.get("TREX_DIR", "/opt/trex/current"))
    ap.add_argument("--tx-port", type=int, default=0)
    ap.add_argument("--rx-port", type=int, default=1)
    ap.add_argument("--pps-min", type=float, default=10000, help="Minimum PPS to probe")
    ap.add_argument("--pps-max", type=float, default=5000000, help="Maximum PPS to probe")
    ap.add_argument("--size", type=int, default=64, help="Packet size in bytes")
    ap.add_argument("--proto", choices=["udp", "tcp"], default="udp")
    ap.add_argument("--duration", type=float, default=5, help="Duration per probe (seconds)")
    ap.add_argument("--loss-threshold", type=float, default=1.0, help="Max acceptable loss %")
    ap.add_argument("--json-output", help="Save tuning report to JSON file")
    args = ap.parse_args()

    stl = load_stl(args.trex_dir)
    client = stl.STLClient(server=args.server)

    try:
        client.connect()
        logger.info(f"Connected to TRex at {args.server}")
        logger.info(f"Auto-tuning: {args.pps_min} -> {args.pps_max} PPS, size={args.size}, proto={args.proto}")

        max_pps = binary_search_max_pps(
            client, stl, args.tx_port, args.rx_port,
            args.pps_min, args.pps_max, args.size, args.proto, args.duration,
            args.loss_threshold
        )

        # Final measurement at max_pps
        final = measure_at_pps(client, stl, args.tx_port, args.rx_port, max_pps,
                               args.size, args.proto, args.duration)

        report = {
            "max_sustainable_pps": max_pps,
            "loss_threshold_pct": args.loss_threshold,
            "packet_size": args.size,
            "protocol": args.proto,
            "final_measurement": final,
            "recommendation": f"Use PPS <= {max_pps} for {args.loss_threshold}% loss threshold",
        }

        logger.info("=" * 50)
        logger.info("AUTO-TUNING COMPLETE")
        logger.info("=" * 50)
        logger.info(f"Max sustainable PPS: {max_pps:,}")
        logger.info(f"Final loss: {final['loss_pct']:.2f}%")
        logger.info(f"Final TX BPS: {final['tx_bps']:.2f}")
        logger.info(f"Recommendation: {report['recommendation']}")

        if args.json_output:
            with open(args.json_output, "w") as f:
                json.dump(report, f, indent=2)
            logger.info(f"Report saved to {args.json_output}")

    except Exception as e:
        logger.error(f"Auto-tuning failed: {e}")
        sys.exit(1)
    finally:
        client.disconnect()


if __name__ == "__main__":
    main()