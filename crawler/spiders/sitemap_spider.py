"""Sitemap 补充发现 Spider：发现站点的 sitemap.xml URL（辅助能力）。

不直接落库，仅产出 sitemap URL 的 Item 交由 Pipeline 处理；
发现站点 `robots.txt` 中的 Sitemap 声明与常见 sitemap 路径。
"""

import scrapy


class SitemapSpider(scrapy.Spider):
    name = "sitemap"

    def __init__(
        self,
        task_id: int,
        seed_urls: list[str],
        allowed_domains: list[str],
        *args,
        **kwargs,
    ):
        super().__init__(*args, **kwargs)
        self.task_id = int(task_id)
        self.seed_urls = seed_urls
        self.allowed_domains = [d.lower() for d in allowed_domains]

    async def start(self):
        """Scrapy 2.13+ 初始请求入口（异步生成器，替代旧 start_requests）。"""
        for url in self.seed_urls:
            # robots.txt 中的 Sitemap 声明
            yield scrapy.Request(
                url=url.rstrip("/") + "/robots.txt",
                callback=self.parse_robots,
                meta={"origin_url": url, "render_mode": "http", "sitemap_candidate": True},
                dont_filter=True,
            )
            # 常见 sitemap 路径
            for path in ("sitemap.xml", "sitemap_index.xml"):
                yield scrapy.Request(
                    url=url.rstrip("/") + "/" + path,
                    callback=self.parse_sitemap,
                    meta={"origin_url": url, "render_mode": "http"},
                    dont_filter=True,
                )

    def parse_robots(self, response):
        if response.status != 200:
            return
        text = response.text
        for line in text.splitlines():
            line = line.strip()
            if line.lower().startswith("sitemap:"):
                yield response.follow(
                    line.split(":", 1)[1].strip(),
                    callback=self.parse_sitemap,
                    meta=response.meta,
                )

    def parse_sitemap(self, response):
        if response.status != 200:
            return
        yield {
            "task_id": self.task_id,
            "origin_url": response.url,
            "normalized_url": response.url,
            "final_url": response.url,
            "status_code": response.status,
            "content_type": response.headers.get("Content-Type", b"")
            .decode("latin1")
            .split(";")[0]
            .strip(),
            "encoding": response.encoding,
            "body": response.body,
            "headers": {
                k.decode("latin1"): [v.decode("latin1") for v in vals]
                for k, vals in response.headers.items()
            },
            "fetch_method": "scrapy_http",
            "fetch_duration": 0,
            "depth": 0,
            "discovered_links": [],
        }
