"""E2E 辅助脚本：在独立子进程内运行 spider 采集。

两个 e2e 测试文件各自 start/stop CrawlerProcess 会触发 ReactorNotRestartable
（Twisted reactor 停止后不可重启），而在进程内重建 reactor 又会与
scrapy-playwright 的事件循环绑定冲突导致挂起。子进程天然隔离 reactor 生命周期。

用法：python _spider_runner.py <task_id> <seed_url> <jobdir> <max_pages>
"""

import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from crawler.core.config import settings  # noqa: E402
from crawler.spiders.eol_api_spider import EolApiSpider  # noqa: E402
from scrapy.crawler import CrawlerProcess  # noqa: E402
from scrapy.utils.project import get_project_settings  # noqa: E402


def main() -> None:
    task_id = int(sys.argv[1])
    seed_url = sys.argv[2]
    jobdir = sys.argv[3]
    max_pages = int(sys.argv[4])

    # 靶场位于 127.0.0.1：SSRF 守卫显式豁免（与主测试进程的设置等价）
    settings.ssrf_allowed_hosts = "127.0.0.1"

    # 必须在项目 settings 基础上覆盖：直接传 dict 会丢失 middleware/pipelines
    scrapy_settings = get_project_settings()
    scrapy_settings.set("CLOSESPIDER_PAGECOUNT", max_pages, priority="cmdline")
    scrapy_settings.set("JOBDIR", jobdir, priority="cmdline")
    scrapy_settings.set("LOG_LEVEL", "WARNING", priority="cmdline")

    process = CrawlerProcess(settings=scrapy_settings)
    process.crawl(
        EolApiSpider,
        task_id=task_id,
        seed_urls=[seed_url],
        allowed_domains=["127.0.0.1"],
        max_depth=1,
        render_mode="http",
    )
    process.start()  # 阻塞直至爬取结束


if __name__ == "__main__":
    main()
