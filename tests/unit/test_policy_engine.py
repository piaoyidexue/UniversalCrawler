"""招生政策规则引擎单元测试（load_rules 用假会话，其余纯函数无 DB 依赖）。"""

import asyncio

from crawler.advisor.policy_engine import (
    check_major_subjects,
    hard_filter,
    load_rules,
    simulate_bidding,
    subject_requirement_from_content,
    validate_plan_structure,
)
from crawler.gaokao.models import GaokaoPolicyRule


def _rule(
    policy_type="subject_requirement",
    rule_key="subject",
    school_id=None,
    province_id=None,
    year=None,
    content=None,
    doc_id=7,
):
    return GaokaoPolicyRule(
        policy_type=policy_type,
        policy_name="测试规则",
        rule_key=rule_key,
        rule_content=content or {},
        effective_year=year,
        school_id=school_id,
        province_id=province_id,
        source_document_id=doc_id,
        confidence=0.9,
        review_status=0,
    )


class _FakeScalars:
    def __init__(self, rows):
        self._rows = rows

    def all(self):
        return self._rows


class _FakeResult:
    def __init__(self, rows):
        self._scalars = _FakeScalars(rows)

    def scalars(self):
        return self._scalars


class _FakeSession:
    def __init__(self, rows):
        self._rows = rows

    async def execute(self, stmt):
        return _FakeResult(self._rows)


def _run_load(rows, province_id, school_id, year=None):
    return asyncio.run(load_rules(_FakeSession(rows), province_id, school_id, year))


class TestLoadRules:
    def test_university_overrides_others(self):
        rows = [
            _rule(year=2023, content={"mode": "all", "subjects": ["物理"]}),
            _rule(province_id=13, year=2024, content={"mode": "all", "subjects": ["化学"]}),
            _rule(school_id=100, year=2024, content={"mode": "any_of", "subjects": ["生物"]}),
        ]
        grouped = _run_load(rows, 13, 100)
        rule = grouped["subject_requirement"][0]
        assert rule["level"] == "university"
        assert rule["school_id"] == 100
        assert rule["rule_content"]["subjects"] == ["生物"]

    def test_provincial_overrides_national(self):
        rows = [
            _rule(year=2023, content={"mode": "all", "subjects": ["物理"]}),
            _rule(province_id=13, year=2024, content={"mode": "all", "subjects": ["化学"]}),
        ]
        rule = _run_load(rows, 13, None)["subject_requirement"][0]
        assert rule["level"] == "provincial"

    def test_same_level_latest_year(self):
        rows = [
            _rule(school_id=100, year=2023, content={"mode": "all", "subjects": ["物理"]}),
            _rule(school_id=100, year=2025, content={"mode": "all", "subjects": ["化学"]}),
        ]
        rule = _run_load(rows, None, 100)["subject_requirement"][0]
        assert rule["effective_year"] == 2025

    def test_grouped_by_policy_type(self):
        rows = [
            _rule(policy_type="subject_requirement", rule_key="subject"),
            _rule(policy_type="batch_rule", rule_key="batch", content={"volunteer_max": 45}),
        ]
        grouped = _run_load(rows, None, None)
        assert set(grouped.keys()) == {"subject_requirement", "batch_rule"}


def _rule_set(rule_key, content, doc_id=7):
    return {
        "subject_requirement": [
            {
                "policy_type": "subject_requirement",
                "rule_key": rule_key,
                "rule_content": content,
                "source_document_id": doc_id,
            }
        ]
    }


def _restriction_set(rule_key, content, doc_id=8):
    return {
        "major_restriction": [
            {
                "policy_type": "major_restriction",
                "rule_key": rule_key,
                "rule_content": content,
                "source_document_id": doc_id,
            }
        ]
    }


class TestSubjectRequirementFromContent:
    def test_any_of_mode(self):
        req = subject_requirement_from_content({"mode": "any_of", "subjects": ["化学", "生物"]})
        assert req == {"must": set(), "any_of": [{"化学", "生物"}]}

    def test_all_with_groups(self):
        req = subject_requirement_from_content(
            {"mode": "all", "subjects": ["物理"], "any_of": [["化学", "生物"]]}
        )
        assert req == {"must": {"物理"}, "any_of": [{"化学", "生物"}]}

    def test_empty_subjects(self):
        # "不提科目要求"：空 must + 空 any_of 对任何三科匹配
        req = subject_requirement_from_content({"mode": "all", "subjects": []})
        assert req == {"must": set(), "any_of": []}


