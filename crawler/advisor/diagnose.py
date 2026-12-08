"""位次诊断：一分一段定位位次、百分位、等位分与标杆院校。

数据口径（透明保守）：
- 位次 = 命中分数段的累计 total（段内任一名次均按段末累计，保守口径）；
- total 超过 500 万视为脏数据（实测 type_id=1 存在 total=1337222016），查询时排除；
- 百分位 = 位次 / 该批次累计总人数（max total）；等位分 = appositive_fraction[0]。
"""

import re

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection

from crawler.advisor.constants import TYPE_ID_NAMES, TYPE_TO_LOCAL_TYPE

_MAX_TOTAL = 5_000_000  # 累计人数脏数据防御上限

_SCORE_SEGMENT_RE = re.compile(r"^(\d+)(?:-(\d+))?$")

# 标杆院校档位：985 / 211（非 985）/ 其他
_BENCHMARK_LABELS: tuple[tuple[str, str], ...] = (
    ("985", "f985"),
    ("211", "f211"),
    ("其他", "other"),
)


def parse_score_segment(score_str: str) -> tuple[int, int] | None:
    """分数段形态解析："700" -> (700, 700)；"701-750" -> (701, 750)；非法返 None。"""
    m = _SCORE_SEGMENT_RE.match((score_str or "").strip())
    if not m:
        return None
    lo = int(m.group(1))
    hi = int(m.group(2)) if m.group(2) else lo
    return (lo, hi) if lo <= hi else None


async def _province_name(conn: AsyncConnection, province_id: int) -> str | None:
    row = (
        await conn.execute(
            text("SELECT province_name FROM gaokao_province_mode WHERE province_id = :p"),
            {"p": province_id},
        )
    ).fetchone()
    return row[0] if row else None


async def _latest_year(
    conn: AsyncConnection, province_id: int, type_id: int, level_id: int
) -> int | None:
    row = (
        await conn.execute(
            text(
                "SELECT MAX(year) FROM gaokao_score_section "
                "WHERE province_id = :p AND type_id = :t AND level_id = :l"
            ),
            {"p": province_id, "t": type_id, "l": level_id},
        )
    ).fetchone()
    return row[0] if row else None


async def _pick_batch(
    conn: AsyncConnection, province_id: int, type_id: int, level_id: int, year: int
) -> str | None:
    """未指定批次时优先本科批（P0 聚焦本科志愿），否则取累计人数最大的批次。

    新高考省本科批次命名不含“本科”（如山东“普通类一段”），同时要避开
    专科段（普通类二段）——用“本科/一段”优先、其余按人数兜底。
    """
    row = (
        await conn.execute(
            text(
                "SELECT batch_name FROM gaokao_score_section "
                "WHERE province_id = :p AND year = :y AND type_id = :t AND level_id = :l "
                "AND total IS NOT NULL AND total <= :max_total "
                "GROUP BY batch_name "
                "ORDER BY (COALESCE(batch_name, '') LIKE '%本科%' "
                "          OR COALESCE(batch_name, '') LIKE '%一段%') DESC, "
                "MAX(total) DESC "
                "LIMIT 1"
            ),
            {"p": province_id, "y": year, "t": type_id, "l": level_id, "max_total": _MAX_TOTAL},
        )
    ).fetchone()
    return row[0] if row else None


