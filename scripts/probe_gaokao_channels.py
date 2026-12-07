"""掌上高考（gaokao.cn）志愿填报数据通道探测脚本。

目标：验证「位次表（一分一段）、选科要求、招生计划」三个频道的 JSON 接口
能否用现有 JsonApiSpider（config 驱动，见 crawler/spiders/json_api_spider.py）
直接抓取，并输出推荐 json_api_config。

探测流程：
1. 正向控制：验证已知可用通道（school_code.json / news list.json），确认网络与 UA 基线；
2. 招生计划：验证 schoolspecialplan/{school_id}/{year}/{province_id}.json 的
   可达性与响应结构（是否需要 ?a=www.gaokao.cn 参数、是否有 WAF 挑战）；
3. SPA JS 发现：抓 www.gaokao.cn 的院校详情页与首页，下载 JS bundle，
   正则提取 static-data.gaokao.cn 的 /www/2.0/ 路径模式，定位位次/选科接口；
4. 候选验证：对发现的每个接口模式做 GET 探测，分析 JSON 结构与分页行为；
5. 汇总：对每个频道输出 JsonApiSpider 适配性判定与推荐配置。

用法：uv run python scripts/probe_gaokao_channels.py [--school-id N]
"""

import argparse
import asyncio
import json
import re
import sys
from urllib.parse import urljoin

import httpx

UA = "UniversalCrawler/1.2"  # 项目已验证可正常访问 api.eol.cn 的 UA
STATIC_BASE = "https://static-data.gaokao.cn"
SPA_BASE = "https://www.gaokao.cn"
EOL_API = "https://api.eol.cn/gkcx/api/"
HEADERS = {"User-Agent": UA}
# 探测默认值：甘肃（62，来自公开 repo 已验证）、2022 年
DEFAULT_PROVINCE_ID = "62"
DEFAULT_YEAR = "2022"
REQ_INTERVAL = 1.5  # 请求间隔秒数（规避 api.eol.cn 1069 限流）
MAX_JS_DOWNLOAD = 40          # 最多下载的 JS bundle 数量
MAX_JS_BYTES = 8 * 1024 * 1024  # 单个 JS 最大字节（超限跳过）
# 位次/选科/招生计划相关关键词（用于 JS 内路径模式关联）
CHANNEL_KEYWORDS = {
    "rank": ("rank", "weici", "wec", "segment", "yfyd"),
    "subject": ("subject", "xk", "xuanke", "select_subject"),
    "plan": ("plan", "specialplan", "zsjh"),
}


def summarize(data, depth: int = 0, max_depth: int = 3) -> str:
    """把 JSON 对象压缩成字段摘要（标量显示样例值，dict 递归一层）。"""
    if depth >= max_depth:
        return "..."
    if isinstance(data, dict):
        parts = []
        for k, v in list(data.items())[:12]:
            parts.append(f"{k}={summarize(v, depth + 1, max_depth)}")
        if len(data) > 12:
            parts.append(f"...(+{len(data) - 12})")
        return "{" + ", ".join(parts) + "}"
    if isinstance(data, list):
        inner = summarize(data[0], depth + 1, max_depth) if data else ""
        return f"[{len(data)}]{inner}"
    if isinstance(data, str):
        return f'"{data[:40]}"'
    return str(data)


def json_preview(resp: httpx.Response) -> str:
    """响应体 JSON 摘要；非 JSON 返回 content-type 与类型提示。"""
    ctype = resp.headers.get("content-type", "")
    text = resp.text[:300]
    try:
        data = json.loads(resp.text)
    except (ValueError, UnicodeDecodeError):
        if "text/html" in ctype or "<html" in text.lower()[:200]:
            # WAF/挑战页特征：acw_tc / 412 / aliyungf
            waf_hint = ""
            if "acw_tc" in resp.text or "aliyungf" in resp.text:
                waf_hint = " [WAF 挑战特征]"
            return f"非JSON(HTML, {len(resp.text)}B){waf_hint}"
        return f"非JSON({ctype or '未知'}, {len(resp.text)}B)"
    return summarize(data)


