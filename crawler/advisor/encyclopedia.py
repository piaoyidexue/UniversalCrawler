"""静态内容库服务（advisor P1）：专业百科 / 职业反推 / 生活标签匹配。

数据源为 gaokao_major_wiki / gaokao_career / gaokao_life_tag 三张 seed 表
（见 crawler.advisor.library_seed），全部为只读查询，无写路径（后台修订后续
按需补充）。匹配打分逻辑为纯函数（score_majors_by_tags），便于单测覆盖。
"""

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

# 专业百科列表字段（不含课程/就业等重字段，详情接口返回全量）
_WIKI_LIST_COLS = "name, special_id, category, subcategory, intro"
_WIKI_DETAIL_COLS = (
    "name, special_id, category, subcategory, intro, courses, jobs, postgrad, traits, updated_at"
)
_CAREER_LIST_COLS = "name, category, description, majors"


def score_majors_by_tags(tags: list[dict]) -> list[dict]:
    """标签列表 -> 专业命中打分，返回 [{"name": 专业名, "hits": 命中标签数}] 降序。

    tags 元素须含 "majors" 专业名数组（gaokao_life_tag 行）。同命中数按名称
    升序保证结果确定性。
    """
    counter: dict[str, int] = {}
    for tag in tags:
        for major in tag.get("majors") or []:
            if major:
                counter[major] = counter.get(major, 0) + 1
    return [
        {"name": name, "hits": hits}
        for name, hits in sorted(counter.items(), key=lambda kv: (-kv[1], kv[0]))
    ]


async def list_majors(
    session: AsyncSession,
    category: str | None = None,
    keyword: str | None = None,
    page: int = 1,
    page_size: int = 20,
) -> dict:
    """专业百科列表（门类筛选 + 名称关键词搜索）。"""
    where: list[str] = []
    params: dict = {}
    if category:
        where.append("category = :cat")
        params["cat"] = category
    if keyword:
        where.append("name ILIKE :kw")
        params["kw"] = f"%{keyword}%"
    where_sql = " AND ".join(where) if where else "1 = 1"
    total = (
        await session.execute(
            text(f"SELECT COUNT(*) FROM gaokao_major_wiki WHERE {where_sql}"), params
        )
    ).scalar_one()
    rows = (
        await session.execute(
            text(
                f"SELECT {_WIKI_LIST_COLS} FROM gaokao_major_wiki WHERE {where_sql} "
                "ORDER BY category, name LIMIT :limit OFFSET :offset"
            ),
            {**params, "limit": page_size, "offset": (page - 1) * page_size},
        )
    ).fetchall()
    categories = (
        await session.execute(
            text(
                "SELECT category, COUNT(*) AS n FROM gaokao_major_wiki "
                "GROUP BY category ORDER BY category"
            )
        )
    ).fetchall()
    return {
        "items": [dict(r._mapping) for r in rows],
        "total": total,
        "page": page,
        "page_size": page_size,
        "categories": [dict(r._mapping) for r in categories],
    }


async def get_major(session: AsyncSession, name: str) -> dict | None:
    """专业百科详情：百科全量字段 + 开设院校数 + 相关职业 + 特质标签。"""
    row = (
        (
            await session.execute(
                text(f"SELECT {_WIKI_DETAIL_COLS} FROM gaokao_major_wiki WHERE name = :n"),
                {"n": name},
            )
        )
        .mappings()
        .first()
    )
    if row is None:
        return None
    result = dict(row)
    # 开设院校数（special_id 匹配不上时为 0，前端隐藏该区块）
    college_count = 0
    if result.get("special_id") is not None:
        college_count = (
            await session.execute(
                text(
                    "SELECT COUNT(DISTINCT school_id) FROM gaokao_college_special "
                    "WHERE special_id = :sid"
                ),
                {"sid": result["special_id"]},
            )
        ).scalar_one()
    result["college_count"] = college_count
    # 相关职业（majors 含该专业名的职业）
    career_rows = (
        await session.execute(
            text("SELECT name, category FROM gaokao_career WHERE majors @> CAST(:mj AS jsonb)"),
            {"mj": f'["{name}"]'},
        )
    ).fetchall()
    result["related_careers"] = [dict(r._mapping) for r in career_rows]
    # 特质标签（traits 数组对应生活标签）
    tag_rows = (
        await session.execute(
            text(
                "SELECT key, name, icon, description FROM gaokao_life_tag WHERE name = ANY(:traits)"
            ),
            {"traits": result["traits"] or []},
        )
    ).fetchall()
    result["related_tags"] = [dict(r._mapping) for r in tag_rows]
    return result


