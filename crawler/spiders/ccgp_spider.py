"""中国政府采购网（ccgp）公告采集 Spider。

种子为搜索页：
    http://search.ccgp.gov.cn/bxsearch?searchtype=1&page_index=1&kw=<关键词>
        &start_time=<起>&end_time=<止>
（由 scripts/generate_intel_seeds.py 按关键词 + 时间窗生成）。

采集流程：
- 搜索列表页：提取公告详情链接（ul.vT-srch-result）-> 扩散详情请求
  （meta parse_hint=ccgp_notice），page_index 递增翻页，空列表终止；
  列表页自身落库 parse_hint=ccgp_list；
- 公告详情页：仅落库不扩散链接（parse_hint=ccgp_notice）；
- 限流检测：搜索接口存在 IP 级限流（"频繁访问"页，HTTP 200），
  命中即产失败 Item（错误可见，不产脏数据）。

注意：2026-12 实测搜索接口被 IP 限流，crawl_source 注册默认禁用；
代码就绪待来源许可/IP 环境恢复后启用。Spider 不碰 DB/MinIO。
"""

from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

import scrapy

from crawler.core.url_normalizer import normalize_url
from crawler.intel.constants import CCGP_SEARCH_HOST
from crawler.spiders.general_spider import GeneralSpider

# 限流页特征（HTTP 200 但正文为拦截提示）
_RATE_LIMIT_MARKERS = ("频繁访问", "您的访问过于频繁")


def _set_page_index(url: str, page: int) -> str:
    """仅更新 query 中的 page_index（保留 kw/searchtype/时间窗等业务参数）。"""
    parts = urlsplit(url)
    pairs = [(k, v) for k, v in parse_qsl(parts.query, keep_blank_values=True) if k != "page_index"]
    pairs.append(("page_index", str(page)))
    return urlunsplit((parts.scheme, parts.netloc, parts.path, urlencode(pairs), ""))


def _query_int(url: str, key: str, default: int) -> int:
    try:
        for k, v in parse_qsl(urlsplit(url).query, keep_blank_values=True):
            if k == key:
                return int(v)
    except (TypeError, ValueError):
        pass
    return default


class CcgpSpider(GeneralSpider):
    """ccgp 搜索列表翻页 + 公告详情扩散（列表/详情分别带解析提示）。"""

    name = "ccgp"

    def parse(self, response):
        host = (urlsplit(response.url).hostname or "").lower()
        if host == CCGP_SEARCH_HOST:
            yield from self._parse_search(response)
            return
        # 公告详情页：仅落库，不扩散链接（避免全站漫游）
        if response.meta.get("parse_hint") == "ccgp_notice":
            if response.status >= 400 or response.meta.get("download_error"):
                yield self._build_failure_item(response)
                return
            content_type = response.headers.get("Content-Type", b"").decode("latin1").lower()
            if "text/html" not in content_type and "application/xhtml+xml" not in content_type:
                return
            yield self._build_page_item(response, [])
            return
        yield from super().parse(response)

    def _is_rate_limited(self, response) -> bool:
        title = response.css("title::text").get() or ""
        if any(marker in title for marker in _RATE_LIMIT_MARKERS):
            return True
        head = response.text[:3000]
        return any(marker in head for marker in _RATE_LIMIT_MARKERS)

    def _extract_notice_links(self, response) -> list[dict]:
        """提取公告详情链接：主选择器 ul.vT-srch-result，兜底全站 ccgp 公告链接。"""
        anchors = response.css("ul.vT-srch-result li a[href]")
        if not anchors:
            anchors = response.css("a[href]")
        links: list[dict] = []
        seen: set[str] = set()
        for a_tag in anchors:
            href = (a_tag.attrib.get("href") or "").strip()
            if not href:
                continue
            abs_url = response.urljoin(href)
            parts = urlsplit(abs_url)
            if not parts.hostname or not parts.hostname.endswith("ccgp.gov.cn"):
                continue
            if parts.hostname == CCGP_SEARCH_HOST:
                continue
            if not abs_url.startswith(("http://", "https://")):
                continue
            norm_url = normalize_url(abs_url)
            if norm_url in seen:
                continue
            seen.add(norm_url)
            anchor_text = " ".join(a_tag.css("::text").getall()).strip()[:200]
            links.append({"url": norm_url, "anchor_text": anchor_text})
        return links

    def _parse_search(self, response):
        if response.status >= 400 or response.meta.get("download_error"):
            yield self._build_failure_item(response)
            return
        # IP 级限流页（HTTP 200）：失败落库，不翻页不扩散
        if self._is_rate_limited(response):
            yield self._build_failure_item(response, reason="ccgp search rate limited")
            return

        current_depth = response.meta.get("depth", 0)
        links = self._extract_notice_links(response)

        # 公告详情扩散（深度空间内）
        if current_depth < self.max_depth:
            for link in links:
                meta = self._build_request_meta(
                    depth=current_depth + 1,
                    origin_url=link["url"],
                    source_url=response.url,
                )
                meta["parse_hint"] = "ccgp_notice"
                yield scrapy.Request(
                    url=link["url"],
                    callback=self.parse,
                    errback=self._handle_download_error,
                    meta=meta,
                )

        # 列表页落库（parse_hint=ccgp_list）
        response.meta["parse_hint"] = "ccgp_list"
        yield self._build_page_item(response, links)

        # 翻页：page_index 递增，空列表终止（页数上限由 CLOSESPIDER_PAGECOUNT 控制）
        if links:
            next_url = _set_page_index(response.url, _query_int(response.url, "page_index", 1) + 1)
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
