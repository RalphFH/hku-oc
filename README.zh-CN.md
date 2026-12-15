# hku-oc

[English](README.md) · [下载源码包](https://github.com/RalphFH/hku-oc/releases)

通过 OpenConnect 登录港大 HKUVPN，再由 ocproxy 在本机提供 SOCKS5 代理。把需要访问校园网的应用指向 `127.0.0.1:11080` 即可。启动器不会修改系统路由或 DNS，也无需使用管理员权限连接 VPN。

| 系统 | 手动登录 | 自动填邮箱和 Portal PIN |
| --- | --- | --- |
| macOS | 支持 | 可选，使用 macOS 钥匙串 |
| Linux | 实验性支持 | 暂不支持 |
| Windows 原生 | 暂不支持 | 暂不支持 |

登录成功后，默认每 **10 分钟**通过本地 SOCKS5 代理向 `https://www.hku.hk/` 发一次 HTTPS HEAD 请求。即使没有 SSH 等应用连接，也会持续保活。运行 `hku-oc --no-keepalive` 可为本次连接关闭定时请求。

你需要有 HKUVPN 访问权限，并已按[港大 ITS 指引](https://its.hku.hk/kb/user-guide-on-making-hkuvpn-connection-with-mfa/)配置多因素验证。钥匙串模式适用于在 `Response:` 提示处输入动态数字验证码的登录流程。

## 安装与连接

macOS 用户先安装 Xcode 命令行工具（如未安装可运行 `xcode-select --install`），再通过 Homebrew 安装依赖。

```sh
brew install openconnect ocproxy
```

Linux 需要 Bash、curl、OpenConnect 和 ocproxy。提供这些软件包的 Debian 版本可运行 `sudo apt install curl openconnect ocproxy`。

```sh
git clone https://github.com/RalphFH/hku-oc.git
cd hku-oc
./install.sh
~/.local/bin/hku-oc
```

用普通用户运行安装脚本。默认安装目录为 `~/.local`，可通过 `PREFIX` 指定其他绝对路径。只想手动连接时，在源码目录直接运行 `./bin/hku-oc --manual`，无需安装或编译。

1. macOS 默认首次运行会让你输入完整港大邮箱，并输入两次 Portal PIN，保存到钥匙串。只想手动输入时加 `--manual`。Linux 默认手动登录。
2. 看到 `Response:` 后输入当次 Authenticator 验证码。保持窗口打开。
3. 把应用的 SOCKS5 代理设为 `127.0.0.1:11080`，如有远程 DNS 选项可一并启用。按 **Ctrl+C** 断开 VPN。

另开终端，验证代理能访问港大官网。

```sh
curl --noproxy "" --proxy socks5h://127.0.0.1:11080 -I https://www.hku.hk/
```

官网是公开页面。校内资源的访问权限需用你平时使用的服务验证。

## 登录管理

| 命令 | 功能 |
| --- | --- |
| `hku-oc` | 连接 VPN |
| `hku-oc --manual` | 本次手动输入完整登录信息，不读写钥匙串 |
| `hku-oc --no-keepalive` | 关闭本次连接的定时保活，可与 `--manual` 一起使用 |
| `hku-oc --setup` | 在 macOS 上预存或更新邮箱和 PIN，不连接 VPN |
| `hku-oc --forget` | 删除本工具在 macOS 钥匙串中保存的记录 |
| `hku-oc --help` | 查看命令帮助 |

钥匙串记录名为 **HKU VPN (hku-oc)**。PIN 和验证码通过管道交给 OpenConnect，验证码不会保存。邮箱作为 `--user` 参数传递，可能出现在本机进程列表中。网关再次要求密码时，自动登录会停止。提示词变化时可改用 `--manual`。

本地代理无额外身份验证，同一台机器上的其他进程也可以使用它。请在可信设备上使用，避免将端口对外开放。

## 分流与掉线

- Clash 是可选项。[Mihomo 配置片段](examples/mihomo.yaml)将 `hku.hk` 的 TCP 流量交给本地代理，VPN 网关保持直连。请合并到已有配置，并将网关规则置于校园网规则之前。使用 fake-IP 时需排除网关域名。发布版通过 DNS 解析网关，并保留 TLS 证书校验。
- 只有发往本地代理的 TCP 连接才会经过 VPN。支持 SOCKS5 的应用无需开启全局 TUN。
- OpenConnect 完成登录并启动 ocproxy 后开始计时，每个会话只有一个定时器。curl 请求不携带登录凭据，不下载网页正文，12 秒超时。请求失败后会等到下个周期再试，断开 VPN 时定时器随之退出。[港大 ITS](https://its.hku.hk/kb/why-hkuvpn-disconnect-soon/)公布的空闲超时为 30 分钟，单次会话上限为 4 小时。服务器断开后需重新运行命令登录。

## 测试与卸载

[本地测试](tests/README.md)使用模拟网关和虚构账号，无需港大账号。

卸载默认安装时，先断开 VPN。如需清除已保存的登录信息，先运行 `~/.local/bin/hku-oc --forget`。随后删除 `~/.local/bin/hku-oc` 和 `~/.local/libexec/hku-oc/tunnel`，macOS 上还需删除 `~/.local/libexec/hku-oc/login`。

本项目独立于港大和 Cisco，以 [MIT 许可证](LICENSE)发布。OpenConnect 和 ocproxy 由各自项目单独分发。
