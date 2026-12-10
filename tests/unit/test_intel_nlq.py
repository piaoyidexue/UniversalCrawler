"""nlq 规则解析单元测试：地区/行业/规模/信号维度 + LLM 回退。"""

from crawler.intel import nlq
from crawler.intel.llm import RuleFallback


class TestRuleParse:
    def test_full_dimensions(self):
        draft = nlq.parse_nlq("帮我找江苏的机械制造企业，最近有采购招标，注册资本1000万以上")
        assert draft["target_regions"] == ["江苏省"]
        assert "C34" in draft["target_industries"]
        assert "PROCUREMENT" in draft["signal_types"]
        assert draft["target_company_size"]["min_capital"] == 10_000_000
        assert draft["unparsed"] is False
        assert draft["confidence"] >= 60
        assert draft["parsed_by"] == nlq.RULE_VERSION

    def test_product_extraction(self):
        draft = nlq.parse_nlq("我们销售数控系统与工业软件，想找浙江的客户")
        assert "数控系统" in draft["product_description"]
        assert draft["target_regions"] == ["浙江省"]
        assert "I65" in draft["target_industries"]

    def test_size_tier(self):
        draft = nlq.parse_nlq("找大型企业，有扩产动作的")
        assert draft["target_company_size"]["min_capital"] == 50_000_000
        assert "COMPANY_EXPANSION" in draft["signal_types"]

    def test_capital_upper_bound(self):
        draft = nlq.parse_nlq("注册资本500万以下的小公司")
        assert draft["target_company_size"]["max_capital"] == 5_000_000

    def test_municipality_region(self):
        draft = nlq.parse_nlq("上海的软件开发公司")
        assert draft["target_regions"] == ["上海市"]
        assert "I65" in draft["target_industries"]

    def test_unparsed(self):
        draft = nlq.parse_nlq("你好")
        assert draft["unparsed"] is True
        assert draft["confidence"] == 0
        assert draft["target_regions"] == []
        assert draft["target_industries"] == []

    def test_empty_text(self):
        draft = nlq.parse_nlq("")
        assert draft["unparsed"] is True


class TestLlmFallback:
    async def test_disabled_llm_uses_rules(self):
        draft = await nlq.parse_nlq_with_llm(RuleFallback(), "江苏机械制造企业采购")
        assert draft["parsed_by"] == nlq.RULE_VERSION
        assert draft["target_regions"] == ["江苏省"]

    async def test_enabled_llm_overrides(self):
        class FakeLlm:
            enabled = True

            async def extract_json(self, system, user, schema_hint=None):
                return {
                    "product_description": "工业软件",
                    "target_industries": ["I65"],
                    "target_regions": ["广东省"],
                    "confidence": 95,
                }

        draft = await nlq.parse_nlq_with_llm(FakeLlm(), "随便什么文本")
        assert draft["parsed_by"] == "llm"
        assert draft["target_regions"] == ["广东省"]
        assert draft["unparsed"] is False

    async def test_llm_failure_falls_back(self):
        class BrokenLlm:
            enabled = True

            async def extract_json(self, system, user, schema_hint=None):
                return None

        draft = await nlq.parse_nlq_with_llm(BrokenLlm(), "江苏机械制造企业采购")
        assert draft["parsed_by"] == nlq.RULE_VERSION
        assert draft["target_regions"] == ["江苏省"]
