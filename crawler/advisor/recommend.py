"""冲稳保推荐：院校候选、录取概率计算、选科硬屏蔽与标签筛选。

概率公式（透明规则，基于近 3 年 min_section 位次升序 lo≤mid≤hi）：
- rank ≤ 0.9·lo → 99；(0.9·lo, lo] → 90-98 线性；(lo, mid] → 60-89；
- (mid, hi] → 40-59；(hi, 1.5·hi] → 15-39；> 1.5·hi → 10；
- 数据不足 2 年 → probability=null，标注"数据不足"；
- 大小年修正：去年位次比前年松 15%（r_last > 1.15·r_prev）→ prob-10（下限 5）+ 标注。
"""

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection

from crawler.advisor.constants import CITY_TAGS, TYPE_TO_LOCAL_TYPE
from crawler.advisor.policy_engine import hard_filter
from crawler.advisor.subjects import match_subjects, parse_sg_requirement

_LO_BOUND = 0.9
_SMALL_YEAR_FACTOR = 1.15
_SMALL_YEAR_PENALTY = 10
_PROB_FLOOR = 5
_TAIL_BOUND = 1.5
_EXCLUDED_LIMIT = 50  # excluded 列表返回上限（其余计入 excluded_total）


def compute_probability(
    my_rank: int, year_ranks: list[tuple[int, int]]
) -> tuple[int | None, str | None]:
    """计算录取概率。

    year_ranks: [(year, min_section), ...] 近 N 年数据。
    返回 (probability, flag)；不足 2 年返回 (None, None)。
    """
    if len(year_ranks) < 2:
        return None, None
    ranks = sorted(ms for _, ms in year_ranks)
    lo, hi = ranks[0], ranks[-1]
    mid = ranks[1] if len(ranks) == 3 else (lo + hi) / 2
    # 防御位次重复导致的除零（clamp 保证 lo < mid < hi）
    mid = max(mid, lo + 1)
    hi = max(hi, mid + 1)

    if my_rank <= _LO_BOUND * lo:
        prob = 99
    elif my_rank <= lo:
        prob = round(90 + 8 * (lo - my_rank) / ((1 - _LO_BOUND) * lo))
    elif my_rank <= mid:
        prob = round(60 + 29 * (mid - my_rank) / (mid - lo))
    elif my_rank <= hi:
        prob = round(40 + 19 * (hi - my_rank) / (hi - mid))
    elif my_rank <= _TAIL_BOUND * hi:
        prob = round(15 + 24 * (_TAIL_BOUND * hi - my_rank) / ((_TAIL_BOUND - 1) * hi))
    else:
        prob = 10

    # 大小年修正：最近两年（year 降序）
    flag = _small_year_flag(year_ranks)
    if flag:
        prob = max(_PROB_FLOOR, prob - _SMALL_YEAR_PENALTY)
    return prob, flag


def _small_year_flag(year_ranks: list[tuple[int, int]]) -> str | None:
    """去年位次比前年松 15% → 判定为小年/反弹风险。"""
    recent = sorted(year_ranks, key=lambda x: -x[0])[:2]
    if len(recent) == 2:
        last_rank, prev_rank = recent[0][1], recent[1][1]
        if last_rank > _SMALL_YEAR_FACTOR * prev_rank:
            return "去年小年或反弹"
    return None


def tag_of(prob: int | None) -> str | None:
    """概率分级：≥90 保 / 60-89 稳 / <60 冲 / None 未知。"""
    if prob is None:
        return None
    if prob >= 90:
        return "保"
    if prob >= 60:
        return "稳"
    return "冲"


