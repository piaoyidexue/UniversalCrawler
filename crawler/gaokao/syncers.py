"""志愿填报 ETL 同步器：从 crawl_page_content 提取 JSON 变换为业务表行。

数据源定位约定：不依赖具体 task_id，按 URL 模式匹配（重采后产生的新任务也能被同步），
同一 URL 多版本内容取 parsed_at 最新一条（历史重采/重解析自动去重）。

六域数据流：
- college          task 617 school/lists -> gaokao_college
- college_special  task 655 pc_special.json -> gaokao_college_special（含学科实力回填）
- special          由 gaokao_college_special 聚合生成（SQL DISTINCT）
- score_special    task 618 score/special -> gaokao_score_special
- score_province   task 619 score/province -> gaokao_score_province
- score_section    task 653 section2021 -> gaokao_score_section（四元组取自 URL）
"""

import json
import logging
import re
from collections.abc import AsyncIterator, Sequence

from sqlalchemy import bindparam, text, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncConnection

from crawler.gaokao.models import (
    GaokaoCollege,
    GaokaoCollegeSpecial,
    GaokaoScoreProvince,
    GaokaoScoreSection,
    GaokaoScoreSpecial,
)

logger = logging.getLogger(__name__)

INSERT_BATCH = 1000  # 单批 INSERT 行数（asyncpg 单语句参数上限 32767，行数×列数须留余量）
UPSERT_BATCH = 500  # upsert 每行参数翻倍（含 excluded 更新列），批次更小

# ---- URL 模式：%2F 为 URL 编码斜杠，兼顾未编码形态 ----

_COLLEGE_PATTERNS = [
    "%apidata%2Fapi%2Fgk%2Fschool%2Flists%",
    "%apidata/api/gk/school/lists%",
]
_SCORE_SPECIAL_PATTERNS = [
    "%apidata%2Fapi%2Fgk%2Fscore%2Fspecial%",
    "%apidata/api/gk/score/special%",
]
_SCORE_PROVINCE_PATTERNS = [
    "%apidata%2Fapi%2Fgk%2Fscore%2Fprovince%",
    "%apidata/api/gk/score/province%",
]
_SECTION_PATTERNS = ["%section2021%lists.json%"]
_PC_SPECIAL_PATTERNS = ["%pc_special.json%"]

# section2021/{year}/{province}/{type}/{level}/lists.json 四元组提取
_SECTION_URL_RE = re.compile(r"section2021/(\d+)/(\d+)/(\d+)/(\d+)/lists\.json")
# school/{school_id}/pc_special.json 学校 id 提取
_PC_SPECIAL_URL_RE = re.compile(r"/school/(\d+)/pc_special\.json")

# 学科实力列（educational_strength 回填 gaokao_college 的字段）
_STRENGTH_FIELDS = ["num_doctor", "num_master", "a_subject", "dualclass", "nation_feature"]

_FETCH_SQL = """
WITH latest AS (
    SELECT c.content AS content, u.url AS url,
           ROW_NUMBER() OVER (PARTITION BY u.url ORDER BY c.parsed_at DESC) AS rn
    FROM crawl_page_content c
    JOIN crawl_page p ON p.id = c.page_id
    JOIN crawl_url u ON u.id = p.url_id
    WHERE c.content IS NOT NULL
      AND c.page_type IN ('eol_json', 'json_api')
      AND ({pattern_sql})
      {extra_sql}
)
SELECT url, content FROM latest WHERE rn = 1
ORDER BY url
LIMIT :limit OFFSET :offset
"""

# special 维表聚合：以院校专业目录为权威来源，同 special_id 取首条
# ON CONFLICT DO NOTHING：全量模式 DELETE 后无冲突；子集模式（集成测试）
# 跳过 DELETE 时对已存在 special_id 幂等保底，不清除存量。
_SPECIAL_AGGREGATE_SQL = """
INSERT INTO gaokao_special (special_id, name, level2_name, level3_name, code)
SELECT DISTINCT ON (special_id)
       special_id, special_name, level2_name, level3_name, code
FROM gaokao_college_special
WHERE special_name IS NOT NULL
ON CONFLICT (special_id) DO NOTHING
"""


# ---- 类型转换：源数据数值可能是数字、"-" 或 "" ----


