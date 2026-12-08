"""招生政策规则引擎（纯函数优先）：三层规则加载 / 确定性硬过滤 / 投档模拟 / 志愿结构校验。

load_rules 合并 national（双空）/ provincial（省）/ university（校）三层规则集，
同 (policy_type, rule_key) 按 university > provincial > national 优先，同层取最新 effective_year。
hard_filter 只做确定性判断并返回可追溯理由（rule_ref 含 source_document_id + quote 原文），
数据缺失（如无单科成绩）不误杀。hard_filter 专业级优先：带 major_name 的
major_restriction 规则仅当命中意向专业（major_names）时纳入判定，未命中跳过不误杀；
check_major_subjects 复用 subjects.parse_sg_requirement + match_subjects 校验
score_special 专业选科。simulate_bidding 为"平行志愿一轮参考出档"，
非官方投档系统复刻，前端须标注"参考模拟"。
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from sqlalchemy import and_, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from crawler.advisor.subjects import match_subjects, parse_sg_requirement
from crawler.gaokao.models import GaokaoPolicyRule

_LEVEL_PRIORITY = {"national": 0, "provincial": 1, "university": 2}

_SINGLE_SCORE_FIELDS = {"英语": "english_score", "数学": "math_score"}


@dataclass
class FilterResult:
    """硬过滤单条判定结果。ok=False 时 reason 为可追溯理由。"""

    ok: bool
    dimension: str
    reason: str | None = None
    rule_ref: dict | None = None


def _get(item, key: str, default=None):
    if isinstance(item, dict):
        return item.get(key, default)
    return getattr(item, key, default)


# ---- 一、三层规则加载 ----


def _rule_to_dict(rule: GaokaoPolicyRule, level: str) -> dict:
    return {
        "policy_type": rule.policy_type,
        "policy_name": rule.policy_name,
        "rule_key": rule.rule_key,
        "rule_content": rule.rule_content or {},
        "confidence": float(rule.confidence) if rule.confidence is not None else None,
        "effective_year": rule.effective_year,
        "source_document_id": rule.source_document_id,
        "school_id": rule.school_id,
        "province_id": rule.province_id,
        "level": level,
    }


async def load_rules(
    session: AsyncSession, province_id: int | None, school_id: int | None, year: int | None
) -> dict[str, list[dict]]:
    """合并三层规则集（national/provincial/university），按 policy_type 分组。

    year 为 None 时不限年份（取各键最新 effective_year）；
    P1 不按 review_status 过滤（全量解析规则默认生效，审核流留后续）。
    """
    conditions = [
        or_(
            and_(
                GaokaoPolicyRule.province_id.is_(None),
                GaokaoPolicyRule.school_id.is_(None),
            ),
            GaokaoPolicyRule.province_id == province_id,
            GaokaoPolicyRule.school_id == school_id,
        )
    ]
    if year is not None:
        conditions.append(
            or_(
                GaokaoPolicyRule.effective_year.is_(None),
                GaokaoPolicyRule.effective_year <= year,
            )
        )
    stmt = select(GaokaoPolicyRule).where(*conditions)
    rows = (await session.execute(stmt)).scalars().all()

    merged: dict[tuple[str, str], dict] = {}
    for rule in rows:
        if rule.school_id is not None:
            level = "university"
        elif rule.province_id is not None:
            level = "provincial"
        else:
            level = "national"
        key = (rule.policy_type, rule.rule_key)
        current = merged.get(key)
        if current is None:
            merged[key] = _rule_to_dict(rule, level)
            continue
        if _LEVEL_PRIORITY[level] > _LEVEL_PRIORITY[current["level"]]:
            merged[key] = _rule_to_dict(rule, level)
            continue
        if level == current["level"]:
            r_year = rule.effective_year or 0
            c_year = current["effective_year"] or 0
            if r_year > c_year:
                merged[key] = _rule_to_dict(rule, level)

    grouped: dict[str, list[dict]] = {}
    for item in merged.values():
        grouped.setdefault(item["policy_type"], []).append(item)
    return grouped


# ---- 二、确定性硬过滤 ----


def _rule_ref(rule: dict) -> dict:
    content = rule.get("rule_content") or {}
    return {"source_document_id": rule.get("source_document_id"), "quote": content.get("quote")}


def subject_requirement_from_content(content: dict) -> dict:
    """rule_content {"mode","subjects"[, "any_of"]} → subjects.py 匹配结构。"""
    mode = content.get("mode", "all")
    subjects = set(content.get("subjects") or [])
    groups = content.get("any_of") or []
    if mode == "any_of":
        return {"must": set(), "any_of": [subjects]}
    return {"must": subjects, "any_of": [set(g) for g in groups]}


def _subject_reason(content: dict) -> str:
    mode = content.get("mode", "all")
    subjects = content.get("subjects") or []
    if mode == "any_of":
        return f"选科要求：{'/'.join(subjects)} 中须选考其一"
    return f"选科要求：须选考 {'、'.join(subjects)}"


def _parse_height(raw: str | None) -> int | None:
    if not raw:
        return None
    m = re.search(r"(\d{2,3})", str(raw))
    return int(m.group(1)) if m else None


_MAJOR_KEY_SUFFIX_RE = re.compile(r"[:：](.+)$")


def _major_from_key(rule_key: str) -> str | None:
    """rule_key 内嵌专业名兜底解析（content.major_name 缺失时）。"""
    m = _MAJOR_KEY_SUFFIX_RE.search(rule_key)
    return m.group(1) if m else None


def _major_hit(major_name: str | None, major_names: list[str] | None) -> bool:
    """专业级规则是否命中意向专业：精确 / 意向专业前缀 / "XX类"类前缀。"""
    if not major_name or not major_names:
        return False
    for name in major_names:
        if name == major_name or name.startswith(major_name):
            return True
        if major_name.endswith("类") and name.startswith(major_name[:-1]):
            return True
    return False


def hard_filter(
    subjects: set[str] | None,
    profile: dict | None,
    rule_set: dict[str, list[dict]],
    major_names: list[str] | None = None,
) -> list[FilterResult]:
    """确定性硬过滤：选科 / 单科成绩 / 语种 / 体检（色觉+身高）。

    subjects：用户三门选科；profile：防雷档案
    {color_vision, height, foreign_language, english_score, math_score}；
    major_names：意向专业名列表（专业级优先）——major_restriction 判定集 =
    院校级规则（major_name 为空）+ 专业级规则中 major_name 命中意向专业者，
    专业级规则未命中任何意向专业时跳过（不误杀）。
    返回全部不通过的判定结果；对应档案数据缺失时跳过（不误杀）。
    """
    profile = profile or {}
    results: list[FilterResult] = []

    # 1. 选科要求（不足三科视为未配置，跳过屏蔽）
    if subjects and len(subjects) >= 3:
        for rule in rule_set.get("subject_requirement", []):
            content = rule.get("rule_content") or {}
            requirement = subject_requirement_from_content(content)
            if match_subjects(requirement, subjects) is False:
                results.append(
                    FilterResult(
                        ok=False,
                        dimension="subject_requirement",
                        reason=_subject_reason(content),
                        rule_ref=_rule_ref(rule),
                    )
                )

    # 2. 专业限制（专业级优先：带 major_name 的规则仅当命中意向专业时纳入判定，
    #    未命中任何意向专业时跳过，不误杀；院校级规则不变）
    for rule in rule_set.get("major_restriction", []):
        content = rule.get("rule_content") or {}
        rule_key = rule.get("rule_key") or ""
        major_name = content.get("major_name") or _major_from_key(rule_key)
        if major_name and not _major_hit(major_name, major_names):
            continue
        prefix = f"{major_name}：" if major_name else ""
        if rule_key.startswith("single_score-"):
            subject = content.get("subject")
            field = _SINGLE_SCORE_FIELDS.get(subject)
            if not field:
                continue  # 语文/外语等无档案成绩字段，无法判定
            score = profile.get(field)
            if score is None:
                continue
            min_score = content.get("min_score")
            if min_score is not None and score < min_score:
                results.append(
                    FilterResult(
                        ok=False,
                        dimension="single_score",
                        reason=f"{prefix}{subject}成绩 {score} 分低于章程要求 {min_score} 分",
                        rule_ref=_rule_ref(rule),
                    )
                )
        elif rule_key == "language" or rule_key.startswith("language:"):
            language = profile.get("foreign_language")
            if language and content.get("restrict") and content.get("language") != language:
                results.append(
                    FilterResult(
                        ok=False,
                        dimension="language",
                        reason=(
                            f"{prefix}章程限 {content.get('language')} 语种考生，"
                            f"档案语种为 {language}"
                        ),
                        rule_ref=_rule_ref(rule),
                    )
                )
        elif rule_key == "health" or rule_key.startswith("health:"):
            # 色觉：档案与规则同值受限；色盲比色弱更严重，同样受限
            color_rule = content.get("color_vision")
            color = profile.get("color_vision")
            if color_rule and color:
                blocked = color == color_rule or (color == "色盲" and color_rule == "色弱")
                if blocked:
                    results.append(
                        FilterResult(
                            ok=False,
                            dimension="health",
                            reason=(
                                f"{prefix}章程规定{color_rule}考生"
                                f"{content.get('action', '不予录取')}，档案色觉为 {color}"
                            ),
                            rule_ref=_rule_ref(rule),
                        )
                    )
            # 身高
            min_cm = content.get("min_height_cm")
            height = _parse_height(profile.get("height"))
            if min_cm and height is not None and height < min_cm:
                results.append(
                    FilterResult(
                        ok=False,
                        dimension="health",
                        reason=f"{prefix}身高 {height}cm 低于章程要求 {min_cm}cm",
                        rule_ref=_rule_ref(rule),
                    )
                )
    return results


# ---- 三、专业选科校验 check_major_subjects ----


def _sg_requirement_reason(requirement: dict) -> str:
    """选科要求集合 → 可读理由（供 check_major_subjects 追溯）。"""
    parts: list[str] = []
    if requirement["must"]:
        parts.append("须选考 " + "、".join(sorted(requirement["must"])))
    for group in requirement["any_of"]:
        parts.append("、".join(sorted(group)) + " 中须选考其一")
    return "；".join(parts) or "不限选科"


def check_major_subjects(major_rows: list, user_subjects: set[str] | None) -> list[dict]:
    """score_special 专业选科校验：复用 subjects.parse_sg_requirement + match_subjects。

    major_rows：专业行（dict 或 ORM 行，含 spname/sg_info/sg_sxk 字段）；
    返回不匹配专业列表 [{major, sg_info, reason}]，sg_info 原文可追溯；
    要求缺失（parse 返 None）或用户未配置选科（不足三科）不判不匹配。
    """
    mismatches: list[dict] = []
    for row in major_rows:
        spname = _get(row, "spname") or _get(row, "special_name")
        sg_info = _get(row, "sg_info")
        sg_sxk = _get(row, "sg_sxk")
        requirement = parse_sg_requirement(sg_info, sg_sxk)
        if requirement is None:
            continue  # 要求缺失：待确认，不判不匹配
        if match_subjects(requirement, user_subjects) is False:
            mismatches.append(
                {
                    "major": spname,
                    "sg_info": sg_info or "",
                    "reason": _sg_requirement_reason(requirement),
                }
            )
    return mismatches


def major_matches_intent(spname: str | None, major_names: list[str] | None) -> bool:
    """招生专业名是否命中意向专业（双向包含 + "XX类"前缀），供专业筛选复用。"""
    if not spname or not major_names:
        return False
    for name in major_names:
        if name in spname or spname in name:
            return True
        if name.endswith("类") and name[:-1] in spname:
            return True
    return False


# ---- 四、投档模拟（参考口径，非官方投档系统复刻）----


def simulate_bidding(
    rank: int,
    plan_items: list,
    school_mins: dict[int, int] | None = None,
    mode: str | None = "平行志愿",
) -> dict:
    """平行志愿一轮参考模拟出档。

    plan_items：按志愿顺序的项（每项含 school_id/school_name，可带 min_section 快照）。
    school_mins：{school_id: min_section}，缺省回退项内 min_section 快照。
    平行志愿：按志愿顺序找第一个"考生位次 ≤ 该校 min_section"的志愿即出档；
    顺序志愿：仅按第一志愿优先模拟。返回 None 出档即 unmatched。
    """
    items = list(plan_items)
    if not items:
        return {
            "matched_index": None,
            "school": None,
            "matched_min_section": None,
            "unmatched": True,
            "note": "志愿表为空",
        }
    note = None
    if mode and "顺序" in mode:
        items = items[:1]
        note = "顺序志愿模式：仅按第一志愿优先模拟"
    school_mins = school_mins or {}
    for idx, item in enumerate(items):
        school_id = _get(item, "school_id")
        min_section = school_mins.get(school_id) if school_id is not None else None
        if not min_section:
            min_section = _get(item, "min_section")
        if not min_section:
            continue
        if rank <= min_section:
            return {
                "matched_index": idx,
                "school": _get(item, "school_name") or school_id,
                "matched_min_section": min_section,
                "unmatched": False,
                "note": note,
            }
    return {
        "matched_index": None,
        "school": None,
        "matched_min_section": None,
        "unmatched": True,
        "note": note or "参考模拟：所有志愿位次均未达线",
    }


# ---- 五、志愿结构校验 ----


def validate_plan_structure(
    items: list, batch_rule: dict | None, province_mode: dict | None
) -> list[dict]:
    """志愿数上限与调剂约束校验（health.py 升级合并用）。

    batch_rule：load_rules 的 batch_rule 规则（volunteer_max/adjust 优先）；
    province_mode：{"mode", "volunteer_max"} seed 兜底。
    "专业组模式"判定取 province_mode.mode（院校专业组），batch_rule.mode 为投档模式（平行/顺序）。
    返回 [{level, code, message}]，level ∈ {error, warning}。
    """
    checks: list[dict] = []
    volunteer_max: int | None = None
    adjust_risk = False
    if batch_rule:
        content = batch_rule.get("rule_content") or {}
        volunteer_max = content.get("volunteer_max")
        adjust = content.get("adjust") or {}
        adjust_risk = bool(adjust.get("risk"))
    group_mode: str | None = None
    if province_mode:
        if volunteer_max is None:
            volunteer_max = province_mode.get("volunteer_max")
        group_mode = province_mode.get("mode")

    # 1. ERROR 志愿数超上限（batch_rule.volunteer_max 优先，province_mode 兜底）
    if volunteer_max and len(items) > volunteer_max:
        checks.append(
            {
                "level": "error",
                "code": "over_limit",
                "message": f"志愿数 {len(items)} 超出本省上限 {volunteer_max} 个",
            }
        )

    # 2. 调剂约束：专业组模式且非保底志愿不服从调剂
    if group_mode and "专业组" in group_mode:
        no_adjust = [
            idx + 1
            for idx, item in enumerate(items)
            if _get(item, "adjust") is False and (_get(item, "probability") or 0) < 90
        ]
        if no_adjust:
            nums = "、".join(map(str, no_adjust))
            if adjust_risk:
                # 章程明文"不服从调剂退档" → 升级 ERROR
                checks.append(
                    {
                        "level": "error",
                        "code": "no_adjust",
                        "message": f"第 {nums} 志愿选择不服从调剂，章程明确不服从调剂将退档",
                    }
                )
            else:
                checks.append(
                    {
                        "level": "warning",
                        "code": "no_adjust",
                        "message": f"第 {nums} 志愿选择不服从调剂，院校专业组模式下存在退档风险",
                    }
                )
    return checks
