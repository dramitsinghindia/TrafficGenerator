"""
conftest.py - pytest fixtures for TRex testing

Provides reusable fixtures for connecting to TRex, managing ports,
and running tests. Usage in test files:

    def test_http_traffic(trex_client):
        result = trex_client.run_test(pps=5000, size=64, proto="udp", duration=2)
        assert result["passed"]
"""
import os
import sys
import pytest


@pytest.fixture(scope="session")
def trex_dir():
    return os.environ.get("TREX_DIR", "/opt/trex/current")


@pytest.fixture(scope="session")
def trex_server():
    return os.environ.get("TREX_SERVER", "127.0.0.1")


@pytest.fixture(scope="session")
def stl(trex_dir):
    """Load the TRex STL API module."""
    api_path = os.path.join(trex_dir, "automation", "trex_control_plane", "interactive")
    if not os.path.isdir(api_path):
        pytest.skip(f"TRex Python API not found at {api_path}")
    sys.path.insert(0, api_path)
    import trex.stl.api as stl
    return stl


@pytest.fixture(scope="session")
def trex_client(stl, trex_server):
    """Connect to TRex and provide a client. Disconnects after session."""
    client = stl.STLClient(server=trex_server)
    client.connect()
    yield client
    try:
        client.disconnect()
    except Exception:
        pass


@pytest.fixture
def reset_ports(trex_client):
    """Reset TX/RX ports before each test."""
    trex_client.reset(ports=[0, 1])
    trex_client.clear_stats(ports=[0, 1])
    yield
    trex_client.clear_stats(ports=[0, 1])


@pytest.fixture
def run_smoke_test(trex_client, stl):
    """Factory fixture: returns a function to run a smoke test and return stats."""

    def _run(pps=5000, size=64, proto="udp", duration=2, tx_port=0, rx_port=1, vlan=None):
        from trex_api import TrexAPI  # reuse the wrapper logic
        # Build stream inline to avoid import coupling issues in tests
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
        if proto.lower() == "tcp":
            base_pkt /= stl.TCP(dport=80, flags="S")
        else:
            base_pkt /= stl.UDP(dport=12)

        pad = b"x" * max(0, size - len(base_pkt) - 4)
        pkt = stl.STLPktBuilder(pkt=base_pkt / pad, vm=vm)
        stream = stl.STLStream(packet=pkt, mode=stl.STLTXCont(pps=pps))

        trex_client.reset(ports=[tx_port, rx_port])
        trex_client.add_streams(stream, ports=[tx_port])
        trex_client.clear_stats(ports=[tx_port, rx_port])
        trex_client.start(ports=[tx_port], duration=duration)
        trex_client.wait_on_traffic(ports=[tx_port])

        stats = trex_client.get_stats()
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

    return _run