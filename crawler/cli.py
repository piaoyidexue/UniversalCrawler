"""CLI 任务入口：创建任务记录、校验种子 SSRF、动态拼装参数拉起 CrawlerProcess。

用法示例：
    uv run python -m crawler.cli crawl \
        --name 技术文章采集 \
        --seeds https://example.com \
        --max-depth 3 --max-pages 100 --render-mode auto

支持 Ctrl+C 中断后使用同一 JOBDIR（data/jobs/task_{id}）断点续爬。
"""

import argparse
import asyncio
import json
import sys
from pathlib import Path
from urllib.parse import urlsplit

from scrapy.crawler import CrawlerProcess
from scrapy.utils.project import get_project_settings
from sqlalchemy import text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from crawler.core.config import settings
from crawler.core.ssrf_guard import is_safe_url_sync
from crawler.core.url_normalizer import normalize_url
from crawler.spiders.ccgp_spider import CcgpSpider
from crawler.spiders.eol_api_spider import EolApiSpider
from crawler.spiders.general_spider import GeneralSpider
from crawler.spiders.ggzy_spider import GgzySpider
from crawler.spiders.gk_news_spider import GkNewsSpider
from crawler.spiders.json_api_spider import JsonApiSpider
from crawler.storage import repositories

RENDER_MODES = {"http", "browser", "auto"}

# JSON API 采集域名（EOL 中国教育在线）：种子全为该域名时使用 EolApiSpider 自动分页
EOL_API_DOMAINS = {"api.eol.cn"}
# 掌上高考静态数据域名（招生快讯 JSON）：种子全为该域名时使用 GkNewsSpider
GK_STATIC_DOMAINS = {"static-data.gaokao.cn"}
# 中国政府采购网（搜索列表 + 公告详情）：种子全为该域名时使用 CcgpSpider
CCGP_DOMAINS = {"search.ccgp.gov.cn", "www.ccgp.gov.cn"}
# ggzy 数据服务（result 信封 JSON）：声明 json_api_config 且种子全为该域名时使用 GgzySpider
GGZY_DATA_DOMAINS = {"data.ggzy.gov.cn"}


def _select_spider_class(seed_urls: list[str], json_api_config: dict | None = None):
    """按种子域名与任务配置选择 Spider：

    - 任务声明了 json_api_config（通用 JSON API 模式）：
      种子全为 data.ggzy.gov.cn -> GgzySpider（result 信封），否则 JsonApiSpider；
    - 全为 search/www.ccgp.gov.cn（政府采购公告）-> CcgpSpider（搜索翻页 + 详情扩散）；
    - 全为 api.eol.cn（EOL JSON 接口）-> EolApiSpider（自动翻页）；
    - 全为 static-data.gaokao.cn（掌上高考快讯 JSON）-> GkNewsSpider（列表扩散详情）；
    - 否则 -> GeneralSpider（HTML 页面，官网富集经 parse_hint=company_site 分派）。

    混合种子（JSON 接口 + HTML 页面）建议拆分为两个任务，保证采集语义清晰。
    """
    hosts = {urlsplit(u).hostname or "" for u in seed_urls}
    if json_api_config:
        if hosts and hosts <= GGZY_DATA_DOMAINS:
            return GgzySpider
        return JsonApiSpider
    if hosts and hosts <= CCGP_DOMAINS:
        return CcgpSpider
    if hosts and hosts <= EOL_API_DOMAINS:
        return EolApiSpider
    if hosts and hosts <= GK_STATIC_DOMAINS:
        return GkNewsSpider
    return GeneralSpider


# JOBDIR/日志目录错定项目根：无论进程 CWD 在哪，断点续爬与日志流路径一致
PROJECT_ROOT = Path(__file__).resolve().parents[1]


def _extract_allowed_domains(seed_urls: list[str]) -> list[str]:
    domains = []
    for url in seed_urls:
        host = urlsplit(url).hostname
        if host and host.lower() not in domains:
            domains.append(host.lower())
    return domains


def _validate_seeds(seed_urls: list[str]) -> None:
    """种子 URL 合法性 + SSRF 安全校验（协议白名单 + 私网 IP 拦截）。"""
    for url in seed_urls:
        scheme = urlsplit(url).scheme.lower()
        if scheme not in ("http", "https"):
            raise SystemExit(f"seed url must be http/https: {url}")
        if not is_safe_url_sync(url):
            raise SystemExit(f"seed url blocked by SSRF guard: {url}")