class TestHardFilter:
    def test_subject_fail_with_ref(self):
        content = {"mode": "all", "subjects": ["物理"], "quote": "首选物理"}
        results = hard_filter({"历史", "地理", "政治"}, {}, _rule_set("subject", content))
        assert len(results) == 1
        r = results[0]
        assert r.ok is False
        assert r.dimension == "subject_requirement"
        assert "物理" in r.reason
        assert r.rule_ref == {"source_document_id": 7, "quote": "首选物理"}

    def test_subject_ok(self):
        content = {"mode": "all", "subjects": ["物理"]}
        assert hard_filter({"物理", "化学", "生物"}, {}, _rule_set("subject", content)) == []

    def test_subject_any_of(self):
        content = {"mode": "any_of", "subjects": ["化学", "生物"]}
        assert hard_filter({"物理", "化学", "地理"}, {}, _rule_set("subject", content)) == []
        results = hard_filter({"物理", "历史", "地理"}, {}, _rule_set("subject", content))
        assert len(results) == 1

    def test_subject_skipped_when_incomplete(self):
        # 不足三科视为未配置，不误杀
        content = {"mode": "all", "subjects": ["物理"]}
        assert hard_filter({"物理", "化学"}, {}, _rule_set("subject", content)) == []
        assert hard_filter(None, {}, _rule_set("subject", content)) == []

    def test_single_score_below(self):
        content = {"subject": "英语", "min_score": 110, "quote": "英语成绩不低于110分"}
        results = hard_filter(
            {"物理", "化学", "生物"},
            {"english_score": 100},
            _restriction_set("single_score-英语", content),
        )
        assert len(results) == 1
        assert results[0].dimension == "single_score"
        assert "110" in results[0].reason

    def test_single_score_ok_or_missing(self):
        content = {"subject": "英语", "min_score": 110}
        rs = _restriction_set("single_score-英语", content)
        assert hard_filter({"物理", "化学", "生物"}, {"english_score": 115}, rs) == []
        # 档案无单科成绩：跳过不误杀
        assert hard_filter({"物理", "化学", "生物"}, {}, rs) == []

    def test_language_mismatch(self):
        content = {"language": "英语", "restrict": True}
        rs = _restriction_set("language", content)
        results = hard_filter({"物理", "化学", "生物"}, {"foreign_language": "日语"}, rs)
        assert len(results) == 1
        assert results[0].dimension == "language"
        assert hard_filter({"物理", "化学", "生物"}, {"foreign_language": "英语"}, rs) == []
        assert hard_filter({"物理", "化学", "生物"}, {}, rs) == []

    def test_color_vision_severity(self):
        content = {"color_vision": "色弱", "action": "不予录取"}
        rs = _restriction_set("health", content)
        # 同值受限
        assert len(hard_filter(None, {"color_vision": "色弱"}, rs)) == 1
        # 色盲比色弱更严重，同样受限
        assert len(hard_filter(None, {"color_vision": "色盲"}, rs)) == 1
        # 正常不受限
        assert hard_filter(None, {"color_vision": "正常"}, rs) == []
        assert hard_filter(None, {}, rs) == []

    def test_height(self):
        content = {"min_height_cm": 170}
        rs = _restriction_set("health", content)
        results = hard_filter(None, {"height": "165cm"}, rs)
        assert len(results) == 1
        assert results[0].dimension == "health"
        assert hard_filter(None, {"height": "175cm"}, rs) == []
        assert hard_filter(None, {}, rs) == []

    def test_all_pass(self):
        rule_set = {
            "subject_requirement": [
                {
                    "policy_type": "subject_requirement",
                    "rule_key": "subject",
                    "rule_content": {"mode": "all", "subjects": ["物理"]},
                    "source_document_id": 7,
                }
            ],
            "major_restriction": [
                {
                    "policy_type": "major_restriction",
                    "rule_key": "single_score-英语",
                    "rule_content": {"subject": "英语", "min_score": 110},
                    "source_document_id": 8,
                }
            ],
        }
        profile = {"english_score": 120, "foreign_language": "英语", "color_vision": "正常"}
        assert hard_filter({"物理", "化学", "生物"}, profile, rule_set) == []


def _item(school_id, school_name, min_section=None):
    return {"school_id": school_id, "school_name": school_name, "min_section": min_section}


