"""专业组纯度分析：组内专业王牌/冷门占比（防雷）。

- 王牌专业 = gaokao_college_special 同校同行中国家级特色/国家一流本科/学科评估 A；
- 冷门专业 = 命中冷门关键词库（COLD_SPECIAL_KEYWORDS）；
- 纯度 = (王牌数 - 冷门数) / 组内专业数；冷门占比 > 30% → risk=true。
"""

import re

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection

from crawler.advisor.constants import COLD_SPECIAL_KEYWORDS

_COLD_RISK_RATIO = 0.3

_BRACKET_RE = re.compile(r"[（(][^）)]*[）)]")


def _core_name(spname: str) -> str:
    """专业主干名：去掉括号内招生属性（如"临床医学（5+3一体化）"→"临床医学"）。"""
    return _BRACKET_RE.sub("", spname or "").strip()


def _is_elite(row) -> bool:
    """college_special 行是否王牌：国家级特色 / 国家一流 / 学科评估 A。"""
    if row["nation_feature"] == "1" or row["nation_first_class"] == "1":
        return True
    score = row["xueke_rank_score"] or ""
    return score.startswith("A")


def _cold_hits(spname: str) -> list[str]:
    return [kw for kw in COLD_SPECIAL_KEYWORDS if kw in (spname or "")]


async def group_purity(
    conn: AsyncConnection,
    school_id: int,
    province_name: str,
    year: int | None = None,
) -> dict:
    """分析该校在该省招生专业组的纯度。

    year 未指定时取该校该省最新年份的组数据。
    """
    if year is None:
        year = (
            await conn.execute(
                text(
                    "SELECT MAX(year) FROM gaokao_score_special "
                    "WHERE school_id = :s AND local_province_name = :p"
                ),
                {"s": school_id, "p": province_name},
            )
        ).scalar_one_or_none()
    result: dict = {
        "school_id": school_id,
        "province_name": province_name,
        "year": year,
        "groups": [],
    }
    if year is None:
        result["notes"] = ["该校该省暂无专业组数据"]
        return result

    school_name = (
        await conn.execute(
            text("SELECT name FROM gaokao_college WHERE school_id = :s"),
            {"s": school_id},
        )
    ).scalar_one_or_none()
    result["school_name"] = school_name

    group_rows = (
        await conn.execute(
            text(
                "SELECT special_group, spname FROM gaokao_score_special "
                "WHERE school_id = :s AND local_province_name = :p AND year = :y "
                "AND special_group IS NOT NULL AND special_group != '' "
                "AND spname IS NOT NULL AND spname != ''"
            ),
            {"s": school_id, "p": province_name, "y": year},
        )
    ).fetchall()
    if not group_rows:
        result["notes"] = ["该校该省无专业组数据（可能按院校或专业招生）"]
        return result

    # 王牌判定数据源：college_special 同校最新年专业行，按主干名建映射
    cs_year = (
        await conn.execute(
            text("SELECT MAX(year) FROM gaokao_college_special WHERE school_id = :s"),
            {"s": school_id},
        )
    ).scalar_one_or_none()
    elite_names: set[str] = set()
    if cs_year is not None:
        cs_rows = (
            await conn.execute(
                text(
                    "SELECT special_name, nation_feature, nation_first_class, xueke_rank_score "
                    "FROM gaokao_college_special WHERE school_id = :s AND year = :y"
                ),
                {"s": school_id, "y": cs_year},
            )
        ).mappings()
        elite_names = {
            _core_name(row["special_name"])
            for row in cs_rows
            if _core_name(row["special_name"]) and _is_elite(row)
        }

    # 按组聚合
    groups: dict[str, dict] = {}
    for special_group, spname in group_rows:
        entry = groups.setdefault(
            special_group,
            {"names": set(), "elite": 0, "cold": set()},
        )
        entry["names"].add(spname)
        if _core_name(spname) in elite_names:
            entry["elite"] += 1
        entry["cold"].update(_cold_hits(spname))

    for special_group, entry in groups.items():
        special_count = len(entry["names"])
        cold_count = len(entry["cold"])
        purity = round((entry["elite"] - cold_count) / special_count, 2)
        cold_ratio = cold_count / special_count
        risk = cold_ratio > _COLD_RISK_RATIO
        message = None
        if risk:
            sample = "、".join(sorted(entry["cold"])[:3])
            message = (
                f"该组冷门专业占比 {round(cold_ratio * 100)}%，不服从调剂有退档风险；"
                f"服从调剂可能调入 {sample} 等专业"
            )
        result["groups"].append(
            {
                "special_group": special_group,
                "special_count": special_count,
                "elite_count": entry["elite"],
                "cold_count": cold_count,
                "purity": purity,
                "risk": risk,
                "cold_names": sorted(entry["cold"]),
                "message": message,
            }
        )
    result["groups"].sort(key=lambda g: g["purity"])
    return result
