"""Network address selection and invitation URL helpers."""

from __future__ import annotations

import ipaddress
import os
import re
import socket
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path


HOSTNAME_RE = re.compile(r"^(?=.{1,253}$)(?!-)[A-Za-z0-9.-]+(?<!-)$")


@dataclass(frozen=True)
class NetworkConfig:
    mode: str
    invite_host: str
    bind_host: str
    secure: bool = False
    certfile: str | None = None
    keyfile: str | None = None

    @property
    def guest_url(self) -> str:
        scheme = "https" if self.secure else "http"
        return build_invite_url(self.invite_host, 8443, scheme)


def parse_host(value: str, *, require_global_ipv6: bool = False) -> str:
    host = value.strip()
    if host.startswith("[") and host.endswith("]"):
        host = host[1:-1]
    if not host or "://" in host or "/" in host or "\\" in host or any(c.isspace() for c in host):
        raise ValueError("请输入单独的 IP 地址或主机名，不要包含协议、端口或路径。")
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        if require_global_ipv6:
            raise ValueError("请输入有效的公网 IPv6 地址。") from None
        if not HOSTNAME_RE.fullmatch(host) or ".." in host:
            raise ValueError("虚拟局域网地址格式不正确。") from None
        return host.lower()
    if require_global_ipv6 and not (isinstance(address, ipaddress.IPv6Address) and address.is_global):
        raise ValueError("该地址不是可公开路由的全球单播 IPv6。")
    return address.compressed


def build_invite_url(host: str, port: int, scheme: str) -> str:
    address = ipaddress.ip_address(host) if _is_ip(host) else None
    formatted = f"[{address.compressed}]" if isinstance(address, ipaddress.IPv6Address) else host
    return f"{scheme}://{formatted}:{port}/"


def _is_ip(value: str) -> bool:
    try:
        ipaddress.ip_address(value)
        return True
    except ValueError:
        return False


def discover_global_ipv6() -> list[str]:
    if os.name == "nt":
        try:
            result = subprocess.run(
                ["netsh", "interface", "ipv6", "show", "addresses"],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                check=False,
            )
            parsed = parse_netsh_ipv6(result.stdout)
            if parsed:
                return parsed
        except OSError:
            pass
    elif sys.platform == "darwin":
        try:
            result = subprocess.run(
                ["ifconfig"],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                check=False,
            )
            parsed = parse_ifconfig_ipv6(result.stdout)
            if parsed:
                return parsed
        except OSError:
            pass

    found: set[str] = set()
    try:
        records = socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET6)
    except OSError:
        records = []
    for record in records:
        raw = record[4][0].split("%", 1)[0]
        try:
            address = ipaddress.IPv6Address(raw)
        except ValueError:
            continue
        if address.is_global:
            found.add(address.compressed)
    return sorted(found)


def parse_ifconfig_ipv6(output: str) -> list[str]:
    """Parse non-temporary global IPv6 addresses from macOS ifconfig output."""
    candidates: list[str] = []
    seen: set[str] = set()
    for match in re.finditer(r"^\s*inet6\s+([0-9a-fA-F:]+)(?:%\S+)?\s+prefixlen\b(.*)$", output, re.MULTILINE):
        raw_address, flags = match.groups()
        flags_lower = flags.lower()
        if any(flag in flags_lower for flag in ("temporary", "deprecated", "duplicated", "detached")):
            continue
        try:
            address = ipaddress.IPv6Address(raw_address)
        except ValueError:
            continue
        if address.is_global and address.compressed not in seen:
            seen.add(address.compressed)
            candidates.append(address.compressed)
    return candidates


