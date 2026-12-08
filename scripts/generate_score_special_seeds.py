"""EOL 专业分数线（score/special）分片采集种子生成器。

背景：api.eol.cn 的 score/special 接口不带过滤参数时按 min 降序返回
2026 年最新数据，且单接口硬上限 200 页（4000 行）——旧任务 618 只采到
顶级院校高分区间子集，低分段（如 600 分）反查无数据。

接口支持 local_province_id / local_type_id / year 过滤（已探测验证）：
- 科类编码：1=理科 2=文科（老高考省）、3=综合（3+3 省）、
  2073=物理类 2074=历史类（新高考省）；艺术(4)/体育(5)非普通文化类，跳过。
- 每片（省×年×科类）最多 200 页，EolApiSpider 以空数据页终止翻页。

种子推导自 gaokao_score_section 的每省科类分布（与一分一段口径一致），
年份取 2021-2026 与该省该科类年份范围的交集（2020 及更早接口无数据）。

用法：
    uv run python scripts/generate_score_special_seeds.py \
        --out data/seeds_score_special.json

产物为 {"seed_urls": [...], "count": N}，可直接喂给 POST /api/v1/tasks
（spider 按域名分派 eol_api，自动翻页到空页终止）。
"""

import argparse
import asyncio
import json
import sys
from pathlib import Path

from crawler.core.config import settings
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

# 普通高考科类编码（排除艺术/体育/噪声编码）
NORMAL_TYPES = {1, 2, 3, 2073, 2074}
YEARS = range(2021, 2027)  # 2021-2026（2020 及更早接口返回空）

SEED_TEMPLATE = (
    "https://api.eol.cn/gkcx/api/?size=20&uri=apidata%2Fapi%2Fgk%2Fscore%2Fspecial"
    "&page=1&local_province_id={province_id}&local_type_id={type_id}&year={year}"
)


async def main() -> int:
    parser = argparse.ArgumentParser(description="EOL 专业分数线分片种子生成")
    parser.add_argument("--out", default=None, help="输出 JSON 文件路径（缺省仅打印到 stdout）")
    parser.add_argument(
        "--min-year", type=int, default=2021, help="起始年份（缺省 2021，接口更早无数据）"
    )
    args = parser.parse_args()

    years = range(args.min_year, 2027)
    engine = create_async_engine(str(settings.pg_dsn))
    async with engine.connect() as conn:
        rows = (
            await conn.execute(
                text(
                    "SELECT s.province_id, s.type_id, MIN(s.year) AS min_year, "
                    "MAX(s.year) AS max_year "
                    "FROM gaokao_score_section s "
                    "WHERE s.total IS NOT NULL AND s.total <= 5000000 "
                    "AND s.type_id IN (1, 2, 3, 2073, 2074) "
                    "GROUP BY s.province_id, s.type_id "
                    "ORDER BY s.province_id, s.type_id"
                )
            )
        ).fetchall()
    await engine.dispose()

    seeds: list[str] = []
    for r in rows:
        for year in years:
            if r.min_year <= year <= r.max_year:
                seeds.append(
                    SEED_TEMPLATE.format(province_id=r.province_id, type_id=r.type_id, year=year)
                )

    result = {
        "seed_urls": seeds,
        "count": len(seeds),
        "years": [years.start, years.stop - 1],
        "normal_types": sorted(NORMAL_TYPES),
    }
    if args.out:
        out_path = Path(args.out)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"已生成 {len(seeds)} 个分片种子 -> {out_path}")
    else:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
