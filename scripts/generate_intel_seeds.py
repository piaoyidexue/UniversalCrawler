"""企业情报采集种子生成器 + 数据源注册（M2）。

功能：
1. 登记默认 crawl_source（授权台账）：ggzy_data 启用（数据服务 JSON 可直采）、
   ccgp 禁用（2026-12 实测搜索接口 IP 级限流，代码就绪待恢复）；
2. 生成 ggzy 企业搜索任务载荷（关键词 -> /yjcx/index/search 种子 +
   json_api_config，详情扩散 /yjcx/index/show 注册信息）；
3. 生成 ccgp 搜索任务载荷（关键词 + 时间窗 -> bxsearch 种子，默认不启用）；
4. --expand-bids：从已采集的 ggzy 搜索页提取 uniscid，生成交易项目
   bid_list 任务载荷（详情扩散 bid_show 公告全文）。

用法（项目根目录，-m 方式保证 crawler 包可导入）：
    uv run python -m scripts.generate_intel_seeds --out data/seeds_intel.json
    uv run python -m scripts.generate_intel_seeds --create-tasks
    uv run python -m scripts.generate_intel_seeds --expand-bids --create-tasks

产物为任务载荷列表，可直接喂给 POST /api/v1/tasks；--create-tasks 直接建任务
（pending，由 CrawlDispatcher 拉起）。
"""

import argparse
import asyncio
import datetime as dt
import json
import sys
from pathlib import Path
from urllib.parse import quote

from crawler.core.config import settings
from crawler.intel.constants import (
    DEFAULT_INTEL_KEYWORDS,
    GGZY_BASE,
    GGZY_BID_CONFIG,
    GGZY_SEARCH_CONFIG,
    SOURCE_CCGP,
    SOURCE_GGZY,
)
from crawler.storage import repositories
from sqlalchemy import text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

# 首批行业关键词（共享常量，见 crawler/intel/constants.py）
DEFAULT_KEYWORDS = DEFAULT_INTEL_KEYWORDS

# 数据源注册台账（enabled 重跑不覆盖，保留运维开关状态）
_SOURCE_REGISTRY = (
    {
        "source_code": SOURCE_GGZY,
        "source_name": "全国公共资源交易平台数据服务",
        "category": "public_resource_trading",
        "base_url": GGZY_BASE,
        "adapter_type": "ggzy",
        "config": {"endpoints": ["search", "show", "bid_list", "bid_show", "searchDateTypeCount"]},
        "license_reference": "公共资源交易公开信息（依法公开披露，仅采企业主体与项目字段）",
        "terms_url": GGZY_BASE + "/",
        "rate_limit_hint": "建议 <=1 req/s；search total 截断 1 万，翻页受 max_pages 约束",
        "enabled": True,
    },
    {
        "source_code": SOURCE_CCGP,
        "source_name": "中国政府采购网",
        "category": "government_procurement",
        "base_url": "http://www.ccgp.gov.cn",
        "adapter_type": "ccgp",
        "config": {"search_host": "search.ccgp.gov.cn", "searchtype": 1},
        "license_reference": "政府采购公告依法公开（仅采公告主体/金额/时间字段）",
        "terms_url": "http://www.ccgp.gov.cn/",
        "rate_limit_hint": "搜索接口 IP 级限流（2026-12 实测），恢复后启用；公告详情低频",
        "enabled": False,
    },
)


async def register_sources(session) -> None:
    """幂等登记默认数据源（ON CONFLICT 更新台账，enabled 保留现值）。"""
    for src in _SOURCE_REGISTRY:
        await session.execute(
            text(
                """
                INSERT INTO crawl_source (
                    source_code, source_name, category, base_url, adapter_type,
                    config, license_reference, terms_url, rate_limit_hint, enabled
                ) VALUES (
                    :source_code, :source_name, :category, :base_url, :adapter_type,
                    CAST(:config AS jsonb), :license_reference, :terms_url,
                    :rate_limit_hint, :enabled
                )
                ON CONFLICT (source_code) DO UPDATE SET
                    source_name = EXCLUDED.source_name,
                    category = EXCLUDED.category,
                    base_url = EXCLUDED.base_url,
                    adapter_type = EXCLUDED.adapter_type,
                    config = EXCLUDED.config,
                    license_reference = EXCLUDED.license_reference,
                    terms_url = EXCLUDED.terms_url,
                    rate_limit_hint = EXCLUDED.rate_limit_hint,
                    updated_at = NOW()
                """
            ),
            {**src, "config": json.dumps(src["config"], ensure_ascii=False)},
        )
    await session.commit()


def build_ggzy_search_payloads(keywords: list[str], max_pages: int) -> list[dict]:
    """每个关键词一个 ggzy 企业搜索任务（列表翻页 + 注册详情扩散）。"""
    payloads = []
    for kw in keywords:
        seed = f"{GGZY_BASE}/yjcx/index/search?keyword={quote(kw)}&pageNo=1&pageSize=20"
        payloads.append(
            {
                "task_name": f"ggzy 企业搜索-{kw}",
                "seed_urls": [seed],
                "max_depth": 1,
                "max_pages": max_pages,
                "render_mode": "http",
                "json_api_config": GGZY_SEARCH_CONFIG,
            }
        )
    return payloads


