"""Loopback-only TLS fixture for the two AnyConnect login forms."""

import ipaddress
import multiprocessing
import ssl
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, HTTPServer
from xml.etree import ElementTree as ET

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import NameOID

USER = "test@example.invalid"
PIN = "Test&<>! -$#42"
OTP = "012345"
COOKIE = "FAKE_TEST_ONLY_ABCDEF"

LOGIN = """
<auth id="main"><form method="post" action="/">
  <input type="text" name="username" label="Username:"/>
  <input type="password" name="password" label="Password:"/>
</form></auth>"""
CHALLENGE = """
<auth id="challenge"><form method="post" action="/">
  <input type="password" name="answer" label="Response:"/>
</form></auth>"""
SUCCESS = f'<session-token>{COOKIE}</session-token><auth id="success"/><config/>'


class LoginHandler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass  # Never log request bodies or authentication values.

    def do_POST(self):
        length = int(self.headers.get("Content-Length", 0))
        if not 0 < length < 32768:
            return self.send_error(400)
        root = ET.fromstring(self.rfile.read(length))
        kind = root.get("type")
        user = root.findtext("auth/username")
        value = root.findtext("auth/password")
        if kind == "init":
            event, form = "init", LOGIN
        elif kind == "auth-reply" and user is not None:
            if user == USER and value == PIN:
                event, form = "login", CHALLENGE
            else:
                # A second password prompt must never consume the MFA code.
                event = "otp-as-password" if value == OTP else "wrong-login"
                form = LOGIN
        elif kind == "auth-reply" and self.server.challenge:
            event, form = ("mfa", SUCCESS) if value == OTP else ("wrong-code", CHALLENGE)
        else:
            return self.send_error(400)

        self.server.challenge = form == CHALLENGE
        self.server.events.send(event)
        reply = "complete" if form == SUCCESS else "auth-request"
        xml = (
            '<?xml version="1.0" encoding="UTF-8"?>'
            f'<config-auth client="vpn" type="{reply}" aggregate-auth-version="2">'
            f"{form}</config-auth>"
        ).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/xml")
        self.send_header("Content-Length", str(len(xml)))
        self.end_headers()
        self.wfile.write(xml)


def tls_context(cafile):
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "127.0.0.1")])
    now = datetime.now(timezone.utc)
    ip = x509.IPAddress(ipaddress.ip_address("127.0.0.1"))
    cert = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - timedelta(minutes=1))
        .not_valid_after(now + timedelta(hours=1))
        .add_extension(x509.SubjectAlternativeName([ip]), critical=False)
        .add_extension(x509.BasicConstraints(ca=True, path_length=None), critical=True)
        .sign(key, hashes.SHA256())
    )
    cafile.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    keyfile = cafile.with_suffix(".key")
    keyfile.write_bytes(key.private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    ))
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(cafile, keyfile)
    keyfile.unlink()
    return context


def serve(cafile, events):
    context = tls_context(cafile)
    with HTTPServer(("127.0.0.1", 0), LoginHandler) as server:
        server.socket = context.wrap_socket(server.socket, server_side=True)
        server.events = events
        server.challenge = False
        events.send(server.server_port)
        server.serve_forever()


@contextmanager
def gateway(cafile):
    # Keep the test process single-threaded when it forks a pseudo-terminal.
    ctx = multiprocessing.get_context("spawn")
    reader, writer = ctx.Pipe(duplex=False)
    process = ctx.Process(target=serve, args=(cafile, writer), daemon=True)
    process.start()
    writer.close()
    try:
        if not reader.poll(10):
            raise TimeoutError("Local TLS server failed to start")
        yield reader.recv(), reader
    finally:
        process.terminate()
        process.join()
        reader.close()