def _match_tags(filters: set[str], row: dict) -> bool:
    """标签过滤（全部满足）。row 含 college 维度字段与 subject_a 预计算结果。"""
    if not filters:
        return True
    for tag in filters:
        if tag == "public" and row["nature_name"] != "公办":
            return False
        if tag == "985" and not row["f985"]:
            return False
        if tag == "211" and not row["f211"]:
            return False
        if tag == "dual_class" and not row["dual_class_name"]:
            return False
        if tag == "subject_a" and not row["subject_a"]:
            return False
        if tag in CITY_TAGS:
            field, values = CITY_TAGS[tag]
            value = row.get(field)
            if value is None:
                return False
            # province 匹配省名全等或前缀；city 匹配城市名前缀
            if field == "province":
                matched = any(value == v or value.startswith(v) for v in values)
            else:
                matched = any(str(value).startswith(v) for v in values)
            if not matched:
                return False
    return True


_POLICY_RULE_SQL = (
    "SELECT DISTINCT ON (school_id, policy_type, rule_key) "
    "school_id, policy_type, rule_key, rule_content, source_document_id, "
    "confidence, effective_year "
    "FROM gaokao_policy_rule "
    "WHERE school_id IN ({placeholders}) "
    "AND policy_type IN ('subject_requirement', 'major_restriction') "
    "AND (effective_year IS NULL OR effective_year <= :year) "
    "ORDER BY school_id, policy_type, rule_key, effective_year DESC NULLS LAST"
)


async def _load_school_policy_rules(
    conn: AsyncConnection, school_ids: list[int], year: int
) -> dict[int, dict[str, list[dict]]]:
    """候选院校的政策规则：{school_id: {policy_type: [rule dict]}}，同键取最新年度。"""
    if not school_ids:
        return {}
    placeholders = ",".join(f":sid{i}" for i in range(len(school_ids)))
    params: dict = {f"sid{i}": sid for i, sid in enumerate(school_ids)}
    params["year"] = year
    rows = (
        await conn.execute(text(_POLICY_RULE_SQL.format(placeholders=placeholders)), params)
    ).fetchall()
    grouped: dict[int, dict[str, list[dict]]] = {}
    for row in rows:
        school_rules = grouped.setdefault(row[0], {})
        school_rules.setdefault(row[1], []).append(
            {
                "policy_type": row[1],
                "rule_key": row[2],
                "rule_content": row[3] or {},
                "source_document_id": row[4],
                "confidence": float(row[5]) if row[5] is not None else None,
                "effective_year": row[6],
            }
        )
    return grouped


async def _load_profile(conn: AsyncConnection) -> dict:
    """防雷档案（单行 id=1）：专业限制硬过滤用。"""
    row = (
        await conn.execute(
            text(
                "SELECT color_vision, height, foreign_language, english_score, math_score "
                "FROM gaokao_user_profile WHERE id = 1"
            )
        )
    ).fetchone()
    return dict(row._mapping) if row is not None else {}


