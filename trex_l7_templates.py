#!/usr/bin/env python3
"""
trex_l7_templates.py - L7 Application Traffic Templates

Generates realistic L7 traffic profiles for common application protocols:
- HTTP/HTTPS (GET, POST, keep-alive)
- DNS (queries, responses, amplification)
- SIP/RTP (VoIP call setup, media)
- MQTT (IoT publish/subscribe)

Usage:
    from trex_l7_templates import L7Templates
    import trex.stl.api as stl

    templates = L7Templates(stl)
    http_stream = templates.http_get(pps=10000, size=512)
    dns_stream = templates.dns_query(pps=5000, size=256)
"""
import logging

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    handlers=[logging.StreamHandler(__import__("sys").stdout)]
)
logger = logging.getLogger("trex_l7_templates")


class L7Templates:
    """Factory for L7 application traffic profiles."""

    def __init__(self, stl):
        self.stl = stl

    def _build_stream(self, pkt_builder, pps, vm=None, mode="cont"):
        """Helper to build an STLStream from a packet builder."""
        if vm:
            pkt_builder = self.stl.STLPktBuilder(pkt=pkt_builder, vm=vm)
        if mode == "cont":
            stream_mode = self.stl.STLTXCont(pps=pps)
        elif mode == "burst":
            stream_mode = self.stl.STLTXBurst(pps=pps, pkts=1000)
        else:
            stream_mode = self.stl.STLTXCont(pps=pps)
        return self.stl.STLStream(packet=pkt_builder, mode=stream_mode)

    def http_get(self, pps=10000, size=512, dst_ip="48.0.0.1", dst_port=80,
                 src_ip_range=("16.0.0.1", "16.0.0.254"),
                 src_port_range=(1025, 65000), vlan=None):
        """
        Generate an HTTP GET traffic stream with randomized source IP/port.

        Returns an STLStream ready to be added to TRex.
        """
        vm = self.stl.STLVM()
        vm.var(name="src", min_value=src_ip_range[0], max_value=src_ip_range[1], size=4, op="random")
        vm.var(name="sport", min_value=src_port_range[0], max_value=src_port_range[1], size=2, op="random")
        vm.write(fv_name="src", pkt_offset="IP.src")
        vm.write(fv_name="sport", pkt_offset="TCP.sport")
        vm.fix_checksum()

        http_payload = (
            b"GET /index.html HTTP/1.1\r\n"
            b"Host: example.com\r\n"
            b"User-Agent: TRex-L7-Generator/1.0\r\n"
            b"Accept: */*\r\n"
            b"Connection: keep-alive\r\n"
            b"\r\n"
        )

        base_pkt = self.stl.Ether()
        if vlan:
            base_pkt /= self.stl.Dot1Q(vlan=vlan)
        base_pkt /= self.stl.IP(dst=dst_ip) / self.stl.TCP(dport=dst_port, flags="S") / http_payload

        pad = b"x" * max(0, size - len(base_pkt) - 4)
        pkt = self.stl.STLPktBuilder(pkt=base_pkt / pad, vm=vm)
        return self.stl.STLStream(packet=pkt, mode=self.stl.STLTXCont(pps=pps))

    def http_post(self, pps=10000, size=1024, dst_ip="48.0.0.1", dst_port=80,
                  src_ip_range=("16.0.0.1", "16.0.0.254"),
                  src_port_range=(1025, 65000), vlan=None):
        """Generate an HTTP POST traffic stream with JSON body."""
        vm = self.stl.STLVM()
        vm.var(name="src", min_value=src_ip_range[0], max_value=src_ip_range[1], size=4, op="random")
        vm.var(name="sport", min_value=src_port_range[0], max_value=src_port_range[1], size=2, op="random")
        vm.write(fv_name="src", pkt_offset="IP.src")
        vm.write(fv_name="sport", pkt_offset="TCP.sport")
        vm.fix_checksum()

        json_body = b'{"event":"traffic_test","timestamp":1234567890,"data":"x"'
        http_payload = (
            b"POST /api/collect HTTP/1.1\r\n"
            b"Host: example.com\r\n"
            b"Content-Type: application/json\r\n"
            f"Content-Length: {len(json_body)}\r\n".encode()
            b"\r\n" + json_body
        )

        base_pkt = self.stl.Ether()
        if vlan:
            base_pkt /= self.stl.Dot1Q(vlan=vlan)
        base_pkt /= self.stl.IP(dst=dst_ip) / self.stl.TCP(dport=dst_port, flags="S") / http_payload

        pad = b"x" * max(0, size - len(base_pkt) - 4)
        pkt = self.stl.STLPktBuilder(pkt=base_pkt / pad, vm=vm)
        return self.stl.STLStream(packet=pkt, mode=self.stl.STLTXCont(pps=pps))

    def dns_query(self, pps=5000, size=256, dst_ip="48.0.0.1", dst_port=53,
                  src_ip_range=("16.0.0.1", "16.0.0.254"),
                  src_port_range=(1025, 65000), vlan=None):
        """Generate a DNS query traffic stream over UDP."""
        vm = self.stl.STLVM()
        vm.var(name="src", min_value=src_ip_range[0], max_value=src_ip_range[1], size=4, op="random")
        vm.var(name="sport", min_value=src_port_range[0], max_value=src_port_range[1], size=2, op="random")
        vm.write(fv_name="src", pkt_offset="IP.src")
        vm.write(fv_name="sport", pkt_offset="UDP.sport")
        vm.fix_checksum()

        # DNS header: transaction ID, flags, questions, answer/authority/additional RRs
        dns_payload = (
            b"\x12\x34"  # Transaction ID
            b"\x01\x00"  # Flags: standard query
            b"\x00\x01"  # Questions: 1
            b"\x00\x00"  # Answer RRs: 0
            b"\x00\x00"  # Authority RRs: 0
            b"\x00\x00"  # Additional RRs: 0
            b"\x03www\x07example\x03com\x00"  # QNAME: www.example.com
            b"\x00\x01"  # QTYPE: A
            b"\x00\x01"  # QCLASS: IN
        )

        base_pkt = self.stl.Ether()
        if vlan:
            base_pkt /= self.stl.Dot1Q(vlan=vlan)
        base_pkt /= self.stl.IP(dst=dst_ip) / self.stl.UDP(dport=dst_port) / dns_payload

        pad = b"x" * max(0, size - len(base_pkt) - 4)
        pkt = self.stl.STLPktBuilder(pkt=base_pkt / pad, vm=vm)
        return self.stl.STLStream(packet=pkt, mode=self.stl.STLTXCont(pps=pps))

    def dns_amplification(self, pps=10000, size=512, dst_ip="48.0.0.1", dst_port=53,
                          src_ip_range=("16.0.0.1", "16.0.0.254"),
                          src_port_range=(1025, 65000), vlan=None):
        """Generate DNS amplification-style queries (large response triggers)."""
        vm = self.stl.STLVM()
        vm.var(name="src", min_value=src_ip_range[0], max_value=src_ip_range[1], size=4, op="random")
        vm.var(name="sport", min_value=src_port_range[0], max_value=src_port_range[1], size=2, op="random")
        vm.write(fv_name="src", pkt_offset="IP.src")
        vm.write(fv_name="sport", pkt_offset="UDP.sport")
        vm.fix_checksum()

        # DNS query for ANY record (amplification target)
        dns_payload = (
            b"\x56\x78"  # Transaction ID
            b"\x01\x00"  # Flags
            b"\x00\x01"  # Questions: 1
            b"\x00\x00\x00\x00\x00\x00"
            b"\x07example\x03com\x00"  # QNAME: example.com
            b"\x00\xff"  # QTYPE: ANY
            b"\x00\x01"  # QCLASS: IN
        )

        base_pkt = self.stl.Ether()
        if vlan:
            base_pkt /= self.stl.Dot1Q(vlan=vlan)
        base_pkt /= self.stl.IP(dst=dst_ip) / self.stl.UDP(dport=dst_port) / dns_payload

        pad = b"x" * max(0, size - len(base_pkt) - 4)
        pkt = self.stl.STLPktBuilder(pkt=base_pkt / pad, vm=vm)
        return self.stl.STLStream(packet=pkt, mode=self.stl.STLTXCont(pps=pps))

    def sip_invite(self, pps=1000, size=600, dst_ip="48.0.0.1", dst_port=5060,
                   src_ip_range=("16.0.0.1", "16.0.0.254"),
                   src_port_range=(1025, 65000), vlan=None):
        """Generate SIP INVITE traffic for VoIP call setup testing."""
        vm = self.stl.STLVM()
        vm.var(name="src", min_value=src_ip_range[0], max_value=src_ip_range[1], size=4, op="random")
        vm.var(name="sport", min_value=src_port_range[0], max_value=src_port_range[1], size=2, op="random")
        vm.write(fv_name="src", pkt_offset="IP.src")
        vm.write(fv_name="sport", pkt_offset="UDP.sport")
        vm.fix_checksum()

        sip_payload = (
            b"INVITE sip:user@example.com SIP/2.0\r\n"
            b"Via: SIP/2.0/UDP 16.0.0.1:5060;branch=z9hG4bK776asdhds\r\n"
            b"Max-Forwards: 70\r\n"
            b"To: <sip:user@example.com>\r\n"
            b"From: <sip:caller@example.com>;tag=1928301774\r\n"
            b"Call-ID: a84b4c76e66710@16.0.0.1\r\n"
            b"CSeq: 314159 INVITE\r\n"
            b"Contact: <sip:caller@16.0.0.1>\r\n"
            b"Content-Type: application/sdp\r\n"
            b"Content-Length: 137\r\n"
            b"\r\n"
            b"v=0\r\no=- 1568226822 1568226822 IN IP4 16.0.0.1\r\n"
            b"s=-\r\nc=IN IP4 16.0.0.1\r\nt=0 0\r\nm=audio 12348 RTP/AVP 0\r\n"
        )

        base_pkt = self.stl.Ether()
        if vlan:
            base_pkt /= self.stl.Dot1Q(vlan=vlan)
        base_pkt /= self.stl.IP(dst=dst_ip) / self.stl.UDP(dport=dst_port) / sip_payload

        pad = b"x" * max(0, size - len(base_pkt) - 4)
        pkt = self.stl.STLPktBuilder(pkt=base_pkt / pad, vm=vm)
        return self.stl.STLStream(packet=pkt, mode=self.stl.STLTXCont(pps=pps))

    def mqtt_publish(self, pps=2000, size=256, dst_ip="48.0.0.1", dst_port=1883,
                     src_ip_range=("16.0.0.1", "16.0.0.254"),
                     src_port_range=(1025, 65000), vlan=None):
        """Generate MQTT PUBLISH traffic for IoT device simulation."""
        vm = self.stl.STLVM()
        vm.var(name="src", min_value=src_ip_range[0], max_value=src_ip_range[1], size=4, op="random")
        vm.var(name="sport", min_value=src_port_range[0], max_value=src_port_range[1], size=2, op="random")
        vm.write(fv_name="src", pkt_offset="IP.src")
        vm.write(fv_name="sport", pkt_offset="TCP.sport")
        vm.fix_checksum()

        # MQTT CONNECT + PUBLISH combined payload
        mqtt_connect = (
            b"\x10\x0c\x00\x04MQTT\x04\x02\x00\x3c\x00\x0atrex_client"
        )
        topic = b"sensors/temperature"
        payload = b'{"temp":23.5,"humidity":45}'
        mqtt_publish = (
            b"\x30"  # Fixed header: PUBLISH, QoS 0
            + bytes([2 + len(topic) + len(payload)])  # Remaining length
            + bytes([len(topic) >> 8, len(topic) & 0xFF]) + topic
            + payload
        )

        base_pkt = self.stl.Ether()
        if vlan:
            base_pkt /= self.stl.Dot1Q(vlan=vlan)
        base_pkt /= self.stl.IP(dst=dst_ip) / self.stl.TCP(dport=dst_port, flags="S") / mqtt_connect / mqtt_publish

        pad = b"x" * max(0, size - len(base_pkt) - 4)
        pkt = self.stl.STLPktBuilder(pkt=base_pkt / pad, vm=vm)
        return self.stl.STLStream(packet=pkt, mode=self.stl.STLTXCont(pps=pps))

    def all_profiles(self, pps=10000, size=512, dst_ip="48.0.0.1", vlan=None):
        """Return a list of all L7 streams for mixed-protocol testing."""
        return [
            self.http_get(pps=pps // 4, size=size, dst_ip=dst_ip, vlan=vlan),
            self.http_post(pps=pps // 4, size=size, dst_ip=dst_ip, vlan=vlan),
            self.dns_query(pps=pps // 4, size=size, dst_ip=dst_ip, vlan=vlan),
            self.sip_invite(pps=pps // 4, size=size, dst_ip=dst_ip, vlan=vlan),
        ]