async def diagnose(
    conn: AsyncConnection,
    province_id: int,
    type_id: int,
    level_id: int,
    score: int,
    batch_name: str | None = None,
) -> dict:
    """诊断用户分数的位次、等位分与标杆院校。

    conn：由调用方注入的 AsyncConnection/AsyncSession。
    """
    result: dict = {
        "province_id": province_id,
        "province_name": await _province_name(conn, province_id),
        "type_id": type_id,
        "type_name": TYPE_ID_NAMES.get(type_id, f"科类{type_id}"),
        "level_id": level_id,
        "score": score,
        "year": None,
        "batch_name": batch_name,
        "rank": None,
        "max_total": None,
        "percentile": None,
        "beat_percent": None,
        "equivalent": None,
        "benchmarks": [],
        "notes": [],
    }
    year = await _latest_year(conn, province_id, type_id, level_id)
    if year is None:
        result["notes"].append("该省份该科类暂无一分一段数据")
        return result
    result["year"] = year
    if batch_name is None:
        batch_name = await _pick_batch(conn, province_id, type_id, level_id, year)
        result["batch_name"] = batch_name
    if batch_name is None:
        result["notes"].append("该省份该科类暂无有效批次数据")
        return result

    # 加载该批次分数段（排除脏数据），Python 定位用户分数所在段
    rows = (
        await conn.execute(
            text(
                "SELECT score, total, appositive_fraction FROM gaokao_score_section "
                "WHERE province_id = :p AND year = :y AND type_id = :t AND level_id = :l "
                "AND batch_name IS NOT DISTINCT FROM :b "
                "AND total IS NOT NULL AND total <= :max_total"
            ),
            {
                "p": province_id,
                "y": year,
                "t": type_id,
                "l": level_id,
                "b": batch_name,
                "max_total": _MAX_TOTAL,
            },
        )
    ).fetchall()
    if not rows:
        result["notes"].append("该批次暂无分数段数据")
        return result

    max_total = max(r[1] for r in rows)
    result["max_total"] = max_total
    hit = None
    for row in rows:
        segment = parse_score_segment(row[0])
        if segment is None:
            continue
        lo, hi = segment
        if lo <= score <= hi and (hit is None or row[1] < hit[1]):
            # 同分段按 total 升序取首个（段重复防御）
            hit = row
    if hit is None:
        result["notes"].append(f"分数 {score} 不在该批次分数段范围内")
        return result

    rank = hit[1]
    result["rank"] = rank
    percentile = rank / max_total if max_total else None
    result["percentile"] = round(percentile, 6) if percentile is not None else None
    result["beat_percent"] = round((1 - percentile) * 100, 1) if percentile is not None else None
    appositive = hit[2]
    if isinstance(appositive, list) and appositive:
        result["equivalent"] = appositive[0]

    await _fill_benchmarks(conn, result, type_id, rank)
    return result


async def _fill_benchmarks(conn: AsyncConnection, result: dict, type_id: int, rank: int) -> None:
    """标杆院校：同省同科类最新年本科批投档线中 |min_section-位次| 最近，985/211/其他各一所。"""
    province_name = result.get("province_name")
    if province_name is None:
        result["notes"].append("省份投档模式未配置，无法生成标杆院校")
        return

    local_type = TYPE_TO_LOCAL_TYPE.get(type_id)
    sql = (
        "SELECT p.school_id, p.name, p.min_section, c.f985, c.f211, "
        "c.city_name, c.province_name, c.nature_name, c.dual_class_name "
        "FROM gaokao_score_province p "
        "LEFT JOIN gaokao_college c ON c.school_id = p.school_id "
        "WHERE p.local_province_name = :prov AND p.year = ("
        "  SELECT MAX(year) FROM gaokao_score_province WHERE local_province_name = :prov"
        ") AND (p.local_batch_name IS NULL OR "
        "     (p.local_batch_name NOT LIKE '%专科%' "
        "      AND p.local_batch_name NOT LIKE '%二段%')) "
        "AND p.min_section IS NOT NULL "
        "AND p.min_section > 0"
    )
    params: dict = {"prov": province_name}
    if local_type:
        sql += " AND p.local_type_name = :local_type"
        params["local_type"] = local_type
    rows = (await conn.execute(text(sql), params)).fetchall()
    if not rows:
        result["notes"].append("该省投档线数据不足，无法生成标杆院校")
        return

    # 按 |min_section - rank| 升序，各档取最近一所，缺档从未取候选中顺延
    ordered = sorted(rows, key=lambda r: abs((r[2] or 0) - rank))
    used: set[int] = set()
    for label, kind in _BENCHMARK_LABELS:
        for idx, row in enumerate(ordered):
            if idx in used:
                continue
            if kind == "985":
                match = bool(row[3])
            elif kind == "211":
                match = bool(row[4]) and not row[3]
            else:
                match = not row[3] and not row[4]
            if match:
                used.add(idx)
                _append_benchmark(result, label, row)
                break
    # 缺档顺延
    for label, _kind in _BENCHMARK_LABELS:
        if any(b["tag"] == label for b in result["benchmarks"]):
            continue
        for idx, row in enumerate(ordered):
            if idx not in used:
                used.add(idx)
                _append_benchmark(result, label, row)
                break


def _append_benchmark(result: dict, label: str, row) -> None:
    result["benchmarks"].append(
        {
            "tag": label,
            "school_id": row[0],
            "name": row[1],
            "min_section": row[2],
            "f985": bool(row[3]) if row[3] is not None else False,
            "f211": bool(row[4]) if row[4] is not None else False,
            "city_name": row[5],
            "province_name": row[6],
            "nature_name": row[7],
            "dual_class_name": row[8],
        }
    )