def _s(value) -> str | None:
    """字符串字段：非字符串原样转字符串，None/"" 归一为 NULL。"""
    if value is None or value == "":
        return None
    return str(value)


def _dash_str(value) -> str | None:
    """分数类字符串字段："-" 表示无值，与 None/"" 一并归一为 NULL。"""
    if value is None or value == "" or value == "-":
        return None
    return str(value)


def _num(value) -> float | None:
    """数值字段：数字或数字字符串转 float，"-"/""/None 归一为 NULL。"""
    if value is None or value == "-" or value == "":
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _int(value) -> int | None:
    """整数字段：源数据可能是 int、"22"、"-"。"""
    num = _num(value)
    return int(num) if num is not None else None


def _bool(value) -> bool | None:
    """布尔字段："1"/1 -> True，"0"/0/"" -> False，其余 NULL。"""
    if value in (1, "1"):
        return True
    if value in (0, "0", ""):
        return False
    return None


# ---- 变换函数（纯函数，单测覆盖）----


def transform_college_rows(content: str) -> list[dict]:
    """school/lists 列表页（content 为 JSON 数组）-> 院校行。"""
    try:
        arr = json.loads(content)
    except (TypeError, ValueError):
        return []
    if not isinstance(arr, list):
        return []
    rows = []
    for item in arr:
        if not isinstance(item, dict):
            continue
        school_id = _int(item.get("school_id"))
        if school_id is None:
            continue
        rows.append(
            {
                "school_id": school_id,
                "name": _s(item.get("name")),
                "code_enroll": _s(item.get("code_enroll")),
                "province_id": _s(item.get("province_id")),
                "province_name": _s(item.get("province_name")),
                "city_name": _s(item.get("city_name")),
                "level_name": _s(item.get("level_name")),
                "type_name": _s(item.get("type_name")),
                "nature_name": _s(item.get("nature_name")),
                "f985": _bool(item.get("f985")),
                "f211": _bool(item.get("f211")),
                "dual_class_name": _s(item.get("dual_class_name")),
                "belong": _s(item.get("belong")),
                "raw": item,
            }
        )
    return rows


def transform_score_special_rows(content: str) -> list[dict]:
    """score/special 列表页 -> 专业分数线行（含选科要求）。"""
    try:
        arr = json.loads(content)
    except (TypeError, ValueError):
        return []
    if not isinstance(arr, list):
        return []
    rows = []
    for item in arr:
        if not isinstance(item, dict):
            continue
        rows.append(
            {
                "source_id": _s(item.get("id")),
                "school_id": _int(item.get("school_id")),
                "spe_id": _int(item.get("spe_id")),
                "special_id": _int(item.get("special_id")),
                "special_group": _s(item.get("special_group")),
                "spname": _s(item.get("spname")),
                "level2_name": _s(item.get("level2_name")),
                "level3_name": _s(item.get("level3_name")),
                "local_province_name": _s(item.get("local_province_name")),
                "local_type_name": _s(item.get("local_type_name")),
                "local_batch_name": _s(item.get("local_batch_name")),
                "year": _int(item.get("year")),
                "average": _num(item.get("average")),
                "min": _num(item.get("min")),
                "max": _num(item.get("max")),
                "min_section": _int(item.get("min_section")),
                "proscore": _dash_str(item.get("proscore")),
                "sg_info": _s(item.get("sg_info")),
                "sg_name": _s(item.get("sg_name")),
                "sg_type": _int(item.get("sg_type")),
                "sg_sxk": _s(item.get("sg_sxk")),
                "zslx_name": _s(item.get("zslx_name")),
                "info": _s(item.get("info")),
            }
        )
    return rows


def transform_score_province_rows(content: str) -> list[dict]:
    """score/province 列表页 -> 院校投档线行。"""
    try:
        arr = json.loads(content)
    except (TypeError, ValueError):
        return []
    if not isinstance(arr, list):
        return []
    rows = []
    for item in arr:
        if not isinstance(item, dict):
            continue
        rows.append(
            {
                "school_id": _int(item.get("school_id")),
                "name": _s(item.get("name")),
                "local_province_name": _s(item.get("local_province_name")),
                "local_type_name": _s(item.get("local_type_name")),
                "local_batch_id": _s(item.get("local_batch_id")),
                "local_batch_name": _s(item.get("local_batch_name")),
                "year": _int(item.get("year")),
                # average 源值为 "-" 或数字，按字符串原样保留（"-" 归一 NULL）
                "average": _dash_str(item.get("average")),
                "min": _num(item.get("min")),
                "filing": _num(item.get("filing")),
                "diff": _num(item.get("diff")),
                "proscore": _num(item.get("proscore")),
                "min_section": _int(item.get("min_section")),
                "sg_info": _s(item.get("sg_info")),
                "sg_name": _s(item.get("sg_name")),
                "sg_type": _int(item.get("sg_type")),
                "sg_sxk": _s(item.get("sg_sxk")),
                "zslx_name": _s(item.get("zslx_name")),
                "special_group": _s(item.get("special_group")),
            }
        )
    return rows


