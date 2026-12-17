"""
test_smoke.py - Example pytest tests for TRex

Run with:
    pip install pytest
    TREX_SERVER=127.0.0.1 pytest test_smoke.py -v
"""
import pytest


def test_udp_traffic_passes(run_smoke_test):
    """Basic UDP smoke test should pass with low loss."""
    result = run_smoke_test(pps=5000, size=64, proto="udp", duration=2)
    assert result["passed"], f"UDP test failed: {result}"


def test_tcp_traffic_passes(run_smoke_test):
    """Basic TCP smoke test should pass with low loss."""
    result = run_smoke_test(pps=5000, size=64, proto="tcp", duration=2)
    assert result["passed"], f"TCP test failed: {result}"


def test_high_pps_degrades(run_smoke_test):
    """At very high PPS, some packet loss is acceptable (not a hard failure)."""
    result = run_smoke_test(pps=500000, size=64, proto="udp", duration=2)
    # Log the result; assert only on catastrophic failure
    assert result["tx_pkts"] > 0, "No packets transmitted at all"


@pytest.mark.parametrize("size", [64, 256, 1518])
def test_different_frame_sizes(run_smoke_test, size):
    """Verify traffic passes across common frame sizes."""
    result = run_smoke_test(pps=5000, size=size, proto="udp", duration=2)
    assert result["passed"], f"Frame size {size} failed: {result}"