"""专业名感知解析器单元测试（纯函数，无 DB 依赖）。

覆盖章程分段（第X条/行首序号/（一）式/无结构回退）、专业名捕获
（关键词/通用模式/语言词裸词排除）、专业级 rule_key 后缀下沉、
confidence 下限与 quote 原文截取。
"""

from crawler.advisor.policy_parsers import (
    _major_names_in,
    parse_major_restriction,
    parse_policy_document,
    split_charter_sections,
)

TITLE = "X大学2026年本科招生章程"
YEAR = 2026
NEWS_TYPE = "68002"


class TestSplitCharterSections:
    def test_clause_boundaries(self):
        text = "第一条 总则\n本校招生工作遵循公平公正原则。\n第二条 录取规则\n英语成绩不低于110分。"
        sections = split_charter_sections(text)
        assert len(sections) == 2
        assert "公平公正" in sections[0]
        assert "英语成绩" in sections[1]

    def test_line_ordinal_boundaries(self):
        text = "1、报考条件\n英语成绩不低于110分。\n2、录取规则\n数学成绩须达到120分。"
        sections = split_charter_sections(text)
        assert len(sections) == 2
        assert sections[0].startswith("1、")
        assert sections[1].startswith("2、")

    def test_cn_parenthesis_boundaries(self):
        text = "（一）报考条件\n英语成绩不低于110分。\n（二）录取规则\n身高不低于165cm。"
        sections = split_charter_sections(text)
        assert len(sections) == 2
        assert "身高" in sections[1]

    def test_unstructured_fallback_single(self):
        text = "英语成绩不低于110分，数学成绩须达到120分。"
        assert split_charter_sections(text) == [text]

    def test_empty_text(self):
        assert split_charter_sections("") == []
        assert split_charter_sections("   ") == []


class TestMajorNameCapture:
    def test_keyword_class_suffix(self):
        names = [n for n, _ in _major_names_in("计算机类专业录取实行分数优先")]
        assert names == ["计算机类"]

    def test_keyword_bare(self):
        # 关键词裸词（无"XX类"后缀）按原词捕获
        names = [n for n, _ in _major_names_in("软件工程专业英语成绩不低于110分")]
        assert "软件工程" in names

    def test_generic_pattern(self):
        # 通用"XX专业"模式优先（MAJOR_KEYWORDS 之外的词也捕获）
        names = [n for n, _ in _major_names_in("临床医学专业色盲考生不予录取")]
        assert "临床医学" in names

    def test_no_major(self):
        assert _major_names_in("英语成绩不低于110分") == []

    def test_lang_bare_word_not_major(self):
        # 语言词裸词是语种/单科维度词，不作专业名候选
        assert _major_names_in("限英语语种考生报考") == []

    def test_noise_filtered(self):
        # "普通类专业"的"普通类"为噪声，不误捕
        assert _major_names_in("普通类专业录取实行分数优先") == []

    def test_enrollment_noise_filtered(self):
        # "填报志愿时/省部级一流本科/本科/录取"等招生噪声均不误捕
        assert _major_names_in("填报志愿时专业调剂风险自担") == []
        assert _major_names_in("省部级一流本科专业名单见附表") == []
        assert _major_names_in("本科专业录取规则另见") == []
        assert _major_names_in("选考科目与专业要求科目一致的考生") == []

    def test_enrollment_prefix_then_major(self):
        # 招生噪声前缀后接真实专业名："报考英语专业" → "英语"
        names = [n for n, _ in _major_names_in("报考英语专业只招收英语语种考生")]
        assert "英语" in names

    def test_our_school_prefix_stripped(self):
        # "报考我校空中乘务专业" → "空中乘务"（我校等代词前缀剥离）
        names = [n for n, _ in _major_names_in("报考我校空中乘务专业须满足体检要求")]
        assert names == ["空中乘务"]

    def test_keyword_relocate_in_capture(self):
        # 捕获串内关键词二次定位："报考我校艺术类专业" → "艺术类"
        names = [n for n, _ in _major_names_in("报考我校艺术类专业色盲不予录取")]
        assert names == ["艺术类"]

    def test_tail_noise_filtered(self):
        # 结尾虚词/招生噪声过滤："录取到我校所有专业"不误捕
        assert _major_names_in("录取到我校所有专业均须参加体检") == []

    def test_school_name_prefix_stripped(self):
        # 校名/招生噪声前缀剥离："北京大学普通高考外语类专业" → "外语类"
        names = [n for n, _ in _major_names_in("北京大学普通高考外语类专业只招收英语语种考生")]
        assert names == ["外语类"]

    def test_school_name_prefix_then_major(self):
        # 校名后接真实专业名："北京邮电大学计算机类专业" → "计算机类"
        names = [n for n, _ in _major_names_in("北京邮电大学计算机类专业色盲不予录取")]
        assert names == ["计算机类"]

    def test_overseas_joint_noise_filtered(self):
        # "中外合作办学"为培养方式噪声（通用模式不捕）；关键词兜底仍捕获"中外合作"类
        names = [n for n, _ in _major_names_in("中外合作办学专业外语成绩要求见备注")]
        assert names == ["中外合作"]

    def test_normal_university_keyword_not_major(self):
        # "师范大学"中的"师范"不误捕（校名粘连跳过），"师范类"仍捕获
        assert _major_names_in("XX师范大学招生章程") == []
        names = [n for n, _ in _major_names_in("XX师范大学师范类专业英语成绩要求")]
        assert names == ["师范类"]