def parse_section_tuple(url: str) -> tuple[int, int, int, int] | None:
    """从 section2021 URL 提取 (province_id, year, type_id, level_id)。"""
    match = _SECTION_URL_RE.search(url)
    if match is None:
        return None
    year, province, type_id, level_id = (int(g) for g in match.groups())
    return province, year, type_id, level_id


def transform_section_rows(content: str, url: str) -> list[dict]:
    """section2021 详情页 -> 一分一段行（四元组取自 URL，分数段取自 search）。"""
    quad = parse_section_tuple(url)
    if quad is None:
        return []
    try:
        obj = json.loads(content)
    except (TypeError, ValueError):
        return []
    search = obj.get("search") if isinstance(obj, dict) else None
    if not isinstance(search, dict):
        return []
    rows = []
    seen: set[str] = set()
    for group in search.values():
        # search 分组两种形态：{满分: 记录}（组本身即记录）或 {满分: {分数段: 记录}}
        candidates = (
            [group]
            if isinstance(group, dict) and "score" in group
            else (group.values() if isinstance(group, dict) else [])
        )
        for rec in candidates:
            if not isinstance(rec, dict):
                continue
            score = _s(rec.get("score"))
            if score is None or score in seen:
                continue
            seen.add(score)
            rows.append(
                {
                    "province_id": quad[0],
                    "year": quad[1],
                    "type_id": quad[2],
                    "level_id": quad[3],
                    "batch_name": _s(rec.get("batch_name")),
                    "score": score,
                    "num": _int(rec.get("num")),
                    "total": _int(rec.get("total")),
                    "rank_range": _s(rec.get("rank_range")),
                    "controlscore": _s(rec.get("controlscore")),
                    "appositive_fraction": rec.get("appositive_fraction") or None,
                }
            )
    return rows


def parse_pc_special_school_id(url: str) -> int | None:
    """从 pc_special.json URL 提取 school_id。"""
    match = _PC_SPECIAL_URL_RE.search(url)
    return int(match.group(1)) if match else None


def transform_pc_special_rows(content: str, url: str = "") -> tuple[list[dict], dict | None]:
    """pc_special.json 详情页 -> (院校专业行, educational_strength)。

    special 数组按专业类分组（含 special[] 条目），special_detail 按组 id 聚合，
    两者合并按 (school_id, special_id, year) 去重；strength 为学校级指标，
    由调用方回填 gaokao_college。
    """
    try:
        obj = json.loads(content)
    except (TypeError, ValueError):
        return [], None
    if not isinstance(obj, dict):
        return [], None

    rows: list[dict] = []
    seen: set[tuple] = set()

    def add(item: dict, group: dict) -> None:
        school_id = _int(item.get("school_id"))
        special_id = _int(item.get("special_id"))
        if school_id is None or special_id is None:
            return
        year = _int(item.get("year"))
        key = (school_id, special_id, year)
        if key in seen:
            return
        seen.add(key)
        rows.append(
            {
                "school_id": school_id,
                "special_id": special_id,
                "special_name": _s(item.get("special_name")),
                "level2_name": _s(item.get("level2_name")),
                "level3_name": _s(item.get("level3_name")),
                "code": _s(item.get("code") or group.get("code")),
                "limit_year": _s(item.get("limit_year")),
                "year": year,
                "nation_feature": _s(item.get("nation_feature")),
                "province_feature": _s(item.get("province_feature")),
                "is_important": _s(item.get("is_important")),
                "nation_first_class": _s(item.get("nation_first_class")),
                "xueke_rank": _s(item.get("xueke_rank")),
                "xueke_rank_score": _s(item.get("xueke_rank_score")),
                "ruanke_rank": _s(item.get("ruanke_rank")),
                "ruanke_level": _s(item.get("ruanke_level")),
            }
        )

    for group in obj.get("special") or []:
        if not isinstance(group, dict):
            continue
        for item in group.get("special") or []:
            if isinstance(item, dict):
                add(item, group)
    for group_items in (obj.get("special_detail") or {}).values():
        for item in group_items or []:
            if isinstance(item, dict):
                add(item, {})

    strength = obj.get("educational_strength")
    return rows, strength if isinstance(strength, dict) else None


