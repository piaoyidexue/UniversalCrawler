"""掌上高考院校开设专业目录种子生成器。

数据源（static-data.gaokao.cn 静态通道，无签名直抓）：
- 院校列表: https://static-data.gaokao.cn/www/2.0/school/list_v2.json
  （{school_id: {name/f985/f211/dual_class...}}）
- 专业目录: https://static-data.gaokao.cn/www/2.0/school/{school_id}/pc_special.json?a=www.gaokao.cn
  （data.special 为按专业类分组的开设专业列表，item 含 special_name 专业名、
  limit_year 学制、level2_name 学科门类、xueke_rank_score 学科评估、nation_feature
  国家级特色、ruanke_level 软科评级；data.educational_strength 为博士点/硕士点等实力指标）

用法：
    uv run python scripts/generate_school_special_seeds.py \
        --out data/seeds_school_special.json
    uv run python scripts/generate_school_special_seeds.py \
        --limit 10 --out data/seeds_school_special_probe.json

产物为 {"seed_urls": [...], "count": N}，可直接喂给 POST /api/v1/tasks
（json_api_config: {"pagination": "none", "list_path": "data.special"}）。
"""

import argparse
import asyncio
import json
import sys
from pathlib import Path

import httpx

SCHOOL_LIST_URL = "https://static-data.gaokao.cn/www/2.0/school/list_v2.json"
SPECIAL_TEMPLATE = (
    "https://static-data.gaokao.cn/www/2.0/school/{school_id}/pc_special.json?a=www.gaokao.cn"
)
UA = {"User-Agent": "UniversalCrawler/1.2"}


async def main() -> int:
    parser = argparse.ArgumentParser(description="掌上高考院校专业目录种子生成")
    parser.add_argument("--limit", type=int, default=None, help="仅取前 N 所学校（试采用）")
    parser.add_argument(
        "--out", default=None, help="输出 JSON 文件路径（缺省仅打印到 stdout）"
    )
    args = parser.parse_args()

    async with httpx.AsyncClient() as client:
        resp = await client.get(
            SCHOOL_LIST_URL, params={"a": "www.gaokao.cn"}, headers=UA, timeout=120
        )
    resp.raise_for_status()
    payload = resp.json()
    if payload.get("code") != "0000":
        print(f"院校列表拉取失败: code={payload.get('code')}", file=sys.stderr)
        return 1
    school_map = payload["data"]
    school_ids = sorted(school_map, key=int)
    if args.limit:
        school_ids = school_ids[: args.limit]

    seeds = [SPECIAL_TEMPLATE.format(school_id=sid) for sid in school_ids]
    result = {
        "seed_urls": seeds,
        "count": len(seeds),
        "total_schools": len(school_map),
    }
    if args.out:
        out_path = Path(args.out)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"已生成 {len(seeds)} 个种子（共 {len(school_map)} 所学校）-> {out_path}")
    else:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