async def _create_task(
    args, seed_urls: list[str], allowed_domains: list[str], json_api_config: dict | None
) -> int:
    # 必须使用 NullPool 独立引擎：建任务运行在 asyncio.run 的临时事件循环中，
    # 若使用全局池化 engine，循环结束后残留连接会绑定到已关闭的 loop，
    # 污染后续 CrawlerProcess 的 Reactor 事件循环（Event loop is closed）。
    engine = create_async_engine(str(settings.pg_dsn), poolclass=NullPool)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    try:
        async with factory() as session:
            return await repositories.TaskRepository.create_task(
                session,
                task_name=args.name,
                seed_urls=seed_urls,
                allowed_domains=allowed_domains,
                scope=args.scope,
                max_depth=args.max_depth,
                max_pages=args.max_pages,
                render_mode=args.render_mode,
                json_api_config=json_api_config,
                parse_hint=getattr(args, "parse_hint", None),
            )
    finally:
        await engine.dispose()


def _parse_json_api_config(raw: str | None) -> dict | None:
    """解析 --json-api-config JSON 字符串（校验为 dict，字段合法性由 Spider 兜底）。"""
    if not raw:
        return None
    try:
        cfg = json.loads(raw)
    except ValueError as exc:
        raise SystemExit(f"--json-api-config 非法 JSON: {exc}") from exc
    if not isinstance(cfg, dict):
        raise SystemExit("--json-api-config 必须是 JSON 对象")
    return cfg


def cmd_crawl(args) -> None:
    seed_urls = [normalize_url(u) for u in args.seeds.split(",")]
    allowed_domains = _extract_allowed_domains(seed_urls)
    _validate_seeds(seed_urls)
    json_api_config = _parse_json_api_config(args.json_api_config)

    # 建任务记录（需在 Reactor 启动前完成异步 DB 操作）
    task_id = asyncio.run(_create_task(args, seed_urls, allowed_domains, json_api_config))
    jobdir = str(PROJECT_ROOT / "data" / "jobs" / f"task_{task_id}")
    print(f"task {task_id} created, jobdir={jobdir}")

    # 必须在项目 settings 基础上覆盖：直接传 dict 会丢失 middleware/pipelines 配置
    scrapy_settings = get_project_settings()
    scrapy_settings.set("CLOSESPIDER_PAGECOUNT", args.max_pages, priority="cmdline")
    scrapy_settings.set("JOBDIR", jobdir, priority="cmdline")
    scrapy_settings.set("LOG_LEVEL", args.log_level.upper(), priority="cmdline")

    process = CrawlerProcess(settings=scrapy_settings)
    # 直接传 Spider 类：传全路径字符串会被 spider_loader 当作 spider 名查找而报 KeyError
    spider_cls = _select_spider_class(seed_urls, json_api_config)
    process.crawl(
        spider_cls,
        task_id=task_id,
        seed_urls=seed_urls,
        allowed_domains=allowed_domains,
        max_depth=args.max_depth,
        render_mode=args.render_mode,
        json_api_config=json_api_config,
        parse_hint=args.parse_hint,
    )
    process.start()  # 阻塞直至爬取结束（支持 Ctrl+C 优雅退出）


async def _prepare_task_for_run(task_id: int) -> dict:
    """读取任务配置并一次性消费 retry_urls 清单（NullPool 独立引擎）。

    返回任务行 dict，并在 config 中注入 `retry_urls`（读后即从 DB 删除，
    避免每次续爬重复重试已处理清单）。
    """
    engine = create_async_engine(str(settings.pg_dsn), poolclass=NullPool)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    try:
        async with factory() as session:
            row = await repositories.TaskRepository.get_task(session, task_id)
            if row is None:
                raise SystemExit(f"task {task_id} not found")
            data = dict(row._mapping)
            config = data.get("config") or {}
            retry_urls = config.pop("retry_urls", None) or []
            data["retry_urls"] = retry_urls
            if retry_urls:
                await session.execute(
                    text("UPDATE crawl_task SET config = CAST(:config AS jsonb) WHERE id = :tid"),
                    {"config": json.dumps(config, ensure_ascii=False), "tid": task_id},
                )
                await session.commit()
            return data
    finally:
        await engine.dispose()


