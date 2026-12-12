"""DHT 观测台 Playwright 确定性验收（角色/结构定位器）。

前置：api/web 已部署（localhost:8080 反代），_accept_dht_live.py 已产生真实节点/样本。
运行：.venv\\Scripts\\python.exe scripts\\_accept_dht_ui.py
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
        page.set_default_timeout(20_000)
        page.on("pageerror", lambda e: errors.append(f"pageerror: {e}"))
        page.on(
            "console",
            lambda m: errors.append(f"console.error: {m.text}") if m.type == "error" else None,
        )

        # ---- 登录 + 菜单导航 ----
        page.goto(f"{BASE}/login", wait_until="domcontentloaded")
        page.get_by_placeholder("用户名").fill("admin")
        page.get_by_placeholder("密码").fill("change_me_admin_password")
        page.get_by_role("button", name=re.compile("登")).click()
        page.wait_for_url(lambda u: "/login" not in u)
        page.get_by_text("BT 资源网络", exact=True).click()
        page.get_by_text("DHT 观测", exact=True).click()
        page.wait_for_url(lambda u: "/bt/dht" in u)
        ok("菜单导航 → /bt/dht")

        # ---- 横幅与图表 ----
        expect(page.get_by_text("DHT 网络观测台")).to_be_visible()
        expect(page.get_by_text("BEP 51 支持率")).to_be_visible()
        expect(page.get_by_text("InfoHash 样本", exact=True)).to_be_visible()
        expect(page.get_by_text("BEP 51 支持分布")).to_be_visible()
        expect(page.get_by_text("近 24 小时观测留痕趋势")).to_be_visible()
        page.locator("canvas").first.wait_for(state="visible")
        page.wait_for_timeout(1500)  # 等 G2 入场动画结束再截图
        ok("横幅指标 / 支持分布环图 / 趋势图渲染")

        # ---- 观测配置 ----
        expect(page.get_by_text("观测配置", exact=True)).to_be_visible()
        expect(page.get_by_text("合规观测边界")).to_be_visible()
        bootstrap_input = page.get_by_placeholder(
            "router.bittorrent.com:6881,dht.transmissionbt.com:6881"
        )
        expect(bootstrap_input).to_have_value(re.compile("router.bittorrent.com"))
        page.get_by_role("button", name=re.compile("保存配置")).click()
        expect(page.locator(".ant-message").get_by_text(re.compile("观测配置已保存"))).to_be_visible()
        ok("观测配置表单回显 / 保存")

        # ---- 节点台账 ----
        node_card = page.locator(".ant-card").filter(has_text="节点台账")
        node_rows = node_card.locator(".ant-table-tbody .ant-table-row")
        expect(node_rows.first).to_be_visible()
        ok(f"节点台账：{node_rows.count()} 行")

        # 支持态过滤（点容器避免 placeholder 被内部 input 拦截）
        node_card.locator(
            ".ant-select:has(.ant-select-selection-placeholder:text-is('全部支持态'))"
        ).click()
        page.locator(
            ".ant-select-dropdown:not(.ant-select-dropdown-hidden) "
            ".ant-select-item-option[title='支持采样']"
        ).click()
        page.wait_for_timeout(800)
        ok("节点支持态过滤「支持采样」")

        # 单节点立即采样（真实出网，成功/超时退避均为合法反馈）
        node_rows.first.get_by_role("button", name=re.compile("立即采样")).click()
        expect(
            page.locator(".ant-message").get_by_text(re.compile("采样成功|未响应"))
        ).to_be_visible(timeout=45_000)
        ok("单节点立即采样反馈")

        page.screenshot(path=str(SHOTS / "dht_overview.png"), full_page=True)

        # ---- InfoHash 样本目录 ----
        hash_card = page.locator(".ant-card").filter(has_text="InfoHash 样本目录")
        hash_rows = hash_card.locator(".ant-table-tbody .ant-table-row")
        if hash_rows.count() == 0:
            print("[WARN] 暂无 BEP 51 样本（网络相关），跳过样本交互验收")
        else:
            expect(hash_rows.first).to_be_visible()
            ok(f"样本目录：{hash_rows.count()} 行")

            # 哈希点击开抽屉（不触发路由跳转）
            hash_rows.first.locator("td").nth(1).locator(".ant-typography").first.click()
            drawer = page.locator(".ant-drawer-open")
            expect(drawer).to_be_visible()
            assert "/bt/dht" in page.url, f"哈希点击不应跳转路由: {page.url}"
            expect(drawer.get_by_text("InfoHash 观测历史")).to_be_visible()
            expect(drawer.get_by_text("留痕保留 30 天")).to_be_visible()
            expect(drawer.get_by_text("复制磁力链接")).to_be_visible()
            obs_rows = drawer.locator(".ant-table-tbody .ant-table-row")
            expect(obs_rows.first).to_be_visible()
            page.wait_for_timeout(600)  # 等抽屉入场动画结束再截图
            page.screenshot(path=str(SHOTS / "dht_drawer.png"))
            ok(f"观测历史抽屉：{obs_rows.count()} 条留痕 / 无路由跳转")
            page.locator(".ant-drawer-open .ant-drawer-close").click()
            expect(page.locator(".ant-drawer-open")).to_have_count(0)
            ok("抽屉关闭")

            # 勾选 1 行批量入册（真实登记 + 元数据入队）
            hash_rows.first.locator(".ant-checkbox-input").check()
            hash_card.get_by_role("button", name=re.compile("批量入册")).click()
            page.locator(".ant-popconfirm:visible").get_by_role(
                "button", name=re.compile("确")
            ).click()
            expect(
                page.locator(".ant-message").get_by_text(re.compile("已入册|没有可入册"))
            ).to_be_visible(timeout=30_000)
            ok("批量入册闭环")

        page.wait_for_timeout(600)
        page.screenshot(path=str(SHOTS / "dht_samples.png"), full_page=True)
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
