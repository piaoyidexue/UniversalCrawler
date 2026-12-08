"""志愿方案服务：方案 CRUD、志愿项管理、一键理顺、体检与分享。

单用户系统（auth 单 admin 账号），方案无 user_id；防雷档案为单行表 id=1。
session_factory 可注入（测试用 NullPool 工厂隔离事件循环），同 GaokaoSyncService。
"""

import json
import secrets

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from crawler.advisor.constants import TYPE_ID_NAMES, TYPE_TO_LOCAL_TYPE
from crawler.advisor.export import build_export_xlsx
from crawler.advisor.health import check_plan_health
from crawler.advisor.policy_engine import (
    check_major_subjects,
    hard_filter,
    load_rules,
    major_matches_intent,
    simulate_bidding,
)
from crawler.gaokao.models import GaokaoVolunteerItem, GaokaoVolunteerPlan
from crawler.storage.postgres import session_factory as default_session_factory

_PLAN_COLS = (
    "id, name, province_id, province_name, type_id, score, rank, "
    "share_token, created_at, updated_at"
)
_PLAN_LIST_SQL = (
    "SELECT p.id, p.name, p.province_id, p.province_name, p.type_id, p.score, "
    "p.rank, p.share_token, p.created_at, p.updated_at, COUNT(i.id) AS item_count "
    "FROM gaokao_volunteer_plan p "
    "LEFT JOIN gaokao_volunteer_item i ON i.plan_id = p.id "
    "GROUP BY p.id ORDER BY p.id DESC"
)
_ITEM_COLS = (
    "id, plan_id, sort_order, school_id, school_name, code_enroll, "
    "special_group, major_names, adjust, probability, tag, min_section"
)
_PROFILE_COLS = (
    "id, color_vision, height, foreign_language, english_score, math_score, "
    "tuition_limit, subject1, subject2, subject3, updated_at"
)


class PlanNotFoundError(Exception):
    """方案不存在。"""


class PlanValidationError(Exception):
    """方案/志愿项参数不合法。"""


def _clean_major_names(raw) -> list[str]:
    """意向专业名列表清洗：非空去重字符串列表（JSONB list[str] 落库口径）。"""
    if not raw:
        return []
    names: list[str] = []
    for value in raw:
        name = str(value or "").strip()
        if name and name not in names:
            names.append(name)
    return names