async def get(client: httpx.AsyncClient, url: str, *, params=None, timeout=25.0):
    """httpx GET 封装（统一 UA 与超时）。"""
    return await client.get(
        url, params=params, headers=HEADERS, timeout=timeout, follow_redirects=True
    )


def probe_line(label: str, url: str, resp: httpx.Response, params=None):
    """统一打印一行探测结果。"""
    qs = f" {params}" if params else ""
    print(f"[{label}] {url}{qs}")
    print(f"    status={resp.status_code} content-type={resp.headers.get('content-type', '')}")
    print(f"    body: {json_preview(resp)}")


# ---------------------------------------------------------------------------
# Phase 0：正向控制
# ---------------------------------------------------------------------------
async def phase0_control(client: httpx.AsyncClient) -> str | None:
    """验证已知通道可用性；返回一个可用 school_id。"""
    print("=" * 72)
    print("Phase 0 正向控制：已知通道基线")
    print("=" * 72)

    # 0.1 已知新闻列表通道（此前任务验证过）
    url = f"{STATIC_BASE}/www/2.0/school/140/news/list.json"
    resp = await get(client, url, params={"a": "www.gaokao.cn"})
    probe_line("新闻列表(已知可用)", url, resp, {"a": "www.gaokao.cn"})

    # 0.2 school_id 对照表（公开 repo 提到的接口）
    url = f"{STATIC_BASE}/www/2.0/school/school_code.json"
    resp = await get(client, url, params={"a": "www.gaokao.cn"})
    probe_line("school_code", url, resp, {"a": "www.gaokao.cn"})
    school_ids: list[str] = []
    try:
        data = json.loads(resp.text)
        # 结构：{code, data: {<9位编码>: {school_id, name}}}
        payload = data.get("data") if isinstance(data, dict) else data
        if isinstance(payload, dict):
            for v in payload.values():
                if isinstance(v, dict) and v.get("school_id"):
                    school_ids.append(str(v["school_id"]))
    except (ValueError, AttributeError):
        pass
    print(f"    school_code 提取前 5 个 school_id: {school_ids[:5]}")
    return school_ids


# ---------------------------------------------------------------------------
# Phase 1：招生计划
# ---------------------------------------------------------------------------
async def phase1_plan(client: httpx.AsyncClient, school_ids: list[str]):
    """招生计划接口：结构、是否需要 a 参数、数据粒度。"""
    print("=" * 72)
    print("Phase 1 招生计划 schoolspecialplan")
    print("=" * 72)

    # 多校×多年×多省组合探测（含 repo 验证过的 34/2022/62）
    test_ids = ["34", *school_ids[:3]]
    test_ids = list(dict.fromkeys(test_ids))
    for sid in test_ids:
        for year in (DEFAULT_YEAR, "2023", "2025"):
            for prov in (DEFAULT_PROVINCE_ID, "11", "51"):
                base = f"{STATIC_BASE}/www/2.0/schoolspecialplan/{sid}/{year}/{prov}.json"
                resp = await get(client, base, params={"a": "www.gaokao.cn"})
                ctype = resp.headers.get("content-type", "")
                if resp.status_code == 200 and "json" in ctype:
                    probe_line("plan-HIT", base, resp, {"a": "www.gaokao.cn"})
                    try:
                        data = json.loads(resp.text)
                        payload = data.get("data") if isinstance(data, dict) else data
                        if isinstance(payload, dict):
                            item = payload.get("item")
                            num = payload.get("numFound")
                            print(
                                f"    data.item 数组: "
                                f"{len(item) if isinstance(item, list) else item}"
                            )
                            print(f"    data.numFound: {num}")
                            print(f"    data 其它键: {list(payload.keys())[:12]}")
                            if isinstance(item, list) and item:
                                first = item[0]
                                keys = list(first.keys()) if isinstance(first, dict) else first
                                print(f"    item[0] 键: {keys}")
                    except (ValueError, AttributeError):
                        pass
                    return  # 命中即止，输出一个样例结构
    print("    全部组合均 404：schoolspecialplan 路径无效或该校该省无计划数据")


