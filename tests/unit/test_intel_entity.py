"""intel.entity 纯函数单元测试（名称规范化/信用代码校验/机构名启发式）。"""

from crawler.intel.entity import is_valid_credit_code, looks_like_org, normalize_name


def test_normalize_name_fullwidth_and_whitespace():
    assert normalize_name(" 辽宁银隆机械制造（集团）有限公司 ") == "辽宁银隆机械制造(集团)有限公司"
    assert normalize_name("ＡＢＣ　Trading Co") == "abctradingco"  # noqa: RUF001
    assert normalize_name("北京 ABC 科技有限公司") == "北京abc科技有限公司"


def test_normalize_name_idempotent():
    once = normalize_name("辽宁银隆机械制造（集团）有限公司")
    assert normalize_name(once) == once


def test_valid_credit_code():
    assert is_valid_credit_code("91210100MA0YL664X1")
    assert is_valid_credit_code("91370283MA94N1GD3E")
    # 小写输入归一后合法
    assert is_valid_credit_code("91210100ma0yl664x1")


def test_invalid_credit_code():
    assert not is_valid_credit_code(None)
    assert not is_valid_credit_code("")
    # 旧注册号（15 位）
    assert not is_valid_credit_code("130183L26976944")
    # USCC 排除字母 I/O/Z/S/V
    assert not is_valid_credit_code("91210100MA0YL664XI")
    assert not is_valid_credit_code("91210100MA0YL664X")


def test_looks_like_org_accepts_real_names():
    assert looks_like_org("辽宁银隆机械制造有限公司")
    assert looks_like_org("晋州市宏怡机械制造厂")
    assert looks_like_org("平度市自然资源局")
    assert looks_like_org("某市人民医院")
    assert looks_like_org("无锡某某精密机械有限公司")


def test_looks_like_org_rejects_noise():
    assert not looks_like_org(None)
    assert not looks_like_org("")
    assert not looks_like_org("详见公告")
    assert not looks_like_org("中标供应商名称")
    assert not looks_like_org("张三")
    assert not looks_like_org("公司")  # 过短
