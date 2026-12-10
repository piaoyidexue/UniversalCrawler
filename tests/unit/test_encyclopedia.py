"""静态内容库服务纯函数单测（不依赖数据库）。"""

from crawler.advisor.encyclopedia import score_majors_by_tags


class TestScoreMajorsByTags:
    def test_basic_scoring_desc(self):
        """按命中数降序，同分按名称升序（ASCII 名称保证排序可预期）。"""
        tags = [
            {"key": "a", "majors": ["alpha", "shared"]},
            {"key": "b", "majors": ["shared", "beta"]},
        ]
        assert score_majors_by_tags(tags) == [
            {"name": "shared", "hits": 2},
            {"name": "alpha", "hits": 1},
            {"name": "beta", "hits": 1},
        ]

    def test_tie_break_by_name(self):
        """同分档内按名称升序，不同分档互不干扰。"""
        tags = [
            {"key": "a", "majors": ["zeta", "gamma", "delta"]},
            {"key": "b", "majors": ["alpha", "gamma", "delta"]},
        ]
        result = score_majors_by_tags(tags)
        assert result == [
            {"name": "delta", "hits": 2},
            {"name": "gamma", "hits": 2},
            {"name": "alpha", "hits": 1},
            {"name": "zeta", "hits": 1},
        ]

    def test_empty_and_missing_majors(self):
        """空列表、缺失 majors 键、None 值均返回空结果。"""
        assert score_majors_by_tags([]) == []
        assert score_majors_by_tags([{"key": "x"}, {"key": "y", "majors": None}]) == []

    def test_blank_names_ignored(self):
        """空字符串与 None 专业名被忽略，不参与打分。"""
        result = score_majors_by_tags([{"key": "x", "majors": ["", "alpha", None]}])
        assert result == [{"name": "alpha", "hits": 1}]

    def test_same_major_across_tags_accumulates(self):
        """同一专业被多个标签命中时分数累加。"""
        result = score_majors_by_tags(
            [
                {"key": "a", "majors": ["alpha"]},
                {"key": "b", "majors": ["alpha"]},
                {"key": "c", "majors": ["alpha", "beta"]},
            ]
        )
        assert result == [
            {"name": "alpha", "hits": 3},
            {"name": "beta", "hits": 1},
        ]