def cmd_run(args) -> None:
    """按 task_id 读取任务配置并启动采集（供 CrawlDispatcher 子进程拉起）。

    与 cmd_crawl 的区别：不新建任务，而是复用已存在的任务记录与 JOBDIR
    （paused -> pending 恢复后断点续爬）。
    """
    task = asyncio.run(_prepare_task_for_run(args.task_id))
    config = task.get("config") or {}
    seed_urls = config.get("seed_urls") or []
    allowed_domains = config.get("allowed_domains") or _extract_allowed_domains(seed_urls)
    retry_urls = task.get("retry_urls") or []
    _validate_seeds(seed_urls)
    if not seed_urls and not retry_urls:
        raise SystemExit(f"task {args.task_id} has no seed_urls in config")

    jobdir = str(PROJECT_ROOT / "data" / "jobs" / f"task_{args.task_id}")
    print(f"task {args.task_id} starting, jobdir={jobdir}")

    # 必须在项目 settings 基础上覆盖：直接传 dict 会丢失 middleware/pipelines 配置
    scrapy_settings = get_project_settings()
    scrapy_settings.set("CLOSESPIDER_PAGECOUNT", task["max_pages"], priority="cmdline")
    scrapy_settings.set("JOBDIR", jobdir, priority="cmdline")
    scrapy_settings.set("LOG_LEVEL", args.log_level.upper(), priority="cmdline")

    process = CrawlerProcess(settings=scrapy_settings)
    # 直接传 Spider 类：传全路径字符串会被 spider_loader 当作 spider 名查找而报 KeyError
    json_api_config = config.get("json_api_config")
    spider_cls = _select_spider_class(seed_urls, json_api_config)
    process.crawl(
        spider_cls,
        task_id=args.task_id,
        seed_urls=seed_urls,
        allowed_domains=allowed_domains,
        max_depth=task["max_depth"],
        render_mode=task["render_mode"],
        retry_urls=retry_urls,
        json_api_config=json_api_config,
        parse_hint=config.get("parse_hint") or "auto",
    )
    process.start()  # 阻塞直至爬取结束（SIGTERM 触发 Scrapy 优雅关闭并保存 JOBDIR）


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="universal crawler", description="UniversalCrawler 采集任务入口"
    )
    sub = parser.add_subparsers(dest="command", required=True)

    crawl = sub.add_parser("crawl", help="创建并启动一个采集任务")
    crawl.add_argument("--name", required=True, help="任务名称")
    crawl.add_argument("--seeds", required=True, help="种子 URL（逗号分隔）")
    crawl.add_argument("--scope", default="domain", choices=["domain", "host"], help="域名授权范围")
    crawl.add_argument("--max-depth", type=int, default=3, help="最大抓取深度")
    crawl.add_argument(
        "--max-pages", type=int, default=1000, help="最大页数（CLOSESPIDER_PAGECOUNT）"
    )
    crawl.add_argument(
        "--render-mode", default="auto", choices=sorted(RENDER_MODES), help="渲染模式"
    )
    crawl.add_argument(
        "--json-api-config",
        default=None,
        help=(
            "通用 JSON API 采集配置（JSON 字符串，声明后走 JsonApiSpider），"
            '如 \'{"pagination":"none","list_path":"data.list"}\''
        ),
    )
    crawl.add_argument(
        "--parse-hint",
        default=None,
        help="解析提示（如 company_site）：写入任务配置，离线解析直通分派专用解析器",
    )
    crawl.add_argument("--log-level", default="INFO", help="日志级别")
    crawl.set_defaults(func=cmd_crawl)
    run = sub.add_parser("run", help="按 task_id 读取任务配置并启动采集（dispatcher 拉起）")
    run.add_argument("--task-id", type=int, required=True, help="任务 ID")
    run.add_argument("--log-level", default="INFO", help="日志级别")
    run.set_defaults(func=cmd_run)
    return parser


def main(argv: list[str] | None = None) -> None:
    args = build_parser().parse_args(argv)
    args.func(args)


if __name__ == "__main__":
    main(sys.argv[1:])
