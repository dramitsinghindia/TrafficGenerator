#!/usr/bin/env python3
"""
trex_api.py - Clean Python Wrapper for TRex Control-Plane API

Provides a high-level, Pythonic interface to the TRex STL (Stateless) and stateful
control plane, simplifying custom test development and integration.
"""
import os
import sys
import time
import logging

logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s [%(levelname)s] %(message)s',
    handlers=[logging.StreamHandler(sys.stdout)]
)
logger = logging.getLogger("trex_api")


class TrexAPI:
    """High-level wrapper around TRex control-plane API."""

    def __init__(self, server="127.0.0.1", trex_dir=None):
        self.server = server
        self.trex_dir = trex_dir or os.environ.get("TREX_DIR", "/opt/trex/current")
        self.client = None
        self.stl = None
        self._load_api()

    def _load_api(self):
        api_path = os.path.join(self.trex_dir, "automation", "trex_control_plane", "interactive")
        if not os.path.isdir(api_path):
            raise FileNotFoundError(f"TRex Python API not found at {api_path}")
        sys.path.insert(0, api_path)
        import trex.stl.api as stl
        self.stl = stl

    def connect(self):
        """Connect to the TRex server."""
        self.client = self.stl.STLClient(server=self.server)
        self.client.connect()
        logger.info(f"Connected to TRex at {self.server}")
        return self

    def disconnect(self):
        """Disconnect from the TRex server."""
        if self.client:
            self.client.disconnect()
            logger.info("Disconnected from TRex server")

    def reset(self, ports=None):
        """Reset statistics and state on specified ports."""
        if self.client is None:
            raise RuntimeError("Not connected to TRex server")
        self.client.reset(ports=ports)
        logger.info(f"Reset ports: {ports}")

    def clear_stats(self, ports=None):
        """Clear port statistics."""
        self.client.clear_stats(ports=ports)

    def create_stream(self, pps, size=64, proto='udp', vlan=None,
                      src_range=("16.0.0.1", "16.0.0.254"),
                      sport_range=(1025, 65000), dst_ip="48.0.0.1", dport=80):
        """
        Build a stateless TRex stream with field randomization.

        Args:
            pps: Packets per second
            size: Frame size in bytes
            proto: 'udp' or 'tcp'
            vlan: Optional 802.1Q VLAN ID
            src_range: (min, max) source IP range
            sport_range: (min, max) source port range
            dst_ip: Destination IP
            dport: Destination port
        """
        vm = self.stl.STLVM()
        vm.var(name="src", min_value=src_range[0], max_value=src_range[1], size=4, op="random")
        vm.var(name="sport", min_value=sport_range[0], max_value=sport_range[1], size=2, op="random")
        vm.write(fv_name="src", pkt_offset="IP.src")
        vm.write(fv_name="sport", pkt_offset=f"{proto.upper()}.sport")
        vm.fix_checksum()

        base_pkt = self.stl.Ether()
        if vlan:
            base_pkt /= self.stl.Dot1Q(vlan=vlan)
        base_pkt /= self.stl.IP(dst=dst_ip)

        if proto.lower() == 'tcp':
            base_pkt /= self.stl.TCP(dport=dport, flags="S")
        else:
            base_pkt /= self.stl.UDP(dport=dport)

        pad = b"x" * max(0, size - len(base_pkt) - 4)
        pkt = self.stl.STLPktBuilder(pkt=base_pkt / pad, vm=vm)
        return self.stl.STLStream(packet=pkt, mode=self.stl.STLTXCont(pps=pps))

    def add_streams(self, streams, ports=None):
        """Add streams to specified ports."""
        self.client.add_streams(streams, ports=ports)
        logger.info(f"Added {len(streams) if isinstance(streams, list) else 1} stream(s) to ports {ports}")

    def start(self, ports=None, duration=None):
        """Start traffic on specified ports."""
        self.client.start(ports=ports, duration=duration)
        logger.info(f"Started traffic on ports: {ports}")

    def wait_on_traffic(self, ports=None):
        """Wait until traffic completes on specified ports."""
        self.client.wait_on_traffic(ports=ports)

    def get_stats(self):
        """Retrieve port statistics."""
        return self.client.get_stats()

    def run_test(self, pps, size=64, proto='udp', duration=10,
                 tx_port=0, rx_port=1, vlan=None):
        """
        Convenience method: reset, add stream, start, wait, and return stats.

        Returns a dict with tx_pkts, rx_pkts, tx_bps, ratio, and passed flag.
        """
        self.reset(ports=[tx_port, rx_port])
        stream = self.create_stream(pps=pps, size=size, proto=proto, vlan=vlan)
        self.add_streams(stream, ports=[tx_port])
        self.clear_stats(ports=[tx_port, rx_port])
        self.start(ports=[tx_port], duration=duration)
        self.wait_on_traffic(ports=[tx_port])

        stats = self.get_stats()
        tx_pkts = stats[tx_port]["opackets"]
        rx_pkts = stats[rx_port]["ipackets"]
        tx_bps = stats[tx_port]["tx_bps"]
        ratio = rx_pkts / tx_pkts if tx_pkts > 0 else 0

        return {
            "tx_pkts": tx_pkts,
            "rx_pkts": rx_pkts,
            "tx_bps": tx_bps,
            "ratio": ratio,
            "passed": tx_pkts > 0 and ratio > 0.99,
        }

    def __enter__(self):
        self.connect()
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        self.disconnect()


# Example usage
if __name__ == "__main__":
    with TrexAPI() as trex:
        result = trex.run_test(pps=50000, size=64, proto="udp", duration=5)
        print(f"Test result: {result}")