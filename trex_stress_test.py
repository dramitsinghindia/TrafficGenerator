#!/usr/bin/env python3
"""
trex_stress_test.py - TRex Stress & Bottleneck Detection Suite

Stress-tests TRex by ramping up PPS, packet sizes, and concurrent flow counts
to identify performance degradation and hardware/network bottlenecks.

Exports results in JSON and JUnit XML formats for CI/CD integration.
"""
import argparse
import os
import sys
import time
import logging
import json
import xml.etree.ElementTree as ET

logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s [%(levelname)s] %(message)s',
    handlers=[logging.StreamHandler(sys.stdout)]
)
logger = logging.getLogger("trex_stress_test")


def load_trex_api(trex_dir):
    api_path = os.path.join(trex_dir, "automation", "trex_control_plane", "interactive")
    if not os.path.isdir(api_path):
        sys.exit(f"[FAIL] TRex Python API not found at {api_path}")
    sys.path.insert(0, api_path)
    import trex.stl.api as stl
    return stl


def run_stress_cycle(client, stl, tx_port, rx_port, pps, size, proto, duration):
    """Runs a single stress cycle and returns measured metrics."""
    vm = stl.STLVM()
    vm.var(name="src", min_value="16.0.0.1", max_value="16.0.0.254", size=4, op="random")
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
    rx_bps = stats[rx_port]["rx_bps"]

    return {
        "pps": pps,
        "size": size,
        "tx_pkts": tx_pkts,
        "rx_pkts": rx_pkts,
        "tx_bps": tx_bps,
        "rx_bps": rx_bps,
        "loss_pct": (1 - rx_pkts / tx_pkts) * 100 if tx_pkts > 0 else 100,
    }


def generate_junit(results, filename):
    testsuite = ET.Element("testsuite", name="TRexStressTest", tests=str(len(results)))
    for i, r in enumerate(results):
        testcase = ET.SubElement(testsuite, "testcase", name=f"StressCycle_{i+1}")
        passed = r["loss_pct"] < 1.0
        if not passed:
            failure = ET.SubElement(testcase, "failure", message="Packet loss > 1%")
            failure.text = f"PPS: {r['pps']}, Loss: {r['loss_pct']:.2f}%"
    tree = ET.ElementTree(testsuite)
    tree.write(filename, encoding="utf-8", xml_declaration=True)


def main():
    ap = argparse.ArgumentParser(description="TRex Stress & Bottleneck Detection Suite")
    ap.add_argument("--server", default="127.0.0.1")
    ap.add_argument("--trex-dir", default=os.environ.get("TREX_DIR", "/opt/trex/current"))
    ap.add_argument("--tx-port", type=int, default=0)
    ap.add_argument("--rx-port", type=int, default=1)
    ap.add_argument("--pps-start", type=float, default=10000, help="Starting PPS")
    ap.add_argument("--pps-end", type=float, default=1000000, help="Ending PPS")
    ap.add_argument("--pps-step", type=float, default=100000, help="PPS increment step")
    ap.add_argument("--size", type=int, default=64, help="Packet size in bytes")
    ap.add_argument("--proto", choices=['udp', 'tcp'], default='udp')
    ap.add_argument("--duration", type=float, default=5, help="Duration per cycle (seconds)")
    ap.add_argument("--json-output", help="Path to save results in JSON format")
    ap.add_argument("--junit-xml", help="Path to save results in JUnit XML format")
    args = ap.parse_args()

    stl = load_trex_api(args.trex_dir)
    client = stl.STLClient(server=args.server)

    try:
        client.connect()
        logger.info(f"Connected to TRex at {args.server}")
        logger.info(f"Stress test: {args.pps_start} -> {args.pps_end} PPS, step {args.pps_step}")

        results = []
        pps = args.pps_start
        while pps <= args.pps_end:
            logger.info(f"Running stress cycle at {pps} PPS...")
            r = run_stress_cycle(client, stl, args.tx_port, args.rx_port,
                                 pps, args.size, args.proto, args.duration)
            results.append(r)
            logger.info(f"  TX: {r['tx_pkts']}, RX: {r['rx_pkts']}, "
                        f"Loss: {r['loss_pct']:.2f}%, TX BPS: {r['tx_bps']:.2f}")
            if r["loss_pct"] > 5.0:
                logger.warning(f"High packet loss detected at {pps} PPS ({r['loss_pct']:.2f}%)")
            pps += args.pps_step

        # Summary
        summary = {
            "pps_start": args.pps_start,
            "pps_end": args.pps_end,
            "size": args.size,
            "proto": args.proto,
            "cycles": len(results),
            "max_loss_pct": max(r["loss_pct"] for r in results),
            "bottleneck_pps": results[0]["pps"] if results else 0,
        }
        for r in results:
            if r["loss_pct"] > 1.0 and summary["bottleneck_pps"] == results[0]["pps"]:
                summary["bottleneck_pps"] = r["pps"]

        logger.info(f"Stress test complete. Max loss: {summary['max_loss_pct']:.2f}%, "
                    f"Bottleneck at approx: {summary['bottleneck_pps']} PPS")

        if args.json_output:
            with open(args.json_output, 'w') as f:
                json.dump({"summary": summary, "cycles": results}, f, indent=2)
            logger.info(f"Results saved to {args.json_output}")

        if args.junit_xml:
            generate_junit(results, args.junit_xml)
            logger.info(f"JUnit results saved to {args.junit_xml}")

    except Exception as e:
        logger.error(f"Stress test failed: {e}")
        sys.exit(1)
    finally:
        client.disconnect()


if __name__ == "__main__":
    main()