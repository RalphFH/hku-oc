"""Exercise the macOS helper and real OpenConnect against a local TLS fixture.

Run python3 tests/integration.py with cryptography installed and openconnect
on PATH. Add --keychain to exercise the login Keychain with a disposable item.
No VPN tunnel is created. All test accounts and credentials are fictitious.
"""

import argparse
import errno
import json
import os
from pathlib import Path
import pty
import select
import shutil
import signal
import subprocess
import tempfile
import termios
import time
import uuid

from gateway import COOKIE, OTP, PIN, USER, gateway

SOURCE = Path(__file__).resolve().parents[1] / "src" / "login.m"
BAD_PIN = "deliberately-invalid"
BAD_OTP = "999999"


def build(client, cafile, port, service):
    helper = cafile.parent / "login-test"
    subprocess.run([
        "/usr/bin/clang", "-fobjc-arc", "-O2", "-framework", "Foundation",
        "-framework", "Security", "-DHKU_OC_TESTING",
        f"-DOC_CLIENT={json.dumps(client)}",
        f"-DTEST_SERVICE={json.dumps(service)}",
        f"-DTEST_PORT={port}",
        f"-DTEST_CAFILE={json.dumps(str(cafile))}",
        str(SOURCE), "-o", str(helper),
    ], check=True)
    # Refuse to run a production build even if the compiler flags change.
    binary = helper.read_bytes()
    markers = (service.encode(), b"127.0.0.1", b"--cookieonly", str(cafile).encode())
    if not all(m in binary for m in markers) or b"vpn2fa.hku.hk" in binary:
        raise RuntimeError("Test gateway or disposable Keychain service missing")
    subprocess.run([
        "/usr/bin/codesign", "--force", "--sign", "-", "--identifier",
        service, "--options", "runtime", str(helper),
    ], check=True)
    return helper


def interact(helper, args, answers):
    """Drive readpassphrase via a controlling terminal without logging input."""
    pid, fd = pty.fork()
    if pid == 0:
        os.execv(helper, [str(helper), *args])
    output = bytearray()
    start = 0
    pending = list(answers)
    deadline = time.monotonic() + 12
    try:
        while True:
            left = deadline - time.monotonic()
            if left <= 0 or not select.select([fd], [], [], left)[0]:
                raise TimeoutError("Unexpected login prompt or stalled helper")
            try:
                chunk = os.read(fd, 4096)
            except OSError as exc:
                if exc.errno != errno.EIO:
                    raise
                break
            if not chunk:
                break
            output.extend(chunk)
            if pending and pending[0][0].encode() in output[start:]:
                _, answer = pending.pop(0)
                start = len(output)
                # OpenConnect prints the prompt just before disabling echo.
                if answer != USER:
                    while termios.tcgetattr(fd)[3] & termios.ECHO:
                        if time.monotonic() >= deadline:
                            raise AssertionError("Secret prompt did not disable echo")
                        time.sleep(0.01)
                os.write(fd, (answer + "\n").encode())
    except BaseException:
        try:
            os.killpg(pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        raise
    finally:
        os.close(fd)
        _, status = os.waitpid(pid, 0)

    if any(value.encode() in output for value in (PIN, BAD_PIN, OTP, BAD_OTP)):
        raise AssertionError("Terminal echoed a secret")
    if pending:
        raise AssertionError("Expected prompt missing")
    return os.waitstatus_to_exitcode(status), output


def exercise(helper, events, keychain):
    def check(name, args, answers, expected, *, success=True, text=""):
        code, output = interact(helper, args, answers)
        observed = []
        while events.poll():
            observed.append(events.recv())
        if observed != expected or (code == 0) != success:
            raise AssertionError(f"{name}: exit {code}, gateway events {observed}")
        if text.encode() not in output or (COOKIE.encode() in output) != ("mfa" in expected):
            raise AssertionError(f"{name}: unexpected outcome")
        print(f"PASS {name}")

    ok = ["init", "login", "mfa"]
    manual = [("Username:", USER), ("Password:", PIN), ("Response:", OTP)]
    check("manual login", ["--manual"], manual, ok)
    if not keychain:
        return

    user = ("完整港大邮箱：", USER)
    pin = ("Portal PIN：", PIN)
    wrong = ("Portal PIN：", BAD_PIN)
    challenge = "验证码（输入隐藏）："
    otp = (challenge, OTP)
    try:
        check("save", ["--setup"], [user, pin, pin], [], text="已保存")
        check("reuse and prompt only for MFA", [], [otp], ok)
        check("invalid MFA, no retry", [], [(challenge, BAD_OTP)],
              ["init", "login", "wrong-code"], success=False)
        check("update", ["--setup"], [user, wrong, wrong], [], text="已保存")
        check("invalid PIN, no MFA submission", [], [], ["init", "wrong-login"],
              success=False, text="网关再次要求密码")
        check("forget", ["--forget"], [], [], text="已清除")
        check("first login", [], [user, pin, pin, otp], ok)
    finally:
        subprocess.run([str(helper), "--forget"], check=True, timeout=10)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--keychain", action="store_true",
                        help="create and remove a temporary, randomly named Keychain item")
    args = parser.parse_args()
    client = shutil.which("openconnect")
    if not client:
        parser.error("openconnect must be on PATH")
    service = "local.hku-oc.test." + uuid.uuid4().hex
    with tempfile.TemporaryDirectory(prefix="hku-oc-test-") as tmp:
        cafile = Path(tmp) / "loopback.crt"
        with gateway(cafile) as (port, events):
            helper = build(os.path.abspath(client), cafile, port, service)
            exercise(helper, events, args.keychain)


if __name__ == "__main__":
    main()
