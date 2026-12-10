"""通用兜底解析器：title/description/canonical/headings/JSON-LD/纯文本。

作为所有低置信度页面或专用提取失败页面的兜底，必须稳健不抛未捕获异常。
"""

import json
import logging

from parsel import Selector

from crawler.parser.base_parser import BaseParser

logger = logging.getLogger(__name__)

MAX_PLAIN_TEXT_LEN = 50_000
MAX_JSON_LD = 5
MAX_HEADINGS = 20


class GenericParser(BaseParser):
    parser_version = "generic-v1"

    def parse(self, html: str, url: str) -> dict:
        try:
            # 强制 html 类型：parsel 对 JSON 文本会自动建 json 选择器，
            # 后续 css 调用招 ValueError（专用 JSON 解析失败降级时命中）
            sel = Selector(text=html, type="html")
        except Exception:
            logger.warning("selector parse failed for %s", url)
            sel = Selector(text="", type="html")

        title = (
            sel.css('meta[property="og:title"]::attr(content)').get()
            or sel.css("title::text").get()
            or ""
        ).strip()

        description = (
            sel.css('meta[name="description"]::attr(content)').get()
            or sel.css('meta[property="og:description"]::attr(content)').get()
            or ""
        ).strip()

        canonical = sel.css('link[rel="canonical"]::attr(href)').get()
        headings = [h.strip() for h in sel.css("h1::text, h2::text").getall() if h.strip()]
        headings = headings[:MAX_HEADINGS]

        json_lds = []
        for raw_ld in sel.css('script[type="application/ld+json"]::text').getall():
            try:
                json_lds.append(json.loads(raw_ld))
            except json.JSONDecodeError:
                continue
            if len(json_lds) >= MAX_JSON_LD:
                break

        clean_texts = sel.xpath(
            "//body//*[not(self::script or self::style or self::noscript)]/text()"
        ).getall()
        plain_text = " ".join(t.strip() for t in clean_texts if t.strip())[:MAX_PLAIN_TEXT_LEN]

        return {
            "page_type": "generic",
            "title": title or None,
            "description": description or None,
            "content": plain_text or None,
            "author": None,
            "publish_time": None,
            "language": None,
            "metadata": {
                "canonical_url": canonical,
                "headings": headings,
                "json_ld": json_lds,
                "url": url,
            },
            "parser_version": self.parser_version,
        }
