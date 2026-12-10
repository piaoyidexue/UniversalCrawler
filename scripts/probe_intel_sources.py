"""企业情报 P0 数据源可达性探测（ccgp 政府采购 / ggzy 公共资源交易）。

用途：M2 采集接入前实测目标站点的可达性、响应结构与反爬情况，
决定 ggzy 走 JsonApiSpider 声明式配置还是专用 Spider / 降级省级站点。

运行：uv run python scripts/probe_intel_sources.py [--kw ERP] [--days 30]
结果：控制台摘要 + data/probe_intel_results.json（含响应片段，供人工研判）。

注意：仅低频探测（每站点 1~3 个请求），不做批量抓取；遵守来源访问规则。
"""

import argparse
import datetime as dt
import json
import re
import ssl
import sys
import urllib.error
import urllib.request
from pathlib import Path

UA_BROWSER = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)
UA_CRAWLER = "UniversalCrawler/1.2"
TIMEOUT = 25

# 部分政府站点证书链不完整，探测阶段允许放宽校验（仅探测脚本，采集链路不放宽）
_SSL_CTX = ssl.create_default_context()
_SSL_CTX.check_hostname = False
_SSL_CTX.verify_mode = ssl.CERT_NONE


def fetch(url: str, ua: str = UA_BROWSER, method: str = "GET", data: bytes | None = None) -> dict:
    """单请求探测：返回状态/类型/长度/片段，异常不抛出。"""
    req = urllib.request.Request(url, method=method, data=data)
    req.add_header("User-Agent", ua)
    req.add_header("Accept-Language", "zh-CN,zh;q=0.9")
    if data is not None:
        req.add_header("Content-Type", "application/x-www-form-urlencoded")
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT, context=_SSL_CTX) as resp:
            body = resp.read(200_000)
            text = body.decode("utf-8", errors="replace")
            return {
                "url": url,
                "ua": ua,
                "status": resp.status,
                "content_type": resp.headers.get("Content-Type", ""),
                "final_url": resp.url,
                "length": len(body),
                "snippet": re.sub(r"\s+", " ", text[:1500]),
            }
    except urllib.error.HTTPError as e:
        body = e.read(20_000).decode("utf-8", errors="replace") if e.fp else ""
        return {
            "url": url,
            "ua": ua,
            "status": e.code,
            "error": str(e),
            "snippet": re.sub(r"\s+", " ", body[:500]),
        }
    except Exception as e:
        return {"url": url, "ua": ua, "status": None, "error": f"{type(e).__name__}: {e}"}


def probe_ccgp(kw: str, days: int) -> list[dict]:
    """中国政府采购网搜索页 + 首条公告详情页。"""
    end = dt.date.today()
    start = end - dt.timedelta(days=days)
    results = []
    for scheme in ("http", "https"):
        url = (
            f"{scheme}://search.ccgp.gov.cn/bxsearch?searchtype=1&page_index=1"
            f"&bidSort=0&buyerName=&projectId=&pinMu=0&bidType=0&dbselect=bidx"
            f"&kw={urllib.request.quote(kw)}"
            f"&start_time={start:%Y:%m:%d}&end_time={end:%Y:%m:%d}"
            f"&timeType=6&displayZone=&zoneId=&pppStatus=0&agentName="
        )
        r = fetch(url)
        results.append(r)
        if r.get("status") == 200 and r.get("length", 0) > 2000:
            # 提取首条公告详情链接试采
            m = re.search(r'href="(http[s]?://www\.ccgp\.gov\.cn/[^"]+\.htm)"', r["snippet"])
            if m:
                results.append(fetch(m.group(1)))
            break  # 一个协议可达即止，避免多余请求
    # 对照：爬虫 UA 是否被区别对待
    results.append(fetch(url.replace("https://", "http://"), ua=UA_CRAWLER))
    return results


def probe_ggzy() -> list[dict]:
    """全国公共资源交易平台数据服务（2026-12 实测可用的 JSON 接口）。

    门户 data.ggzy.gov.cn 为 Vue SPA 壳，数据来自 /yjcx/* 后端 JSON 接口，
    无签名直抓：企业搜索 search / 注册详情 show / 项目列表 bid_list /
    公告全文 bid_show / 信用统计 searchDateTypeCount。
    """
    results = []
    results.append(fetch("https://data.ggzy.gov.cn/"))
    r = fetch(
        "https://data.ggzy.gov.cn/yjcx/index/search?keyword=%E5%88%B6%E9%80%A0&pageNo=1&pageSize=5"
    )
    results.append(r)
    uniscid = None
    try:
        data = json.loads(r.get("snippet", ""))
        recs = (data.get("result") or {}).get("records") or []
        if recs:
            uniscid = recs[0].get("uniscid")
    except (ValueError, AttributeError):
        pass
    if uniscid:
        results.append(
            fetch(f"https://data.ggzy.gov.cn/yjcx/index/show?uniscid={uniscid}&entname=")
        )
        results.append(
            fetch(
                f"https://data.ggzy.gov.cn/yjcx/index/bid_list?uniscid={uniscid}&tos=&pageNo=1&pageSize=5"
            )
        )
        results.append(
            fetch(f"https://data.ggzy.gov.cn/yjcx/index/searchDateTypeCount?keyword={uniscid}")
        )
    return results


def main() -> None:
    parser = argparse.ArgumentParser(description="企业情报数据源探测")
    parser.add_argument("--kw", default="ERP", help="ccgp 搜索关键词")
    parser.add_argument("--days", type=int, default=30, help="ccgp 时间窗（天）")
    args = parser.parse_args()

    print(f"== ccgp 政府采购（kw={args.kw}, 近 {args.days} 天）==")
    ccgp = probe_ccgp(args.kw, args.days)
    for r in ccgp:
        print(f"  [{r.get('status')}] {r.get('length', 0)}B {r['url'][:110]}")
        if r.get("error"):
            print(f"      error: {r['error']}")

    print("== ggzy 公共资源交易 ==")
    ggzy = probe_ggzy()
    for r in ggzy:
        print(f"  [{r.get('status')}] {r.get('length', 0)}B {r['url'][:110]}")
        if r.get("error"):
            print(f"      error: {r['error']}")

    out = Path("data/probe_intel_results.json")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(
        json.dumps({"ccgp": ccgp, "ggzy": ggzy}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    print(f"\n详细结果已写入 {out}")
    sys.exit(0)


if __name__ == "__main__":
    main()
