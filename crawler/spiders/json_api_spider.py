"""通用 JSON API 采集 Spider（配置驱动，免写专用代码）。

背景：EolApiSpider / GkNewsSpider 分别为两个数据源写了专用翻页/扩散逻辑。
本 Spider 把最常见的 JSON 接口形态配置化，任务创建时声明 `json_api_config`
（见 crawler/api/schemas.py::JsonApiConfig）即可采集，无需新增代码：

- 分页：pagination=page_param（页码递增，total_path 计算总页数）或 none（单页）；
- 列表定位：list_path 点分隔路径（如 data.item）指向条目数组；
- 翻页终止：total_path（如 data.numFound）计算总页数；缺省时以空列表页终止；
- 详情扩散（可选）：detail_url_template 以条目字段占位符
  （如 https://host/x/{id}.json）产详情页请求；
- 业务码：code != ok_code 视为 API 业务失败落库。

解析端配套：JsonApiParser（page_type=json_api），Item 带 parse_hint 由
pg_storage 写入 crawl_parse_task.parser_type，离线解析时直接分派。
"""

import json
import time
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

import scrapy

from crawler.spiders.eol_api_spider import EolApiSpider

# 默认配置（与 JsonApiConfig 一致，供 CLI 直传 dict 时兜底）
_DEFAULTS = {
    "pagination": "none",
    "page_param": "page",
    "page_size_param": "size",
    "page_size": 20,
    "list_path": "data",
    "total_path": None,
    "detail_url_template": None,
    "ok_code": "0000",
}


def _resolve_path(data: dict, path: str):
    """按点分隔路径取值（如 data.numFound -> data["numFound"]），路径不存在返回 None。"""
    current = data
    for part in path.split("."):
        if not isinstance(current, dict) or part not in current:
            return None
        current = current[part]
    return current


def _set_query_params(url: str, page: int, cfg: dict) -> str:
    """按配置更新分页参数（页码 + 每页条数），保留其余业务参数。"""
    parts = urlsplit(url)
    pairs = parse_qsl(parts.query, keep_blank_values=True)
    filtered = [(k, v) for k, v in pairs if k != cfg["page_param"]]
    if cfg["page_size_param"]:
        filtered = [(k, v) for k, v in filtered if k != cfg["page_size_param"]]
        filtered.append((cfg["page_size_param"], str(cfg["page_size"])))
    filtered.append((cfg["page_param"], str(page)))
    return urlunsplit((parts.scheme, parts.netloc, parts.path, urlencode(filtered), ""))


def _query_int(url: str, key: str, default: int) -> int:
    try:
        for k, v in parse_qsl(urlsplit(url).query, keep_blank_values=True):
            if k == key:
                return int(v)
    except (TypeError, ValueError):
        pass
    return default


class JsonApiSpider(EolApiSpider):
    """配置驱动的通用 JSON API 采集：列表分页 + 可选详情模板扩散。"""

    name = "json_api"

    def __init__(self, *args, json_api_config: dict | None = None, **kwargs):
        super().__init__(*args, **kwargs)
        self.cfg = {**_DEFAULTS, **(json_api_config or {})}

    def _build_json_item(self, response, duration_ms: int) -> dict:
        """JSON 页面 Item：附加 parse_hint 使离线解析分派 JsonApiParser。"""
        item = super()._build_json_item(response, duration_ms)
        item["parse_hint"] = "json_api"
        return item

    def _extract_items(self, data: dict):
        """按 list_path 提取条目数组；非数组返回 None。"""
        items = _resolve_path(data, self.cfg["list_path"])
        return items if isinstance(items, list) else None

    def _should_fetch_detail(self) -> bool:
        return bool(self.cfg["detail_url_template"])

    def parse(self, response):
        # 非 2xx 或下载异常：复用通用失败落库逻辑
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
        if not isinstance(data, dict):
            yield self._build_failure_item(response, reason="json payload is not an object")
            return
        code = str(data.get("code", ""))
        message = str(data.get("message", ""))
        if code != self.cfg["ok_code"]:
            yield self._build_failure_item(response, reason=f"api error code={code}: {message}")
            return

        items = self._extract_items(data)
        # 列表页（list_path 命中数组）：落库 + 翻页 + 详情扩散
        if items is not None:
            current_depth = response.meta.get("depth", 0)
            if items:
                yield self._build_json_item(response, duration_ms)

            # 分页调度：total_path 计算总页数；缺省以空列表页作为终止信号
            if self.cfg["pagination"] == "page_param" and (
                self._has_next_page(data, response.url, items)
            ):
                next_url = _set_query_params(
                    response.url, self._current_page(response.url) + 1, self.cfg
                )
                yield scrapy.Request(
                    url=next_url,
                    callback=self.parse,
                    errback=self._handle_download_error,
                    meta=self._build_request_meta(
                        depth=current_depth,
                        origin_url=next_url,
                        source_url=response.url,
                    ),
                )

            # 详情扩散：按模板产详情请求（仅限深度空间内）
            if self._should_fetch_detail() and current_depth < self.max_depth:
                yield from self._build_detail_requests(response, items, current_depth)
            return

        # 详情页（或非列表结构）：直接落库（详情 JSON 整包留存，解析端扁平化）
        yield self._build_json_item(response, duration_ms)

    def _current_page(self, url: str) -> int:
        return _query_int(url, self.cfg["page_param"], 1)

    def _has_next_page(self, data: dict, url: str, items: list) -> bool:
        """判断是否继续翻页：total_path 优先，否则空列表即终止。"""
        total = _resolve_path(data, self.cfg["total_path"]) if self.cfg["total_path"] else None
        if total is not None:
            try:
                total_pages = (int(total) + self.cfg["page_size"] - 1) // self.cfg["page_size"]
                return self._current_page(url) < total_pages
            except (TypeError, ValueError):
                return False
        return bool(items)

    def _build_detail_requests(self, response, items: list, current_depth: int):
        """按 detail_url_template 对每个条目产详情请求（占位符缺失的条目跳过）。"""
        template = self.cfg["detail_url_template"]
        for item in items:
            if not isinstance(item, dict):
                continue
            try:
                detail_url = template.format(**{str(k): v for k, v in item.items()})
            except (KeyError, IndexError, ValueError):
                self.logger.warning("cannot format detail template for item: %s", item.get("id"))
                continue
            yield scrapy.Request(
                url=detail_url,
                callback=self.parse,
                errback=self._handle_download_error,
                meta=self._build_request_meta(
                    depth=current_depth + 1,
                    origin_url=detail_url,
                    source_url=response.url,
                ),
            )