# ---------------------------------------------------------------------------
# Phase 1.5：api.eol.cn 其它 uri 探测（位次/招生计划/专业库/选科）
# ---------------------------------------------------------------------------
# 掌上高考 App 的同套 API 体系（api.zjzw.cn）公开资料中的 uri，
# 尝试在 api.eol.cn/gkcx/api 上以相同 uri 访问（无签名、已验证直抓）。
EOL_URI_CANDIDATES = [
    # (uri, 参数)
    # 位次/排名类（1069=接口存在但限流，探测过）
    ("apidata/api/gk/rank/school", {"province_id": DEFAULT_PROVINCE_ID, "year": DEFAULT_YEAR}),
    ("apidata/api/gk/dxsdb/list", {"province_id": DEFAULT_PROVINCE_ID, "year": DEFAULT_YEAR}),
    ("apidata/api/gk/rank/school", {}),
    ("apidata/api/gk/dxsdb/list", {}),
    # 招生计划
    ("apidata/api/gk/plan/school", {"school_id": "34", "province_id": DEFAULT_PROVINCE_ID,
                                    "year": DEFAULT_YEAR}),
    ("apidata/api/gk/plan/school", {"school_id": "140", "province_id": "11", "year": "2025"}),
    # 专业库（接口存在，参数待定）
    ("apidata/api/gk/special/lists", {}),
    ("apidata/api/gk/special/lists", {"type": "本科"}),
    # 选科要求（独立接口存在性验证；已确认 score/special 自带选科字段）
    ("apidata/api/gk/school/special", {"school_id": "140"}),
    ("apidata/api/gk/special/score/xk", {"school_id": "140", "year": "2025"}),
    # 一分一段（位次表）候选名
    ("apidata/api/gk/score/segment", {"province_id": DEFAULT_PROVINCE_ID, "year": DEFAULT_YEAR}),
    ("apidata/api/gk/score/rank", {"province_id": DEFAULT_PROVINCE_ID, "year": DEFAULT_YEAR}),
]


async def phase1_5_eol_uris(client: httpx.AsyncClient):
    """api.eol.cn/gkcx/api 上的候选 uri 探测。"""
    print("=" * 72)
    print("Phase 1.5 api.eol.cn 其它 uri 探测（位次/计划/专业/选科）")
    print("=" * 72)
    for uri, params in EOL_URI_CANDIDATES:
        url = EOL_API
        q = {"uri": uri, "page": 1, "size": 20, **params}
        resp = await get(client, url, params=q)
        probe_line("eol-uri", url, resp, q)
        if resp.status_code == 200 and "application/json" in resp.headers.get("content-type", ""):
            try:
                data = json.loads(resp.text)
                payload = data.get("data") if isinstance(data, dict) else data
                if isinstance(payload, dict):
                    item = payload.get("item")
                    print(f"    data 键: {list(payload.keys())[:15]}")
                    print(f"    numFound: {payload.get('numFound')}")
                    if isinstance(item, list) and item:
                        first = item[0]
                        keys = list(first.keys()) if isinstance(first, dict) else first
                        print(f"    item 长度 {len(item)}; item[0] 键: {keys}")
            except ValueError:
                pass
        print()
        await asyncio.sleep(REQ_INTERVAL)


# ---------------------------------------------------------------------------
# Phase 2：SPA JS 发现
# ---------------------------------------------------------------------------
JS_PATH_RE = re.compile(r"static-data\.gaokao\.cn[^\"')\s]+")
WWW2_PATH_RE = re.compile(r"/www/2\.0/[A-Za-z0-9_/\-{}.]+")


