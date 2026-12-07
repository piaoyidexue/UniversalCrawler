"""志愿填报 ETL 同步器变换逻辑单元测试（样本 JSON 来自真实采集数据）。"""

import json

from crawler.gaokao import syncers

# ---- 真实采集样本（截取自 crawl_page_content）----

COLLEGE_SAMPLE = {
    "belong": "教育部",
    "city_name": "北京市",
    "code_enroll": "1000300",
    "dual_class_name": "双一流",
    "f211": "1",
    "f985": "1",
    "level_name": "本科",
    "name": "清华大学",
    "nature_name": "公办",
    "province_id": "11",
    "province_name": "北京",
    "school_id": 140,
    "type_name": "综合类",
    "view_total": "3099.7w",
}

SCORE_SPECIAL_SAMPLE = {
    "average": 805,
    "id": "gkspecialscore2026351683",
    "info": "（国家公费师范生）（属国家公费师范生计划;本研衔接）",
    "level2_name": "理学",
    "level3_name": "数学类",
    "local_batch_name": "本科提前批",
    "local_province_name": "海南",
    "local_type_name": "综合",
    "max": 805,
    "min": 805,
    "min_section": 111,
    "name": "华东师范大学",
    "proscore": "-",
    "school_id": 131,
    "sg_info": "物理、化学(2科必选)",
    "sg_name": "（04）",
    "sg_sxk": "70000,70001",
    "sg_type": 80003,
    "spe_id": 116,
    "special_group": 802435,
    "special_id": 90032,
    "spname": "数学与应用数学（国家公费师范生）",
    "year": 2026,
    "zslx_name": "国家公费师范生",
}

SCORE_PROVINCE_SAMPLE = {
    "average": "-",
    "diff": 410,
    "dual_class_name": "双一流",
    "filing": 893,
    "local_batch_id": "14",
    "local_batch_name": "本科批",
    "local_province_name": "海南",
    "local_type_name": "综合",
    "min": 893,
    "min_section": 4,
    "name": "清华大学",
    "proscore": 483,
    "school_id": 140,
    "sg_info": "不限",
    "sg_name": "（03）",
    "sg_sxk": "70008",
    "sg_type": 80001,
    "special_group": "120215",
    "year": 2023,
    "zslx_name": "国际班",
}

SECTION_URL = (
    "https://static-data.gaokao.cn/www/2.0/section2021/2026/13/2073/7/lists.json?a=www.gaokao.cn"
)
SECTION_CONTENT = {
    "search": {
        # 形态一：满分分组 -> 记录
        "750": {
            "score": "681-750",
            "num": "1255",
            "total": "1255",
            "rank_range": "1-1255",
            "batch_name": "本科批",
            "controlscore": "463",
            "appositive_fraction": [{"year": 2025, "score": "656", "rank_range": "1217-1300"}],
        },
        # 形态二：满分分组 -> {分数段: 记录}（嵌套）
        "other": {"680": {"score": "680", "num": "90", "total": "1345"}},
        # 无效分组：值为 None，应被忽略
        "invalid_group": None,
    }
}

PC_SPECIAL_CONTENT = {
    "special": [
        {
            "code": "0201",
            "name": "经济学类(本)",
            "special": [
                {
                    "school_id": "30",
                    "special_id": "5",
                    "special_name": "经济统计学",
                    "level2_name": "经济学",
                    "level3_name": "经济学类",
                    "code": "0201",
                    "limit_year": "四年",
                    "year": "2022",
                    "nation_feature": "2",
                    "province_feature": "2",
                    "nation_first_class": "2",
                    "xueke_rank": "4",
                    "xueke_rank_score": "",
                    "ruanke_rank": "31",
                    "ruanke_level": "B+",
                }
            ],
        }
    ],
    "special_detail": {
        "1": [
            {
                "school_id": "30",
                "special_id": "5",
                "special_name": "经济统计学",
                "level2_name": "经济学",
                "level3_name": "经济学类",
                "code": "0201",
                "limit_year": "四年",
                "year": "2022",
                "xueke_rank_score": "B+",
                "ruanke_rank": "16",
            },
            {
                "school_id": "30",
                "special_id": "8",
                "special_name": "金融学",
                "level2_name": "经济学",
                "level3_name": "金融学类",
                "code": "0203",
                "limit_year": "四年",
                "year": "2022",
            },
        ]
    },
    "educational_strength": {
        "num_doctor": "22",
        "num_master": "33",
        "a_subject": "0",
        "dualclass": 1,
        "nation_feature": 8,
    },
}


