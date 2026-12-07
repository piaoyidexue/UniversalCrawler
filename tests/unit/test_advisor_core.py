"""志愿填报助手核心逻辑单元测试（纯函数，无 DB 依赖）。"""

from crawler.advisor.diagnose import parse_score_segment
from crawler.advisor.export import build_export_xlsx
from crawler.advisor.health import check_plan_health
from crawler.advisor.purity import _cold_hits, _core_name, _is_elite
from crawler.advisor.recommend import compute_probability, tag_of
from crawler.advisor.subjects import match_subjects, parse_sg_requirement
from openpyxl import load_workbook

# 三年位次样例：lo=120, mid=130, hi=140
RANKS_3Y = [(2024, 120), (2025, 130), (2026, 140)]


class TestParseSgRequirement:
    def test_must_required(self):
        assert parse_sg_requirement("物理必选") == {"must": {"物理"}, "any_of": []}

    def test_any_of(self):
        assert parse_sg_requirement("物理/化学(2选1)") == {
            "must": set(),
            "any_of": [{"物理", "化学"}],
        }

    def test_first_then_second_unlimited(self):
        assert parse_sg_requirement("首选物理，再选不限") == {"must": {"物理"}, "any_of": []}

    def test_first_then_second_with_any_of(self):
        result = parse_sg_requirement("首选物理，再选化学/生物(2选1)")
        assert result["must"] == {"物理"}
        assert result["any_of"] == [{"化学", "生物"}]

    def test_must_group_two_subjects(self):
        # "历史、思想政治(2科必选)"：两科都必选（思想政治→政治）
        assert parse_sg_requirement("历史、思想政治(2科必选)") == {
            "must": {"历史", "政治"},
            "any_of": [],
        }

    def test_three_choose_one_with_abbrev(self):
        assert parse_sg_requirement("物/生/地(3选1)") == {
            "must": set(),
            "any_of": [{"物理", "生物", "地理"}],
        }

    def test_unlimited(self):
        assert parse_sg_requirement("不限") == {"must": set(), "any_of": []}

    def test_sg_sxk_fallback(self):
        assert parse_sg_requirement(None, "70000,70001") == {"must": {"物理", "化学"}, "any_of": []}

    def test_pure_subject(self):
        assert parse_sg_requirement("化学") == {"must": {"化学"}, "any_of": []}

    def test_unparseable_returns_none(self):
        assert parse_sg_requirement("详见学校招生章程", None) is None
        assert parse_sg_requirement(None, None) is None


class TestMatchSubjects:
    def test_must_match(self):
        req = parse_sg_requirement("物理必选")
        assert match_subjects(req, {"物理", "化学", "生物"}) is True
        assert match_subjects(req, {"历史", "地理", "政治"}) is False

    def test_any_of_match(self):
        req = parse_sg_requirement("物理/化学(2选1)")
        assert match_subjects(req, {"物理", "化学", "生物"}) is True
        assert match_subjects(req, {"历史", "地理", "政治"}) is False

    def test_must_and_any_of(self):
        req = parse_sg_requirement("首选物理，再选化学/生物(2选1)")
        assert match_subjects(req, {"物理", "化学", "地理"}) is True
        assert match_subjects(req, {"物理", "历史", "地理"}) is False  # 再选不满足
        assert match_subjects(req, {"化学", "生物", "地理"}) is False  # 首选不满足

    def test_unlimited_matches_any(self):
        req = parse_sg_requirement("不限")
        assert match_subjects(req, {"历史", "地理", "政治"}) is True

    def test_none_cases(self):
        assert match_subjects(None, {"物理", "化学", "生物"}) is None
        req = parse_sg_requirement("物理必选")
        assert match_subjects(req, {"物理", "化学"}) is None  # 不足三科
        assert match_subjects(req, None) is None


