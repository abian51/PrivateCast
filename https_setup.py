"""Prepare a publicly trusted IPv6 certificate before launching the Windows host."""

from __future__ import annotations

import base64
import ctypes
import hashlib
import ipaddress
import os
import platform
import shutil
import socket
import ssl
import subprocess
import time
from pathlib import Path

from app import main as start_host
from app import occupied_ports
from network import NetworkConfig, choose_public_ipv6


ACME_DIRECTORY = "https://acme-v02.api.letsencrypt.org/directory"
WINGET_PACKAGE = "simple-acme.simple-acme"
RENEW_BEFORE = 2 * 24 * 60 * 60
BUNDLED_WACS = Path(__file__).resolve().parent / "tools" / "simple-acme" / "wacs.exe"
BUNDLED_WACS_SHA256 = "43b9ed0c5679bb0d59abda1cf84518e29c679cb37815f1c2809eebf77c9f61ae"


def find_wacs() -> Path | None:
    if platform.machine().lower() in {"amd64", "x86_64"} and BUNDLED_WACS.is_file():
        with BUNDLED_WACS.open("rb") as stream:
            checksum = hashlib.file_digest(stream, "sha256").hexdigest()
        if checksum != BUNDLED_WACS_SHA256:
            raise RuntimeError("随项目附带的 simple-acme 文件校验失败，请恢复原始文件。")
        return BUNDLED_WACS
    for base in (os.environ.get("ProgramFiles"), os.environ.get("LOCALAPPDATA")):
        if base:
            installed = Path(base) / "simple-acme" / "wacs.exe"
            if installed.is_file():
                return installed.resolve()
            package_dir = Path(base) / "WinGet" / "Packages"
            for binary in package_dir.glob(f"{WINGET_PACKAGE}_*/**/wacs.exe"):
                if binary.is_file():
                    return binary.resolve()
    configured = os.environ.get("PRIVATECAST_WACS")
    if configured:
        executable = Path(configured)
        if executable.is_absolute() and executable.name.lower() == "wacs.exe" and executable.is_file():
            return executable.resolve()
    return None


def require_wacs() -> Path:
    executable = find_wacs()
    if executable:
        return executable
    winget = shutil.which("winget.exe")
    if winget and input("安装申请证书所需的 simple-acme？输入 Y 继续 [N]：").strip().lower() == "y":
        subprocess.run([winget, "install", "--exact", "--id", WINGET_PACKAGE, "--source", "winget"], check=True)
        executable = find_wacs()
        if executable:
            return executable
    raise RuntimeError(
        "未找到 simple-acme。可从 https://simple-acme.com 下载到 Program Files\\simple-acme，"
        "或将 PRIVATECAST_WACS 设置为 wacs.exe 的完整路径。"
    )


def run_acme(executable: Path, args: list[str]) -> None:
    if ctypes.windll.shell32.IsUserAnAdmin():
        subprocess.run([str(executable), *args], cwd=executable.parent, check=True)
        return

    def quote(value: str) -> str:
        return "'" + value.replace("'", "''") + "'"

    # Elevate only the ACME client's HTTP validation listener, not PrivateCast.
    command = (
        "$ErrorActionPreference='Stop'; "
        f"$p=Start-Process -FilePath {quote(str(executable))} -Verb RunAs -Wait -PassThru "
        f"-WorkingDirectory {quote(str(executable.parent))} "
        f"-ArgumentList {quote(subprocess.list2cmdline(args))}; exit $p.ExitCode"
    )
    encoded = base64.b64encode(command.encode("utf-16-le")).decode("ascii")
    subprocess.run(["powershell.exe", "-NoProfile", "-EncodedCommand", encoded], check=True)


def certificate_lifetime(cert: Path, key: Path, address: str) -> float:
    try:
        # CPython's SSL decoder reads the first (server) certificate in the PEM chain.
        info = ssl._ssl._test_decode_cert(str(cert))
        expected = ipaddress.IPv6Address(address)
        addresses = [ipaddress.ip_address(value) for kind, value in info.get("subjectAltName", ())
                     if kind == "IP Address"]
        now = time.time()
        if expected not in addresses or ssl.cert_time_to_seconds(info["notBefore"]) > now:
            return 0.0
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.load_cert_chain(cert, key, password="")
        return max(0.0, ssl.cert_time_to_seconds(info["notAfter"]) - now)
    except (OSError, ValueError, KeyError):
        return 0.0


def prepare_certificate(address: str, directory: Path) -> tuple[Path, Path]:
    renewal_id = "privatecast-" + ipaddress.IPv6Address(address).exploded.replace(":", "-")
    directory = directory / renewal_id
    cert = directory / "privatecast-chain.pem"
    key = directory / "privatecast-key.pem"
    remaining = certificate_lifetime(cert, key, address)
    if remaining > RENEW_BEFORE:
        print("已找到当前 IPv6 的有效证书。")
        return cert, key

    common = ["--baseuri", ACME_DIRECTORY, "--notaskscheduler"]
    args = ["--renew", "--id", renewal_id, "--force", *common]
    try:
        executable = require_wacs()
        print("申请或续期时，路由器和 Windows 防火墙需要允许公网 IPv6 入站 TCP 80。")
        if cert.is_file() or key.is_file():
            print("正在续期证书。")
            run_acme(executable, args)
        else:
            email = input("请输入用于申请 Let's Encrypt 证书的邮箱：").strip()
            if not email or email.startswith("-") or "@" not in email or any(c.isspace() for c in email):
                raise ValueError("请输入有效邮箱。")
            print("Let's Encrypt 服务条款：https://letsencrypt.org/repository/")
            if input("阅读并同意服务条款后输入 Y [N]：").strip().lower() != "y":
                raise RuntimeError("已取消证书申请。")
            directory.mkdir(parents=True, exist_ok=True)
            run_acme(executable, [
                "--source", "manual", "--host", address, "--id", renewal_id,
                "--profile", "shortlived", "--validationmode", "http-01", "--validation", "selfhosting",
                "--store", "pemfiles", "--pemfilespath", str(directory),
                "--pemfilesname", "privatecast", "--installation", "none",
                "--emailaddress", email, "--accepttos", *common,
            ])
    except (OSError, RuntimeError, subprocess.CalledProcessError) as error:
        if certificate_lifetime(cert, key, address) <= 0:
            raise RuntimeError(f"申请或续期失败。请检查 simple-acme 输出和公网 TCP 80 是否可达。\n{error}") from error
        print(f"本次续期失败，将继续使用尚未过期的证书。\n{error}")

    if certificate_lifetime(cert, key, address) <= 0:
        raise RuntimeError("没有可用于当前 IPv6 的有效证书。请检查申请或续期结果。")
    return cert, key


def main() -> int:
    if os.name != "nt":
        print("此入口用于 Windows 房主。")
        return 1
    try:
        address = choose_public_ipv6()
        with socket.socket(socket.AF_INET6, socket.SOCK_STREAM) as probe:
            probe.bind((address, 0))
        endpoint = NetworkConfig("ipv6", address, "::")
        conflicts = occupied_ports(endpoint)
        if conflicts:
            raise RuntimeError("PrivateCast 端口已被占用，请先退出原来的房间。")
        cert, key = prepare_certificate(address, Path(os.environ["LOCALAPPDATA"]) / "PrivateCast" / "certs")
        start_host(NetworkConfig("ipv6", address, "::", True, str(cert), str(key)))
    except (ValueError, OSError, RuntimeError, EOFError) as error:
        print(f"HTTPS 启动未完成：{error}")
        return 1
    except KeyboardInterrupt:
        return 130
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
