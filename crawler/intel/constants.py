"""情报链路共享常量：来源主机 / 情报页面类型 / 数据源注册码。

分派链路：Spider 产 Item 带 parse_hint（情报类页面类型）-> pg_storage 写入
crawl_parse_task.parser_type -> parse_worker 直通分派专用解析器 ->
保存内容后按 `is_intel_page` 判定入队 intel_process_task（extract）。
"""

from urllib.parse import urlsplit

# ggzy 数据服务主机：门户为 Vue SPA 壳，数据来自 /yjcx/* 后端 JSON 接口（无签名可直采）
GGZY_DATA_HOST = "data.ggzy.gov.cn"
# ccgp 搜索主机：搜索接口存在 IP 级限流（"频繁访问"页），数据源注册默认禁用
CCGP_SEARCH_HOST = "search.ccgp.gov.cn"

# 情报类页面类型（parse_hint 直通分派 + intel 入队白名单）
INTEL_PAGE_TYPES = frozenset({"ggzy_json", "ccgp_list", "ccgp_notice", "company_site"})

# 默认数据源注册码（crawl_source.source_code，scripts/generate_intel_seeds.py 登记）
SOURCE_GGZY = "ggzy_data"
SOURCE_CCGP = "ccgp"

# ---- 采集种子配置（scripts/generate_intel_seeds.py 与 sources API 共用）----

GGZY_BASE = "https://data.ggzy.gov.cn"

# 首批行业关键词（制造业 + 软件信息服务业）
DEFAULT_INTEL_KEYWORDS = (
    "机械制造",
    "数控设备",
    "自动化设备",
    "智能制造",
    "电气设备",
    "仪器仪表",
    "工业软件",
    "包装材料",
)

# ggzy 企业搜索：result.records 列表 + total 翻页（截断 1 万）+ 注册详情扩散
GGZY_SEARCH_CONFIG = {
    "pagination": "page_param",
    "page_param": "pageNo",
    "page_size_param": "pageSize",
    "page_size": 20,
    "list_path": "result.records",
    "total_path": "result.total",
    "ok_code": "200",
    "detail_url_template": GGZY_BASE + "/yjcx/index/show?uniscid={uniscid}",
}

# ggzy 交易项目：result.data.records 列表 + 公告全文扩散
GGZY_BID_CONFIG = {
    "pagination": "page_param",
    "page_param": "pageNo",
    "page_size_param": "pageSize",
    "page_size": 20,
    "list_path": "result.data.records",
    "total_path": "result.data.total",
    "ok_code": "200",
    "detail_url_template": GGZY_BASE + "/yjcx/index/bid_show?id={id}",
}


def is_intel_page(page_type: str, final_url: str | None) -> bool:
    """判断解析结果是否需要入队情报处理（intel_process_task extract）。

    - 情报类页面类型直接命中；
    - 兼容历史任务：通用 json_api 采集且目标为 ggzy 数据服务主机。
    """
    if page_type in INTEL_PAGE_TYPES:
        return True
    if page_type == "json_api" and final_url:
        host = (urlsplit(final_url).hostname or "").lower()
        return host == GGZY_DATA_HOST
    return False