def build_ccgp_payloads(keywords: list[str], days: int, max_pages: int) -> list[dict]:
    """ccgp 搜索任务载荷（时间窗 yyyy:mm:dd；来源默认禁用，仅供恢复后使用）。"""
    end = dt.date.today()
    start = end - dt.timedelta(days=days)
    payloads = []
    for kw in keywords:
        seed = (
            "http://search.ccgp.gov.cn/bxsearch?searchtype=1&page_index=1"
            f"&kw={quote(kw)}&start_time={start.strftime('%Y:%m:%d')}"
            f"&end_time={end.strftime('%Y:%m:%d')}"
        )
        payloads.append(
            {
                "task_name": f"ccgp 公告搜索-{kw}",
                "seed_urls": [seed],
                "max_depth": 1,
                "max_pages": max_pages,
                "render_mode": "http",
            }
        )
    return payloads


async def collect_uniscids(session, limit: int) -> list[str]:
    """从已采集的 ggzy 搜索页内容提取去重 uniscid（最近优先）。"""
    rows = (
        await session.execute(
            text(
                """
                SELECT c.content
                FROM crawl_page_content c
                JOIN crawl_page p ON p.id = c.page_id
                WHERE c.page_type = 'ggzy_json'
                  AND p.final_url LIKE '%/yjcx/index/search%'
                ORDER BY c.id DESC
                LIMIT :limit
                """
            ),
            {"limit": limit},
        )
    ).fetchall()
    uniscids: list[str] = []
    seen: set[str] = set()
    for row in rows:
        try:
            records = json.loads(row.content)
        except (ValueError, TypeError):
            continue
        if not isinstance(records, list):
            continue
        for record in records:
            code = record.get("uniscid") if isinstance(record, dict) else None
            if code and code not in seen:
                seen.add(code)
                uniscids.append(code)
    return uniscids


def build_bid_payloads(uniscids: list[str], batch_size: int, max_pages: int) -> list[dict]:
    """按批生成 bid_list 任务（每批 batch_size 家企业，详情扩散公告全文）。"""
    payloads = []
    for i in range(0, len(uniscids), batch_size):
        batch = uniscids[i : i + batch_size]
        seeds = [
            f"{GGZY_BASE}/yjcx/index/bid_list?uniscid={code}&tos=&pageNo=1&pageSize=20"
            for code in batch
        ]
        payloads.append(
            {
                "task_name": f"ggzy 交易项目-批次{i // batch_size + 1}",
                "seed_urls": seeds,
                "max_depth": 1,
                "max_pages": max_pages,
                "render_mode": "http",
                "json_api_config": GGZY_BID_CONFIG,
            }
        )
    return payloads


async def main() -> int:
    parser = argparse.ArgumentParser(description="企业情报采集种子生成 + 数据源注册")
    parser.add_argument("--keywords", default=None, help="关键词（逗号分隔，缺省首批行业词典）")
    parser.add_argument("--days", type=int, default=30, help="ccgp 搜索时间窗天数")
    parser.add_argument("--max-pages", type=int, default=40, help="单任务页数上限")
    parser.add_argument(
        "--with-ccgp", action="store_true", help="同时生成 ccgp 载荷（来源默认禁用）"
    )
    parser.add_argument("--expand-bids", action="store_true", help="从已采搜索页扩展 bid_list 任务")
    parser.add_argument(
        "--bids-only", action="store_true", help="仅生成 bid_list 任务（跳过搜索载荷）"
    )
    parser.add_argument("--bid-batch-size", type=int, default=20, help="bid_list 每批企业数")
    parser.add_argument("--bid-page-limit", type=int, default=200, help="扫描搜索页内容条数上限")
    parser.add_argument("--create-tasks", action="store_true", help="直接建任务（缺省仅输出载荷）")
    parser.add_argument(
        "--out", default=None, help="载荷输出 JSON 路径（缺省 data/seeds_intel.json）"
    )
    args = parser.parse_args()

    keywords = (
        [k.strip() for k in args.keywords.split(",") if k.strip()]
        if args.keywords
        else list(DEFAULT_KEYWORDS)
    )
    payloads = [] if args.bids_only else build_ggzy_search_payloads(keywords, args.max_pages)
    if args.with_ccgp and not args.bids_only:
        payloads.extend(build_ccgp_payloads(keywords, args.days, args.max_pages))

    # NullPool 独立引擎：脚本运行在 asyncio.run 临时事件循环（同 cli 约定）
    engine = create_async_engine(str(settings.pg_dsn), poolclass=NullPool)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    try:
        async with factory() as session:
            await register_sources(session)
            print(f"crawl_source 已登记: {SOURCE_GGZY}(启用) / {SOURCE_CCGP}(禁用)")
            if args.expand_bids:
                uniscids = await collect_uniscids(session, args.bid_page_limit)
                if not uniscids:
                    print("未找到已采集的 ggzy 搜索页，跳过 bid_list 扩展", file=sys.stderr)
                else:
                    payloads.extend(
                        build_bid_payloads(uniscids, args.bid_batch_size, args.max_pages)
                    )
                    print(f"bid_list 扩展: {len(uniscids)} 家企业")
            if args.create_tasks:
                for payload in payloads:
                    task_id = await repositories.TaskRepository.create_task(
                        session,
                        task_name=payload["task_name"],
                        seed_urls=payload["seed_urls"],
                        allowed_domains=["data.ggzy.gov.cn"]
                        if "ggzy" in payload["task_name"]
                        else ["search.ccgp.gov.cn"],
                        max_depth=payload["max_depth"],
                        max_pages=payload["max_pages"],
                        render_mode=payload["render_mode"],
                        json_api_config=payload.get("json_api_config"),
                    )
                    print(f"task {task_id} created: {payload['task_name']}")
    finally:
        await engine.dispose()

    if not args.create_tasks:
        out_path = Path(args.out or "data/seeds_intel.json")
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json.dumps(payloads, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"已生成 {len(payloads)} 个任务载荷 -> {out_path}")
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