# ---- 域定义 ----

DOMAIN_SPECS: dict[str, dict] = {
    "college": {
        "table": GaokaoCollege,
        "patterns": _COLLEGE_PATTERNS,
        "transform": lambda content, url="": transform_college_rows(content),
    },
    "college_special": {
        "table": GaokaoCollegeSpecial,
        "patterns": _PC_SPECIAL_PATTERNS,
        "transform": transform_pc_special_rows,
        "returns_strength": True,
    },
    "special": {
        "table": None,  # 聚合域：由 gaokao_college_special 生成
        "patterns": [],
        "transform": lambda content, url="": [],
    },
    "score_special": {
        "table": GaokaoScoreSpecial,
        "patterns": _SCORE_SPECIAL_PATTERNS,
        "transform": lambda content, url="": transform_score_special_rows(content),
    },
    "score_province": {
        "table": GaokaoScoreProvince,
        "patterns": _SCORE_PROVINCE_PATTERNS,
        "transform": lambda content, url="": transform_score_province_rows(content),
    },
    "score_section": {
        "table": GaokaoScoreSection,
        "patterns": _SECTION_PATTERNS,
        "transform": transform_section_rows,
    },
}

DOMAIN_ORDER = [
    "college",
    "college_special",
    "special",
    "score_special",
    "score_province",
    "score_section",
]

# 各域行数统计查询（overview 用）
DOMAIN_TABLES: dict[str, str] = {
    "college": "gaokao_college",
    "special": "gaokao_special",
    "college_special": "gaokao_college_special",
    "score_special": "gaokao_score_special",
    "score_province": "gaokao_score_province",
    "score_section": "gaokao_score_section",
}


# ---- 数据源拉取 ----


async def fetch_contents(
    conn: AsyncConnection,
    patterns: Sequence[str],
    extra_like: str | None = None,
    batch_size: int = 500,
) -> AsyncIterator[list[tuple[str, str]]]:
    """按 URL 模式分批拉取 (url, content)，每 URL 取 parsed_at 最新一条。"""
    if not patterns:
        return
    pattern_sql = " OR ".join(f"u.url LIKE :pat{i}" for i in range(len(patterns)))
    params: dict = {f"pat{i}": p for i, p in enumerate(patterns)}
    extra_sql = ""
    if extra_like:
        extra_sql = "AND u.url LIKE :extra"
        params["extra"] = extra_like
    sql = _FETCH_SQL.format(pattern_sql=pattern_sql, extra_sql=extra_sql)
    offset = 0
    while True:
        result = await conn.execute(text(sql), {**params, "limit": batch_size, "offset": offset})
        rows = result.fetchall()
        if not rows:
            break
        yield [(row.url, row.content) for row in rows]
        offset += len(rows)


def _chunks(rows: list[dict], size: int) -> list[list[dict]]:
    return [rows[i : i + size] for i in range(0, len(rows), size)]


async def _backfill_strength(conn: AsyncConnection, strength_map: dict[int, dict]) -> None:
    """把 educational_strength 回填到 gaokao_college（executemany，按 school_id 定位）。"""
    params = []
    for school_id, strength in strength_map.items():
        params.append(
            {
                "_sid": school_id,
                "num_doctor": _s(strength.get("num_doctor")),
                "num_master": _s(strength.get("num_master")),
                "a_subject": _s(strength.get("a_subject")),
                "dualclass": _int(strength.get("dualclass")),
                "nation_feature": _int(strength.get("nation_feature")),
            }
        )
    if not params:
        return
    # Core 表级 update（非 ORM）：executemany 带 WHERE 直接生成 SQL，
    # 不受 ORM session 同步机制影响（AsyncSession/AsyncConnection 均可执行）
    stmt = (
        update(GaokaoCollege.__table__)
        .where(GaokaoCollege.__table__.c.school_id == bindparam("_sid"))
        .values(
            num_doctor=bindparam("num_doctor"),
            num_master=bindparam("num_master"),
            a_subject=bindparam("a_subject"),
            dualclass=bindparam("dualclass"),
            nation_feature=bindparam("nation_feature"),
        )
    )
    await conn.execute(stmt, params)


