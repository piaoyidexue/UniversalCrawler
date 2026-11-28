"""页面自动分类器：结合 OpenGraph / Schema.org / 结构特征输出 (page_type, confidence)。"""

from parsel import Selector


def classify_page(html: str, url: str = "") -> tuple[str, float]:
    """分类页面类型：article / product / list / unknown。

    优先级：og:type > Schema.org 标记 > <article> 标签 > 链接/段落密度启发式。
    """
    try:
        selector = Selector(text=html)
    except Exception:
        return "unknown", 0.1

    og_type = (selector.css('meta[property="og:type"]::attr(content)').get() or "").lower()
    if og_type in ("article", "news", "blog"):
        return "article", 0.95
    if og_type == "product":
        return "product", 0.95

    if selector.css('[itemtype*="schema.org/Product"]'):
        return "product", 0.9

    if selector.css("article") or selector.css('[itemtype*="schema.org/Article"]'):
        return "article", 0.85

    # 链接/段落密度启发式：链接多且段落少 -> 列表导航页
    link_count = len(selector.css("a"))
    paragraph_count = len(selector.css("p"))
    if link_count > 80 and paragraph_count < 5:
        return "list", 0.7

    # 正文段落丰富但无明确类型标记 -> 疑似文章（低置信度，交由解析器兜底）
    if paragraph_count >= 3:
        return "article", 0.5

    return "unknown", 0.3
