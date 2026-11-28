"""域名边界校验单元测试：防止 example.com.evil.com / evil-example.com 绕过。"""

from crawler.middlewares.domain_limit import hostname_allowed
from crawler.middlewares.playwright_guard import (
    hostname_allowed as pw_hostname_allowed,
)
from crawler.middlewares.playwright_guard import (
    set_allowed_domains,
)

ALLOWED = ["example.com"]


def test_exact_match():
    assert hostname_allowed("example.com", ALLOWED)


def test_subdomain_match():
    assert hostname_allowed("www.example.com", ALLOWED)
    assert hostname_allowed("a.b.example.com", ALLOWED)


def test_suffix_lookalike_blocked():
    # 严禁 "example.com" in url 式判断可被绕过的场景
    assert not hostname_allowed("example.com.evil.com", ALLOWED)


def test_prefix_lookalike_blocked():
    assert not hostname_allowed("evil-example.com", ALLOWED)
    assert not hostname_allowed("example.com.cn", ALLOWED)


def test_case_insensitive():
    assert hostname_allowed("WWW.Example.COM", ALLOWED)


def test_empty_hostname_blocked():
    assert not hostname_allowed("", ALLOWED)
    assert not hostname_allowed(None, ALLOWED)


def test_playwright_guard_default_allows_when_unconfigured():
    set_allowed_domains([])
    assert pw_hostname_allowed("anything.com")


def test_playwright_guard_enforces_boundary():
    set_allowed_domains(["example.com"])
    assert pw_hostname_allowed("example.com")
    assert pw_hostname_allowed("sub.example.com")
    assert not pw_hostname_allowed("example.com.evil.com")
    set_allowed_domains([])  # 恢复未配置状态