class TestComputeProbability:
    def test_upper_ceiling(self):
        # rank ≤ 0.9·lo=108 → 99
        assert compute_probability(100, RANKS_3Y) == (99, None)
        assert compute_probability(108, RANKS_3Y) == (99, None)

    def test_segment_90_98_upper_bound(self):
        # rank = lo → 90
        assert compute_probability(120, RANKS_3Y) == (90, None)

    def test_segment_60_89_lower_bound(self):
        # rank = mid → 60
        assert compute_probability(130, RANKS_3Y) == (60, None)

    def test_segment_40_59_lower_bound(self):
        # rank = hi → 40
        assert compute_probability(140, RANKS_3Y) == (40, None)

    def test_segment_15_39_lower_bound(self):
        # rank = 1.5·hi=210 → 15
        assert compute_probability(210, RANKS_3Y) == (15, None)

    def test_tail(self):
        # rank > 1.5·hi → 10
        assert compute_probability(211, RANKS_3Y) == (10, None)

    def test_insufficient_data(self):
        assert compute_probability(200, [(2026, 140)]) == (None, None)

    def test_two_years_midpoint(self):
        # 2 年：lo=100, mid=(100+110)/2=105, hi=110；rank=105 → 60（无大小年）
        assert compute_probability(105, [(2025, 100), (2026, 110)]) == (60, None)

    def test_small_year_penalty(self):
        # 去年(160)比前年(100)松 15% → prob-10
        prob, flag = compute_probability(100, [(2024, 100), (2025, 100), (2026, 160)])
        assert flag == "去年小年或反弹"
        assert prob == 80  # 90 - 10

    def test_small_year_floor(self):
        # 修正后不低于 5：rank 超尾档 10 → 10-10 → 5
        prob, flag = compute_probability(1000, [(2024, 100), (2025, 100), (2026, 160)])
        assert flag == "去年小年或反弹"
        assert prob == 5

    def test_duplicate_ranks_no_division_error(self):
        # 三年位次相同：clamp 后不除零；rank=100 == lo → 90，无大小年
        prob, flag = compute_probability(100, [(2024, 100), (2025, 100), (2026, 100)])
        assert prob == 90
        assert flag is None


class TestTagOf:
    def test_grading(self):
        assert tag_of(99) == "保"
        assert tag_of(90) == "保"
        assert tag_of(89) == "稳"
        assert tag_of(60) == "稳"
        assert tag_of(59) == "冲"
        assert tag_of(5) == "冲"
        assert tag_of(None) is None


class TestPlanHealth:
    def test_inversion_boundary(self):
        # 前项位次 > 后项 ×1.15 才报倒挂：115 == 100*1.15 边界不触发
        items = [
            {"min_section": 115, "probability": 95, "adjust": True},
            {"min_section": 100, "probability": 90, "adjust": True},
        ]
        result = check_plan_health(items, "院校专业组", 30)
        assert not any(c["code"] == "inversion" for c in result["checks"])
        # 116 > 115 → 触发
        items[0]["min_section"] = 116
        result = check_plan_health(items, "院校专业组", 30)
        codes = [c["code"] for c in result["checks"]]
        assert "inversion" in codes
        assert any(c["level"] == "error" for c in result["checks"])

    def test_safe_shortage_threshold(self):
        # volunteer_max=30 → 保底下限 max(5, ceil(6))=6
        base = {"min_section": 50000, "adjust": True}
        items = [{"probability": 90, **base} for _ in range(5)]
        result = check_plan_health(items, "院校专业组", 30)
        codes = [c["code"] for c in result["checks"]]
        assert "safe_shortage" in codes
        items.append({"probability": 90, **base})
        result = check_plan_health(items, "院校专业组", 30)
        assert "safe_shortage" not in [c["code"] for c in result["checks"]]

    def test_rush_excess_ratio(self):
        base = {"min_section": 10000, "adjust": True}
        items = [
            {"probability": 40, "tag": "冲", **base},
            {"probability": 40, "tag": "冲", **base},
            {"probability": 70, "tag": "稳", **base},
        ]
        result = check_plan_health(items, "院校专业组", 30)
        assert "rush_excess" in [c["code"] for c in result["checks"]]
        # 3/5 = 60% 不超阈值（>60% 才报）
        items.append({"probability": 70, "tag": "稳", **base})
        items.append({"probability": 90, "tag": "保", **base})
        result = check_plan_health(items, "院校专业组", 30)
        assert "rush_excess" not in [c["code"] for c in result["checks"]]

    def test_vacancy_info(self):
        items = [{"min_section": 100, "probability": 90, "adjust": True}]
        result = check_plan_health(items, "院校专业组", 5)
        codes = [c["code"] for c in result["checks"]]
        assert "vacancy" in codes
        assert any(c["level"] == "info" for c in result["checks"])

    def test_no_adjust_rule(self):
        risky = {"min_section": 20000, "probability": 70, "adjust": False}
        result = check_plan_health([risky], "院校专业组", 30)
        assert "no_adjust" in [c["code"] for c in result["checks"]]
        # 保底（prob≥90）豁免
        safe = {"min_section": 20000, "probability": 90, "adjust": False}
        result = check_plan_health([safe], "院校专业组", 30)
        assert "no_adjust" not in [c["code"] for c in result["checks"]]
        # 专业+院校模式无调剂检查
        result = check_plan_health([risky], "专业+院校", 30)
        assert "no_adjust" not in [c["code"] for c in result["checks"]]

    def test_score(self):
        items = [
            {"min_section": 116, "probability": 40, "adjust": False, "tag": "冲"},
            {"min_section": 100, "probability": 95, "adjust": True, "tag": "保"},
        ]
        result = check_plan_health(items, "院校专业组", 30)
        # error(30) + safe_shortage(10) + no_adjust(10) + vacancy(2) = 100-52 = 48
        assert result["score"] == 48


