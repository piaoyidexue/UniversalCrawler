"""掌上高考（www.gaokao.cn）招生快讯 JSON 静态数据采集 Spider。

背景：gaokao.eol.cn 招生章程频道页（e_html/gk/zszc/）中的章程条目由
www.gaokao.cn SPA（Vue 壳）渲染，但其背后是纯 JSON 静态数据通道
（static-data.gaokao.cn 阿里云 OSS），无需 Playwright 即可直接 HTTP 采集：

- 院校快讯列表：`/www/2.0/school/{school_id}/news/list.json`
  响应 `{"code":"0000","data":[{id, school_id, type, title, year, update_time, ...}]}`；
- 快讯详情（章程/简章全文）：`/www/2.0/school/{school_id}/news/{type}/{news_id}.json`
  响应 `{"code":"0000","data":{id, school_id, type, title, content, year, ...}}`。

设计要点：
- 种子为院校快讯列表 URL（一个种子 = 一所院校），列表页 JSON 落库的同时
  从 data 中提取 year >= MIN_YEAR 的快讯条目，产详情页请求（depth=1）；
- 列表页与详情页均以 content_type=application/json 落库，
  由解析 Worker 按域名分派 GkNewsJsonParser 结构化；
- 仅采集 static-data.gaokao.cn 域名，跨域请求交给 DomainLimitMiddleware 拦截。
"""

import json
import re
import time
from urllib.parse import urlsplit

import scrapy

from crawler.spiders.eol_api_spider import EolApiSpider

# 采集年份下界：新高考落地元年（浙江/上海 2017 首次新高考）
MIN_YEAR = 2017
# 快讯类型 -> 中文语义（用于日志与解析元数据）
NEWS_TYPE_NAMES = {
    "68000": "招生简章",
    "68001": "政策解读",
    "68002": "本科招生章程",
    "68003": "自主招生",
    "68004": "高水平运动员/艺术团",
    "68005": "艺术类招生",
    "68007": "常见问题",
    "68008": "保送生",
    "68009": "招生计划",
    "68011": "食宿条件",
    "68012": "录取分数线",
    "68014": "自强计划",
    "68016": "招生政策",
    "68017": "院校动态",
    "68019": "单招录取分数线",
    "68022": "招生信息",
}

# 列表页 URL 后缀（用于区分列表页与详情页）
_LIST_PATH_SUFFIX = "/news/list.json"


class GkNewsSpider(EolApiSpider):
    """掌上高考招生快讯采集：列表 JSON -> 提取条目 -> 详情 JSON 落库。"""

    name = "gk_news"

    # static-data.gaokao.cn 为阿里云 OSS 静态数据 CDN：
    # - 无 robots.txt（404 NoSuchKey），关闭探测；
    # - 承载能力高，全局 DOWNLOAD_DELAY=1s 会使 10 万+ 详情页任务耗时数小时，
    #   此处提速到 16 并发 / 50ms 间隔（仍属克制范围）。
    custom_settings = {
        "CONCURRENT_REQUESTS": 16,
        "CONCURRENT_REQUESTS_PER_DOMAIN": 16,
        "DOWNLOAD_DELAY": 0.05,
        "ROBOTSTXT_OBEY": False,
    }

    def __init__(self, *args, min_year: int | None = None, **kwargs):
        super().__init__(*args, **kwargs)
        self.min_year = int(min_year) if min_year is not None else MIN_YEAR

    def parse(self, response):
        """统一入口：按 URL 形态分派列表页 / 详情页处理。"""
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
        if code != "0000":
            yield self._build_api_failure_item(response, code, message)
            return

        if response.url.split("?")[0].endswith(_LIST_PATH_SUFFIX):
            yield from self._handle_list(response, data, duration_ms)
        else:
            yield from self._handle_detail(response, data, duration_ms)

    def _handle_list(self, response, data: dict, duration_ms: int):
        """列表页：JSON 落库，并对 year >= min_year 的条目产详情页请求。"""
        payload = data.get("data")
        if not isinstance(payload, list):
            yield self._build_failure_item(response, reason="unexpected list payload structure")
            return

        yield self._build_json_item(response, duration_ms)

        m = re.search(r"/school/(\d+)/", urlsplit(response.url).path)
        if not m:
            self.logger.warning("cannot extract school_id from %s", response.url)
            return
        school_id = m.group(1)
        skipped_old = 0
        for item in payload:
            if not isinstance(item, dict):
                continue
            news_id = item.get("id")
            news_type = item.get("type")
            if not news_id or not news_type:
                continue
            try:
                year = int(item.get("year") or 0)
            except (TypeError, ValueError):
                year = 0
            if year and year < self.min_year:
                skipped_old += 1
                continue
            detail_url = (
                f"https://static-data.gaokao.cn/www/2.0/school/{school_id}"
                f"/news/{news_type}/{news_id}.json?a=www.gaokao.cn"
            )
            yield scrapy.Request(
                url=detail_url,
                callback=self.parse,
                errback=self._handle_download_error,
                meta=self._build_request_meta(
                    depth=response.meta.get("depth", 0) + 1,
                    origin_url=detail_url,
                    source_url=response.url,
                ),
            )
        self.logger.info(
            "list page %s: %d items, %d skipped (year < %d)",
            response.url,
            len(payload),
            skipped_old,
            self.min_year,
        )

    def _handle_detail(self, response, data: dict, duration_ms: int):
        """详情页：JSON 落库（content 字段为章程/简章 HTML 全文）。"""
        payload = data.get("data")
        if not isinstance(payload, dict) or not payload.get("title"):
            yield self._build_failure_item(response, reason="unexpected detail payload structure")
            return
        yield self._build_json_item(response, duration_ms)