async def major_colleges(
    session: AsyncSession,
    name: str,
    province_id: int | None = None,
    limit: int = 50,
) -> dict:
    """专业开设院校（special_id 联查目录表，按学科评估等级优先、校名次序）。"""
    wiki = (
        await session.execute(
            text("SELECT special_id FROM gaokao_major_wiki WHERE name = :n"), {"n": name}
        )
    ).scalar_one_or_none()
    if wiki is None:
        return {"name": name, "items": [], "total": 0}
    params: dict = {"sid": wiki}
    prov_sql = ""
    if province_id is not None:
        prov_sql = "AND gc.province_id = :pid"
        params["pid"] = str(province_id)
    rows = (
        await session.execute(
            text(
                "SELECT DISTINCT ON (gcs.school_id) gcs.school_id, gc.name AS school_name, "
                "gc.province_name, gc.city_name, gc.f985, gc.f211, gc.dual_class_name, "
                "gcs.xueke_rank_score "
                "FROM gaokao_college_special gcs "
                "JOIN gaokao_college gc ON gc.school_id = gcs.school_id "
                f"WHERE gcs.special_id = :sid {prov_sql} "
                "ORDER BY gcs.school_id, gcs.year DESC NULLS LAST LIMIT :limit"
            ),
            {**params, "limit": limit},
        )
    ).fetchall()
    return {
        "name": name,
        "special_id": wiki,
        "items": [dict(r._mapping) for r in rows],
        "total": len(rows),
    }


async def list_careers(session: AsyncSession, category: str | None = None) -> dict:
    """职业列表（含每个职业匹配的专业数）。"""
    where = "WHERE category = :cat" if category else ""
    params = {"cat": category} if category else {}
    rows = (
        await session.execute(
            text(f"SELECT {_CAREER_LIST_COLS} FROM gaokao_career {where} ORDER BY category, name"),
            params,
        )
    ).fetchall()
    categories = (
        await session.execute(
            text(
                "SELECT category, COUNT(*) AS n FROM gaokao_career "
                "GROUP BY category ORDER BY category"
            )
        )
    ).fetchall()
    return {
        "items": [
            dict(r._mapping) | {"major_count": len(r._mapping["majors"] or [])} for r in rows
        ],
        "categories": [dict(r._mapping) for r in categories],
    }


async def get_career(session: AsyncSession, name: str) -> dict | None:
    """职业详情：描述 + 相关专业（附百科摘要便于直接浏览）。"""
    row = (
        (
            await session.execute(
                text(f"SELECT {_CAREER_LIST_COLS} FROM gaokao_career WHERE name = :n"), {"n": name}
            )
        )
        .mappings()
        .first()
    )
    if row is None:
        return None
    result = dict(row)
    majors = result["majors"] or []
    if majors:
        wiki_rows = (
            await session.execute(
                text(
                    "SELECT name, special_id, category, subcategory, intro "
                    "FROM gaokao_major_wiki WHERE name = ANY(:names) ORDER BY name"
                ),
                {"names": majors},
            )
        ).fetchall()
        # 按职业 majors 定义顺序排列，保持推荐优先级
        wiki_map = {r._mapping["name"]: dict(r._mapping) for r in wiki_rows}
        result["major_details"] = [wiki_map[m] for m in majors if m in wiki_map]
    else:
        result["major_details"] = []
    return result


async def list_life_tags(session: AsyncSession) -> list[dict]:
    """生活标签列表（含各标签匹配的专业数）。"""
    rows = (
        await session.execute(
            text("SELECT key, name, icon, description, majors FROM gaokao_life_tag ORDER BY id")
        )
    ).fetchall()
    return [dict(r._mapping) | {"major_count": len(r._mapping["majors"] or [])} for r in rows]


async def match_life_tags(session: AsyncSession, keys: list[str]) -> dict:
    """多选标签 -> 按命中数排序的专业列表（附百科摘要）。"""
    if not keys:
        return {"tags": [], "items": [], "total": 0}
    tag_rows = (
        await session.execute(
            text("SELECT key, name, icon, majors FROM gaokao_life_tag WHERE key = ANY(:keys)"),
            {"keys": keys},
        )
    ).fetchall()
    tags = [dict(r._mapping) for r in tag_rows]
    scored = score_majors_by_tags(tags)
    if not scored:
        return {
            "tags": [{"key": t["key"], "name": t["name"]} for t in tags],
            "items": [],
            "total": 0,
        }
    names = [item["name"] for item in scored]
    wiki_rows = (
        await session.execute(
            text(
                "SELECT name, special_id, category, subcategory, intro "
                "FROM gaokao_major_wiki WHERE name = ANY(:names)"
            ),
            {"names": names},
        )
    ).fetchall()
    wiki_map = {r._mapping["name"]: dict(r._mapping) for r in wiki_rows}
    items = []
    for item in scored:
        detail = wiki_map.get(item["name"])
        if detail is None:
            continue
        items.append({**detail, "hits": item["hits"]})
    return {
        "tags": [{"key": t["key"], "name": t["name"]} for t in tags],
        "items": items,
        "total": len(items),
    }
