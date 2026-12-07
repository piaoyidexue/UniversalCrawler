"""掌上高考一分一段表种子生成器。

数据源（均为 static-data.gaokao.cn 静态通道，无签名直抓）：
- 枚举字典: https://static-data.gaokao.cn/www/2.0/section2021/dicScoreSection.json
  （{province}.{year}.{type_key|level}，type 为科类，level 为层次）
- 数据接口: https://static-data.gaokao.cn/www/2.0/section2021/{year}/{province_id}/{type_id}/{level_id}/lists.json?a=www.gaokao.cn
  （单页 300~380 条分数段：score/num/total/rank_range/batch_name/controlscore/appositive_fraction）

用法：
    uv run python scripts/generate_section_seeds.py --province 13 --out data/seeds_section_13.json
    uv run python scripts/generate_section_seeds.py --out data/seeds_section_all.json

产物为 {"seed_urls": [...], "count": N}，可直接喂给 POST /api/v1/tasks
（json_api_config: {"pagination": "none", "list_path": "data.list"}）。
"""

import argparse
import asyncio
import json
import sys
from pathlib import Path

import httpx

DICT_URL = "https://static-data.gaokao.cn/www/2.0/section2021/dicScoreSection.json"
# 数据接口模板（静态通道统一带 a=www.gaokao.cn 参数）
LISTS_TEMPLATE = (
    "https://static-data.gaokao.cn/www/2.0/section2021/{year}/{province}/{type_id}/{level_id}/lists.json"
    "?a=www.gaokao.cn"
)
UA = {"User-Agent": "UniversalCrawler/1.2"}


def build_seeds(province_data: dict, province_filter: str | None = None) -> list[str]:
    """按枚举字典展开 (province, year, type, level) 组合，生成数据接口种子 URL。"""
    seeds: list[str] = []
    for province, years in province_data.items():
        if province_filter and province != province_filter:
            continue
        if not isinstance(years, dict):
            continue
        for year, node in years.items():
            if not isinstance(node, dict):
                continue
            level_node = node.get("level")
            if not isinstance(level_node, dict):
                continue
            # level 多键（不含 kemu 选科组合字典），type 键为 "0"/"1" 等科类
            level_ids = [
                str(info["id"])
                for key, info in level_node.items()
                if key != "kemu" and isinstance(info, dict) and "id" in info
            ]
            for type_key, type_info in node.items():
                if type_key == "level" or not isinstance(type_info, dict):
                    continue
                type_id = type_info.get("id")
                if type_id is None:
                    continue
                for level_id in level_ids:
                    seeds.append(
                        LISTS_TEMPLATE.format(
                            year=year, province=province, type_id=type_id, level_id=level_id
                        )
                    )
    return seeds


async def main() -> int:
    parser = argparse.ArgumentParser(description="掌上高考一分一段表种子生成")
    parser.add_argument("--province", default=None, help="省份 ID（缺省全量 623 个组合）")
    parser.add_argument(
        "--out", default=None, help="输出 JSON 文件路径（缺省仅打印到 stdout）"
    )
    args = parser.parse_args()

    async with httpx.AsyncClient() as client:
        resp = await client.get(DICT_URL, params={"a": "www.gaokao.cn"}, headers=UA, timeout=60)
    resp.raise_for_status()
    payload = resp.json()
    if payload.get("code") != "0000":
        print(f"枚举字典拉取失败: code={payload.get('code')}", file=sys.stderr)
        return 1
    province_data = payload["data"]["data"]

    seeds = build_seeds(province_data, args.province)
    if not seeds:
        print(f"省份 {args.province} 无组合（可用省份: {sorted(province_data)}）", file=sys.stderr)
        return 1

    result = {"seed_urls": seeds, "count": len(seeds)}
    if args.out:
        out_path = Path(args.out)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"已生成 {len(seeds)} 个种子 -> {out_path}")
    else:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
