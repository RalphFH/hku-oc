"""Offline checks for the per-session keepalive. Run python3 tests/keepalive.py."""

import json
import os
from pathlib import Path
import signal
import socket
import subprocess
import sys
import tempfile
import time
import unittest


TUNNEL = Path(__file__).resolve().parents[1] / "libexec/hku-oc/tunnel"
HEAD = [
    "curl", "-q", "--silent", "--head", "--output", "/dev/null",
    "--noproxy", "", "--proxy", "socks5h://127.0.0.1:11080",
    "--connect-timeout", "5", "--max-time", "12", "https://www.hku.hk/",
]

# Each stub reports its argv and waits for a one-byte exit status. Releasing a
# sleep advances one simulated interval. ocproxy never opens a listening port.
STUB = r"""
import json, os, socket, sys

args = sys.argv[1:]
if args[0] == "ocproxy":
    channel = socket.socket(fileno=int(os.environ["VPNFD"]))
else:
    channel = socket.socket(socket.AF_UNIX)
    channel.connect("commands.sock")

with channel:
    channel.sendall(json.dumps([os.getpid(), args]).encode() + b"\n")
    sys.exit(channel.recv(1)[0])
"""


def command(channel):
    channel.settimeout(4)
    with channel.makefile("rb") as stream:
        return json.loads(stream.readline())


def cleanup(proc):
    try:
        os.killpg(proc.pid, signal.SIGKILL)
    except ProcessLookupError:
        pass
    proc.wait(timeout=4)


class KeepaliveTest(unittest.TestCase):
    def start(self, disabled=False):
        # Short paths keep the Unix socket name within the macOS limit.
        temp = tempfile.TemporaryDirectory(dir="/tmp")
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        (root / "stub.py").write_text(STUB)
        for name in ("sleep", "curl", "ocproxy"):
            path = root / name
            path.write_text(f'#!/bin/bash\nexec "$PYTHON" -I stub.py {name} "$@"\n')
            path.chmod(0o700)

        self.commands = socket.socket(socket.AF_UNIX)
        self.addCleanup(self.commands.close)
        self.commands.bind(str(root / "commands.sock"))
        self.commands.listen()
        self.commands.settimeout(4)
        vpn, peer = socket.socketpair()
        self.addCleanup(vpn.close)
        with peer:
            # Only our stubs are on PATH. A missing stub cannot fall back to
            # the system curl, and no user VPN settings are inherited.
            env = {"PATH": str(root), "PYTHON": sys.executable, "VPNFD": str(peer.fileno())}
            if disabled:
                env["HKU_OC_KEEPALIVE"] = "0"
            self.proc = subprocess.Popen(
                [str(TUNNEL), str(root / "ocproxy")],
                cwd=root, env=env, pass_fds=(peer.fileno(),), start_new_session=True,
            )
            self.addCleanup(cleanup, self.proc)
        self.assertEqual(command(vpn), [self.proc.pid, ["ocproxy", "-D", "11080"]])

    def expect(self, args, status=0):
        channel, _ = self.commands.accept()
        self.addCleanup(channel.close)
        _, actual = command(channel)
        self.assertEqual(actual, args)
        if status is not None:
            channel.sendall(bytes([status]))
        return channel

    def test_idle_session_recovers_after_timeout(self):
        self.start()
        # No application ever connects. A timeout should lead to another
        # scheduled request, with no immediate retry and no duplicate timer.
        for result in (28, 0):
            self.expect(["sleep", "600"])
            self.expect(HEAD, status=result)
        self.assertIsNone(self.proc.poll())
        self.expect(["sleep", "600"], status=None)

    def test_disabled(self):
        self.start(disabled=True)
        self.commands.settimeout(0.5)
        with self.assertRaises(socket.timeout):
            self.commands.accept()
        self.assertIsNone(self.proc.poll())

    def test_hangup_stops_worker(self):
        self.start()
        timer = self.expect(["sleep", "600"], status=None)
        # OpenConnect signals the entire script-tun process group on shutdown.
        os.killpg(self.proc.pid, signal.SIGHUP)
        self.proc.wait(timeout=4)
        self.assertEqual(timer.recv(1), b"")
        deadline = time.monotonic() + 4
        while time.monotonic() < deadline:
            try:
                os.killpg(self.proc.pid, 0)
            except ProcessLookupError:
                return
            time.sleep(0.02)
        self.fail("keepalive process group survived SIGHUP")


if __name__ == "__main__":
    unittest.main(verbosity=2)
