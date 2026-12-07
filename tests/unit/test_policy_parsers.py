"""招生政策确定性解析器单元测试（纯函数，无 DB 依赖）。

覆盖六类解析器（章程真实表述样例）+ 入口 confidence 过滤 + quote 截取。
"""

from crawler.advisor.policy_parsers import (
    parse_admission_rule,
    parse_batch_rule,
    parse_bonus_policy,
    parse_major_restriction,
    parse_policy_document,
    parse_special_program,
    parse_subject_requirement,
)

TITLE = "X大学2026年本科招生章程"
YEAR = 2026
NEWS_TYPE = "68002"


def _single(drafts, policy_type, rule_key):
    """按 (policy_type, rule_key) 取唯一草稿。"""
    matches = [d for d in drafts if d.policy_type == policy_type and d.rule_key == rule_key]
    assert len(matches) == 1, f"{policy_type}/{rule_key} 应恰有 1 条，实际 {len(matches)}"
    return matches[0]


class TestParseBatchRule:
    def test_volunteer_max_parallel(self):
        drafts = parse_batch_rule("本科批设置45个院校专业组志愿，实行平行志愿投档")
        d = _single(drafts, "batch_rule", "batch")
        assert d.rule_content["volunteer_max"] == 45
        assert d.rule_content["mode"] == "平行志愿"

    def test_sequential_mode(self):
        drafts = parse_batch_rule("设置2个顺序志愿")
        d = _single(drafts, "batch_rule", "batch")
        assert d.rule_content["volunteer_max"] == 2
        assert d.rule_content["mode"] == "顺序志愿"

    def test_adjust_risk(self):
        drafts = parse_batch_rule("对不服从专业调剂者予以退档")
        d = _single(drafts, "batch_rule", "batch")
        assert d.rule_content["adjust"] == {"risk": True, "note": "不服从专业调剂者予以退档"}
        assert d.confidence >= 0.3

    def test_plain_volunteer_count(self):
        drafts = parse_batch_rule("艺术类设置10个志愿")
        d = _single(drafts, "batch_rule", "batch")
        assert d.rule_content["volunteer_max"] == 10

    def test_no_batch_expression(self):
        assert parse_batch_rule("本校不设专业志愿批次限制的说明") == []


class TestParseSubjectRequirement:
    def test_must_all(self):
        drafts = parse_subject_requirement("部分专业物理和化学均须选考")
        d = _single(drafts, "subject_requirement", "subject")
        assert d.rule_content == {"mode": "all", "subjects": ["化学", "物理"]}

    def test_reselect_any_of(self):
        drafts = parse_subject_requirement("再选科目：化学或生物")
        d = _single(drafts, "subject_requirement", "subject")
        assert d.rule_content == {"mode": "any_of", "subjects": ["化学", "生物"]}

    def test_first_then_second_unlimited(self):
        drafts = parse_subject_requirement("首选物理，再选不限")
        d = _single(drafts, "subject_requirement", "subject")
        assert d.rule_content == {"mode": "all", "subjects": ["物理"]}

    def test_no_requirement(self):
        drafts = parse_subject_requirement("各专业不限选科")
        d = _single(drafts, "subject_requirement", "subject")
        assert d.rule_content == {"mode": "all", "subjects": []}

    def test_single_must(self):
        drafts = parse_subject_requirement("化学须选考")
        d = _single(drafts, "subject_requirement", "subject")
        assert d.rule_content == {"mode": "all", "subjects": ["化学"]}

    def test_no_subject_expression(self):
        assert parse_subject_requirement("本校学费每年5000元，住宿费1200元") == []


class TestParseMajorRestriction:
    def test_single_score_english(self):
        drafts = parse_major_restriction("英语成绩不低于110分")
        d = _single(drafts, "major_restriction", "single_score-英语")
        assert d.rule_content == {"subject": "英语", "min_score": 110}

    def test_single_score_math(self):
        drafts = parse_major_restriction("数学单科成绩须达到120分")
        d = _single(drafts, "major_restriction", "single_score-数学")
        assert d.rule_content == {"subject": "数学", "min_score": 120}

    def test_language_restriction(self):
        drafts = parse_major_restriction("仅限日语语种考生报考")
        d = _single(drafts, "major_restriction", "language")
        assert d.rule_content == {"language": "日语", "restrict": True}

    def test_color_vision(self):
        drafts = parse_major_restriction("色盲、色弱考生不予录取")
        d = _single(drafts, "major_restriction", "health")
        assert d.rule_content["color_vision"] == "色盲"
        assert d.rule_content["action"] == "不予录取"

    def test_height(self):
        drafts = parse_major_restriction("身高须达到170cm")
        d = _single(drafts, "major_restriction", "health")
        assert d.rule_content["min_height_cm"] == 170

    def test_multi_dimensions(self):
        text = "英语成绩不低于110分，数学单科成绩须达到120分，限英语考生，身高不低于165cm"
        drafts = parse_major_restriction(text)
        keys = {d.rule_key for d in drafts}
        assert keys == {"single_score-英语", "single_score-数学", "language", "health"}
        assert all(d.confidence >= 0.3 for d in drafts)
        assert all(d.quote for d in drafts)


