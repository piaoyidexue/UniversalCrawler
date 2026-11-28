"""商品解析器：提取 Schema.org Product / OpenGraph 商品价格与描述到 metadata。"""

import json
import logging

from parsel import Selector

from crawler.parser.base_parser import BaseParser

logger = logging.getLogger(__name__)


class ProductParser(BaseParser):
    parser_version = "product-v1"

    def parse(self, html: str, url: str) -> dict | None:
        try:
            sel = Selector(text=html)
        except Exception:
            logger.warning("selector parse failed for %s", url)
            return None

        title = (
            sel.css('meta[property="og:title"]::attr(content)').get()
            or sel.css("title::text").get()
            or ""
        ).strip()
        if not title:
            return None

        description = (
            sel.css('meta[name="description"]::attr(content)').get()
            or sel.css('meta[property="og:description"]::attr(content)').get()
            or ""
        ).strip()

        # Schema.org Product 结构化数据
        product_json_ld = {}
        for raw_ld in sel.css('script[type="application/ld+json"]::text').getall():
            try:
                data = json.loads(raw_ld)
            except json.JSONDecodeError:
                continue
            for node in data if isinstance(data, list) else [data]:
                if isinstance(node, dict) and "Product" in str(node.get("@type", "")):
                    product_json_ld = node
                    break
            if product_json_ld:
                break

        # 价格：JSON-LD offers.price 优先，其次 og:price:amount
        price = None
        offers = product_json_ld.get("offers")
        if isinstance(offers, dict) and offers.get("price") is not None:
            price = offers["price"]
        elif isinstance(offers, list):
            for offer in offers:
                if isinstance(offer, dict) and offer.get("price") is not None:
                    price = offer["price"]
                    break
        if price is None:
            price = sel.css('meta[property="product:price:amount"]::attr(content)').get()

        currency = None
        if isinstance(offers, dict):
            currency = offers.get("priceCurrency")
        if not currency:
            currency = sel.css('meta[property="product:price:currency"]::attr(content)').get()

        return {
            "page_type": "product",
            "title": title,
            "description": description,
            "content": description or None,
            "author": None,
            "publish_time": None,
            "language": None,
            "metadata": {
                "price": price,
                "currency": currency,
                "brand": product_json_ld.get("brand"),
                "sku": product_json_ld.get("sku"),
                "product_json_ld": product_json_ld,
                "canonical_url": sel.css('link[rel="canonical"]::attr(href)').get(),
            },
            "parser_version": self.parser_version,
        }
