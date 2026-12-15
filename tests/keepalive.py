"""Check ocproxy's TCP keepalive behavior without a VPN or external network.

Run with python3 tests/keepalive.py. Set OCPROXY to test a specific executable.
Only the SOCKS client uses loopback. The VPN side is a Unix datagram socket
pair, with this test acting as a TCP peer at a documentation-only IP address.
"""

import os
import shutil
import socket
import subprocess
import time
import unittest
from contextlib import contextmanager
from struct import pack, unpack_from
from typing import NamedTuple


LOCAL = socket.inet_aton("192.0.2.1")
REMOTE = socket.inet_aton("192.0.2.2")
SYN, ACK = 0x02, 0x10
PEER_SEQ = 4000
OBSERVE_SECONDS = 5


class Segment(NamedTuple):
    src: int
    dst: int
    seq: int
    ack: int
    flags: int
    payload: bytes


def checksum(data):
    """Internet checksum, used by both the IPv4 and TCP headers."""
    if len(data) % 2:
        data += b"\x00"
    total = sum(unpack_from(f"!{len(data) // 2}H", data))
    while total >> 16:
        total = (total & 0xffff) + (total >> 16)
    return total ^ 0xffff


def read_tcp(vpn, timeout=3):
    deadline = time.monotonic() + timeout
    while True:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            return None
        vpn.settimeout(remaining)
        try:
            packet = vpn.recv(65535)
        except socket.timeout:
            return None
        # ocproxy can also send zero-length datagrams on the VPN socket.
        if len(packet) < 20 or packet[0] >> 4 != 4:
            continue
        if packet[9] != socket.IPPROTO_TCP or packet[12:20] != LOCAL + REMOTE:
            continue
        ip_size = (packet[0] & 0x0f) * 4
        src, dst, seq, ack, offset, flags = unpack_from("!HHIIBB", packet, ip_size)
        payload = packet[ip_size + (offset >> 4) * 4:]
        return Segment(src, dst, seq, ack, flags, payload)


def reply(vpn, syn, flags, seq):
    """Acknowledge the initial SYN. No application data is ever sent."""
    ack = (syn.seq + 1) & 0xffffffff
    tcp = pack("!HHIIBBHHH", syn.dst, syn.src, seq, ack, 5 << 4, flags, 32768, 0, 0)
    pseudo = REMOTE + LOCAL + pack("!BBH", 0, socket.IPPROTO_TCP, len(tcp))
    tcp = tcp[:16] + pack("!H", checksum(pseudo + tcp)) + tcp[18:]
    ip = pack(
        "!BBHHHBBH4s4s", 0x45, 0, 20 + len(tcp), 1, 0, 64,
        socket.IPPROTO_TCP, 0, REMOTE, LOCAL,
    )
    vpn.send(ip[:10] + pack("!H", checksum(ip)) + ip[12:] + tcp)


def connect_socks(proc, address):
    deadline = time.monotonic() + 3
    while time.monotonic() < deadline:
        if proc.poll() is not None:
            raise RuntimeError(f"ocproxy exited with status {proc.returncode}")
        try:
            return socket.create_connection(address, timeout=3)
        except ConnectionRefusedError:
            time.sleep(0.05)
    raise TimeoutError("ocproxy did not start its local SOCKS listener")


@contextmanager
def proxy(*args):
    binary = os.environ.get("OCPROXY") or shutil.which("ocproxy")
    if not binary:
        raise RuntimeError("Install ocproxy on PATH or set OCPROXY")
    with socket.socket() as tmp:
        tmp.bind(("127.0.0.1", 0))
        address = tmp.getsockname()

    vpn, peer = socket.socketpair(socket.AF_UNIX, socket.SOCK_DGRAM)
    with vpn, peer:
        env = {
            "VPNFD": str(peer.fileno()),
            "INTERNAL_IP4_MTU": "1350",
            "INTERNAL_IP4_ADDRESS": socket.inet_ntoa(LOCAL),
        }
        cmd = [binary, "-D", str(address[1]), *args]
        with subprocess.Popen(cmd, env=env, pass_fds=(peer.fileno(),)) as proc:
            peer.close()
            try:
                with connect_socks(proc, address) as client:
                    yield vpn, client
                    if proc.poll() is not None:
                        raise RuntimeError("ocproxy exited during the observation")
            finally:
                proc.terminate()
                try:
                    proc.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    proc.kill()


class KeepaliveTest(unittest.TestCase):
    def handshake(self, vpn, client):
        client.sendall(b"\x05\x01\x00")  # SOCKS5, no authentication
        self.assertEqual(client.recv(2, socket.MSG_WAITALL), b"\x05\x00")
        client.sendall(b"\x05\x01\x00\x01" + REMOTE + pack("!H", 443))
        syn = read_tcp(vpn)
        self.assertIsNotNone(syn, "missing TCP SYN")
        self.assertEqual((syn.dst, syn.flags), (443, SYN))
        reply(vpn, syn, SYN | ACK, PEER_SEQ)
        expected = Segment(
            syn.src, syn.dst, (syn.seq + 1) & 0xffffffff, PEER_SEQ + 1, ACK, b""
        )
        self.assertEqual(read_tcp(vpn), expected)
        result = client.recv(10, socket.MSG_WAITALL)
        self.assertEqual(len(result), 10)
        self.assertEqual(result[:4], b"\x05\x00\x00\x01")
        return syn

    def test_default_is_quiet(self):
        with proxy() as (vpn, client):
            self.handshake(vpn, client)
            self.assertIsNone(read_tcp(vpn, OBSERVE_SECONDS))

    def test_keepalive(self):
        with proxy("-k", "2") as (vpn, client):
            syn = self.handshake(vpn, client)
            # A keepalive probes one sequence number before the next data byte.
            expected = Segment(syn.src, syn.dst, syn.seq, PEER_SEQ + 1, ACK, b"")
            self.assertEqual(read_tcp(vpn, OBSERVE_SECONDS), expected)
            reply(vpn, syn, ACK, PEER_SEQ + 1)


if __name__ == "__main__":
    unittest.main(verbosity=2)