def parse_netsh_ipv6(output: str) -> list[str]:
    """Parse preferred, non-temporary global addresses from Windows netsh."""
    candidates: list[tuple[int, str]] = []

    # `netsh ... show addresses` uses this compact table when all interfaces
    # are requested: Type, DAD state, valid life, preferred life, address.
    table_row = re.compile(
        r"^\s*(Public|Dhcp|Temporary|Other)\s+(Preferred|Deprecated|Tentative|Invalid)"
        r"\s+\S+\s+\S+\s+([^\s]+)\s*$",
        re.I | re.MULTILINE,
    )
    for address_type, state, address_text in table_row.findall(output):
        if state.lower() != "preferred" or address_type.lower() == "temporary":
            continue
        try:
            address = ipaddress.IPv6Address(address_text.split("%", 1)[0])
        except ValueError:
            continue
        if address.is_global:
            priority = {"public": 0, "dhcp": 1}.get(address_type.lower(), 2)
            candidates.append((priority, address.compressed))

    blocks = re.split(r"(?=^Address\s+[^\s]+\s+Parameters\s*$)", output, flags=re.MULTILINE)
    for block in blocks:
        match = re.search(r"^Address\s+([^\s]+)\s+Parameters\s*$", block, re.MULTILINE)
        if not match or "DAD State" not in block or "Preferred" not in block:
            continue
        address_text = match.group(1).split("%", 1)[0]
        try:
            address = ipaddress.IPv6Address(address_text)
        except ValueError:
            continue
        if not address.is_global or re.search(r"Address Type\s*:\s*Temporary", block, re.I):
            continue
        type_match = re.search(r"Address Type\s*:\s*(\w+)", block, re.I)
        address_type = type_match.group(1).lower() if type_match else "other"
        priority = {"public": 0, "dhcp": 1}.get(address_type, 2)
        candidates.append((priority, address.compressed))
    return [address for _, address in sorted(set(candidates))]


def select_ipv6_candidate(value: str, candidates: list[str]) -> str:
    """Resolve an IPv6 menu selection or a fully entered current address."""
    entered = value.strip()
    if not entered:
        if not candidates:
            raise ValueError("未检测到可用的公网 IPv6，请检查网络后重新启动。")
        return candidates[0]

    if entered.isdecimal() and candidates:
        index = int(entered)
        if 1 <= index <= len(candidates):
            return candidates[index - 1]
        raise ValueError(f"请选择 1 到 {len(candidates)} 之间的 IPv6 序号。")

    host = parse_host(entered, require_global_ipv6=True)
    if candidates and host not in candidates:
        raise ValueError(
            "该 IPv6 当前不是本机可用的首选地址；它可能已经过期。请从上方候选中选择。"
        )
    return host


def _tls_settings() -> tuple[bool, str | None, str | None]:
    certfile = os.environ.get("PRIVATECAST_CERTFILE")
    keyfile = os.environ.get("PRIVATECAST_KEYFILE")
    if bool(certfile) != bool(keyfile):
        raise ValueError("HTTPS 需要同时设置 PRIVATECAST_CERTFILE 和 PRIVATECAST_KEYFILE。")
    if certfile and keyfile:
        if not Path(certfile).is_file() or not Path(keyfile).is_file():
            raise ValueError("HTTPS 证书或私钥文件不存在。")
        return True, certfile, keyfile
    return False, None, None


def choose_public_ipv6() -> str:
    candidates = discover_global_ipv6()
    if candidates:
        print("检测到的当前可用公网 IPv6：")
        for index, address in enumerate(candidates, 1):
            recommendation = "（推荐）" if index == 1 else ""
            print(f"  {index}. {address} {recommendation}")
        print("输入序号即可；直接按回车默认选择 1。旧地址即使尾号熟悉也不要继续使用。")
        entered = input("请选择 IPv6 序号 [1]：")
    else:
        print("未能自动列出地址；如确认地址仍有效，可以输入完整的公网 IPv6。")
        entered = input("请输入本机完整公网 IPv6：")
    return select_ipv6_candidate(entered, candidates)


def choose_network(choice: str) -> NetworkConfig:
    if choice not in {"1", "2"}:
        raise ValueError("房主连接方式只能选择 1 或 2。")
    secure, certfile, keyfile = _tls_settings()

    if choice == "1":
        host = choose_public_ipv6()
        # Listen on all local IPv6 addresses. Binding to a single temporary
        # address is brittle on Windows when privacy addresses rotate.
        return NetworkConfig("ipv6", host, "::", secure, certfile, keyfile)

    entered = input("请输入本机的虚拟局域网 IP 或主机名：").strip()
    host = parse_host(entered)
    if _is_ip(host):
        address = ipaddress.ip_address(host)
        bind_host = "::" if isinstance(address, ipaddress.IPv6Address) else host
    else:
        # A hostname may move between adapters. Listening on IPv4 interfaces is
        # the predictable fallback; Windows Firewall should still limit access.
        bind_host = "0.0.0.0"
    return NetworkConfig("virtual-lan", host, bind_host, secure, certfile, keyfile)
