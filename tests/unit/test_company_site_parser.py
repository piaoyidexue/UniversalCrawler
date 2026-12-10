"""CompanySiteParser 单元测试：页面分类 + 联系渠道 + 产品/岗位清单。"""

import json

from crawler.parser.company_site_parser import CompanySiteParser

ABOUT_HTML = """
<html><head><title>关于我们_青岛某机械制造有限公司</title>
<meta name="description" content="公司专注数控车床与自动化产线研发制造二十年。">
</head><body>
<div><p>青岛某机械制造有限公司成立于2005年，专注数控车床、自动化产线的研发与制造，
产品服务于汽车零部件与航空航天行业，现有员工三百余人，年产能两千台套。</p></div>
</body></html>
"""

CONTACT_HTML = """
<html><head><title>联系我们_青岛某机械制造有限公司</title></head><body>
<div><p>公司地址：青岛市城阳区某工业园88号，欢迎各界朋友莅临参观指导洽谈业务。</p>
<p>服务热线：400-800-1234，总机：0532-88886666，商务邮箱：sales@example-machine.com。</p>
<p>招聘投递：hr@example-machine.com，联系人手机13812345678请勿采集。</p></div>
</body></html>
"""

JOBS_HTML = """
<html><head><title>诚聘英才_青岛某机械制造有限公司</title></head><body>
<ul>
<li>数控车床装配工程师（10人）</li>
<li>电气自动化工程师（5人）</li>
<li>销售大区经理（3人）</li>
</ul>
<p>以上岗位长期招聘，待遇从优，欢迎投递简历至公司官方邮箱。</p>
</body></html>
"""

PRODUCT_HTML = """
<html><head><title>产品中心_青岛某机械制造有限公司</title></head><body>
<h2>数控车床系列</h2>
<h3>CK6140 数控车床</h3>
<h3>CK6150 数控车床</h3>
<h2>自动化产线</h2>
<p>公司提供整线自动化解决方案，覆盖上下料、检测与包装环节。</p>
</body></html>
"""


def test_about_page_classification_and_description():
    parsed = CompanySiteParser().parse(ABOUT_HTML, "https://example-machine.com/about/")
    assert parsed is not None
    assert parsed["page_type"] == "company_site"
    assert parsed["parser_version"] == "company-site-v1"
    assert parsed["metadata"]["page_category"] == "about"
    assert "数控车床" in parsed["description"]
    assert json.loads(parsed["content"])["page_category"] == "about"


def test_home_page_by_root_path():
    parsed = CompanySiteParser().parse(ABOUT_HTML, "https://example-machine.com/")
    assert parsed is not None
    assert parsed["metadata"]["page_category"] == "home"


def test_contact_extracts_official_channels_only():
    parsed = CompanySiteParser().parse(CONTACT_HTML, "https://example-machine.com/contact/")
    assert parsed is not None
    assert parsed["metadata"]["page_category"] == "contact"
    contact = parsed["metadata"]["contact"]
    assert "400-800-1234" in contact["phones"]
    assert "0532-88886666" in contact["phones"]
    assert "sales@example-machine.com" in contact["emails"]
    # 合规：个人手机号不入联系渠道
    assert all("13812345678" not in p for p in contact["phones"])


def test_jobs_page_extracts_job_titles():
    parsed = CompanySiteParser().parse(JOBS_HTML, "https://example-machine.com/jobs/")
    assert parsed is not None
    assert parsed["metadata"]["page_category"] == "jobs"
    titles = parsed["metadata"]["job_titles"]
    assert "数控车床装配工程师（10人）" in titles
    assert len(titles) == 3


def test_product_page_extracts_products():
    parsed = CompanySiteParser().parse(PRODUCT_HTML, "https://example-machine.com/products/")
    assert parsed is not None
    assert parsed["metadata"]["page_category"] == "product"
    products = parsed["metadata"]["products"]
    assert "CK6140 数控车床" in products
    assert "数控车床系列" in products


def test_title_keyword_fallback_classification():
    """URL 无语义时按标题关键词兜底分类。"""
    parsed = CompanySiteParser().parse(JOBS_HTML, "https://example-machine.com/page/123.html")
    assert parsed is not None
    assert parsed["metadata"]["page_category"] == "jobs"


def test_invalid_returns_none():
    parser = CompanySiteParser()
    assert parser.parse("", "https://example-machine.com/") is None
    assert parser.parse("plain text", "https://example-machine.com/") is None
    assert parser.parse("<html><body>短</body></html>", "https://example-machine.com/") is None