class PlanService:
    """志愿方案与志愿项管理（全部方法自管会话事务）。"""

    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession] | None = None,
    ) -> None:
        self._session_factory = session_factory or default_session_factory

    # ---- 方案 CRUD ----

    async def list_plans(self) -> list[dict]:
        async with self._session_factory() as session:
            rows = (await session.execute(text(_PLAN_LIST_SQL))).fetchall()
        return [dict(r._mapping) for r in rows]

    async def create_plan(self, payload: dict) -> dict:
        name = (payload.get("name") or "").strip()
        if not name:
            raise PlanValidationError("方案名称不能为空")
        if len(name) > 100:
            raise PlanValidationError("方案名称过长（100 字符内）")
        async with self._session_factory() as session:
            plan = GaokaoVolunteerPlan(
                name=name,
                province_id=payload.get("province_id"),
                province_name=payload.get("province_name"),
                type_id=payload.get("type_id"),
                score=payload.get("score"),
                rank=payload.get("rank"),
            )
            session.add(plan)
            await session.commit()
            await session.refresh(plan)
            plan_id = plan.id
        return await self.get_plan(plan_id)

    async def get_plan(self, plan_id: int) -> dict:
        async with self._session_factory() as session:
            plan = (
                await session.execute(
                    text(f"SELECT {_PLAN_COLS} FROM gaokao_volunteer_plan WHERE id = :id"),
                    {"id": plan_id},
                )
            ).fetchone()
            if plan is None:
                raise PlanNotFoundError(f"plan {plan_id} not found")
            items = (
                await session.execute(
                    text(
                        f"SELECT {_ITEM_COLS} FROM gaokao_volunteer_item "
                        "WHERE plan_id = :id ORDER BY sort_order ASC, id ASC"
                    ),
                    {"id": plan_id},
                )
            ).fetchall()
        result = dict(plan._mapping)
        result["items"] = [dict(r._mapping) for r in items]
        result["type_name"] = (
            TYPE_ID_NAMES.get(result["type_id"], f"科类{result['type_id']}")
            if result["type_id"] is not None
            else None
        )
        return result

    async def update_plan(self, plan_id: int, payload: dict) -> dict:
        updatable = {
            "name",
            "province_id",
            "province_name",
            "type_id",
            "score",
            "rank",
        }
        fields = {k: v for k, v in payload.items() if k in updatable and v is not None}
        if "name" in fields:
            name = (fields["name"] or "").strip()
            if not name:
                raise PlanValidationError("方案名称不能为空")
            fields["name"] = name
        if not fields:
            raise PlanValidationError("无有效更新字段")
        async with self._session_factory() as session:
            exists = (
                await session.execute(
                    text("SELECT 1 FROM gaokao_volunteer_plan WHERE id = :id"),
                    {"id": plan_id},
                )
            ).fetchone()
            if exists is None:
                raise PlanNotFoundError(f"plan {plan_id} not found")
            assignments = ", ".join(f"{k} = :{k}" for k in fields)
            await session.execute(
                text(
                    f"UPDATE gaokao_volunteer_plan SET {assignments}, updated_at = now() "
                    "WHERE id = :id"
                ),
                {**fields, "id": plan_id},
            )
            await session.commit()
        return await self.get_plan(plan_id)

    async def delete_plan(self, plan_id: int) -> None:
        async with self._session_factory() as session:
            result = await session.execute(
                text("DELETE FROM gaokao_volunteer_plan WHERE id = :id"),
                {"id": plan_id},
            )
            await session.commit()
            if result.rowcount == 0:
                raise PlanNotFoundError(f"plan {plan_id} not found")

    # ---- 志愿项 ----

    async def add_items(self, plan_id: int, items: list[dict]) -> list[dict]:
        """批量加入志愿项（尾插 sort_order）。

        校验：院校存在于 gaokao_college；同方案同校同组去重（已存在则跳过）。
        """
        if not items:
            raise PlanValidationError("志愿项列表不能为空")
        async with self._session_factory() as session:
            plan_row = (
                await session.execute(
                    text("SELECT id FROM gaokao_volunteer_plan WHERE id = :id"),
                    {"id": plan_id},
                )
            ).fetchone()
            if plan_row is None:
                raise PlanNotFoundError(f"plan {plan_id} not found")
            existing = {
                (r[0], r[1] or "")
                for r in (
                    await session.execute(
                        text(
                            "SELECT school_id, COALESCE(special_group, '') "
                            "FROM gaokao_volunteer_item WHERE plan_id = :id"
                        ),
                        {"id": plan_id},
                    )
                ).fetchall()
            }
            max_order = (
                await session.execute(
                    text(
                        "SELECT COALESCE(MAX(sort_order), 0) FROM gaokao_volunteer_item "
                        "WHERE plan_id = :id"
                    ),
                    {"id": plan_id},
                )
            ).scalar_one()
            added: list[GaokaoVolunteerItem] = []
            order = max_order
            for entry in items:
                school_id = entry.get("school_id")
                if school_id is None:
                    raise PlanValidationError("志愿项缺少 school_id")
                raw_names = entry.get("major_names")
                if raw_names is not None and not isinstance(raw_names, list):
                    raise PlanValidationError("major_names 必须为列表")
                group = (entry.get("special_group") or "").strip() or None
                if (school_id, group or "") in existing:
                    continue
                school = (
                    await session.execute(
                        text("SELECT name, code_enroll FROM gaokao_college WHERE school_id = :sid"),
                        {"sid": school_id},
                    )
                ).fetchone()
                if school is None:
                    raise PlanValidationError(f"院校 {school_id} 不存在于院校库")
                order += 1
                item = GaokaoVolunteerItem(
                    plan_id=plan_id,
                    sort_order=order,
                    school_id=school_id,
                    school_name=school[0],
                    code_enroll=school[1],
                    special_group=group,
                    major_names=_clean_major_names(raw_names),
                    adjust=bool(entry.get("adjust", True)),
                    probability=entry.get("probability"),
                    tag=entry.get("tag"),
                    min_section=entry.get("min_section"),
                )
                session.add(item)
                existing.add((school_id, group or ""))
                added.append(item)
            await session.commit()
            for item in added:
                await session.refresh(item)
        return [
            {
                "id": item.id,
                "plan_id": item.plan_id,
                "sort_order": item.sort_order,
                "school_id": item.school_id,
                "school_name": item.school_name,
                "code_enroll": item.code_enroll,
                "special_group": item.special_group,
                "major_names": item.major_names or [],
                "adjust": item.adjust,
                "probability": item.probability,
                "tag": item.tag,
                "min_section": item.min_section,
            }
            for item in added
        ]

    async def update_item(self, plan_id: int, item_id: int, payload: dict) -> dict:
        """更新志愿项：adjust/special_group/概率快照/上移下移（move: up|down）。"""
        move = payload.get("move")
        if move not in (None, "up", "down"):
            raise PlanValidationError("move 仅支持 up/down")
        async with self._session_factory() as session:
            item = (
                await session.execute(
                    text(
                        f"SELECT {_ITEM_COLS} FROM gaokao_volunteer_item "
                        "WHERE id = :id AND plan_id = :plan"
                    ),
                    {"id": item_id, "plan": plan_id},
                )
            ).fetchone()
            if item is None:
                raise PlanNotFoundError(f"item {item_id} not found")
            item_map = dict(item._mapping)
            if move is not None:
                await self._swap_order(session, plan_id, item_map, move)
            else:
                fields: dict = {}
                for key in (
                    "adjust",
                    "special_group",
                    "major_names",
                    "probability",
                    "tag",
                    "min_section",
                ):
                    if key in payload and payload[key] is not None:
                        fields[key] = payload[key]
                if "major_names" in fields:
                    if not isinstance(fields["major_names"], list):
                        raise PlanValidationError("major_names 必须为列表")
                    fields["major_names"] = _clean_major_names(fields["major_names"])
                if not fields:
                    raise PlanValidationError("无有效更新字段")
                # major_names 为 JSONB 列：asyncpg 不编码 list，先 json.dumps 后 CAST 落库
                assignments = ", ".join(
                    f"{k} = CAST(:{k} AS JSONB)" if k == "major_names" else f"{k} = :{k}"
                    for k in fields
                )
                params = {**fields, "id": item_id}
                if "major_names" in params:
                    params["major_names"] = json.dumps(params["major_names"])
                await session.execute(
                    text(f"UPDATE gaokao_volunteer_item SET {assignments} WHERE id = :id"),
                    params,
                )
            await session.commit()
            updated = (
                await session.execute(
                    text(f"SELECT {_ITEM_COLS} FROM gaokao_volunteer_item WHERE id = :id"),
                    {"id": item_id},
                )
            ).fetchone()
        return dict(updated._mapping)

    async def _swap_order(
        self, session: AsyncSession, plan_id: int, item_map: dict, move: str
    ) -> None:
        """与相邻志愿项交换 sort_order。"""
        if move == "up":
            neighbor = (
                await session.execute(
                    text(
                        "SELECT id, sort_order FROM gaokao_volunteer_item "
                        "WHERE plan_id = :plan AND sort_order < :order "
                        "ORDER BY sort_order DESC LIMIT 1"
                    ),
                    {"plan": plan_id, "order": item_map["sort_order"]},
                )
            ).fetchone()
        else:
            neighbor = (
                await session.execute(
                    text(
                        "SELECT id, sort_order FROM gaokao_volunteer_item "
                        "WHERE plan_id = :plan AND sort_order > :order "
                        "ORDER BY sort_order ASC LIMIT 1"
                    ),
                    {"plan": plan_id, "order": item_map["sort_order"]},
                )
            ).fetchone()
        if neighbor is None:
            raise PlanValidationError("已在边界，无法移动")
        # 三步临时值交换：PG 逐行验证 UNIQUE(plan_id, sort_order)，先把当前项
        # 置为负 id（不与任何正常序号冲突），再交换（同一事务内 commit，异常整体回滚）
        await session.execute(
            text("UPDATE gaokao_volunteer_item SET sort_order = :tmp WHERE id = :a"),
            {"tmp": -item_map["id"], "a": item_map["id"]},
        )
        await session.execute(
            text("UPDATE gaokao_volunteer_item SET sort_order = :my_order WHERE id = :neighbor_id"),
            {"my_order": item_map["sort_order"], "neighbor_id": neighbor[0]},
        )
        await session.execute(
            text("UPDATE gaokao_volunteer_item SET sort_order = :neighbor_order WHERE id = :a"),
            {"neighbor_order": neighbor[1], "a": item_map["id"]},
        )

    async def delete_item(self, plan_id: int, item_id: int) -> None:
        async with self._session_factory() as session:
            result = await session.execute(
                text("DELETE FROM gaokao_volunteer_item WHERE id = :id AND plan_id = :plan"),
                {"id": item_id, "plan": plan_id},
            )
            await session.commit()
            if result.rowcount == 0:
                raise PlanNotFoundError(f"item {item_id} not found")

    async def sort_plan(self, plan_id: int) -> dict:
        """一键理顺：按 min_section 升序（缺失排尾、同分按 probability 升序）重写 sort_order。"""
        async with self._session_factory() as session:
            items = (
                await session.execute(
                    text(
                        f"SELECT {_ITEM_COLS} FROM gaokao_volunteer_item "
                        "WHERE plan_id = :id ORDER BY sort_order ASC, id ASC"
                    ),
                    {"id": plan_id},
                )
            ).fetchall()
            if not items:
                raise PlanNotFoundError(f"plan {plan_id} not found")
            # 位次升序 = 录取难度从高到低（冲在前保在后）
            ordered = sorted(
                items,
                key=lambda r: (
                    r.min_section is None,
                    r.min_section if r.min_section is not None else 0,
                    r.probability is None,
                    r.probability if r.probability is not None else 0,
                    r.id,
                ),
            )
            # 先把全部项置为负 id 临时值（PG 逐行验证 UNIQUE，直接改序号会中间态冲突）
            for row in items:
                await session.execute(
                    text("UPDATE gaokao_volunteer_item SET sort_order = :tmp WHERE id = :id"),
                    {"tmp": -row.id, "id": row.id},
                )
            for order, row in enumerate(ordered, start=1):
                await session.execute(
                    text("UPDATE gaokao_volunteer_item SET sort_order = :o WHERE id = :id"),
                    {"o": order, "id": row.id},
                )
            await session.commit()
        return await self.get_plan(plan_id)

    async def health(self, plan_id: int) -> dict:
        """体检：mode/volunteer_max 取自省份投档模式，章程规则见 advisor.health；

        专业级检查（major P1）：意向专业选科 vs 用户选科（ERROR）+ 专业级章程限制（WARNING）。
        """
        async with self._session_factory() as session:
            plan = (
                await session.execute(
                    text(
                        "SELECT province_id, province_name, type_id FROM gaokao_volunteer_plan "
                        "WHERE id = :id"
                    ),
                    {"id": plan_id},
                )
            ).fetchone()
            if plan is None:
                raise PlanNotFoundError(f"plan {plan_id} not found")
            mode_row = None
            if plan[0] is not None:
                mode_row = (
                    await session.execute(
                        text(
                            "SELECT mode, volunteer_max, has_adjust "
                            "FROM gaokao_province_mode WHERE province_id = :p"
                        ),
                        {"p": plan[0]},
                    )
                ).fetchone()
            if mode_row is None and plan[1]:
                mode_row = (
                    await session.execute(
                        text(
                            "SELECT mode, volunteer_max, has_adjust "
                            "FROM gaokao_province_mode WHERE province_name = :p"
                        ),
                        {"p": plan[1]},
                    )
                ).fetchone()
            if mode_row is None:
                return {
                    "score": None,
                    "checks": [],
                    "notes": ["省份投档模式未配置，无法体检"],
                }
            items = (
                await session.execute(
                    text(
                        "SELECT sort_order, min_section, probability, adjust, tag, "
                        "school_id, school_name, major_names "
                        "FROM gaokao_volunteer_item WHERE plan_id = :id "
                        "ORDER BY sort_order ASC"
                    ),
                    {"id": plan_id},
                )
            ).fetchall()
            item_dicts = [dict(r._mapping) for r in items]
            # 章程批次规则（志愿数/调剂风险）优先，province_mode seed 兜底
            batch_rule = None
            rules = await load_rules(session, plan[0], None, None)
            batch_rules = rules.get("batch_rule") or []
            if batch_rules:
                batch_rule = batch_rules[0]
            # 专业级检查：意向专业选科 + 专业级章程限制（计入体检评分）
            major_checks = await self._major_health_checks(session, plan[0], plan[2], item_dicts)
        mode, volunteer_max, has_adjust = mode_row
        result = check_plan_health(
            item_dicts, mode, volunteer_max, batch_rule, extra_checks=major_checks
        )
        result["mode"] = mode
        result["volunteer_max"] = volunteer_max
        result["has_adjust"] = has_adjust
        result["item_count"] = len(item_dicts)
        return result

    async def _major_health_checks(
        self,
        session: AsyncSession,
        province_id: int | None,
        type_id: int | None,
        items: list[dict],
    ) -> list[dict]:
        """专业级体检检查项（major P1）。

        1. 意向专业选科校验（ERROR）：score_special 该省科类最新年 sg_info/sg_sxk
           vs 防雷档案三科，不匹配的意向专业逐条报错（sg_info 原文可追溯）；
        2. 专业级章程限制（WARNING）：校/省规则 hard_filter（专业级优先，未命中
           意向专业跳过不误杀），不通过逐条警示（rule_ref 可追溯）。
        """
        profile_row = (
            await session.execute(
                text(f"SELECT {_PROFILE_COLS} FROM gaokao_user_profile WHERE id = 1")
            )
        ).fetchone()
        profile = dict(profile_row._mapping) if profile_row is not None else {}
        user_subjects = {
            s
            for s in (profile.get("subject1"), profile.get("subject2"), profile.get("subject3"))
            if s
        } or None
        province_name = None
        if province_id is not None:
            province_name = (
                await session.execute(
                    text("SELECT province_name FROM gaokao_province_mode WHERE province_id = :p"),
                    {"p": province_id},
                )
            ).scalar_one_or_none()
        local_type = TYPE_TO_LOCAL_TYPE.get(type_id) if type_id is not None else None
        checks: list[dict] = []
        rules_cache: dict[int, dict] = {}
        for item in items:
            major_names = _clean_major_names(item.get("major_names"))
            if not major_names:
                continue
            school_id = item.get("school_id")
            school_name = item.get("school_name") or f"院校{school_id}"
            # 1) score_special 选科校验（该省科类最新年）
            if province_name is not None:
                spec_rows = await self._fetch_score_special_rows(
                    session, school_id, province_name, local_type
                )
                for mismatch in check_major_subjects(spec_rows, user_subjects):
                    if not major_matches_intent(mismatch["major"], major_names):
                        continue
                    checks.append(
                        {
                            "level": "error",
                            "code": "major_subject",
                            "message": (
                                f"{school_name} 意向专业「{mismatch['major']}」选科不匹配："
                                f"{mismatch['reason']}"
                                f"（要求原文：{mismatch['sg_info'] or '未注明'}）"
                            ),
                        }
                    )
            # 2) 专业级章程限制 hard_filter（专业级优先）
            rules = rules_cache.get(school_id)
            if rules is None:
                rules = await load_rules(session, province_id, school_id, None)
                rules_cache[school_id] = rules
            for failure in hard_filter(user_subjects, profile, rules, major_names):
                checks.append(
                    {
                        "level": "warning",
                        "code": "major_restriction",
                        "message": f"{school_name}：{failure.reason}",
                        "rule_ref": failure.rule_ref,
                    }
                )
        return checks

    async def _fetch_score_special_rows(
        self,
        session: AsyncSession,
        school_id: int,
        province_name: str,
        local_type: str | None,
    ) -> list[dict]:
        """该校该省（科类）最新年 score_special 专业行（spname/sg_info/sg_sxk）。"""
        params: dict = {"sid": school_id, "prov": province_name}
        type_sql = ""
        if local_type:
            type_sql = "AND local_type_name = :lt"
            params["lt"] = local_type
        rows = (
            await session.execute(
                text(
                    "SELECT spname, sg_info, sg_sxk FROM gaokao_score_special "
                    "WHERE school_id = :sid AND local_province_name = :prov "
                    f"{type_sql} AND year = (SELECT MAX(year) FROM gaokao_score_special "
                    f"WHERE school_id = :sid AND local_province_name = :prov {type_sql})"
                ),
                params,
            )
        ).fetchall()
        return [dict(r._mapping) for r in rows]

    async def simulate_plan(self, plan_id: int) -> dict:
        """投档模拟（参考口径，非官方投档系统复刻）：按志愿顺序找第一个位次达线志愿。

        min_section 取该校该省该科类最新年本科批投档线位次（快照兜底）；
        章程 batch_rule.mode 决定平行/顺序志愿模拟口径。
        """
        plan = await self.get_plan(plan_id)
        rank = plan.get("rank")
        if rank is None:
            raise PlanValidationError("方案缺少诊断位次，无法模拟出档")
        items = plan["items"]
        if not items:
            raise PlanValidationError("志愿表为空，无法模拟出档")
        province_id = plan.get("province_id")
        if province_id is None:
            raise PlanValidationError("方案缺少省份，无法模拟出档")
        school_ids = [it["school_id"] for it in items]
        async with self._session_factory() as session:
            province_name = (
                await session.execute(
                    text("SELECT province_name FROM gaokao_province_mode WHERE province_id = :p"),
                    {"p": province_id},
                )
            ).scalar_one_or_none()
            if province_name is None:
                raise PlanValidationError("省份投档模式未配置，无法模拟出档")
            max_year = (
                await session.execute(
                    text(
                        "SELECT MAX(year) FROM gaokao_score_province "
                        "WHERE local_province_name = :prov"
                    ),
                    {"prov": province_name},
                )
            ).scalar_one_or_none()
            school_mins: dict[int, int] = {}
            if max_year is not None:
                placeholders = ",".join(f":sid{i}" for i in range(len(school_ids)))
                sql = (
                    "SELECT school_id, MIN(min_section) FROM gaokao_score_province "
                    f"WHERE school_id IN ({placeholders}) "
                    "AND local_province_name = :prov AND year = :year "
                    "AND (local_batch_name IS NULL OR "
                    "     (local_batch_name NOT LIKE '%专科%' "
                    "      AND local_batch_name NOT LIKE '%二段%')) "
                    "AND min_section IS NOT NULL AND min_section > 0 "
                )
                params: dict = {
                    **{f"sid{i}": sid for i, sid in enumerate(school_ids)},
                    "prov": province_name,
                    "year": max_year,
                }
                local_type = TYPE_TO_LOCAL_TYPE.get(plan.get("type_id"))
                if local_type:
                    sql += "AND local_type_name = :local_type "
                    params["local_type"] = local_type
                sql += "GROUP BY school_id"
                rows = (await session.execute(text(sql), params)).fetchall()
                school_mins = {r[0]: r[1] for r in rows}
            # 章程批次规则决定平行/顺序志愿模拟口径
            rules = await load_rules(session, province_id, None, None)
            batch_rules = rules.get("batch_rule") or []
            mode = None
            if batch_rules:
                mode = (batch_rules[0].get("rule_content") or {}).get("mode")
        result = simulate_bidding(rank, items, school_mins, mode)
        result["reference"] = True  # 参考口径标注（前端展示"参考模拟"）
        result["rank"] = rank
        result["data_year"] = max_year
        return result

    # ---- 导出与分享 ----

    async def export_plan(self, plan_id: int) -> tuple[bytes, str]:
        """官方格式导出：返回 (xlsx 字节流, 文件名)。"""
        plan = await self.get_plan(plan_id)
        mode = "院校+专业"
        async with self._session_factory() as session:
            if plan.get("province_id") is not None:
                row = (
                    await session.execute(
                        text("SELECT mode FROM gaokao_province_mode WHERE province_id = :p"),
                        {"p": plan["province_id"]},
                    )
                ).fetchone()
                if row is not None:
                    mode = row[0]
        buffer = build_export_xlsx(plan, mode, plan["items"])
        filename = f"志愿表_{plan['name']}_{mode}.xlsx"
        return buffer.getvalue(), filename

    async def create_share(self, plan_id: int) -> str:
        token = secrets.token_urlsafe(16)
        async with self._session_factory() as session:
            result = await session.execute(
                text(
                    "UPDATE gaokao_volunteer_plan SET share_token = :t, "
                    "updated_at = now() WHERE id = :id"
                ),
                {"t": token, "id": plan_id},
            )
            await session.commit()
            if result.rowcount == 0:
                raise PlanNotFoundError(f"plan {plan_id} not found")
        return token

    async def get_shared_plan(self, token: str) -> dict | None:
        """公开分享读取（不鉴权）：方案 + 志愿项 + 诊断摘要 + 体检结论。"""
        async with self._session_factory() as session:
            plan = (
                await session.execute(
                    text(f"SELECT {_PLAN_COLS} FROM gaokao_volunteer_plan WHERE share_token = :t"),
                    {"t": token},
                )
            ).fetchone()
            if plan is None:
                return None
            items = (
                await session.execute(
                    text(
                        f"SELECT {_ITEM_COLS} FROM gaokao_volunteer_item "
                        "WHERE plan_id = :id ORDER BY sort_order ASC, id ASC"
                    ),
                    {"id": plan[0]},
                )
            ).fetchall()
            # 体检结论：模式/上限取自省份投档模式（province_id 优先，province_name 兜底）
            # plan 列序见 _PLAN_COLS：id, name, province_id, province_name, ...
            mode_row = None
            if plan[2] is not None:
                mode_row = (
                    await session.execute(
                        text(
                            "SELECT mode, volunteer_max, has_adjust "
                            "FROM gaokao_province_mode WHERE province_id = :p"
                        ),
                        {"p": plan[2]},
                    )
                ).fetchone()
            if mode_row is None and plan[3]:
                mode_row = (
                    await session.execute(
                        text(
                            "SELECT mode, volunteer_max, has_adjust "
                            "FROM gaokao_province_mode WHERE province_name = :p"
                        ),
                        {"p": plan[3]},
                    )
                ).fetchone()
        result = dict(plan._mapping)
        result.pop("share_token", None)
        item_dicts = [dict(r._mapping) for r in items]
        result["items"] = item_dicts
        result["type_name"] = (
            TYPE_ID_NAMES.get(result["type_id"], f"科类{result['type_id']}")
            if result["type_id"] is not None
            else None
        )
        if mode_row is not None:
            mode, volunteer_max, has_adjust = mode_row
            health = check_plan_health(item_dicts, mode, volunteer_max)
            health["mode"] = mode
            health["volunteer_max"] = volunteer_max
            health["has_adjust"] = has_adjust
            health["item_count"] = len(item_dicts)
            result["health"] = health
        return result

    # ---- 防雷档案（单行 id=1）----

    async def get_profile(self) -> dict:
        async with self._session_factory() as session:
            row = (
                await session.execute(
                    text(f"SELECT {_PROFILE_COLS} FROM gaokao_user_profile WHERE id = 1")
                )
            ).fetchone()
        return dict(row._mapping) if row is not None else {}

    async def update_profile(self, payload: dict) -> dict:
        updatable = {
            "color_vision",
            "height",
            "foreign_language",
            "english_score",
            "math_score",
            "tuition_limit",
            "subject1",
            "subject2",
            "subject3",
        }
        fields = {k: v for k, v in payload.items() if k in updatable and v is not None}
        async with self._session_factory() as session:
            if fields:
                assignments = ", ".join(f"{k} = :{k}" for k in fields)
                await session.execute(
                    text(
                        f"UPDATE gaokao_user_profile SET {assignments}, "
                        "updated_at = now() WHERE id = 1"
                    ),
                    fields,
                )
            await session.commit()
        return await self.get_profile()


service = PlanService()