async def recommend(
    conn: AsyncConnection,
    *,
    province_id: int,
    type_id: int,
    rank: int,
    tags: set[str] | None = None,
    keyword: str | None = None,
    user_subjects: set[str] | None = None,
    page: int = 1,
    page_size: int = 20,
) -> dict:
    """推荐候选：该省该科类最新年本科批投档线 + 概率/证据/选科结论。

    老高考省份（type_id 无 local_type 映射）降级为不按科类过滤，type_limited=true。
    """
    filters = tags or set()
    province_row = (
        await conn.execute(
            text("SELECT province_name FROM gaokao_province_mode WHERE province_id = :p"),
            {"p": province_id},
        )
    ).fetchone()
    province_name = province_row[0] if province_row else None
    local_type = TYPE_TO_LOCAL_TYPE.get(type_id)
    type_limited = local_type is None
    if province_name is None:
        return {
            "items": [],
            "total": 0,
            "page": page,
            "page_size": page_size,
            "type_limited": type_limited,
            "notes": ["省份投档模式未配置，无法推荐"],
        }

    max_year = (
        await conn.execute(
            text("SELECT MAX(year) FROM gaokao_score_province WHERE local_province_name = :prov"),
            {"prov": province_name},
        )
    ).scalar_one_or_none()
    if max_year is None:
        return {
            "items": [],
            "total": 0,
            "page": page,
            "page_size": page_size,
            "type_limited": type_limited,
            "notes": ["该省暂无投档线数据"],
        }

    # ---- 候选：最新年本科批投档线，每校取最热专业组行（min_section 最小，保守线）----
    candidate_sql = (
        "SELECT DISTINCT ON (p.school_id) "
        "p.school_id, p.name, p.min_section, p.sg_info, p.sg_sxk, "
        "c.city_name, c.province_name AS college_province, c.nature_name, "
        "c.f985, c.f211, c.dual_class_name, "
        "EXISTS (SELECT 1 FROM gaokao_college_special s "
        "  WHERE s.school_id = p.school_id AND s.xueke_rank_score LIKE 'A%') AS subject_a "
        "FROM gaokao_score_province p "
        "LEFT JOIN gaokao_college c ON c.school_id = p.school_id "
        "WHERE p.local_province_name = :prov AND p.year = :year "
        # 新高考省本科批次命名不含“本科”（如山东“普通类一段”），
        # 反选排除专科批/专科提前批/普通类二段。
        "AND (p.local_batch_name IS NULL OR "
        "     (p.local_batch_name NOT LIKE '%专科%' "
        "      AND p.local_batch_name NOT LIKE '%二段%')) "
        "AND p.min_section IS NOT NULL AND p.min_section > 0 "
    )
    params: dict = {"prov": province_name, "year": max_year}
    if local_type:
        candidate_sql += "AND p.local_type_name = :local_type "
        params["local_type"] = local_type
    candidate_sql += "ORDER BY p.school_id, p.min_section ASC, p.id"
    candidates = (await conn.execute(text(candidate_sql), params)).fetchall()

    # ---- 近 3 年位次证据 ----
    history_sql = (
        "SELECT school_id, year, MIN(min_section) AS ms "
        "FROM gaokao_score_province "
        "WHERE local_province_name = :prov "
        "AND year BETWEEN :y0 AND :y1 "
        "AND (local_batch_name IS NULL OR "
        "     (local_batch_name NOT LIKE '%专科%' "
        "      AND local_batch_name NOT LIKE '%二段%')) "
        "AND min_section IS NOT NULL AND min_section > 0 "
    )
    history_params: dict = {"prov": province_name, "y0": max_year - 2, "y1": max_year}
    if local_type:
        history_sql += "AND local_type_name = :local_type "
        history_params["local_type"] = local_type
    history_sql += "GROUP BY school_id, year"
    history_rows = (await conn.execute(text(history_sql), history_params)).fetchall()
    history: dict[int, list[tuple[int, int]]] = {}
    for school_id, year, ms in history_rows:
        history.setdefault(school_id, []).append((year, ms))

    # ---- 政策规则与防雷档案（选科双数据源 + 专业限制硬过滤）----
    school_policy_rules = await _load_school_policy_rules(
        conn, [row[0] for row in candidates], max_year
    )
    profile = await _load_profile(conn)

    # ---- 组装、选科硬屏蔽、专业限制过滤、标签过滤 ----
    items: list[dict] = []
    excluded: list[dict] = []
    for row in candidates:
        school_id = row[0]
        year_ranks = history.get(school_id, [])
        prob, flag = compute_probability(rank, year_ranks)
        candidate: dict = {
            "school_id": school_id,
            "name": row[1],
            "min_section": row[2],
            "city_name": row[5],
            "province_name": row[6],
            "nature_name": row[7],
            "f985": bool(row[8]) if row[8] is not None else False,
            "f211": bool(row[9]) if row[9] is not None else False,
            "dual_class_name": row[10],
            "subject_a": bool(row[11]),
            "probability": prob,
            "tag": tag_of(prob),
            "flags": [f for f in (flag,) if f] or (["数据不足"] if prob is None else []),
            "evidence": sorted(
                ({"year": y, "min_section": ms} for y, ms in year_ranks),
                key=lambda e: -e["year"],
            ),
            "subject_note": None,
        }
        school_rules = school_policy_rules.get(school_id, {})
        # 选科双数据源：policy_rule(subject_requirement) 优先，未命中回退 sg_info/sg_sxk
        subject_rule = school_rules.get("subject_requirement")
        matched = None
        requirement = None
        if subject_rule is None:
            requirement = parse_sg_requirement(row[3], row[4])
            if user_subjects:
                matched = match_subjects(requirement, user_subjects)
                if matched is False:
                    excluded.append(
                        {
                            "school_id": school_id,
                            "name": row[1],
                            "reasons": ["选科要求不匹配（投档线选科字段）"],
                            "rule_refs": [],
                        }
                    )
                    continue
        # 确定性硬过滤：政策选科规则（如有）+ 专业限制（单科/语种/体检）
        failures = hard_filter(user_subjects, profile, school_rules)
        if failures:
            excluded.append(
                {
                    "school_id": school_id,
                    "name": row[1],
                    "reasons": [f.reason for f in failures if f.reason],
                    "rule_refs": [f.rule_ref for f in failures if f.rule_ref],
                }
            )
            continue
        # 选科要求待确认标记：政策规则存在但用户未配三科；或双源均缺失
        if subject_rule is not None:
            if not user_subjects or len(user_subjects) < 3:
                candidate["subject_note"] = "选科要求待确认"
        elif matched is None and requirement is None:
            candidate["subject_note"] = "选科要求待确认"
        if not _match_tags(filters, candidate):
            continue
        if keyword and keyword not in (candidate["name"] or ""):
            continue
        items.append(candidate)

    # ---- 排序（概率降序，未知排尾）与分页 ----
    items.sort(
        key=lambda it: (
            it["probability"] is None,
            -(it["probability"] or 0),
            it["school_id"],
        )
    )
    total = len(items)
    start = (page - 1) * page_size
    return {
        "items": items[start : start + page_size],
        "total": total,
        "page": page,
        "page_size": page_size,
        "type_limited": type_limited,
        "excluded": excluded[:_EXCLUDED_LIMIT],
        "excluded_total": len(excluded),
        "notes": ["科类区分数据不完整，推荐未按文理过滤"] if type_limited else [],
    }


