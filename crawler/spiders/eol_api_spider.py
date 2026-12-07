"""EOL（中国教育在线掌上高考）JSON API 采集 Spider。

背景：学信网 gaokao.chsi.com.cn 由瑞数动态安全防护（412 挑战 + JS 动态 token），
所有自动化通道均被拦截；中国教育在线公开数据接口 api.eol.cn 可直接 HTTP 采集，
作为学信网数据的替代数据源（院校库 / 专业分数线 / 院校分数线）。

设计要点：
- 种子 URL 为 `https://api.eol.cn/gkcx/api/?...&uri=apidata/api/gk/xxx` 形式的 JSON 接口；
- 响应结构 `{"code": "0000", "data": {"item": [...], "numFound": N}}`：
  按 numFound / size 自动翻页，直到末页或触发 CLOSESPIDER_PAGECOUNT；
- 每个 JSON 响应体作为"页面"落库（content_type=application/json），
  由解析 Worker 按 content_type 分派 EolJsonParser 结构化；
- 仅采集 api.eol.cn 域名，跨域请求交给 DomainLimitMiddleware 拦截。
"""

import json
import time
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

import scrapy

from crawler.core.url_normalizer import normalize_url
from crawler.spiders.general_spider import GeneralSpider

# EOL API 成功码
EOL_OK_CODE = "0000"
# 单页默认条数（无 size 参数时按官方默认 20 计算总页数）
EOL_DEFAULT_SIZE = 20


def _set_page_param(url: str, page: int) -> str:
    """仅更新 query 中的 page 参数（保留 uri/size/province_id 等业务参数）。"""
    parts = urlsplit(url)
    pairs = parse_qsl(parts.query, keep_blank_values=True)
    filtered = [(k, v) for k, v in pairs if k != "page"]
    filtered.append(("page", str(page)))
    return urlunsplit((parts.scheme, parts.netloc, parts.path, urlencode(filtered), ""))


class EolApiSpider(GeneralSpider):
    """EOL JSON API 分页采集（继承通用失败落库与请求元数据逻辑）。"""

    name = "eol_api"

    @staticmethod
    def _query_int(url: str, key: str, default: int) -> int:
        try:
            for k, v in parse_qsl(urlsplit(url).query, keep_blank_values=True):
                if k == key:
                    return int(v)
        except (TypeError, ValueError):
            pass
        return default

    async def start(self):
        for url in self.seed_urls:
            yield scrapy.Request(
                url=url,
                callback=self.parse,
                errback=self._handle_download_error,
                meta=self._build_request_meta(depth=0, origin_url=url),
            )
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

    def _build_json_item(self, response, duration_ms: int) -> dict:
        """构造 JSON 页面 Item：与通用 Item 同构，content_type 固定 application/json。"""
        current_depth = response.meta.get("depth", 0)
        return {
            "task_id": self.task_id,
            "origin_url": response.meta.get("origin_url", response.url),
            "normalized_url": normalize_url(response.meta.get("origin_url", response.url)),
            "source_url": response.meta.get("source_url"),
            "final_url": response.url,
            "status_code": response.status,
            "content_type": "application/json",
            "encoding": "utf-8",
            "body": response.body,
            "headers": {
                k.decode("latin1"): [v.decode("latin1") for v in vals]
                for k, vals in response.headers.items()
            },
            "fetch_method": "scrapy_http",
            "fetch_duration": duration_ms,
            "depth": current_depth,
            "discovered_links": [],
        }

    def _build_api_failure_item(self, response, code: str, message: str) -> dict:
        """API 业务错误（code != 0000）：失败 Item 落库（不产脏数据）。"""
        origin_url = response.meta.get("origin_url", response.url)
        return {
            "task_id": self.task_id,
            "origin_url": origin_url,
            "normalized_url": normalize_url(origin_url),
            "depth": int(response.meta.get("depth", 0)),
            "status_code": response.status,
            "last_error": f"eol api error code={code}: {message}"[:500],
        }

    def parse(self, response):
        # 非 2xx（WAF/网关拦截等）或下载异常：复用通用失败落库逻辑
        if response.status >= 400 or response.meta.get("download_error"):
            yield self._build_failure_item(response)
            return

        duration_ms = int(
            (time.monotonic() - response.meta.get("start_time", time.monotonic())) * 1000
        )

        # 响应体解析失败：作为失败 Item 落库（异常可见，不静默丢弃）
        try:
            data = json.loads(response.body)
        except (ValueError, UnicodeDecodeError) as exc:
            yield self._build_failure_item(response, reason=f"invalid json: {exc}")
            return

        # 业务码校验：非成功码直接失败落库
        code = str(data.get("code", ""))
        message = str(data.get("message", ""))
        if code != EOL_OK_CODE:
            yield self._build_api_failure_item(response, code, message)
            return

        # 空数据页：部分接口（score/special、score/province）的 numFound 为 10000
        # 截断值，超出实际数据范围后返回空 list（data 非 dict 或 item 为空）。
        # 这是接口的分页终止信号：不落库空页、不再产下一页请求。
        payload = data.get("data")
        if not isinstance(payload, dict) or not payload.get("item"):
            self.logger.info("empty data page (pagination end): %s", response.url)
            return

        # 分页调度：numFound/size 计算总页数，未到末页则产下一页请求
        current_page = self._query_int(response.url, "page", 1)
        size = self._query_int(response.url, "size", EOL_DEFAULT_SIZE)
        num_found = int(payload.get("numFound") or 0)
        total_pages = (num_found + size - 1) // size if num_found > 0 else 1
        if current_page < total_pages:
            next_url = _set_page_param(response.url, current_page + 1)
            yield scrapy.Request(
                url=next_url,
                callback=self.parse,
                errback=self._handle_download_error,
                meta=self._build_request_meta(
                    depth=response.meta.get("depth", 0),
                    origin_url=next_url,
                    source_url=response.url,
                ),
            )

        # JSON 页面 Item 落库（解析 Worker 按 content_type 分派 EolJsonParser）
        yield self._build_json_item(response, duration_ms)
