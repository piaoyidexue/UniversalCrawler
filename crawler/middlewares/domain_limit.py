"""域名边界校验：基于完整 hostname 的精确匹配或 `.domain` 后缀匹配。

禁止使用 `"example.com" in url` 这类可被 `example.com.attacker.com` 绕过的写法。
同时向 `playwright_guard` 同步授权域名，供浏览器层导航请求校验复用。
"""

from urllib.parse import urlsplit

from scrapy.exceptions import IgnoreRequest

from crawler.middlewares import playwright_guard


def hostname_allowed(hostname: str | None, allowed_domains: list[str]) -> bool:
    """判断 hostname 是否命中授权域名边界（精确或子域名）。"""
    if not hostname:
        return False
    host = hostname.lower().rstrip(".")
    return any(host == d or host.endswith("." + d) for d in allowed_domains)


class DomainLimitMiddleware:
    """基于完整 hostname 边界的授权域名校验。"""

    def __init__(self) -> None:
        self.crawler = None

    @classmethod
    def from_crawler(cls, crawler):
        mw = cls()
        mw.crawler = crawler
        return mw

    def process_request(self, request):
        spider = self.crawler.spider if self.crawler is not None else None
        allowed_domains = getattr(spider, "allowed_domains", None)
        if not allowed_domains:
            return None

        hostname = urlsplit(request.url).hostname
        if not hostname_allowed(hostname, [d.lower() for d in allowed_domains]):
            if spider is not None:
                spider.logger.warning("domain not allowed, request dropped: %s", request.url)
            raise IgnoreRequest(f"domain not allowed: {hostname}")

        # 同步授权域名给浏览器子请求拦截钩子（导航请求同样受边界约束）
        playwright_guard.set_allowed_domains([d.lower() for d in allowed_domains])
        return None