async def college_evidence(
    conn: AsyncConnection,
    *,
    school_id: int,
    province_id: int,
    type_id: int,
) -> dict | None:
    """院校证据链：近 3 年位次数组 + 大小年标注（前端折线图）。"""
    province_row = (
        await conn.execute(
            text("SELECT province_name FROM gaokao_province_mode WHERE province_id = :p"),
            {"p": province_id},
        )
    ).fetchone()
    province_name = province_row[0] if province_row else None
    local_type = TYPE_TO_LOCAL_TYPE.get(type_id)
    if province_name is None:
        return None
    sql = (
        "SELECT year, MIN(min_section) AS ms FROM gaokao_score_province "
        "WHERE school_id = :s AND local_province_name = :prov "
        "AND (local_batch_name IS NULL OR "
        "     (local_batch_name NOT LIKE '%专科%' "
        "      AND local_batch_name NOT LIKE '%二段%')) "
        "AND min_section IS NOT NULL AND min_section > 0 "
    )
    params: dict = {"s": school_id, "prov": province_name}
    if local_type:
        sql += "AND local_type_name = :local_type "
        params["local_type"] = local_type
    sql += "GROUP BY year ORDER BY year DESC LIMIT 3"
    rows = (await conn.execute(text(sql), params)).fetchall()
    if not rows:
        return {"school_id": school_id, "years": [], "flag": None}
    year_ranks = [(r[0], r[1]) for r in rows]
    return {
        "school_id": school_id,
        "province_name": province_name,
        "years": sorted(
            ({"year": y, "min_section": ms} for y, ms in year_ranks), key=lambda e: -e["year"]
        ),
        "flag": _small_year_flag(year_ranks),
    }
