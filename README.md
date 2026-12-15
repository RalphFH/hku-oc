# hku-oc

[简体中文](README.zh-CN.md) · [Releases](https://github.com/RalphFH/hku-oc/releases)

Use HKUVPN from individual apps through a local SOCKS5 proxy. This unofficial launcher runs [OpenConnect](https://www.infradead.org/openconnect/) and [ocproxy](https://github.com/cernekee/ocproxy) as your user. It leaves system routes and DNS settings alone.

```text
App → 127.0.0.1:11080 (SOCKS5, TCP) → ocproxy → OpenConnect → HKUVPN
```

| Platform | Manual login | Save email and Portal PIN |
| --- | --- | --- |
| macOS | Yes | Optional, in macOS Keychain |
| Linux | Experimental | No |
| Native Windows | Unsupported | Unsupported |

By default, each connected session sends a single HTTPS HEAD request to `https://www.hku.hk/` through the SOCKS5 proxy every **10 minutes**, including when no app is connected. Run `hku-oc --no-keepalive` to disable these requests for one session.

You need HKUVPN access and a working MFA method. For account setup see the [HKU ITS guide](https://its.hku.hk/kb/user-guide-on-making-hkuvpn-connection-with-mfa/). The Keychain flow expects a numeric code at the `Response:` prompt. Prompts from the macOS helper are in Chinese.

## Quick start

On macOS, install the command line tools if needed (`xcode-select --install`) and use Homebrew for the two dependencies.

```sh
brew install openconnect ocproxy
```

On Linux, install Bash, curl, OpenConnect and ocproxy from your distribution. On Debian releases that package both tools, run `sudo apt install curl openconnect ocproxy`.

```sh
git clone https://github.com/RalphFH/hku-oc.git
cd hku-oc
./install.sh
~/.local/bin/hku-oc
```

Run the installer as your regular user. It writes to `~/.local` by default. Set `PREFIX` to a different absolute path if needed. For a one-off manual connection without installing or compiling the helper, run `./bin/hku-oc --manual` from the checkout.

1. On your first macOS run, enter your full HKU email, then enter your Portal PIN twice. Subsequent runs retrieve them from Keychain. Use `--manual` to skip saving. Linux always prompts manually.
2. Enter the current Authenticator code at `Response:`. Keep the terminal open.
3. Configure your app to use SOCKS5 at `127.0.0.1:11080`. Choose remote DNS where supported. Press **Ctrl+C** in the VPN terminal to disconnect.

You can check the proxy from another terminal with curl.

```sh
curl --noproxy "" --proxy socks5h://127.0.0.1:11080 -I https://www.hku.hk/
```

This checks the proxy path to a public page. Verify private resource access separately with a service you normally use.

## Login and privacy

| Command | Effect |
| --- | --- |
| `hku-oc` | Connect using the installed macOS helper or manual login |
| `hku-oc --manual` | Prompt for the full login without reading or writing Keychain |
| `hku-oc --no-keepalive` | Disable the session timer. Also works with `--manual` |
| `hku-oc --setup` | Save or update email and PIN on macOS without connecting |
| `hku-oc --forget` | Remove this launcher's macOS Keychain item |
| `hku-oc --help` | Show available options |

The macOS helper uses the Keychain item **HKU VPN (hku-oc)**. It sends the PIN and one-time code to OpenConnect over a pipe. It never stores the code. The email is passed as `--user` and may appear in local process listings. A repeated password prompt aborts automatic login. If a prompt changes, try `--manual`.

The loopback proxy has no authentication. Other processes on the same machine can use it while connected. Keep it on a trusted machine and avoid exposing the port to a network.

## Routing and timeouts

- Clash is optional. [Example Mihomo rules](examples/mihomo.yaml) send TCP traffic for `hku.hk` through the proxy while keeping the VPN gateway direct. Merge them into an existing profile. If you use fake-IP DNS, exclude the gateway names from fake-IP resolution. The launcher uses DNS and normal TLS certificate verification.
- Only traffic sent to the local proxy uses the VPN. This configuration supports TCP. SSH clients and browsers can use it without enabling system-wide TUN.
- The timer starts when OpenConnect launches ocproxy after authentication. The request uses curl, sends no login credentials, fetches no page body and has a 12-second timeout. A failed request waits for the next interval. Disconnecting stops the timer. [HKU ITS](https://its.hku.hk/kb/why-hkuvpn-disconnect-soon/) lists a 30-minute idle timeout and a four-hour session limit. Run the launcher again if the server ends the session.

## Tests and removal

The [offline tests](tests/README.md) use local fixtures and synthetic credentials. No HKU account is required.

To uninstall a default installation, disconnect first. On macOS, run `~/.local/bin/hku-oc --forget` before removing the helper if you want to erase the saved login. Remove `~/.local/bin/hku-oc` and `~/.local/libexec/hku-oc/tunnel`. On macOS also remove `~/.local/libexec/hku-oc/login`.

## License

[MIT](LICENSE) covers this launcher and its tests. OpenConnect and ocproxy are separate dependencies distributed under their own licenses. This project is independent of HKU and Cisco.