class TestExport:
    PLAN = {
        "name": "测试方案",
        "province_name": "河北",
        "type_name": "物理类",
        "score": 600,
        "rank": 30000,
    }

    def _items(self):
        return [
            {
                "sort_order": 1,
                "code_enroll": "1001",
                "school_name": "甲大学",
                "special_group": "01组",
                "adjust": True,
            },
            {
                "sort_order": 2,
                "code_enroll": "1002",
                "school_name": "乙大学",
                "special_group": "02组",
                "adjust": False,
            },
            {
                "sort_order": 3,
                "code_enroll": "1003",
                "school_name": "丙大学",
                "special_group": None,
                "adjust": True,
            },
        ]

    def _headers(self, buffer):
        wb = load_workbook(buffer)
        ws = wb.active
        return [c.value for c in ws[2]]

    def test_group_mode_headers(self):
        buffer = build_export_xlsx(self.PLAN, "院校专业组", self._items())
        assert self._headers(buffer) == [
            "志愿序号",
            "院校代码",
            "院校名称",
            "专业组代码",
            "是否服从调剂",
            "专业代码",
        ]

    def test_special_mode_headers(self):
        buffer = build_export_xlsx(self.PLAN, "专业+院校", self._items())
        assert self._headers(buffer) == [
            "志愿序号",
            "院校代码",
            "院校名称",
            "专业组代码",
            "专业代码",
        ]

    def test_legacy_mode_headers(self):
        buffer = build_export_xlsx(self.PLAN, "院校+专业", self._items())
        assert self._headers(buffer) == [
            "志愿序号",
            "院校代码",
            "院校名称",
            "是否服从调剂",
        ]

    def test_rows_stable_order_and_values(self):
        buffer = build_export_xlsx(self.PLAN, "院校专业组", self._items())
        wb = load_workbook(buffer)
        ws = wb.active
        rows = [[c.value for c in row] for row in ws.iter_rows(min_row=3)]
        assert [r[0] for r in rows] == [1, 2, 3]  # 输出顺序 = 传入顺序
        assert [r[1] for r in rows] == ["1001", "1002", "1003"]
        assert [r[4] for r in rows] == ["是", "否", "是"]
        assert all(r[5] in (None, "") for r in rows)  # 专业代码留空


class TestPurityHelpers:
    def test_core_name_strips_brackets(self):
        assert _core_name("临床医学（5+3一体化）") == "临床医学"
        assert _core_name("数学与应用数学") == "数学与应用数学"

    def test_is_elite(self):
        assert (
            _is_elite({"nation_feature": "1", "nation_first_class": "2", "xueke_rank_score": ""})
            is True
        )
        assert (
            _is_elite({"nation_feature": "2", "nation_first_class": "1", "xueke_rank_score": ""})
            is True
        )
        assert (
            _is_elite({"nation_feature": "2", "nation_first_class": "2", "xueke_rank_score": "A+"})
            is True
        )
        assert (
            _is_elite({"nation_feature": "2", "nation_first_class": "2", "xueke_rank_score": "B+"})
            is False
        )

    def test_cold_hits(self):
        assert _cold_hits("护理学") == ["护理"]
        assert _cold_hits("计算机科学与技术") == []
        assert "中外合作" in _cold_hits("软件工程（中外合作）")


class TestParseScoreSegment:
    def test_forms(self):
        assert parse_score_segment("700") == (700, 700)
        assert parse_score_segment("701-750") == (701, 750)
        assert parse_score_segment("abc") is None
        assert parse_score_segment("750-700") is None
        assert parse_score_segment("") is None
