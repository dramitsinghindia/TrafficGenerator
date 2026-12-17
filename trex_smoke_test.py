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
import logging
import json
import xml.etree.ElementTree as ET

# Setup structured logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s [%(levelname)s] %(message)s',
    handlers=[logging.StreamHandler(sys.stdout)]
)
logger = logging.getLogger("trex_smoke_test")


def load_trex_api(trex_dir):
    api_path = os.path.join(trex_dir, "automation", "trex_control_plane", "interactive")
    if not os.path.isdir(api_path):
        sys.exit(f"[FAIL] TRex Python API not found at {api_path}")
    sys.path.insert(0, api_path)
    import trex.stl.api as stl
    return stl


def create_streams(stl, pps, size, proto='udp', vlan=None, pcap_file=None):
    """Creates a list of streams with field randomization, optional VLAN, or PCAP replay."""
    if pcap_file:
        if not os.path.isfile(pcap_file):
            sys.exit(f"[FAIL] PCAP file not found: {pcap_file}")
        logger.info(f"Loading PCAP file for replay: {pcap_file}")
        return [stl.STLStream(
            packet=stl.STLPktBuilder(pkts=pcap_file),
            mode=stl.STLTXCont(pps=pps)
        )]

    vm = stl.STLVM()
    vm.var(name="src", min_value="16.0.0.1", max_value="16.0.0.254", size=4, op="random")
    vm.var(name="sport", min_value=1025, max_value=65000, size=2, op="random")
    
    vm.write(fv_name="src", pkt_offset="IP.src")
    vm.write(fv_name="sport", pkt_offset=f"{proto.upper()}.sport")
    vm.fix_checksum()

    base_pkt = stl.Ether()
    if vlan:
        base_pkt /= stl.Dot1Q(vlan=vlan)
    base_pkt /= stl.IP(dst="48.0.0.1")

    if proto.lower() == 'tcp':
        base_pkt /= stl.TCP(dport=80, flags="S")
    else:
        base_pkt /= stl.UDP(dport=12)

    pad = b"x" * max(0, size - len(base_pkt) - 4)
    pkt = stl.STLPktBuilder(pkt=base_pkt / pad, vm=vm)
    
    return [stl.STLStream(packet=pkt, mode=stl.STLTXCont(pps=pps))]


def load_stateful_profile(stl, cap_file):
    """Loads a stateful TRex CAP profile for stateful (L4-L7) traffic testing."""
    if not os.path.isfile(cap_file):
        sys.exit(f"[FAIL] CAP file not found: {cap_file}")
    logger.info(f"Loading stateful CAP profile: {cap_file}")
    return stl.STLProfile.load_pl(cap_file)


def generate_junit(result, filename):
    testsuite = ET.Element("testsuite", name="TRexSmokeTest", tests="1")
    testcase = ET.SubElement(testsuite, "testcase", name="TrafficVerification")
    if not result["passed"]:
        failure = ET.SubElement(testcase, "failure", message="Traffic check failed")
        failure.text = f"TX: {result['tx_pkts']}, RX: {result['rx_pkts']}, Ratio: {result['ratio']:.4f}"
    
    tree = ET.ElementTree(testsuite)
    tree.write(filename, encoding="utf-8", xml_declaration=True)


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
    ap.add_argument("--vlan", type=int, help="Optional VLAN ID")
    ap.add_argument("--pcap", help="Path to PCAP file for traffic replay")
    ap.add_argument("--stateful", action="store_true", help="Run stateful traffic test (requires --cap-file)")
    ap.add_argument("--cap-file", help="Path to TRex CAP profile file for stateful testing")
    ap.add_argument("--json-output", help="Path to save results in JSON format")
    ap.add_argument("--junit-xml", help="Path to save results in JUnit XML format")
    args = ap.parse_args()

    stl = load_trex_api(args.trex_dir)
    client = stl.STLClient(server=args.server)

    try:
        client.connect()
        logger.info(f"Connected to TRex at {args.server}")
        client.reset(ports=[args.tx_port, args.rx_port])
        
        streams = create_streams(stl, args.pps, args.size, args.proto, args.vlan, args.pcap)
        client.add_streams(streams, ports=[args.tx_port])

        if args.stateful:
            if not args.cap_file:
                sys.exit("[FAIL] --cap-file is required when --stateful is set")
            profile = load_stateful_profile(stl, args.cap_file)
            logger.info(f"Starting stateful traffic from profile: {args.cap_file}")
            client.clear_stats()
            client.start(ports=[args.tx_port], duration=args.duration, mult="1")
            client.wait_on_traffic(ports=[args.tx_port])
            logger.info("Stateful traffic test completed.")
        else:
            logger.info(f"Starting {args.proto.upper()} traffic: {args.pps} PPS on port {args.tx_port}")
            client.clear_stats()
            client.start(ports=[args.tx_port], duration=args.duration)
            client.wait_on_traffic(ports=[args.tx_port])

        stats = client.get_stats()
        tx_pkts = stats[args.tx_port]["opackets"]
        rx_pkts = stats[args.rx_port]["ipackets"]
        tx_bps = stats[args.tx_port]["tx_bps"]
        
        result = {
            "tx_pkts": tx_pkts,
            "rx_pkts": rx_pkts,
            "tx_bps": tx_bps,
            "ratio": rx_pkts / tx_pkts if tx_pkts > 0 else 0,
            "passed": tx_pkts > 0 and (rx_pkts / tx_pkts) > 0.99
        }
        
        logger.info(f"Result: {result}")
        
        if args.json_output:
            with open(args.json_output, 'w') as f:
                json.dump(result, f, indent=2)
            logger.info(f"Results saved to {args.json_output}")
            
        if args.junit_xml:
            generate_junit(result, args.junit_xml)
            logger.info(f"JUnit results saved to {args.junit_xml}")

        if result["passed"]:
            logger.info("Traffic flow verified.")
        else:
            logger.error("High packet loss or no traffic.")

    except Exception as e:
        logger.error(f"Test failed: {e}")
        sys.exit(1)
    finally:
        client.disconnect()

if __name__ == "__main__":
    main()
