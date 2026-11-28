"""解析器注册表：按 page_type 分发解析器，unknown 兜底回退。"""

import logging

from crawler.parser.base_parser import BaseParser

logger = logging.getLogger(__name__)


class ParserRegistry:
    """按页面类型注册解析器；缺失时回退到 unknown 兜底解析器。"""

    def __init__(self) -> None:
        self.parsers: dict[str, BaseParser] = {}

    def register(self, page_type: str, parser: BaseParser) -> None:
        self.parsers[page_type] = parser

    def get_parser(self, page_type: str) -> BaseParser:
        parser = self.parsers.get(page_type)
        if parser is None:
            parser = self.parsers.get("unknown")
        if parser is None:
            raise KeyError("no parser registered, missing 'unknown' fallback parser")
        return parser

    def available_types(self) -> list[str]:
        return sorted(self.parsers)


def build_default_registry() -> ParserRegistry:
    """构建默认注册表：article / product / generic(兜底 unknown)。"""
    from crawler.parser.article_parser import ArticleParser
    from crawler.parser.generic_parser import GenericParser
    from crawler.parser.product_parser import ProductParser

    registry = ParserRegistry()
    registry.register("article", ArticleParser())
    registry.register("product", ProductParser())
    registry.register("unknown", GenericParser())
    return registry
