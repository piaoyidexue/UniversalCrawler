"""Playwright 浏览器子请求拦截钩子（PLAYWRIGHT_ABORT_REQUEST）。

页面进入 Chromium 后，JS 发起的 fetch/XHR/iframe 与页面跳转不再经过 Scrapy
下载器中间件，必须在此于浏览器内核层强制把关：
1. 屏蔽 image/media/font/stylesheet 等非必要静态资源；
2. 仅放行 http/https 协议；
3. 对所有子请求执行异步 DNS + IP 校验（防 SSRF / DNS Rebinding）；
4. 对导航请求额外执行授权域名边界校验（域名由 DomainLimitMiddleware 同步）。
"""

from urllib.parse import urlsplit

from crawler.core.ssrf_guard import is_safe_url_async

# 非必要静态资源：提升渲染速度、节省带宽
BLOCKED_RESOURCE_TYPES = {"image", "media", "font", "stylesheet"}

# 授权域名（由 DomainLimitMiddleware 在每批请求处理时同步）
_allowed_domains: list[str] = []


def set_allowed_domains(domains: list[str]) -> None:
    """更新授权域名集合（全小写，供导航请求校验）。"""
    global _allowed_domains
    _allowed_domains = [d.lower() for d in domains or []]


def hostname_allowed(hostname: str | None) -> bool:
    """判断 hostname 是否命中授权域名边界；未配置授权域时默认放行。"""
    if not _allowed_domains:
        return True
    if not hostname:
        return False
    host = hostname.lower().rstrip(".")
    return any(host == d or host.endswith("." + d) for d in _allowed_domains)


async def should_abort_request(request) -> bool:
    """scrapy-playwright 的 PLAYWRIGHT_ABORT_REQUEST 回调。"""
    # 1. 屏蔽非必要静态资源，大幅减少流量消耗与渲染耗时
    if request.resource_type in BLOCKED_RESOURCE_TYPES:
        return True

    # 2. 协议限制
    scheme = urlsplit(request.url).scheme.lower()
    if scheme not in ("http", "https"):
        return True

    # 3. 拦截浏览器内部子请求或跳转指向内网/元数据的 SSRF 行为
    if not await is_safe_url_async(request.url):
        return True

    # 4. 导航请求额外校验授权域名边界（防 JS 跳转越界）
    return request.is_navigation_request() and not hostname_allowed(urlsplit(request.url).hostname)