class TestParseMajorRestrictionMajorLevel:
    def test_single_score_major_suffix(self):
        drafts = parse_major_restriction("临床医学专业英语成绩不低于120分")
        assert len(drafts) == 1
        d = drafts[0]
        assert d.rule_key == "single_score-英语:临床医学"
        assert d.rule_content["major_name"] == "临床医学"
        assert d.confidence >= 0.45
        assert "120" in d.quote

    def test_keyword_class_suffix(self):
        drafts = parse_major_restriction("计算机类专业数学单科成绩须达到110分")
        d = drafts[0]
        assert d.rule_key == "single_score-数学:计算机类"
        assert d.rule_content["major_name"] == "计算机类"

    def test_language_major_suffix(self):
        drafts = parse_major_restriction("英语专业仅限英语语种考生报考")
        d = drafts[0]
        assert d.rule_key == "language:英语"
        assert d.rule_content["language"] == "英语"
        assert d.rule_content["major_name"] == "英语"

    def test_language_school_name_prefix_stripped(self):
        # 校名前缀剥离后规则下沉为专业级："北京大学普通高考外语类专业" → language:外语类
        drafts = parse_major_restriction("第十九条 北京大学普通高考外语类专业只招收英语语种考生。")
        d = drafts[0]
        assert d.rule_key == "language:外语类"
        assert d.rule_content["major_name"] == "外语类"

    def test_health_major_suffix(self):
        drafts = parse_major_restriction("护理学专业色盲考生不予录取")
        d = drafts[0]
        assert d.rule_key == "health:护理学"
        assert d.rule_content["major_name"] == "护理学"

    def test_gender_major_suffix(self):
        drafts = parse_major_restriction("运动训练专业仅招收男生")
        d = drafts[0]
        assert d.rule_key == "gender:运动训练"

    def test_no_major_school_level(self):
        drafts = parse_major_restriction("英语成绩不低于110分")
        d = drafts[0]
        assert d.rule_key == "single_score-英语"
        assert "major_name" not in d.rule_content

    def test_quote_window(self):
        # quote 截取含命中句上下文（±60 字窗口）
        text = "本校根据教育部规定，临床医学专业英语成绩不低于120分，其他专业不受此限制。"
        drafts = parse_major_restriction(text)
        d = drafts[0]
        assert "临床医学专业英语成绩不低于120分" in d.quote


CHARTER_WITH_MAJOR = """
第一条 总则
本校招生工作遵循公平公正原则。
第二条 录取规则
临床医学专业英语成绩不低于120分，数学单科成绩须达到110分。
第三条 体检要求
护理学专业色盲考生不予录取。
第四条 其他
本科批设置45个院校专业组志愿。
"""


class TestParsePolicyDocumentMajor:
    def test_major_rules_from_sections(self):
        drafts = parse_policy_document(TITLE, CHARTER_WITH_MAJOR, 100, YEAR, NEWS_TYPE)
        keys = {d.rule_key for d in drafts}
        assert "single_score-英语:临床医学" in keys
        assert "single_score-数学:临床医学" in keys
        assert "health:护理学" in keys
        assert "batch" in keys  # 非限制类仍全文扫描

    def test_school_level_when_no_major(self):
        text = "第一条 录取规则\n英语成绩不低于110分。"
        drafts = parse_policy_document(TITLE, text, 100, YEAR, NEWS_TYPE)
        keys = {d.rule_key for d in drafts}
        assert "single_score-英语" in keys
        assert not any(":" in k for k in keys)

    def test_same_key_dedup(self):
        # 同 rule_key 跨段重复时取一条（最高置信度）
        text = "第一条\n英语成绩不低于110分。\n第二条\n英语成绩不低于110分。"
        drafts = parse_policy_document(TITLE, text, 100, YEAR, NEWS_TYPE)
        singles = [d for d in drafts if d.rule_key == "single_score-英语"]
        assert len(singles) == 1

    def test_confidence_floor(self):
        drafts = parse_policy_document(TITLE, CHARTER_WITH_MAJOR, 100, YEAR, NEWS_TYPE)
        assert all(d.confidence >= 0.45 for d in drafts)
