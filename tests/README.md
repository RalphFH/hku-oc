# Local tests

Run from the project root. No test needs a real HKU account.

| Command | Requirements and coverage |
| --- | --- |
| `bash tests/launcher.sh` | Bash and standard shell utilities. Stubs both OS paths and VPN commands, including a busy port. |
| `python3 tests/keepalive.py` | Python 3.9+. Stubs sleep, curl and ocproxy. Tests idle requests, timeout recovery, opt-out and shutdown without an external network or a ten-minute wait. |
| `python3 tests/integration.py` | macOS command line tools, OpenConnect, Python 3.9+ and `cryptography`. Tests manual login against a temporary loopback TLS server. |
| `python3 tests/integration.py --keychain` | Also checks saving, updating, deleting and reusing a temporary Keychain item, including incorrect PIN and MFA responses. |

Install the optional test dependency in a virtual environment.

```sh
python3 -m venv .venv
. .venv/bin/activate
python3 -m pip install cryptography
```

The integration test compiles a separate helper with a loopback-only gateway and a random `local.hku-oc.test.` service name. It checks for test markers before running the binary. The Keychain test removes its own item on completion. It never uses the production Keychain item.
