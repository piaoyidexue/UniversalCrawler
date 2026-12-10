"""通用发现与采集 Spider。

- 只负责发现链接和产出标准 Item，严禁直接访问 MinIO / PostgreSQL；
- 页数上限交给 Scrapy 原生 CLOSESPIDER_PAGECOUNT 控制，严禁使用内存计数；
- render_mode：http（高速）/ browser（Playwright 直采）/ auto（HTTP 探测 + SPA 降级）。
"""

import time

import scrapy
from scrapy.spidermiddlewares.httperror import HttpError

from crawler.core.url_normalizer import normalize_url

# 静态资源后缀黑名单（不可爬取）
IGNORED_EXTENSIONS = (
    ".jpg",
    ".jpeg",
    ".png",
    ".gif",
    ".webp",
    ".svg",
    ".ico",
    ".css",
    ".js",
    ".woff",
    ".woff2",
    ".ttf",
    ".eot",
    ".pdf",
    ".zip",
    ".mp3",
    ".mp4",
    ".avi",
    ".mov",
    ".doc",
    ".docx",
    ".xls",
    ".xlsx",
)

# 非页面协议（直接丢弃）
SKIP_PREFIXES = ("#", "javascript:", "mailto:", "tel:", "data:", "ftp:", "file:")


class GeneralSpider(scrapy.Spider):
    name = "general"

    def __init__(
        self,
        task_id: int,
        seed_urls: list[str],
        allowed_domains: list[str],
        max_depth: int = 3,
        render_mode: str = "auto",
        retry_urls: list[dict] | None = None,
        parse_hint: str = "auto",
        *args,
        **kwargs,
    ):
        super().__init__(*args, **kwargs)
        self.task_id = int(task_id)
        self.seed_urls = seed_urls
        self.allowed_domains = [d.lower() for d in allowed_domains]
        self.max_depth = int(max_depth)
        self.render_mode = render_mode
        # 增量补抓清单：[{url, depth}]，带 dont_filter=True 绕过 JOBDIR dupefilter
        self.retry_urls = retry_urls or []
        # 任务级解析提示（如 company_site）：写入 Item 供离线解析直通分派；
        # 请求级 meta["parse_hint"] 优先（子类按页面类型覆盖）
        self.parse_hint = parse_hint or "auto"

    def _build_request_meta(
        self, depth: int, origin_url: str, source_url: str | None = None
    ) -> dict:
        meta = {
            "task_id": self.task_id,
            "depth": depth,
            "start_time": time.monotonic(),
            "origin_url": origin_url,
            "source_url": source_url,
            "render_mode": self.render_mode,
        }
        if self.render_mode == "browser":
            meta["playwright"] = True
            meta["playwright_page_goto_kwargs"] = {"wait_until": "domcontentloaded"}
        return meta

    async def start(self):
        """Scrapy 2.13+ 初始请求入口（异步生成器，替代旧 start_requests）。"""
        for url in self.seed_urls:
            yield scrapy.Request(
                url=url,
                callback=self.parse,
                errback=self._handle_download_error,
                meta=self._build_request_meta(depth=0, origin_url=url),
            )
        # 增量补抓：失败 URL 重试，dont_filter=True 绕过持久化 dupefilter
        for entry in self.retry_urls:
            url = entry.get("url") if isinstance(entry, dict) else entry
            depth = int(entry.get("depth", 0)) if isinstance(entry, dict) else 0
            if not url:
                continue
            yield scrapy.Request(
                url=url,
                callback=self.parse,
                errback=self._handle_download_error,
                dont_filter=True,
                meta=self._build_request_meta(depth=depth, origin_url=url),
            )

    def _handle_download_error(self, failure):
        """下载异常统一入口：直接产出失败 Item 交 pipeline 落库。

        - 网络异常（DNS/超时/连接拒绝）无响应对象；
        - 若仍有 4xx/5xx 绕过中间件放行，HttpError 携带原响应。
        注意：Scrapy 2.20 中 errback 返回的 Response 会被当作 item 送入 pipeline（而非继续
        走 callback），因此这里直接返回失败 item dict，确保错误落库可见。
        """
        if failure.check(HttpError):
            response = failure.value.response
            return self._build_failure_item(response, reason=f"HTTP {response.status}")
        request = failure.request
        reason = f"{type(failure.value).__name__}: {failure.value}"[:500]
        origin_url = request.meta.get("origin_url", request.url)
        return {
            "task_id": self.task_id,
            "origin_url": origin_url,
            "normalized_url": normalize_url(origin_url),
            "depth": int(request.meta.get("depth", 0)),
            "status_code": 0,
            "last_error": reason,
        }

    def _build_failure_item(self, response, reason: str | None = None) -> dict:
        """构造失败 Item：pipeline 落库 crawl_url failed + last_error（无 body，不入 CAS）。"""
        origin_url = response.meta.get("origin_url", response.url)
        if reason is None:
            reason = response.meta.get("download_error") or f"HTTP {response.status}"
        return {
            "task_id": self.task_id,
            "origin_url": origin_url,
            "normalized_url": normalize_url(origin_url),
            "depth": int(response.meta.get("depth", 0)),
            "status_code": response.status,
            "last_error": str(reason)[:500],
        }

    def _build_page_item(self, response, discovered_links: list) -> dict:
        """构造 HTML 页面 Item：请求级 parse_hint 优先于任务级。"""
        content_type = response.headers.get("Content-Type", b"").decode("latin1").lower()
        duration_ms = int(
            (time.monotonic() - response.meta.get("start_time", time.monotonic())) * 1000
        )
        fetch_method = "playwright" if response.meta.get("playwright") else "scrapy_http"
        # Playwright 渲染后的响应体固定为 utf-8
        encoding = "utf-8" if fetch_method == "playwright" else response.encoding
        item = {
            "task_id": self.task_id,
            "origin_url": response.meta.get("origin_url", response.url),
            "normalized_url": normalize_url(response.meta.get("origin_url", response.url)),
            "source_url": response.meta.get("source_url"),
            "final_url": response.url,
            "status_code": response.status,
            "content_type": content_type.split(";")[0].strip(),
            "encoding": encoding,
            "body": response.body,
            "headers": {
                k.decode("latin1"): [v.decode("latin1") for v in vals]
                for k, vals in response.headers.items()
            },
            "fetch_method": fetch_method,
            "fetch_duration": duration_ms,
            "depth": response.meta.get("depth", 0),
            "discovered_links": discovered_links,
        }
        hint = response.meta.get("parse_hint") or self.parse_hint
        if hint and hint != "auto":
            item["parse_hint"] = hint
        return item

    def parse(self, response):
        # 非 2xx（WAF 拦截等）或下载异常：产出失败 Item 供 pipeline 落库，不提取链接
        if response.status >= 400 or response.meta.get("download_error"):
            yield self._build_failure_item(response)
            return

        content_type = response.headers.get("Content-Type", b"").decode("latin1").lower()
        if "text/html" not in content_type and "application/xhtml+xml" not in content_type:
            return

        current_depth = response.meta.get("depth", 0)
        discovered_links = []
        if current_depth < self.max_depth:
            for a_tag in response.css("a[href]"):
                href = (a_tag.attrib.get("href") or "").strip()
                if not href or href.lower().startswith(SKIP_PREFIXES):
                    continue
                abs_url = response.urljoin(href)
                if not abs_url.startswith(("http://", "https://")):
                    continue
                if abs_url.split("?")[0].lower().endswith(IGNORED_EXTENSIONS):
                    continue

                norm_url = normalize_url(abs_url)
                anchor_text = " ".join(a_tag.css("::text").getall()).strip()[:200]
                discovered_links.append({"url": norm_url, "anchor_text": anchor_text})

                yield scrapy.Request(
                    url=norm_url,
                    callback=self.parse,
                    errback=self._handle_download_error,
                    meta=self._build_request_meta(
                        depth=current_depth + 1,
                        origin_url=norm_url,
                        source_url=response.url,
                    ),
                )

        yield self._build_page_item(response, discovered_links)
