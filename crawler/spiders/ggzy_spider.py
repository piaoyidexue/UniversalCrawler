"""ggzy 全国公共资源交易平台数据服务采集 Spider。

继承配置驱动的 JsonApiSpider（翻页/详情扩散/业务码校验全部复用），
仅覆盖 parse_hint 使离线解析分派 GgzyJsonParser（result 信封，
区别于通用 JsonApiParser 的顶层 data 键）。

任务配置示例（json_api_config，企业搜索 + 注册详情扩散）：
    {
        "pagination": "page_param",
        "page_param": "pageNo", "page_size_param": "pageSize", "page_size": 20,
        "list_path": "result.records", "total_path": "result.total",
        "ok_code": "200",
        "detail_url_template":
            "https://data.ggzy.gov.cn/yjcx/index/show?uniscid={uniscid}"
    }

注意：search 接口 total 截断 1 万，实际翻页上限由 CLOSESPIDER_PAGECOUNT 控制。
"""

from crawler.spiders.json_api_spider import JsonApiSpider


class GgzySpider(JsonApiSpider):
    """ggzy 数据服务采集：parse_hint=ggzy_json 直通 GgzyJsonParser。"""

    name = "ggzy"

    def _build_json_item(self, response, duration_ms: int) -> dict:
        item = super()._build_json_item(response, duration_ms)
        item["parse_hint"] = "ggzy_json"
        return item
