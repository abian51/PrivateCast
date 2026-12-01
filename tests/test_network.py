import pytest

from network import (
    NetworkConfig,
    build_invite_url,
    parse_ifconfig_ipv6,
    parse_host,
    parse_netsh_ipv6,
    select_ipv6_candidate,
)


def test_ipv6_url_uses_square_brackets():
    assert build_invite_url("240e:1234:5678:abcd::100", 8443, "https") == (
        "https://[240e:1234:5678:abcd::100]:8443/"
    )


def test_virtual_lan_ipv4_and_hostname_urls():
    assert NetworkConfig("virtual-lan", "100.64.0.5", "100.64.0.5").guest_url == (
        "http://100.64.0.5:8443/"
    )


def test_ipv6_network_listens_on_all_ipv6_interfaces():
    config = NetworkConfig("ipv6", "240e:1234:5678:abcd::100", "::")
    assert config.bind_host == "::"
    assert config.guest_url == "http://[240e:1234:5678:abcd::100]:8443/"
    assert build_invite_url("host.example.test", 8443, "https") == (
        "https://host.example.test:8443/"
    )


def test_global_ipv6_validation_rejects_local_ranges():
    assert parse_host("[2606:4700:4700::1111]", require_global_ipv6=True) == (
        "2606:4700:4700::1111"
    )
    for address in ("::1", "fe80::1", "fd00::1", "192.168.1.5"):
        with pytest.raises(ValueError):
            parse_host(address, require_global_ipv6=True)


def test_ipv6_candidate_menu_defaults_to_first_and_accepts_number():
    candidates = ["240e:1234::ca59", "240e:1234::14f"]
    assert select_ipv6_candidate("", candidates) == candidates[0]
    assert select_ipv6_candidate("2", candidates) == candidates[1]


def test_ipv6_candidate_menu_rejects_stale_or_partial_address():
    candidates = ["240e:1234::ca59", "240e:1234::14f"]
    with pytest.raises(ValueError, match="可能已经过期"):
        select_ipv6_candidate("240e:1234::f777", candidates)
    with pytest.raises(ValueError, match="有效的公网 IPv6"):
        select_ipv6_candidate("f777", candidates)


def test_virtual_lan_host_rejects_urls_and_ports():
    assert parse_host("100.64.0.8") == "100.64.0.8"
    assert parse_host("my-pc.tailnet.example") == "my-pc.tailnet.example"
    for value in ("http://100.64.0.8", "100.64.0.8:8443", "host/path"):
        with pytest.raises(ValueError):
            parse_host(value)


def test_netsh_parser_prefers_public_and_excludes_temporary():
    output = """
Address 240e:1234::14f Parameters
--------------------------------
DAD State          : Preferred
Address Type       : Dhcp

Address 240e:1234::abcd Parameters
----------------------------------
DAD State          : Preferred
Address Type       : Temporary

Address 240e:1234::7777 Parameters
----------------------------------
DAD State          : Preferred
Address Type       : Public

Address 240e:1234::8888 Parameters
----------------------------------
DAD State          : Deprecated
Address Type       : Public
"""
    assert parse_netsh_ipv6(output) == ["240e:1234::7777", "240e:1234::14f"]


def test_netsh_table_parser_prefers_public_and_excludes_temporary():
    output = """
Addr Type  DAD State   Valid Life Pref. Life Address
---------  ----------- ---------- ---------- ------------------------
Dhcp       Preferred       10h1m      10h1m 240e:1234::14f
Temporary  Preferred        6d3h        3h2m 240e:1234::abcd
Public     Preferred    infinite    infinite 240e:1234::7777
Other      Preferred    infinite    infinite fe80::1%21
"""
    assert parse_netsh_ipv6(output) == ["240e:1234::7777", "240e:1234::14f"]


def test_ifconfig_parser_excludes_temporary_and_local_addresses():
    output = """
en0: flags=8863<UP,BROADCAST,SMART,RUNNING,SIMPLEX,MULTICAST> mtu 1500
    inet6 fe80::1111%en0 prefixlen 64 secured scopeid 0x6
    inet6 240e:1234::14f prefixlen 64 autoconf secured
    inet6 240e:1234::abcd prefixlen 64 autoconf temporary
    inet6 240e:1234::8888 prefixlen 64 autoconf deprecated
"""
    assert parse_ifconfig_ipv6(output) == ["240e:1234::14f"]
