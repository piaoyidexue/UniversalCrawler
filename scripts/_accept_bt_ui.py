"""BT 前端三页面 Playwright 确定性验收（角色/结构定位器，排除坐标漂移误报）。

前置：docker compose up -d api web（经 localhost:8080 反代）。
运行：.venv\\Scripts\\python.exe scripts\\_accept_bt_ui.py
"""

import re
import sys
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

BASE = "http://localhost:8080"
SHOTS = Path(__file__).resolve().parent.parent / "_ui_accept_shots"
SHOTS.mkdir(exist_ok=True)

errors: list[str] = []


def ok(label: str) -> None:
    print(f"[PASS] {label}")


def main() -> int:
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        page = browser.new_page(viewport={"width": 1680, "height": 950})
        page.set_default_timeout(15_000)
        page.on("pageerror", lambda e: errors.append(f"pageerror: {e}"))
        page.on(
            "console",
            lambda m: errors.append(f"console.error: {m.text}") if m.type == "error" else None,
        )

        # ---- 登录 ----
        page.goto(f"{BASE}/login", wait_until="domcontentloaded")
        page.get_by_placeholder("用户名").fill("admin")
        page.get_by_placeholder("密码").fill("change_me_admin_password")
        page.get_by_role("button", name=re.compile("登")).click()
        page.wait_for_url(lambda u: "/login" not in u)
        ok("登录")

        # ---- 一、网络总览 ----
        page.goto(f"{BASE}/bt/overview", wait_until="domcontentloaded")
        expect(page.get_by_text("BT 资源网络总览")).to_be_visible()
        expect(page.get_by_text("资源分类分布")).to_be_visible()
        page.locator("canvas").first.wait_for(state="visible")  # 饼图渲染
        page.wait_for_timeout(1500)  # 等 G2 入场动画结束再截图
        expect(page.get_by_text("fedora_torrents")).to_be_visible()
        expect(page.get_by_text("数据源服务", exact=True)).to_be_visible()
        expect(page.get_by_text("采集作业记录（最近 8 次）")).to_be_visible()
        expect(page.get_by_text("运行配置")).to_be_visible()
        banner = page.get_by_text("资源总量").locator("..")
        print("  资源总量显示:", banner.inner_text().replace("\n", " "))
        page.screenshot(path=str(SHOTS / "bt2_overview.png"), full_page=True)
        ok("总览：横幅指标 / 饼图 / 源服务 / 作业 / 配置")

        # ---- 二、资源搜索 ----
        page.goto(f"{BASE}/bt/search", wait_until="domcontentloaded")
        page.get_by_placeholder("按名称 / 哈希搜索").fill("fedora")
        page.get_by_placeholder("按名称 / 哈希搜索").press("Enter")
        rows = page.locator(".ant-table-tbody .ant-table-row")
        expect(rows.first).to_be_visible()
        ok(f"搜索 fedora：{rows.count()} 行")

        # 名称链接打开抽屉（验证不触发路由跳转）
        rows.first.locator("a").first.click()
        drawer = page.locator(".ant-drawer-open")
        expect(drawer).to_be_visible()
        assert "/bt/search" in page.url, f"名称点击不应跳转路由: {page.url}"
        expect(drawer.get_by_text(re.compile("文件清单"))).to_be_visible()
        expect(drawer.get_by_text("复制磁力").first).to_be_visible()
        expect(drawer.get_by_text("磁力链接（")).to_be_visible()
        page.screenshot(path=str(SHOTS / "bt2_search_drawer.png"))
        ok("详情抽屉：文件清单 / 磁力溯源 / 无路由跳转")

        # 抽屉关闭
        page.locator(".ant-drawer-open .ant-drawer-close").click()
        expect(page.locator(".ant-drawer-open")).to_have_count(0)
        ok("抽屉关闭按钮")

        # 分类过滤 Select（点容器而非 placeholder，避免被内部 search input 拦截）
        page.locator(
            ".ant-select:has(.ant-select-selection-placeholder:text-is('全部分类'))"
        ).click()
        page.locator(
            ".ant-select-dropdown:not(.ant-select-dropdown-hidden) "
            ".ant-select-item-option[title='游戏']"
        ).click()
        expect(rows.first).to_be_visible()
        ok("分类过滤 Select 选「游戏」")

        # 提交磁力 Modal
        page.get_by_role("button", name=re.compile("提交磁力链接")).click()
        modal = page.locator(".ant-modal:visible")
        expect(modal.get_by_text("提交磁力链接")).to_be_visible()
        expect(modal.get_by_placeholder("magnet:?xt=urn:btih:…")).to_be_visible()
        modal.get_by_role("button", name=re.compile("取")).click()
        expect(page.locator(".ant-modal:visible")).to_have_count(0)
        ok("提交磁力 Modal 打开 / 取消")
        page.screenshot(path=str(SHOTS / "bt2_search.png"), full_page=True)

        # ---- 三、归类管理 ----
        page.goto(f"{BASE}/bt/categories", wait_until="domcontentloaded")
        cards = page.locator(".ant-card").filter(has=page.locator(".ant-progress"))
        expect(cards).to_have_count(8)
        ok("8 张分类卡片")

        game_card = cards.filter(has_text="游戏")
        game_card.click()
        expect(game_card.get_by_text("当前")).to_be_visible()
        expect(rows.first).to_be_visible()
        ok(f"点击「游戏」卡片钻取：{rows.count()} 行")

        # 勾选前 2 行 → 批量移动到「软件」
        rows.nth(0).locator(".ant-checkbox-input").check()
        rows.nth(1).locator(".ant-checkbox-input").check()
        page.locator(
            ".ant-select:has(.ant-select-selection-placeholder:text-is('移动到…'))"
        ).click()
        page.locator(
            ".ant-select-dropdown:not(.ant-select-dropdown-hidden) "
            ".ant-select-item-option[title='软件']"
        ).click()
        page.get_by_role("button", name=re.compile("批量移动")).click()
        page.locator(".ant-popconfirm:visible").get_by_role("button", name=re.compile("确")).click()
        expect(page.locator(".ant-message").get_by_text(re.compile("已将 2 条"))).to_be_visible()
        ok("批量移动 2 条 → 软件")

        software_card = cards.filter(has_text="软件")
        expect(software_card).to_contain_text("2")
        software_card.click()
        expect(software_card.get_by_text("当前")).to_be_visible()
        expect(rows.first).to_be_visible()
        assert rows.count() == 2, f"软件分类应 2 行，实际 {rows.count()}"
        page.screenshot(path=str(SHOTS / "bt2_categories_software.png"), full_page=True)
        ok("钻取「软件」：2 行")

        # 行内下拉逐条改回「游戏」（恢复原状）
        for _i in range(2):
            row = page.locator(".ant-table-tbody .ant-table-row").first
            row.locator(".ant-select").click()
            page.locator(
                ".ant-select-dropdown:not(.ant-select-dropdown-hidden) "
                ".ant-select-item-option[title='游戏']"
            ).click()
            expect(page.locator(".ant-message").get_by_text(re.compile("已移动到"))).to_be_visible()
            page.wait_for_timeout(800)  # 等列表刷新该行消失
        expect(page.locator(".ant-table-tbody .ant-table-row")).to_have_count(0)
        expect(game_card).to_contain_text("75")
        ok("行内改类恢复：软件 0 / 游戏 75")
        page.locator(".ant-card").filter(has_text="游戏").first.click()
        expect(rows.first).to_be_visible()  # 等钻取表格加载完再截终态
        page.wait_for_timeout(600)  # 等 message 提示消散
        page.screenshot(path=str(SHOTS / "bt2_categories.png"), full_page=True)

        browser.close()

    if errors:
        print("\n[CONSOLE/PAGE ERRORS]")
        for e in errors:
            print(" ", e)
        return 1
    print("\n全部通过，无 console 错误。截图目录:", SHOTS)
    return 0


if __name__ == "__main__":
    sys.exit(main())