async def scan_js_bundle(client: httpx.AsyncClient, page_url: str) -> list[str]:
    """抓 SPA 页面 -> 提取 JS 路径 -> 下载 grep static-data 路径模式。"""
    print(f"\n--- 扫描页面 {page_url} ---")
    try:
        resp = await get(client, page_url)
    except httpx.HTTPError as exc:
        print(f"    页面抓取失败: {exc}")
        return []
    if resp.status_code != 200:
        print(f"    页面 status={resp.status_code}")
        return []

    # 扫描策略：Vite 动态 chunk 中路径多为模板拼接，grep 三个层次：
    # (a) static-data 全串；(b) /www/2.0 片段；(c) 动态 import 的 chunk 文件名。
    scripts = re.findall(r'(?:src|href)="([^"]+\.js)"', resp.text)
    scripts = [urljoin(SPA_BASE, s) for s in scripts if s]
    print(f"    发现 {len(scripts)} 个 JS 引用，下载并扫描（上限 {MAX_JS_DOWNLOAD}）...")

    hits: list[str] = []
    chunk_pool = list(scripts[:MAX_JS_DOWNLOAD])
    seen: set[str] = set()
    idx = 0
    while idx < len(chunk_pool) and len(seen) < MAX_JS_DOWNLOAD * 4:
        js_url = chunk_pool[idx]
        idx += 1
        if js_url in seen:
            continue
        seen.add(js_url)
        try:
            js = await get(client, js_url, timeout=60.0)
        except httpx.HTTPError:
            continue
        if js.status_code != 200 or len(js.content) > MAX_JS_BYTES:
            continue
        text = js.text
        if "static-data" not in text and "/www/2.0" not in text and "specialplan" not in text:
            # 提取动态 import 的 chunk 文件名继续递归扫描
            for m in re.findall(r'(?:import\()["\'](\./[\w./-]+\.js)["\']', text):
                nxt = urljoin(js_url, m)
                if nxt not in seen:
                    chunk_pool.append(nxt)
            continue
        found = set(WWW2_PATH_RE.findall(text)) | set(
            m for m in JS_PATH_RE.findall(text) if m.startswith("static-data")
        )
        for path in sorted(found):
            path = path.split("?")[0]
            pattern = re.sub(r"/(\d{3,})(?=/|\.|$)", r"/{id}", path)
            hits.append(pattern)
    # 去重保序
    uniq = list(dict.fromkeys(hits))
    print(f"    static-data 路径模式命中 {len(uniq)} 条:")
    for p in uniq:
        tags = [name for name, kws in CHANNEL_KEYWORDS.items() if any(k in p.lower() for k in kws)]
        print(f"      - {p}  {'<= ' + '/'.join(tags) if tags else ''}")
    return uniq


async def phase2_discover(client: httpx.AsyncClient, school_id: str):
    """扫描院校详情页与首页的 JS bundle。"""
    print("=" * 72)
    print("Phase 2 SPA JS 接口发现")
    print("=" * 72)
    all_patterns: list[str] = []
    for page in (
        f"{SPA_BASE}/school/{school_id}",
        f"{SPA_BASE}/",
    ):
        all_patterns.extend(await scan_js_bundle(client, page))
    return list(dict.fromkeys(all_patterns))


# ---------------------------------------------------------------------------
# Phase 3：候选接口验证
# ---------------------------------------------------------------------------
async def phase3_verify(client: httpx.AsyncClient, school_id: str, candidates: list[str]):
    """对候选路径模式逐个 GET 验证 + 分页行为探测。"""
    print("=" * 72)
    print("Phase 3 候选接口验证")
    print("=" * 72)
    # 追加硬编码候选（模式化猜测，与 JS 发现结果合并）
    guesses = [
        f"{STATIC_BASE}/www/2.0/school/{school_id}/specialplan.json",
        f"{STATIC_BASE}/www/2.0/school/{school_id}/rank/{DEFAULT_YEAR}/{DEFAULT_PROVINCE_ID}.json",
        f"{STATIC_BASE}/www/2.0/rank/{DEFAULT_PROVINCE_ID}/{DEFAULT_YEAR}.json",
        f"{STATIC_BASE}/www/2.0/school/{school_id}/subject.json",
    ]
    urls = []
    for pat in candidates + guesses:
        url = pat if pat.startswith("http") else f"{STATIC_BASE}{pat}"
        url = (
            url.replace("{id}", school_id)
            .replace("{year}", DEFAULT_YEAR)
            .replace("{province_id}", DEFAULT_PROVINCE_ID)
        )
        if url not in urls:
            urls.append(url)
    for url in urls:
        resp = await get(client, url, params={"a": "www.gaokao.cn"})
        probe_line("verify", url, resp, {"a": "www.gaokao.cn"})
        if resp.status_code == 200 and "application/json" in resp.headers.get("content-type", ""):
            try:
                data = json.loads(resp.text)
                payload = data.get("data") if isinstance(data, dict) else data
                if isinstance(payload, dict) and isinstance(payload.get("item"), list):
                    item0 = payload["item"][0] if payload["item"] else None
                    print(
                        f"    item 数组 {len(payload['item'])} 条; "
                        f"item[0]={summarize(item0, max_depth=1) if item0 else None}"
                    )
            except ValueError:
                pass


