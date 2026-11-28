"""URL 规范化单元测试：Fragment 剔除、参数重排等价、业务参数保留、跟踪参数剔除。"""

from crawler.core.url_normalizer import normalize_url


def test_remove_fragment():
    assert normalize_url("https://example.com/page#section") == "https://example.com/page"


def test_tracking_params_removed():
    url = "https://example.com/p?utm_source=twitter&utm_medium=social&id=1001"
    assert normalize_url(url) == "https://example.com/p?id=1001"


def test_business_params_preserved():
    assert (
        normalize_url("https://example.com/p?id=1001&lang=zh")
        == "https://example.com/p?id=1001&lang=zh"
    )


def test_param_reorder_equivalent():
    a = normalize_url("https://example.com/p?a=1&b=2")
    b = normalize_url("https://example.com/p?b=2&a=1")
    assert a == b == "https://example.com/p?a=1&b=2"


def test_default_port_stripped():
    assert normalize_url("https://example.com:443/p") == "https://example.com/p"
    assert normalize_url("http://example.com:80/p") == "http://example.com/p"


def test_relative_path_normalization():
    assert normalize_url("https://example.com/a/../b/./c") == "https://example.com/b/c"


def test_chinese_path_encoding_consistent():
    a = normalize_url("https://example.com/%E4%B8%AD%E6%96%87")
    b = normalize_url("https://example.com/中文")
    assert a == b


def test_extra_ignore_params():
    url = "https://example.com/p?spm=a.b&custom=1&id=2"
    assert normalize_url(url, extra_ignore_params={"custom"}) == "https://example.com/p?id=2"
    assert normalize_url(url) == "https://example.com/p?custom=1&id=2"


def test_case_insensitive_tracking_param():
    assert normalize_url("https://example.com/p?UTM_SOURCE=x&id=1") == "https://example.com/p?id=1"


def test_blank_query_values_kept():
    assert normalize_url("https://example.com/p?flag=&id=1") == "https://example.com/p?flag=&id=1"


def test_no_query_path_default():
    assert normalize_url("https://example.com") == "https://example.com/"