# 子集模式（extra_like 非 None，集成测试专用）下各域的 upsert 唯一键：
# 跳过 DELETE 后按唯一约束幂等合并，避免测试 url_subset 重建清空生产业务表。
# score_province 无自然唯一键，子集模式仅拉取变换不落库。
_SUBSET_UPSERT_KEYS: dict[str, list[str]] = {
    "college": ["school_id"],
    "college_special": ["school_id", "special_id", "year"],
    "score_special": ["source_id"],
    "score_section": ["province_id", "year", "type_id", "level_id", "batch_name", "score"],
}


async def rebuild_domain(conn: AsyncConnection, domain: str, extra_like: str | None = None) -> dict:
    """全量重建一个域：DELETE + 分批 INSERT，返回 {"rows": n}。

    extra_like 非 None 时为子集模式（集成测试专用）：跳过 DELETE，按唯一键
    幂等 upsert，不破坏存量生产数据。
    由调用方负责事务边界（本函数不 commit）。
    """
    spec = DOMAIN_SPECS[domain]
    subset = extra_like is not None

    # special 维表为聚合域：直接从 college_special 生成
    if domain == "special":
        if not subset:
            await conn.execute(text("DELETE FROM gaokao_special"))
        await conn.execute(text(_SPECIAL_AGGREGATE_SQL))
        count = (await conn.execute(text("SELECT COUNT(*) FROM gaokao_special"))).scalar_one()
        return {"rows": count}

    table = spec["table"]
    if not subset:
        await conn.execute(text(f"DELETE FROM {table.__tablename__}"))
    upsert_keys = _SUBSET_UPSERT_KEYS.get(domain) if subset else None

    total = 0
    strength_map: dict[int, dict] = {}
    async for batch in fetch_contents(conn, spec["patterns"], extra_like):
        rows: list[dict] = []
        for url, content in batch:
            if spec.get("returns_strength"):
                items, strength = spec["transform"](content, url)
                rows.extend(items)
                if strength:
                    school_id = parse_pc_special_school_id(url)
                    if school_id is not None:
                        strength_map[school_id] = strength
            else:
                rows.extend(spec["transform"](content, url))
        if subset and upsert_keys is None:
            total += len(rows)  # 无唯一键域（score_province）：仅统计不落库
            continue
        for chunk in _chunks(rows, INSERT_BATCH):
            if subset:
                total += await upsert_rows(conn, table, chunk, upsert_keys)
            else:
                # 全量模式：同一 source_id 可能出现在多个 URL 的内容中（如断点补爬
                # 生成的 URL 参数顺序差异），按唯一约束冲突静默跳过，保留首条。
                await conn.execute(pg_insert(table).values(chunk).on_conflict_do_nothing())
                # asyncpg 对 ON CONFLICT DO NOTHING 的 rowcount 不可靠，
                # 以批次行数计（全量模式先 DELETE，跨行重复仅少数）
                total += len(chunk)

    if domain == "college_special" and strength_map:
        await _backfill_strength(conn, strength_map)

    logger.info(
        "gaokao sync domain=%s rows=%d strength_schools=%d", domain, total, len(strength_map)
    )
    return {"rows": total, "strength_schools": len(strength_map)}


async def upsert_rows(conn: AsyncConnection, table, rows: list[dict], index_elements) -> int:
    """幂等写入（集成测试用）：ON CONFLICT DO UPDATE 全部业务列。

    要求目标表存在与 index_elements 匹配的唯一约束。
    """
    if not rows:
        return 0
    total = 0
    for chunk in _chunks(rows, UPSERT_BATCH):
        stmt = pg_insert(table).values(chunk)
        set_ = {
            col.name: stmt.excluded[col.name] for col in table.__table__.columns if col.name != "id"
        }
        await conn.execute(stmt.on_conflict_do_update(index_elements=index_elements, set_=set_))
        total += len(chunk)
    return total