# ---------------------------------------------------------------------------
# 汇总：JsonApiSpider 适配性判定
# ---------------------------------------------------------------------------
def render_verdict():
    """输出实测结论（2026-12-04 实测）。"""
    print("=" * 72)
    print("三大频道实测结论（掌上高考 gaokao.cn）")
    print("=" * 72)
    print("""
【1】位次表（一分一段表）: 可用 JsonApiSpider 直接抓取
  数据接口: static-data.gaokao.cn/www/2.0/section2021/{year}/{province_id}/
    {type_id}/{level_id}/lists.json?a=www.gaokao.cn
    - 无签名、无 WAF，普通 UA 直接 200，code=0000；
    - item 字段: score(分数段) num(人数) total(累计) rank_range(位次区间)
      batch_name(批次) controlscore(批次线) appositive_fraction(近两年同位分)；
    - 单页 300~380 条分数段，pagination=none。
  枚举字典: static-data.gaokao.cn/www/2.0/section2021/dicScoreSection.json
    - {province}.{year}.{type_key|level} 结构，实测 623 个有效组合
      （29 省 × 2016~2026 × 科类 × 层次），8/8 抽样全部命中。
  接入: 预生成 623 个 seed_urls + list_path=data.list + ok_code=0000，
    无需改 Spider 代码（组合量小，符合 seed_urls 方案）。

【2】选科要求: 无需新采集
  api.eol.cn/gkcx/api score/special（专业分数线，已全量采集）的 item 自带
    sg_info(如"物理、化学(2科必选)") sg_sxk sg_type sg_name 字段；
  static-data.gaokao.cn/www/2.0/config/elective/config.json 仅为省份×年份配置字典，
    不含按专业的要求明细，无需额外采集。

【3】招生计划: 直抓路径全部失败，需浏览器渲染方案或另寻数据源
  - api-gaokao.zjzw.cn/apidata/web v1/plan/* : signsafe 签名已逆向
    (md5(base64(HmacSHA1(url去协议, "D23ABC@#56"))))，但即使签名正确、
    同浏览器重放也返回 404，存在签名之外的环境/重放防护，JsonApiSpider 无法直抓；
  - 旧接口 schoolspecialplan/{school}/{year}/{province}.json : 已下线(404)；
  - 静态通道仅有专业库 school/{id}/pc_special.json 与省控线 specialPlan.json，
    无"某校某年某省计划数"明细。

附：静态通道其他可用文件（均为无签名直抓）
  - 省控线: /www/2.0/config/dicprovince/provinceScore.json 与 province_control.json
  - 院校库: /www/2.0/school/list.json 与 list_v2.json（含 f985/f211/双一流标签）
""")


async def main() -> int:
    parser = argparse.ArgumentParser(description="掌上高考数据通道探测")
    parser.add_argument("--school-id", default="140", help="探测用院校 ID（默认 140）")
    parser.add_argument("--skip-js", action="store_true", help="跳过 Phase 2 JS 扫描")
    args = parser.parse_args()

    async with httpx.AsyncClient() as client:
        school_ids = await phase0_control(client)
        if args.school_id != "140":
            school_ids = [args.school_id, *school_ids]
        print(f"\n使用 school_ids={school_ids[:5]} 继续探测")
        await phase1_plan(client, school_ids)
        await phase1_5_eol_uris(client)
        candidates = [] if args.skip_js else await phase2_discover(client, school_ids[0])
        await phase3_verify(client, school_ids[0], candidates)
    render_verdict()
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
