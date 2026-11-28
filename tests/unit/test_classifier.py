"""页面分类器单元测试：文章页 / 商品页 / 列表导航页 / 空白页。"""

from crawler.parser.classifier import classify_page

ARTICLE_HTML = """
<html><head>
<meta property="og:type" content="article">
<title>深度文章标题</title>
</head><body>
<article><h1>标题</h1><p>正文段落一。</p><p>正文段落二。</p></article>
</body></html>
"""

PRODUCT_HTML = """
<html><head>
<meta property="og:type" content="product">
<meta property="og:title" content="旗舰手机">
</head><body><div itemscope itemtype="https://schema.org/Product">
<span itemprop="name">旗舰手机</span>
</div></body></html>
"""

SCHEMA_ARTICLE_HTML = """
<html><body><article itemscope itemtype="https://schema.org/Article">
<h1>新闻标题</h1><p>新闻正文内容。</p>
</article></body></html>
"""

LIST_HTML = (
    """
<html><body>
<a href="/1">链接1</a><a href="/2">链接2</a>
"""
    + "".join(f'<a href="/{i}">链接{i}</a>' for i in range(3, 120))
    + """
<p>简介</p>
</body></html>
"""
)

EMPTY_HTML = "<html><head><title>x</title></head><body></body></html>"


def test_article_og_type():
    page_type, confidence = classify_page(ARTICLE_HTML)
    assert page_type == "article"
    assert confidence >= 0.9


def test_product_og_type():
    page_type, confidence = classify_page(PRODUCT_HTML)
    assert page_type == "product"
    assert confidence >= 0.9


def test_schema_article():
    page_type, confidence = classify_page(SCHEMA_ARTICLE_HTML)
    assert page_type == "article"
    assert confidence >= 0.8


def test_list_page_by_link_density():
    page_type, confidence = classify_page(LIST_HTML)
    assert page_type == "list"
    assert confidence >= 0.6


def test_empty_page_unknown():
    page_type, _confidence = classify_page(EMPTY_HTML)
    assert page_type == "unknown"


def test_broken_html_graceful():
    page_type, confidence = classify_page("", "https://example.com")
    assert page_type == "unknown"
    assert 0.0 <= confidence <= 1.0
