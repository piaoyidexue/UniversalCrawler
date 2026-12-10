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
    """构建默认注册表：article / product / eol_json / gk_news / json_api /
    ggzy_json / ccgp_list / ccgp_notice / company_site / generic（unknown）。"""
    from crawler.parser.article_parser import ArticleParser
    from crawler.parser.ccgp_notice_parser import CcgpListParser, CcgpNoticeParser
    from crawler.parser.company_site_parser import CompanySiteParser
    from crawler.parser.eol_json_parser import EolJsonParser
    from crawler.parser.generic_parser import GenericParser
    from crawler.parser.ggzy_json_parser import GgzyJsonParser
    from crawler.parser.gk_news_json_parser import GkNewsJsonParser
    from crawler.parser.json_api_parser import JsonApiParser
    from crawler.parser.product_parser import ProductParser

    registry = ParserRegistry()
    registry.register("article", ArticleParser())
    registry.register("product", ProductParser())
    registry.register("eol_json", EolJsonParser())
    registry.register("gk_news", GkNewsJsonParser())
    registry.register("json_api", JsonApiParser())
    registry.register("ggzy_json", GgzyJsonParser())
    registry.register("ccgp_list", CcgpListParser())
    registry.register("ccgp_notice", CcgpNoticeParser())
    registry.register("company_site", CompanySiteParser())
    registry.register("unknown", GenericParser())
    return registry