class TestSimulateBidding:
    def test_first_choice_matched(self):
        items = [_item(1, "A校"), _item(2, "B校"), _item(3, "C校")]
        result = simulate_bidding(5000, items, {1: 10000, 2: 6000, 3: 3000})
        assert result["matched_index"] == 0
        assert result["school"] == "A校"
        assert result["unmatched"] is False
        assert result["matched_min_section"] == 10000

    def test_middle_choice_matched(self):
        items = [_item(1, "A校"), _item(2, "B校"), _item(3, "C校")]
        result = simulate_bidding(5000, items, {1: 3000, 2: 6000, 3: 10000})
        assert result["matched_index"] == 1
        assert result["school"] == "B校"

    def test_all_unmatched(self):
        items = [_item(1, "A校"), _item(2, "B校")]
        result = simulate_bidding(5000, items, {1: 3000, 2: 4000})
        assert result["unmatched"] is True
        assert result["matched_index"] is None
        assert "未达线" in result["note"]

    def test_sequential_only_first_choice(self):
        items = [_item(1, "A校"), _item(2, "B校")]
        result = simulate_bidding(5000, items, {1: 3000, 2: 10000}, mode="顺序志愿")
        assert result["unmatched"] is True
        assert "顺序" in result["note"]

    def test_sequential_first_choice_matched(self):
        items = [_item(1, "A校"), _item(2, "B校")]
        result = simulate_bidding(5000, items, {1: 10000, 2: 3000}, mode="顺序志愿")
        assert result["matched_index"] == 0

    def test_snapshot_fallback(self):
        items = [_item(1, "A校", min_section=8000)]
        result = simulate_bidding(5000, items, None)
        assert result["matched_index"] == 0
        assert result["matched_min_section"] == 8000

    def test_empty_plan(self):
        result = simulate_bidding(5000, [])
        assert result["unmatched"] is True
        assert result["note"] == "志愿表为空"


def _plan_item(adjust=True, probability=50):
    return {"adjust": adjust, "probability": probability}


class TestValidatePlanStructure:
    def test_over_limit_batch_rule(self):
        batch_rule = {"rule_content": {"volunteer_max": 5}}
        checks = validate_plan_structure([_plan_item() for _ in range(6)], batch_rule, None)
        assert any(c["code"] == "over_limit" and c["level"] == "error" for c in checks)

    def test_over_limit_province_fallback(self):
        checks = validate_plan_structure(
            [_plan_item() for _ in range(6)], None, {"mode": "院校专业组", "volunteer_max": 5}
        )
        assert any(c["code"] == "over_limit" for c in checks)

    def test_within_limit_ok(self):
        checks = validate_plan_structure(
            [_plan_item() for _ in range(5)], {"rule_content": {"volunteer_max": 5}}, None
        )
        assert checks == []

    def test_no_adjust_warning(self):
        items = [_plan_item(adjust=False, probability=50)]
        checks = validate_plan_structure(items, None, {"mode": "院校专业组", "volunteer_max": 96})
        match = [c for c in checks if c["code"] == "no_adjust"]
        assert len(match) == 1
        assert match[0]["level"] == "warning"
        assert "1" in match[0]["message"]

    def test_no_adjust_error_with_risk_rule(self):
        batch_rule = {"rule_content": {"adjust": {"risk": True, "note": "不服从调剂退档"}}}
        items = [_plan_item(adjust=False, probability=50)]
        checks = validate_plan_structure(items, batch_rule, {"mode": "院校专业组"})
        match = [c for c in checks if c["code"] == "no_adjust"]
        assert len(match) == 1
        assert match[0]["level"] == "error"

    def test_no_adjust_safe_exempt(self):
        # 保底志愿（probability >= 90）不服从调剂不报
        items = [_plan_item(adjust=False, probability=90)]
        checks = validate_plan_structure(items, None, {"mode": "院校专业组", "volunteer_max": 96})
        assert not any(c["code"] == "no_adjust" for c in checks)

    def test_non_group_mode_no_adjust_check(self):
        items = [_plan_item(adjust=False, probability=50)]
        checks = validate_plan_structure(items, None, {"mode": "专业+院校", "volunteer_max": 96})
        assert not any(c["code"] == "no_adjust" for c in checks)


