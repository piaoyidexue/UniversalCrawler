"""auto 模式动态渲染降级：检测 SPA 空壳响应并重调度为 Playwright 渲染。

默认全部走高速 HTTP；当返回体疑似客户端渲染空壳时，构造
`request.replace(meta={..., "playwright": True, "_pw_retried": True}, dont_filter=True)`
放回调度器执行一次浏览器渲染。等待策略默认 `domcontentloaded`，避免长连接站点卡死。
"""

from parsel import Selector


def looks_like_spa_shell(response) -> bool:
    """判定响应是否为纯客户端渲染空壳（正文极少且含 SPA 挂载特征）。"""
    if response.status != 200:
        return False
    text = response.text
    if len(text) < 200:
        return True
    try:
        sel = Selector(text=text)
    except Exception:  # 解析失败视为异常页面，不做降级
        return False
    visible_text = "".join(
        sel.xpath("//body//text()[not(ancestor::script or ancestor::style)]").getall()
    ).strip()
    has_spa_root = bool(sel.css("#app, #root, #__next, app-root"))
    return len(visible_text) < 120 and (has_spa_root or "enable javascript" in text.lower())


class DynamicRenderMiddleware:
    """检测 SPA 空壳并降级到 Playwright（仅 auto 模式、仅重试一次）。"""

    def __init__(self) -> None:
        self.crawler = None

    @classmethod
    def from_crawler(cls, crawler):
        mw = cls()
        mw.crawler = crawler
        return mw

    def process_response(self, request, response):
        render_mode = request.meta.get("render_mode", "auto")

        # 已走浏览器渲染 / 已重试过 / 非 auto 模式：不再处理
        if (
            request.meta.get("playwright")
            or request.meta.get("_pw_retried")
            or render_mode != "auto"
        ):
            return response

        content_type = response.headers.get("Content-Type", b"").decode("latin1").lower()
        if "text/html" in content_type and looks_like_spa_shell(response):
            spider = self.crawler.spider if self.crawler is not None else None
            if spider is not None:
                spider.logger.info("SPA shell detected, switching to Playwright: %s", request.url)
            new_meta = dict(request.meta)
            new_meta["playwright"] = True
            new_meta["_pw_retried"] = True
            # 部分站点存在持续心跳轮询会导致 networkidle 超时，统一使用 domcontentloaded
            new_meta["playwright_page_goto_kwargs"] = {"wait_until": "domcontentloaded"}
            return request.replace(meta=new_meta, dont_filter=True)

        return response
