# PrivateCast

[中文](#中文) · [English](#english) · [免责声明 / Disclaimer](DISCLAIMER.md)

## 中文

PrivateCast 是一个自托管的小型私人直播工具。房主把屏幕、窗口或浏览器标签页分享给最多 4 位访客，支持共享来源的音轨、语音、摄像头、弹幕和全屏观看。Windows 房主还可以在明确授权后让一位访客远程操作共享的桌面。

### 快速开始

| 平台 | 使用方法 |
| --- | --- |
| Windows x64 | 从 [GitHub Releases](https://github.com/abian51/PrivateCast/releases/latest) 下载并双击 `PrivateCast.exe`，无需安装 Python。 |
| macOS | 使用 [macOS 版本](maczhibo/README.md)运行源码，或按说明在 Mac 上构建安装包。 |
| Android 13 及以上 | 从 [GitHub Releases](https://github.com/abian51/PrivateCast/releases/latest) 下载 `PrivateCast-Android.apk`，使用 [Android 观众端](android/README.md)加入房间。 |
| 浏览器 | 访客可以直接打开邀请链接。远程浏览器开麦或开摄像头需要可信 HTTPS。 |

Windows EXE 的菜单包含四个入口：

1. **公网 IPv6 房主**：选择程序列出的当前有效 IPv6 地址。
2. **虚拟局域网房主**：输入组网分配给本机的 IP 或主机名。房主和访客需要先自行完成组网。
3. **访客加入**：粘贴房主给出的完整邀请链接。桌面访客程序提供本机浏览器入口，浏览器允许时也可对 HTTP 房间启用麦克风或摄像头。对房主的 HTTP 信令仍未加密。
4. **公网 IPv6 + HTTPS 房主**：选择 IPv6 后，使用内置 simple-acme 申请、续期或复用证书。首次申请需要邮箱、确认服务条款和 Windows 管理员授权。

房主可以设置临时房间密码。打开房主页面后，点击「开始共享」，选择共享来源，再把邀请链接发给可信访客。结束时点击「退出程序」。观众点击「退出房间」可清除本机保存的当场登录状态。

### 画质与远程控制

- Windows 房主可在共享中选择 720p、1080p、2K（2560 × 1440）或原始分辨率，以及 30 或 60 FPS，也可选择自动档。自动档从 720p／30 FPS 开始，有观众连接后根据 WebRTC 可用上行带宽估算选择画质。实际分辨率和帧率取决于共享来源、浏览器和网络。
- Windows 远控需要可信 HTTPS、单显示器整屏共享及已建立的媒体连接。房主可允许申请并逐个批准，或另设直连账号和至少 12 字符的密码。一次只允许一位访客控制。停止共享、更换共享画面或媒体断线会撤回权限。
- 直连凭据输错次数按整个房间统计。60 秒内第 3 次失败触发 15 分钟锁定，再次触发后需要房主在本机解除停用并重新启用。

### 网络与证书

- 房主控制页监听本机的 `127.0.0.1:8765`，邀请服务默认使用 TCP `8443`。公网访问需要在路由器和主机防火墙上允许相应入站连接。
- 自动 IPv6 证书申请或续期时需要公网可访问房主的 TCP `80`。证书和私钥存放在 `%LOCALAPPDATA%\PrivateCast\certs`。已有可信证书时，也可在启动前设置 `PRIVATECAST_CERTFILE` 和 `PRIVATECAST_KEYFILE`。
- 媒体通过 WebRTC 点对点传输。程序未配置 TURN，部分网络上会出现网页能打开但媒体无法建立的情况。共享来源是否提供系统音频取决于操作系统、浏览器和所选来源。首次使用公网 IPv6 或证书签发时，请在实际网络上验证。
- 建议将公网 HTTP 用于短期连通性测试，使用一次性密码。HTTP 会明文传输入房凭据和会话令牌。有关授权、隐私和使用风险，见[免责声明](DISCLAIMER.md#中文)。

### Windows 源码运行与打包

需要 Python 3.11 或更高版本。主播建议使用 Chrome、Edge 或 Brave。

```powershell
py -3 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\start.cmd
```

源码版 IPv6 自动证书入口是 `start-https.cmd`。如需构建 Windows x64 EXE，在 x64 Windows 和 x64 Python 环境执行：

```powershell
.\.venv\Scripts\python.exe -m pip install -r build-requirements.txt
.\.venv\Scripts\python.exe -m pytest -q tests
.\build.cmd
```

构建产物为 `dist/PrivateCast.exe`。内置证书工具的来源和许可证见 [simple-acme 说明](tools/simple-acme/UPSTREAM.md)及[许可证](tools/simple-acme/LICENSE)。项目根目录当前没有 PrivateCast 自身的许可证文件。

## English

PrivateCast is a small, self-hosted private streaming tool. Hosts can share a screen, window, or browser tab with up to four guests. It supports shared source audio, voice, cameras, on-screen chat, and full-screen viewing. A Windows host can also authorize one guest at a time to operate the shared desktop remotely.

### Quick start

| Platform | How to use it |
| --- | --- |
| Windows x64 | Download `PrivateCast.exe` from [GitHub Releases](https://github.com/abian51/PrivateCast/releases/latest) and double-click it. The packaged app runs without a separate Python installation. |
| macOS | Follow the [macOS instructions](maczhibo/README.md) to run from source or build an installer on a Mac. |
| Android 13 or later | Download `PrivateCast-Android.apk` from [GitHub Releases](https://github.com/abian51/PrivateCast/releases/latest) and use the [Android viewer](android/README.md) to join a room. |
| Browser | Guests can open the invitation link directly. Remote browser access to the microphone or camera requires trusted HTTPS. |

The Windows EXE offers four menu options:

1. **Host on public IPv6**. Select one of the active IPv6 addresses listed by the app.
2. **Host on a virtual LAN**. Enter the IP address or hostname assigned to your computer. Set up the virtual network for the host and guests first.
3. **Join as a guest**. Paste the full invitation link. The desktop guest app opens a local browser page, which can request microphone or camera access for HTTP rooms where browser permissions allow it. HTTP signaling to the host remains unencrypted.
4. **Host on public IPv6 with HTTPS**. Select an IPv6 address and use the bundled simple-acme tool to obtain, renew, or reuse a certificate. First-time issuance requires an email address, acceptance of the terms, and Windows administrator approval.

The host can set a temporary room password. On the host page, start sharing, choose the source, and send the invitation link to trusted guests. Use the host page’s exit button to stop the app. Guests can clear the saved login for the room by choosing to leave.

### Video quality and remote control

- Windows hosts can switch between 720p, 1080p, 1440p (2560 × 1440), and native resolution during a stream, select 30 or 60 FPS, or use automatic settings. Auto starts at 720p and 30 FPS and uses WebRTC’s outgoing bandwidth estimate once guests connect. Actual resolution and frame rate depend on the source, browser, and network.
- Windows remote control requires trusted HTTPS, full-screen sharing on a single monitor, and an active media connection. The host can approve individual requests or set separate direct-access credentials with a password of at least 12 characters. Only one guest can control the desktop at a time. Stopping or changing the shared source, or losing the media connection, revokes control.
- Failed direct-access attempts are counted across the entire room. The third failure within 60 seconds triggers a 15-minute lock. A repeat trigger disables remote control until the host resets and re-enables it locally.

### Network and certificates

- The host controls listen at `127.0.0.1:8765`. The invitation service uses TCP port `8443` by default. Public access requires the corresponding inbound access through your router and host firewall.
- Automatic IPv6 certificate issuance and renewal require public access to TCP port `80` on the host. Certificates and private keys are stored in `%LOCALAPPDATA%\PrivateCast\certs`. To use an existing trusted certificate, set `PRIVATECAST_CERTFILE` and `PRIVATECAST_KEYFILE` before starting.
- Media is sent over peer-to-peer WebRTC. With no TURN relay configured, some networks may load the page but fail to establish a media connection. Availability of shared system audio depends on the operating system, browser, and capture source. Verify public IPv6 reachability and certificate issuance on the network you intend to use.
- Reserve public HTTP for short connectivity tests and use a one-time password. HTTP transmits room credentials and session tokens in plaintext. See the [disclaimer](DISCLAIMER.md#english) for authorization, privacy, and usage risks.

### Run from source and build on Windows

Use Python 3.11 or later. Chrome, Edge, or Brave is recommended for hosting.

```powershell
py -3 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\start.cmd
```

Use `start-https.cmd` for automatic IPv6 certificate setup from source. To build the Windows x64 executable, use x64 Windows and x64 Python:

```powershell
.\.venv\Scripts\python.exe -m pip install -r build-requirements.txt
.\.venv\Scripts\python.exe -m pytest -q tests
.\build.cmd
```

The executable is written to `dist/PrivateCast.exe`. See the bundled certificate tool’s [upstream information](tools/simple-acme/UPSTREAM.md) and [license](tools/simple-acme/LICENSE). The repository root currently has no license file for PrivateCast itself.
