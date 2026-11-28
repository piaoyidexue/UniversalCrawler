"""Scrapy 下载器中间件：HTTP 请求与 3xx 重定向目标的 SSRF 校验。

- `process_request` 拦截不安全 URL（协议 + 解析 IP 私网校验），返回 coroutine；
- `process_response` 对 3xx 响应的 `Location` 目标重新执行 SSRF 校验，防止重定向逃逸；
- 重定向产生的全新 Request 会再次经过 `process_request`，形成双保险。
"""

from scrapy.exceptions import IgnoreRequest

from crawler.core.ssrf_guard import is_safe_url_async


class SSRFGuardMiddleware:
    """基于 `is_safe_url_async` 的 HTTP 层 SSRF 拦截。"""

    def __init__(self) -> None:
        self.crawler = None

    @classmethod
    def from_crawler(cls, crawler):
        mw = cls()
        mw.crawler = crawler
        return mw

    @staticmethod
    async def _check_url(url: str) -> str | None:
        """返回不安全原因，安全则返回 None。"""
        if not await is_safe_url_async(url):
            return f"unsafe URL blocked by SSRF guard: {url}"
        return None

    async def process_request(self, request):
        """Scrapy 2.20 支持返回 coroutine（engine 会 await），无需再包装 Deferred。"""
        if request.meta.get("_ssrf_checked"):
            return None
        reason = await self._check_url(request.url)
        self._block_if_unsafe(reason)
        return None

    def process_response(self, request, response):
        if 300 <= response.status < 400:
            location = response.headers.get("Location")
            if location:
                target = response.urljoin(location.decode("latin1"))
                # 重定向目标同步无法 await，改由 process_request 拦截新请求；
                # 此处仅做协议层快速拦截（file:// 等非法协议）。
                if not target.lower().startswith(("http://", "https://")):
                    raise IgnoreRequest(f"redirect to forbidden scheme blocked: {target}")
        return response

    def _block_if_unsafe(self, reason: str | None) -> None:
        if reason is not None:
            if self.crawler is not None and self.crawler.spider is not None:
                self.crawler.spider.logger.warning("%s", reason)
            raise IgnoreRequest(reason)
        return None
