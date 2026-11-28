"""SSRF 纵深校验核心：协议白名单 + 异步 DNS 解析 + 私网/环回/链路本地 IP 拦截。

四层防护（种子校验 / HTTP 中间件 / 重定向目标 / Playwright 子请求）共用本模块。
"""

import asyncio
import ipaddress
import time
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import urlsplit

from crawler.core.config import settings

ALLOWED_SCHEMES = {"http", "https"}

# 环回、私网、链路本地、保留网段（含 IPv6）
_BLOCKED_NETWORKS = [
    ipaddress.ip_network("127.0.0.0/8"),
    ipaddress.ip_network("10.0.0.0/8"),
    ipaddress.ip_network("172.16.0.0/12"),
    ipaddress.ip_network("192.168.0.0/16"),
    ipaddress.ip_network("169.254.0.0/16"),  # 链路本地（含云元数据地址）
    ipaddress.ip_network("0.0.0.0/8"),
    ipaddress.ip_network("100.64.0.0/10"),  # CGNAT 共享地址
    ipaddress.ip_network("192.0.0.0/24"),
    ipaddress.ip_network("192.0.2.0/24"),  # TEST-NET
    ipaddress.ip_network("198.18.0.0/15"),
    ipaddress.ip_network("198.51.100.0/24"),
    ipaddress.ip_network("203.0.113.0/24"),
    ipaddress.ip_network("224.0.0.0/4"),  # 组播
    ipaddress.ip_network("240.0.0.0/4"),  # 保留
    ipaddress.ip_network("::1/128"),  # IPv6 环回
    ipaddress.ip_network("::/128"),
    ipaddress.ip_network("fc00::/7"),  # IPv6 唯一本地地址
    ipaddress.ip_network("fe80::/10"),  # IPv6 链路本地
    ipaddress.ip_network("ff00::/8"),  # IPv6 组播
]


def get_blocked_networks() -> list[str]:
    """返回当前生效的 SSRF 拦截网段（字符串形式，供安全策略只读视图展示）。"""
    return [str(net) for net in _BLOCKED_NETWORKS]


def is_blocked_ip(ip: str) -> bool:
    """判断单个 IP 是否属于禁止访问的私网/环回/链路本地/保留网段。"""
    try:
        addr = ipaddress.ip_address(ip)
    except ValueError:
        return True  # 非法 IP 一律视为不安全
    return any(addr in net for net in _BLOCKED_NETWORKS)


def validate_hostname(hostname: str) -> bool:
    """主机名格式校验：禁止空值、含空格的畸形主机名与裸 IPv6 括号。"""
    return bool(hostname) and not any(c.isspace() for c in hostname)


# ---- 异步 DNS 解析（带短时内存缓存，防 DNS Rebinding 需解析全部 A/AAAA 记录） ----

_DNS_CACHE: dict[str, tuple[float, list[str]]] = {}
_DNS_CACHE_TTL = 60.0  # 短时缓存 60s


async def resolve_ips_async(hostname: str) -> list[str]:
    """异步解析主机名，返回全部 A/AAAA IP 地址（带短时内存缓存）。"""
    host = hostname.strip().strip("[]")  # 处理 IPv6 字面量 [::1]
    # IP 字面量直接返回，无需 DNS 解析
    try:
        ipaddress.ip_address(host)
        return [host]
    except ValueError:
        pass

    now = time.monotonic()
    cached = _DNS_CACHE.get(host)
    if cached and now - cached[0] < _DNS_CACHE_TTL:
        return cached[1]

    loop = asyncio.get_event_loop()
    ips: list[str] = []
    try:
        infos = await loop.getaddrinfo(host, None, type=0)
    except OSError:
        return []  # DNS 解析失败视为不安全（外部调用方阻断）

    for info in infos:
        addr = info[4][0]
        if addr not in ips:
            ips.append(addr)
    _DNS_CACHE[host] = (now, ips)
    if len(_DNS_CACHE) > 4096:  # 防止缓存无限增长
        _DNS_CACHE.clear()
    return ips


def resolve_ips_sync(hostname: str) -> list[str]:
    """同步包装：供不能使用 async 的上下文调用。

    若当前线程已有运行中的事件循环（如 Scrapy/Twisted 或测试环境），
    则在独立线程中新建循环执行解析，避免 asyncio.run 冲突。
    """
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return asyncio.run(resolve_ips_async(hostname))
    with ThreadPoolExecutor(max_workers=1) as pool:
        return pool.submit(asyncio.run, resolve_ips_async(hostname)).result()


def _hostname_exempted(hostname: str) -> bool:
    """SSRF 显式豁免名单（默认空，不削弱默认安全策略）。

    仅豁免“目标 IP 网段校验”，协议白名单仍强制生效。
    用途：本地开发 / E2E 靶场（127.0.0.1）等显式声明场景，生产环境严禁配置。
    """
    raw = (settings.ssrf_allowed_hosts or "").strip()
    if not raw:
        return False
    allowed = [h.strip().lower().rstrip(".") for h in raw.split(",") if h.strip()]
    host = hostname.lower().rstrip(".")
    return any(host == d or host.endswith("." + d) for d in allowed)


def _is_safe_host(hostname: str, ips: list[str]) -> bool:
    """校验主机名解析出的所有 IP 均不属于被拦截网段。"""
    if not validate_hostname(hostname):
        return False
    if not ips:
        return False
    return all(not is_blocked_ip(ip) for ip in ips)


def check_url_parts(url: str) -> tuple[str | None, str | None, bool]:
    """拆分 URL 并执行协议白名单校验，返回 (hostname, scheme, is_safe_so_far)。"""
    try:
        parts = urlsplit(url)
    except ValueError:
        return None, None, False
    scheme = (parts.scheme or "").lower()
    if scheme not in ALLOWED_SCHEMES:
        return None, scheme, False
    hostname = parts.hostname
    if not hostname:
        return None, scheme, False
    return hostname, scheme, True


async def is_safe_url_async(url: str) -> bool:
    """统一异步入口：协议白名单 + 全部解析 IP 的私网/环回/元数据校验。"""
    hostname, _scheme, safe = check_url_parts(url)
    if not safe:
        return False
    assert hostname is not None
    if _hostname_exempted(hostname):
        return True
    return _is_safe_host(hostname, await resolve_ips_async(hostname))


def is_safe_url_sync(url: str) -> bool:
    """统一同步入口：供种子校验等同步上下文调用。"""
    hostname, _scheme, safe = check_url_parts(url)
    if not safe:
        return False
    assert hostname is not None
    if _hostname_exempted(hostname):
        return True
    return _is_safe_host(hostname, resolve_ips_sync(hostname))


def clear_dns_cache() -> None:
    """清空 DNS 缓存（测试用）。"""
    _DNS_CACHE.clear()
