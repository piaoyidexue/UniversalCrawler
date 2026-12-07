"""掌上高考 SPA 网络抓包：发现位次/选科/招生计划频道的真实数据接口。

用 Playwright 打开 www.gaokao.cn 的院校详情页与位次相关页面，
监听所有 XHR/fetch 请求，过滤数据接口域名（static-data/api/zjzw/eol），
打印请求 URL 与响应片段，供后续验证能否用 JsonApiSpider 直抓。

用法：uv run python scripts/probe_gaokao_network.py [--page URL] [--click tab文本]
"""

import argparse
import asyncio

import httpx
from playwright.async_api import async_playwright

# 数据接口域名特征
DATA_HOST_HINTS = (
    "static-data",
    "static.gaokao",
    "api.zjzw",
    "api-gaokao",
    "api.eol",
    "api-map",
    "apidata",
)
# 页面加载观察时长（秒）
IDLE_SECONDS = 8

DEFAULT_PAGES = [
    "https://www.gaokao.cn/school/140",  # 清华大学院校页（分数线/位次 tab）
    "https://www.gaokao.cn/school/140/provinceline",  # 分数线子页
    "https://www.gaokao.cn/school/140/special",  # 专业子页
    "https://www.gaokao.cn/rank/",  # 位次查询页（若存在）
]
# 打开后依次点击的 tab 文本（触发懒加载数据请求）
DEFAULT_CLICKS = ("分数线", "录取位次", "位次", "一分一段", "招生计划", "选科要求")


async def dump_home_links():
    """首页导航链接扫描（定位位次查询页路由）。"""
    async with httpx.AsyncClient() as c:
        r = await c.get(
            "https://www.gaokao.cn/",
            headers={"User-Agent": "UniversalCrawler/1.2"},
            timeout=30,
        )
    import re

    links = sorted(set(re.findall(r'href="(/[a-zA-Z0-9_/\-]+)"', r.text)))
    print("首页链接路由:")
    for u in links[:80]:
        print(" ", u)
    print()


async def probe_page(pw, page_url: str, output: list[str]):
    browser = await pw.chromium.launch(headless=True)
    page = await browser.new_page()

    captured: list[tuple[str, str]] = []  # (url, 响应片段)

    async def on_response(resp):
        url = resp.url
        if not any(h in url for h in DATA_HOST_HINTS):
            return
        if any(ext in url for ext in (".js", ".css", ".png", ".jpg", ".svg", ".woff", ".ico")):
            return
        try:
            body = await resp.text()
        except Exception:
            body = ""
        captured.append((url, body[:200]))

    page.on("response", on_response)

    output.append(f"\n{'=' * 72}")
    output.append(f"页面 {page_url}")
    output.append("=" * 72)
    try:
        await page.goto(page_url, wait_until="domcontentloaded", timeout=60000)
        await page.wait_for_timeout(IDLE_SECONDS * 1000)
        for text in DEFAULT_CLICKS:
            try:
                loc = page.get_by_text(text, exact=False).first
                if await loc.count() > 0:
                    await loc.click(timeout=3000)
                    await page.wait_for_timeout(3000)
            except Exception:
                pass
        output.append(f"捕获 {len(captured)} 条数据接口请求:")
        for url, snippet in captured:
            output.append(f"  - {url}")
            if snippet:
                output.append(f"      resp: {snippet[:180]}")
    except Exception as exc:
        output.append(f"  页面加载失败: {type(exc).__name__}: {exc}")
    finally:
        await browser.close()


async def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--page", nargs="*", help="覆盖默认抓包页面列表")
    parser.add_argument("--skip-links", action="store_true", help="跳过首页链接扫描")
    args = parser.parse_args()
    pages = args.page or DEFAULT_PAGES

    if not args.skip_links:
        await dump_home_links()

    output: list[str] = []
    async with async_playwright() as pw:
        for url in pages:
            await probe_page(pw, url, output)
    text = "\n".join(output)
    print(text)
    return 0


if __name__ == "__main__":
    asyncio.run(main())
