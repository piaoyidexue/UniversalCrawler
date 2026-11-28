"""文章解析器：Trafilatura bare_extraction 封装（禁止 JSON 编解码往返）。"""

import logging

import trafilatura
from htmldate import find_date

from crawler.parser.base_parser import BaseParser

logger = logging.getLogger(__name__)


class ArticleParser(BaseParser):
    parser_version = "article-v1"

    def parse(self, html: str, url: str) -> dict | None:
        try:
            doc = trafilatura.bare_extraction(
                html,
                url=url,
                with_metadata=True,
                include_tables=True,
                include_links=False,
            )
        except Exception:
            logger.exception("trafilatura extraction failed for %s", url)
            return None
        if not doc:
            return None

        data = doc.as_dict() if hasattr(doc, "as_dict") else doc
        if not data.get("text"):
            return None  # 无正文 -> 触发 GenericParser 兜底

        publish_time = data.get("date")
        if not publish_time:
            try:
                publish_time = find_date(html)
            except Exception:
                publish_time = None

        return {
            "page_type": "article",
            "title": data.get("title"),
            "description": data.get("description"),
            "content": data.get("text"),
            "author": data.get("author"),
            "publish_time": publish_time,
            "language": data.get("language"),
            "metadata": {
                "sitename": data.get("sitename"),
                "categories": data.get("categories"),
                "tags": data.get("tags"),
                "fingerprint": data.get("fingerprint"),
            },
            "parser_version": self.parser_version,
        }
