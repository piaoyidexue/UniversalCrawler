"""SSRF 防护单元测试：协议白名单、IP 网段拦截、DNS Rebinding、异步/同步入口。"""

from crawler.core.ssrf_guard import (
    _is_safe_host,
    is_blocked_ip,
    is_safe_url_async,
    is_safe_url_sync,
)

# 所有应被拦截的私网/环回/链路本地地址
BLOCKED_IPS = [
    "127.0.0.1",
    "10.0.0.1",
    "172.16.0.1",
    "172.31.255.255",
    "192.168.1.1",
    "169.254.169.254",  # 云元数据
    "0.0.0.0",
    "100.64.0.1",
    "::1",
    "fe80::1",
    "fc00::1",
    "fd12:3456::1",
]

ALLOWED_IPS = [
    "8.8.8.8",
    "93.184.216.34",
    "2606:4700:4700::1111",
]


def test_blocked_ip_ranges():
    for ip in BLOCKED_IPS:
        assert is_blocked_ip(ip), f"{ip} 应当被拦截"


def test_allowed_public_ips():
    for ip in ALLOWED_IPS:
        assert not is_blocked_ip(ip), f"{ip} 不应当被拦截"


def test_invalid_ip_blocked():
    assert is_blocked_ip("not-an-ip")
    assert is_blocked_ip("")


async def test_async_ip_literal_blocked():
    for ip in BLOCKED_IPS:
        assert not await is_safe_url_async(f"http://{ip}/")
    assert not await is_safe_url_async("http://[::1]/")


async def test_async_public_ip_allowed():
    assert await is_safe_url_async("http://8.8.8.8/")


async def test_scheme_whitelist():
    assert not await is_safe_url_async("file:///etc/passwd")
    assert not await is_safe_url_async("ftp://example.com/x")
    assert not await is_safe_url_async("gopher://example.com/")
    assert not await is_safe_url_async("javascript:alert(1)")
    assert not await is_safe_url_async("https://")  # 无主机名


async def test_sync_ip_literal_blocked():
    for ip in BLOCKED_IPS:
        assert not is_safe_url_sync(f"http://{ip}/")
    assert not is_safe_url_sync("http://[::1]/")


def test_dns_rebinding_mixed_records_blocked():
    """DNS Rebinding：解析结果同时含公网与私网 IP 时，必须整体阻断。"""
    assert not _is_safe_host("evil.example.com", ["8.8.8.8", "192.168.1.10"])


def test_dns_resolution_failure_blocked():
    assert not _is_safe_host("nxdomain.invalid", [])


def test_dns_all_public_allowed():
    assert _is_safe_host("public.example.com", ["8.8.8.8", "1.1.1.1"])


def test_localhost_blocked_sync():
    # localhost 解析为环回地址，必须被阻断
    assert not is_safe_url_sync("http://localhost:8080/x")


def test_malformed_hostname_blocked():
    assert not is_safe_url_sync("http://exa mple.com/")
    assert not is_safe_url_sync("http:///path-only")
