"""解析器单元测试：ArticleParser / GenericParser / ProductParser 与 Pydantic 校验。"""

import pytest
from crawler.models.schemas import ParsedPageContent
from crawler.parser.article_parser import ArticleParser
from crawler.parser.generic_parser import GenericParser
from crawler.parser.product_parser import ProductParser
from crawler.parser.registry import ParserRegistry, build_default_registry
from pydantic import ValidationError

ARTICLE_HTML = """
<html><head>
<title>测试文章标题</title>
<meta name="description" content="测试文章描述">
</head><body>
<article>
<h1>测试文章标题</h1>
<p>这是文章的第一段正文内容，包含足够多的文字以供提取。</p>
<p>这是文章的第二段正文内容，继续补充更多细节信息。</p>
<p>这是文章的第三段正文内容，用于验证正文提取的完整性。</p>
</article>
</body></html>
"""

PRODUCT_HTML = """
<html><head>
<title>旗舰智能手机</title>
<script type="application/ld+json">
{
  "@context": "https://schema.org/",
  "@type": "Product",
  "name": "旗舰智能手机",
  "description": "一款高性能智能手机",
  "sku": "SKU-001",
  "brand": {"@type": "Brand", "name": "示例品牌"},
  "offers": {"@type": "Offer", "price": "5999", "priceCurrency": "CNY"}
}
</script>
</head><body><h1>旗舰智能手机</h1></body></html>
"""


def test_article_parser_extracts_content():
    parser = ArticleParser()
    result = parser.parse(ARTICLE_HTML, "https://example.com/a/1")
    assert result is not None
    assert result["page_type"] == "article"
    assert "第一段正文" in result["content"]
    assert result["parser_version"] == "article-v1"
    # 可通过 Pydantic 校验
    model = ParsedPageContent(**result)
    assert model.parser_version == "article-v1"


def test_article_parser_returns_none_on_garbage():
    parser = ArticleParser()
    assert parser.parse("<html><body></body></html>", "https://example.com") is None
    assert parser.parse("", "https://example.com") is None


def test_generic_parser_extracts_basics():
    parser = GenericParser()
    result = parser.parse(ARTICLE_HTML, "https://example.com/a/1")
    assert result["title"] == "测试文章标题"
    assert result["description"] == "测试文章描述"
    assert "第一段正文" in result["content"]
    assert result["parser_version"] == "generic-v1"
    ParsedPageContent(**result)  # 校验通过


def test_generic_parser_extracts_json_ld_and_headings():
    parser = GenericParser()
    result = parser.parse(PRODUCT_HTML, "https://example.com/p/1")
    assert result["metadata"]["json_ld"]
    assert "旗舰智能手机" in result["metadata"]["headings"]


def test_product_parser_extracts_price():
    parser = ProductParser()
    result = parser.parse(PRODUCT_HTML, "https://example.com/p/1")
    assert result is not None
    assert result["page_type"] == "product"
    assert result["metadata"]["price"] == "5999"
    assert result["metadata"]["currency"] == "CNY"
    assert result["metadata"]["sku"] == "SKU-001"
    ParsedPageContent(**result)


def test_product_parser_none_without_title():
    parser = ProductParser()
    assert parser.parse("<html><body></body></html>", "https://example.com") is None


def test_registry_fallback_to_generic():
    registry = ParserRegistry()
    registry.register("unknown", GenericParser())
    assert isinstance(registry.get_parser("article"), GenericParser)
    assert isinstance(registry.get_parser("list"), GenericParser)


def test_default_registry():
    registry = build_default_registry()
    assert "article" in registry.available_types()
    assert "product" in registry.available_types()
    assert "unknown" in registry.available_types()


def test_pydantic_blocks_invalid_confidence():
    with pytest.raises(ValidationError):
        ParsedPageContent(page_type="article", confidence=1.5, parser_version="article-v1")


def test_pydantic_blocks_missing_parser_version():
    with pytest.raises(ValidationError):
        ParsedPageContent(page_type="article", confidence=0.9)


def test_pydantic_blocks_invalid_page_type():
    with pytest.raises(ValidationError):
        ParsedPageContent(page_type="evil", confidence=0.9, parser_version="x")