class TestHardFilterMajorLevel:
    """hard_filter 专业级优先：专业级规则命中意向专业才纳入判定，未命中跳过不误杀。"""

    def test_major_rule_hit(self):
        content = {"subject": "英语", "min_score": 110, "major_name": "临床医学"}
        rs = _restriction_set("single_score-英语:临床医学", content)
        results = hard_filter(
            {"物理", "化学", "生物"}, {"english_score": 100}, rs, major_names=["临床医学"]
        )
        assert len(results) == 1
        assert results[0].dimension == "single_score"
        assert "临床医学" in results[0].reason

    def test_major_rule_miss_skipped(self):
        # 专业级规则未命中意向专业：跳过不误杀（即使成绩不达标）
        content = {"subject": "英语", "min_score": 110, "major_name": "临床医学"}
        rs = _restriction_set("single_score-英语:临床医学", content)
        assert (
            hard_filter(
                {"物理", "化学", "生物"},
                {"english_score": 100},
                rs,
                major_names=["计算机科学与技术"],
            )
            == []
        )

    def test_no_major_names_falls_back_school_level(self):
        # 无意向专业：专业级规则跳过，仅院校级规则判定（120 分通过 110 分门槛 → 不报）
        rule_set = {
            "major_restriction": [
                {
                    "policy_type": "major_restriction",
                    "rule_key": "single_score-英语",
                    "rule_content": {"subject": "英语", "min_score": 110},
                    "source_document_id": 8,
                },
                {
                    "policy_type": "major_restriction",
                    "rule_key": "single_score-英语:临床医学",
                    "rule_content": {"subject": "英语", "min_score": 130, "major_name": "临床医学"},
                    "source_document_id": 8,
                },
            ]
        }
        assert hard_filter({"物理", "化学", "生物"}, {"english_score": 120}, rule_set) == []
        # 命中意向专业后：专业级规则纳入判定（120 分低于 130 分门槛 → 报 1 条）
        results = hard_filter(
            {"物理", "化学", "生物"}, {"english_score": 120}, rule_set, major_names=["临床医学"]
        )
        assert len(results) == 1
        assert "130" in results[0].reason

    def test_major_from_rule_key_suffix(self):
        # content 无 major_name 时从 rule_key 后缀解析专业名
        content = {"subject": "英语", "min_score": 110}
        rs = _restriction_set("single_score-英语:临床医学", content)
        assert (
            len(
                hard_filter(
                    {"物理", "化学", "生物"}, {"english_score": 100}, rs, major_names=["临床医学"]
                )
            )
            == 1
        )
        assert (
            hard_filter(
                {"物理", "化学", "生物"}, {"english_score": 100}, rs, major_names=["口腔医学"]
            )
            == []
        )

    def test_major_class_prefix_hit(self):
        # "计算机类"专业级规则命中意向"计算机科学与技术"（类前缀）
        content = {"subject": "数学", "min_score": 120, "major_name": "计算机类"}
        rs = _restriction_set("single_score-数学:计算机类", content)
        results = hard_filter(
            {"物理", "化学", "生物"}, {"math_score": 100}, rs, major_names=["计算机科学与技术"]
        )
        assert len(results) == 1

    def test_language_major_rule(self):
        content = {"language": "英语", "restrict": True, "major_name": "英语"}
        rs = _restriction_set("language:英语", content)
        results = hard_filter(
            {"物理", "化学", "生物"}, {"foreign_language": "日语"}, rs, major_names=["英语"]
        )
        assert len(results) == 1
        assert results[0].dimension == "language"
        # 意向专业未命中：跳过不误杀
        assert (
            hard_filter(
                {"物理", "化学", "生物"}, {"foreign_language": "日语"}, rs, major_names=["日语"]
            )
            == []
        )

    def test_health_major_rule(self):
        content = {"color_vision": "色弱", "action": "不予录取", "major_name": "护理学"}
        rs = _restriction_set("health:护理学", content)
        assert len(hard_filter(None, {"color_vision": "色弱"}, rs, major_names=["护理学"])) == 1
        assert hard_filter(None, {"color_vision": "色弱"}, rs, major_names=["法学"]) == []


class TestCheckMajorSubjects:
    def test_match_ok(self):
        rows = [
            {
                "spname": "计算机科学与技术",
                "sg_info": "首选物理，再选化学/生物(2选1)",
                "sg_sxk": None,
            }
        ]
        assert check_major_subjects(rows, {"物理", "化学", "生物"}) == []

    def test_mismatch_reported(self):
        rows = [
            {
                "spname": "临床医学",
                "sg_info": "首选物理，再选化学/生物(2选1)",
                "sg_sxk": None,
            }
        ]
        mismatches = check_major_subjects(rows, {"历史", "地理", "政治"})
        assert len(mismatches) == 1
        m = mismatches[0]
        assert m["major"] == "临床医学"
        assert m["sg_info"]
        assert "物理" in m["reason"]

    def test_sg_sxk_code_fallback(self):
        # sg_info 缺失时用 sg_sxk 编码兜底（70000=物理）
        rows = [{"spname": "法学", "sg_info": None, "sg_sxk": "70000"}]
        mismatches = check_major_subjects(rows, {"历史", "地理", "政治"})
        assert len(mismatches) == 1
        assert "物理" in mismatches[0]["reason"]

    def test_missing_requirement_skipped(self):
        rows = [{"spname": "汉语言文学", "sg_info": "", "sg_sxk": None}]
        assert check_major_subjects(rows, {"历史", "地理", "政治"}) == []

    def test_no_user_subjects_skipped(self):
        # 用户未配置选科：不判不匹配
        rows = [{"spname": "临床医学", "sg_info": "首选物理", "sg_sxk": None}]
        assert check_major_subjects(rows, None) == []

    def test_unlimited_matches_anyone(self):
        rows = [{"spname": "经济学", "sg_info": "不限", "sg_sxk": None}]
        assert check_major_subjects(rows, {"历史", "地理", "政治"}) == []