class TestParseAdmissionRule:
    def test_professional_diff(self):
        drafts = parse_admission_rule("专业级差分值为1-1-0-0-0")
        d = _single(drafts, "admission_rule", "admission")
        assert d.rule_content == {"type": "专业级差", "diff": [1, 1, 0, 0, 0]}

    def test_score_first(self):
        drafts = parse_admission_rule("普通类专业录取实行分数优先")
        d = _single(drafts, "admission_rule", "admission")
        assert d.rule_content == {"type": "分数优先"}

    def test_major_first(self):
        drafts = parse_admission_rule("艺术类专业录取实行专业优先")
        d = _single(drafts, "admission_rule", "admission")
        assert d.rule_content == {"type": "专业优先"}

    def test_diff_with_score_first(self):
        drafts = parse_admission_rule("专业级差1、1、0，实行分数优先")
        d = _single(drafts, "admission_rule", "admission")
        assert d.rule_content == {"type": "专业级差", "diff": [1, 1, 0], "score_first": True}

    def test_no_admission_expression(self):
        assert parse_admission_rule("本校教学设施完善") == []


class TestParseBonusPolicy:
    def test_lieshi(self):
        drafts = parse_bonus_policy("烈士子女加20分")
        d = _single(drafts, "bonus_policy", "bonus-烈士子女")
        assert d.rule_content == {"bonus_type": "烈士子女", "score": 20}

    def test_minority_with_batch(self):
        drafts = parse_bonus_policy("少数民族考生增加10分，适用于本科批")
        d = _single(drafts, "bonus_policy", "bonus-少数民族")
        assert d.rule_content == {"bonus_type": "少数民族", "score": 10, "batch": "本科批"}

    def test_overseas_chinese(self):
        drafts = parse_bonus_policy("归侨、华侨子女、台湾省籍考生加5分")
        d = _single(drafts, "bonus_policy", "bonus-归侨/华侨/台湾省籍")
        assert d.rule_content["bonus_type"] == "归侨/华侨/台湾省籍"
        assert d.rule_content["score"] == 5

    def test_no_bonus_expression(self):
        assert parse_bonus_policy("本校实行学分制管理") == []


class TestParseSpecialProgram:
    def test_national_household_years(self):
        drafts = parse_special_program("国家专项计划：本人及法定监护人户籍连续在实施区域3年")
        d = _single(drafts, "special_program", "special-国家专项")
        assert d.rule_content["program"] == "国家专项"
        assert d.rule_content["eligibility"] == {"household_years": 3}

    def test_provincial_reversed_household(self):
        drafts = parse_special_program("报考地方专项计划须具有当地连续3年以上户籍")
        d = _single(drafts, "special_program", "special-地方专项")
        assert d.rule_content["eligibility"] == {"household_years": 3}

    def test_university_rural(self):
        drafts = parse_special_program("高校专项计划面向农村学生")
        d = _single(drafts, "special_program", "special-高校专项")
        assert d.rule_content["eligibility"] == {"rural": True}

    def test_no_special_expression(self):
        assert parse_special_program("本校普通批次招生") == []


CHARTER_SAMPLE = """
<p>第一章 总则</p>
<p>普通类专业录取实行分数优先。</p>
<p>英语成绩不低于110分。</p>
<p>首选物理，再选不限。</p>
<p>本科批设置45个院校专业组志愿，实行平行志愿投档，对不服从专业调剂者予以退档。</p>
<p>烈士子女加20分。</p>
<p>国家专项计划：本人及法定监护人户籍连续在实施区域3年。</p>
"""


class TestParsePolicyDocument:
    def test_entry_multi_types(self):
        drafts = parse_policy_document(TITLE, CHARTER_SAMPLE, 1, YEAR, NEWS_TYPE)
        types = {d.policy_type for d in drafts}
        assert types == {
            "admission_rule",
            "major_restriction",
            "subject_requirement",
            "batch_rule",
            "bonus_policy",
            "special_program",
        }
        for d in drafts:
            assert d.confidence >= 0.3
            assert d.quote, "每条规则都应携带原文引用"

    def test_entry_strips_html(self):
        drafts = parse_policy_document(TITLE, "<p>英语成绩不低于110分</p>", 1, YEAR, NEWS_TYPE)
        assert len(drafts) == 1
        assert drafts[0].policy_type == "major_restriction"

    def test_entry_no_policy_text(self):
        assert parse_policy_document(TITLE, "本校环境优美，欢迎报考。", 1, YEAR, NEWS_TYPE) == []
        assert parse_policy_document(TITLE, "", 1, YEAR, NEWS_TYPE) == []

    def test_entry_confidence_floor(self):
        # 长文多模板命中：confidence 下限 0.45，全部通过 0.3 门槛
        drafts = parse_policy_document(TITLE, CHARTER_SAMPLE * 3, 1, YEAR, NEWS_TYPE)
        assert len(drafts) >= 6
        assert all(d.confidence >= 0.3 for d in drafts)


class TestQuoteWindow:
    def test_quote_bounded(self):
        drafts = parse_major_restriction(CHARTER_SAMPLE)
        for d in drafts:
            assert len(d.quote) <= 120, f"{d.rule_key} quote 超长: {len(d.quote)}"
            assert d.quote.strip()

    def test_quote_contains_hit(self):
        drafts = parse_admission_rule(CHARTER_SAMPLE)
        assert drafts and "分数优先" in drafts[0].quote