class TestTransformCollege:
    def test_basic_mapping(self):
        rows = syncers.transform_college_rows(json.dumps([COLLEGE_SAMPLE]))
        assert len(rows) == 1
        row = rows[0]
        assert row["school_id"] == 140
        assert row["name"] == "清华大学"
        assert row["province_id"] == "11"
        assert row["f985"] is True
        assert row["f211"] is True
        assert row["dual_class_name"] == "双一流"
        assert row["raw"]["view_total"] == "3099.7w"  # 原始 JSON 兜底

    def test_bool_edge_cases(self):
        item = {**COLLEGE_SAMPLE, "f985": "0", "f211": 0}
        row = syncers.transform_college_rows(json.dumps([item]))[0]
        assert row["f985"] is False
        assert row["f211"] is False

    def test_missing_school_id_skipped(self):
        rows = syncers.transform_college_rows(json.dumps([{"name": "无 id"}]))
        assert rows == []

    def test_invalid_json(self):
        assert syncers.transform_college_rows("not-json") == []


class TestTransformScoreSpecial:
    def test_basic_mapping(self):
        rows = syncers.transform_score_special_rows(json.dumps([SCORE_SPECIAL_SAMPLE]))
        assert len(rows) == 1
        row = rows[0]
        assert row["source_id"] == "gkspecialscore2026351683"
        assert row["school_id"] == 131
        assert row["spname"].startswith("数学与应用数学")
        assert row["average"] == 805
        assert row["min"] == 805
        assert row["year"] == 2026
        assert row["sg_info"] == "物理、化学(2科必选)"
        assert row["sg_type"] == 80003
        assert row["min_section"] == 111
        assert row["proscore"] is None  # "-" 归一为 NULL


class TestTransformScoreProvince:
    def test_basic_mapping(self):
        rows = syncers.transform_score_province_rows(json.dumps([SCORE_PROVINCE_SAMPLE]))
        assert len(rows) == 1
        row = rows[0]
        assert row["school_id"] == 140
        assert row["name"] == "清华大学"
        assert row["filing"] == 893
        assert row["diff"] == 410
        assert row["proscore"] == 483
        assert row["year"] == 2023
        assert row["average"] is None  # "-" 归一为 NULL
        assert row["sg_info"] == "不限"
        assert row["local_batch_id"] == "14"


class TestTransformSection:
    def test_parse_url_tuple(self):
        assert syncers.parse_section_tuple(SECTION_URL) == (13, 2026, 2073, 7)

    def test_parse_url_tuple_none(self):
        assert syncers.parse_section_tuple("https://example.com/x.json") is None

    def test_rows_from_search(self):
        rows = syncers.transform_section_rows(json.dumps(SECTION_CONTENT), SECTION_URL)
        assert len(rows) == 2
        row = rows[0]
        assert row["province_id"] == 13
        assert row["year"] == 2026
        assert row["type_id"] == 2073
        assert row["level_id"] == 7
        assert row["score"] == "681-750"
        assert row["num"] == 1255
        assert row["total"] == 1255
        assert row["rank_range"] == "1-1255"
        assert row["batch_name"] == "本科批"
        assert row["controlscore"] == "463"
        assert row["appositive_fraction"][0]["year"] == 2025
        # 嵌套形态（形态二）同样展开
        assert rows[1]["score"] == "680"
        assert rows[1]["num"] == 90

    def test_url_mismatch_returns_empty(self):
        rows = syncers.transform_section_rows(
            json.dumps(SECTION_CONTENT), "https://example.com/other.json"
        )
        assert rows == []


class TestTransformPcSpecial:
    def test_group_expand_and_dedup(self):
        rows, _strength = syncers.transform_pc_special_rows(json.dumps(PC_SPECIAL_CONTENT))
        # special 组 1 条 + special_detail 1 条新专业（special_id=5 重复被去重）
        assert len(rows) == 2
        by_id = {r["special_id"]: r for r in rows}
        assert by_id[5]["special_name"] == "经济统计学"
        assert by_id[5]["ruanke_level"] == "B+"
        assert by_id[8]["special_name"] == "金融学"
        assert by_id[8]["level2_name"] == "经济学"
        assert by_id[8]["code"] == "0203"
        assert by_id[5]["limit_year"] == "四年"

    def test_strength_returned(self):
        _, strength = syncers.transform_pc_special_rows(json.dumps(PC_SPECIAL_CONTENT))
        assert strength == {
            "num_doctor": "22",
            "num_master": "33",
            "a_subject": "0",
            "dualclass": 1,
            "nation_feature": 8,
        }

    def test_parse_school_id(self):
        url = "https://static-data.gaokao.cn/www/2.0/school/300/pc_special.json?a=www"
        assert syncers.parse_pc_special_school_id(url) == 300


class TestTypeConverters:
    def test_num(self):
        assert syncers._num(805) == 805.0
        assert syncers._num("805") == 805.0
        assert syncers._num("-") is None
        assert syncers._num("") is None
        assert syncers._num(None) is None
        assert syncers._num("abc") is None

    def test_int(self):
        assert syncers._int("22") == 22
        assert syncers._int("-") is None

    def test_str(self):
        assert syncers._s(123) == "123"
        assert syncers._s("") is None
