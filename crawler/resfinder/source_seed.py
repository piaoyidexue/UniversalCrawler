"""资源发现 12 类渠道数据源 seed（约 54 源）。

启用策略：仅开放资源库（open_library）与网盘官方解析器默认启用；
其余源待凭据配置/条款核验后由管理台启用。Telegram 频道批源的 channels
列表留空，启用前须在管理台填入已核验的公开频道用户名。
"""

from crawler.resfinder.constants import (
    ADAPTER_BLOG,
    ADAPTER_DISCORD,
    ADAPTER_FORUM,
    ADAPTER_GITHUB,
    ADAPTER_MANUAL,
    ADAPTER_NETDISK_OFFICIAL,
    ADAPTER_NETDISK_SEARCH,
    ADAPTER_OPEN_LIBRARY,
    ADAPTER_REDDIT,
    ADAPTER_RSS,
    ADAPTER_SEARCH_ENGINE,
    ADAPTER_SOCIAL,
    ADAPTER_TELEGRAM,
    CHANNEL_BLOG,
    CHANNEL_DISCORD,
    CHANNEL_FORUM,
    CHANNEL_GITHUB,
    CHANNEL_NETDISK_OFFICIAL,
    CHANNEL_NETDISK_SEARCH,
    CHANNEL_OPEN_LIBRARY,
    CHANNEL_REDDIT,
    CHANNEL_RSS,
    CHANNEL_SEARCH_ENGINE,
    CHANNEL_SOCIAL,
    CHANNEL_TELEGRAM,
)


def _src(
    code: str,
    name: str,
    channel: str,
    adapter: str = ADAPTER_MANUAL,
    endpoint: str | None = None,
    config: dict | None = None,
    credentials: str | None = None,
    enabled: bool = False,
    priority: int = 5,
    interval: int = 1440,
    terms: str | None = None,
) -> dict:
    return {
        "source_code": code,
        "source_name": name,
        "channel_type": channel,
        "adapter_type": adapter,
        "endpoint": endpoint,
        "config": config or {},
        "credentials_ref": credentials,
        "enabled": enabled,
        "priority": priority,
        "collect_interval_minutes": interval,
        "terms_note": terms,
    }


# ---- 1. Telegram 频道批源（10 个主题批源，channels 待核验后填入）----
_TG_BATCHES = [
    ("tg_video_1", "Telegram 影视频道批 1"),
    ("tg_video_2", "Telegram 影视频道批 2"),
    ("tg_ebook_1", "Telegram 电子书频道批 1"),
    ("tg_ebook_2", "Telegram 电子书频道批 2"),
    ("tg_course_1", "Telegram 课程频道批 1"),
    ("tg_course_2", "Telegram 课程频道批 2"),
    ("tg_software_1", "Telegram 软件频道批 1"),
    ("tg_audio_1", "Telegram 音频频道批 1"),
    ("tg_netdisk_1", "Telegram 网盘专题频道批 1"),
    ("tg_mixed_1", "Telegram 综合资源频道批 1"),
]

# ---- 7. RSS 订阅（10 个真实公开 feed）----
_RSS_FEEDS = [
    ("rss_iplaysoft", "异次元软件世界", "https://www.iplaysoft.com/feed"),
    ("rss_appinn", "小众软件", "https://www.appinn.com/feed/"),
    ("rss_ruanyifeng", "阮一峰的网络日志", "https://www.ruanyifeng.com/blog/atom.xml"),
    ("rss_freehao123", "免费资源部落", "https://www.freehao123.com/feed/"),
    ("rss_landian", "蓝点网", "https://www.landiannews.com/feed"),
    ("rss_sspai", "少数派", "https://sspai.com/feed"),
    ("rss_cnblogs", "博客园", "https://www.cnblogs.com/rss"),
    ("rss_36kr", "36氪", "https://36kr.com/feed"),
    ("rss_ifanr", "爱范儿", "https://www.ifanr.com/feed"),
    ("rss_geekpark", "极客公园", "https://www.geekpark.net/rss"),
]

# ---- 8. 博客/资源站（sitemap 发现，5 站）----
_BLOG_SITES = [
    ("blog_iplaysoft", "异次元软件世界", "https://www.iplaysoft.com/sitemap.xml"),
    ("blog_appinn", "小众软件", "https://www.appinn.com/sitemap.xml"),
    ("blog_freehao123", "免费资源部落", "https://www.freehao123.com/sitemap.xml"),
    ("blog_landian", "蓝点网", "https://www.landiannews.com/sitemap.xml"),
    ("blog_ruanyifeng", "阮一峰的网络日志", "https://www.ruanyifeng.com/blog/sitemap.xml"),
]

SOURCE_SEED: list[dict] = (
    [
        _src(
            code,
            name,
            CHANNEL_TELEGRAM,
            adapter=ADAPTER_TELEGRAM,
            config={"channels": [], "backfill_limit": 500, "batch_size": 100},
            credentials="RES_TG_API_ID,RES_TG_API_HASH,RES_TG_STRING_SESSION",
            priority=1,
            interval=60,
            terms="仅采集公开频道；启用前填入已核验频道用户名并遵守 Telegram API 条款",
        )
        for code, name in _TG_BATCHES
    ]
    + [
        # ---- 2. Reddit 社区（5 个真实 sub）----
        _src(
            "reddit_datahoarder",
            "Reddit r/DataHoarder",
            CHANNEL_REDDIT,
            adapter=ADAPTER_REDDIT,
            endpoint="https://www.reddit.com",
            config={"subreddit": "DataHoarder", "queries": ["pan.baidu", "quark", "alipan", "115"]},
            credentials="RES_REDDIT_CLIENT_ID,RES_REDDIT_CLIENT_SECRET",
            priority=2,
            terms="公开 JSON 接口限速访问；可选 OAuth 提升限额",
        ),
        _src(
            "reddit_opendirectories",
            "Reddit r/opendirectories",
            CHANNEL_REDDIT,
            adapter=ADAPTER_REDDIT,
            endpoint="https://www.reddit.com",
            config={"subreddit": "opendirectories", "queries": []},
            credentials="RES_REDDIT_CLIENT_ID,RES_REDDIT_CLIENT_SECRET",
            priority=2,
        ),
        _src(
            "reddit_ebooks",
            "Reddit r/ebooks",
            CHANNEL_REDDIT,
            adapter=ADAPTER_REDDIT,
            endpoint="https://www.reddit.com",
            config={"subreddit": "ebooks", "queries": ["pan.baidu", "alipan"]},
            priority=3,
        ),
        _src(
            "reddit_roms",
            "Reddit r/Roms",
            CHANNEL_REDDIT,
            adapter=ADAPTER_REDDIT,
            endpoint="https://www.reddit.com",
            config={"subreddit": "Roms", "queries": []},
            priority=3,
        ),
        _src(
            "reddit_piracy",
            "Reddit r/Piracy",
            CHANNEL_REDDIT,
            adapter=ADAPTER_REDDIT,
            endpoint="https://www.reddit.com",
            config={"subreddit": "Piracy", "queries": ["megathread"]},
            priority=3,
            terms="仅索引公开帖子中的分享链接；遵守社区规则",
        ),
        # ---- 3. GitHub 资源索引项目（3 组搜索主题）----
        _src(
            "github_netdisk_cn",
            "GitHub 网盘资源合集",
            CHANNEL_GITHUB,
            adapter=ADAPTER_GITHUB,
            endpoint="https://api.github.com",
            config={"queries": ["网盘资源合集"], "type": "repositories", "per_page": 30},
            credentials="RES_GITHUB_TOKEN",
            priority=2,
            terms="Search API 匿名 10 req/min，token 提升限额；README 经 raw 公开拉取",
        ),
        _src(
            "github_alipan",
            "GitHub 阿里云盘资源",
            CHANNEL_GITHUB,
            adapter=ADAPTER_GITHUB,
            endpoint="https://api.github.com",
            config={"queries": ["阿里云盘资源"], "type": "repositories", "per_page": 30},
            credentials="RES_GITHUB_TOKEN",
            priority=2,
        ),
        _src(
            "github_quark",
            "GitHub 夸克网盘资源",
            CHANNEL_GITHUB,
            adapter=ADAPTER_GITHUB,
            endpoint="https://api.github.com",
            config={"queries": ["夸克网盘资源"], "type": "repositories", "per_page": 30},
            credentials="RES_GITHUB_TOKEN",
            priority=2,
        ),
        # ---- 4. Discord 社区（Bot 须被邀请进目标服务器）----
        _src(
            "discord_channels",
            "Discord 资源社区",
            CHANNEL_DISCORD,
            adapter=ADAPTER_DISCORD,
            endpoint="https://discord.com/api/v10",
            config={"channel_ids": []},
            credentials="RES_DISCORD_BOT_TOKEN",
            priority=4,
            terms="Bot 须获服务器管理员邀请并授权读取消息历史；启用前填入频道 ID",
        ),
        # ---- 5. 国内论坛（Discuz RSS / V2EX）----
        _src(
            "forum_v2ex",
            "V2EX",
            CHANNEL_FORUM,
            adapter=ADAPTER_FORUM,
            endpoint="https://www.v2ex.com/index.xml",
            config={"mode": "rss"},
            priority=3,
        ),
        _src(
            "forum_52pojie",
            "吾爱破解",
            CHANNEL_FORUM,
            adapter=ADAPTER_FORUM,
            endpoint="https://www.52pojie.cn/forum.php?mod=rss",
            config={"mode": "rss"},
            priority=3,
            terms="仅公开 RSS；遵守论坛条款与限速",
        ),
        _src(
            "forum_pcbeta",
            "远景论坛",
            CHANNEL_FORUM,
            adapter=ADAPTER_FORUM,
            endpoint="https://bbs.pcbeta.com/forum.php?mod=rss",
            config={"mode": "rss"},
            priority=3,
        ),
        _src(
            "forum_right",
            "恩山无线论坛",
            CHANNEL_FORUM,
            adapter=ADAPTER_FORUM,
            endpoint="https://www.right.com.cn/forum/forum.php?mod=rss",
            config={"mode": "rss"},
            priority=4,
        ),
        _src(
            "forum_hostloc",
            "全球主机交流论坛",
            CHANNEL_FORUM,
            adapter=ADAPTER_FORUM,
            endpoint="https://hostloc.com/forum.php?mod=rss",
            config={"mode": "rss"},
            priority=4,
        ),
        # ---- 6. 搜索引擎（官方 API 优先，SERP best-effort 默认禁用）----
        _src(
            "se_brave",
            "Brave Search API",
            CHANNEL_SEARCH_ENGINE,
            adapter=ADAPTER_SEARCH_ENGINE,
            endpoint="https://api.search.brave.com/res/v1/web/search",
            config={"engine": "brave", "queries": ["阿里云盘 资源", "夸克网盘 分享"]},
            credentials="RES_BRAVE_KEY",
            priority=2,
            interval=720,
        ),
        _src(
            "se_google_cse",
            "Google 可编程搜索",
            CHANNEL_SEARCH_ENGINE,
            adapter=ADAPTER_SEARCH_ENGINE,
            endpoint="https://www.googleapis.com/customsearch/v1",
            config={
                "engine": "google_cse",
                "cx": "",
                "queries": ["pan.quark.cn/s/", "alipan.com/s/"],
            },
            credentials="RES_GOOGLE_CSE_KEY",
            priority=2,
            interval=720,
            terms="启用前填入 CSE cx；免费配额 100 次/日",
        ),
        _src(
            "se_baidu_serp",
            "百度 SERP（best-effort）",
            CHANNEL_SEARCH_ENGINE,
            adapter=ADAPTER_SEARCH_ENGINE,
            endpoint="https://www.baidu.com/s",
            config={"engine": "baidu_serp", "queries": ["阿里云盘资源分享"]},
            priority=5,
            interval=1440,
            terms="无官方 API，公开 SERP 解析仅供研究，强限速且默认禁用",
        ),
    ]
    + [
        _src(
            code,
            name,
            CHANNEL_RSS,
            adapter=ADAPTER_RSS,
            endpoint=feed,
            config={"feed_url": feed},
            priority=3,
            interval=360,
        )
        for code, name, feed in _RSS_FEEDS
    ]
    + [
        _src(
            code,
            name,
            CHANNEL_BLOG,
            adapter=ADAPTER_BLOG,
            endpoint=sitemap,
            config={"sitemap_url": sitemap, "max_pages": 20},
            priority=3,
        )
        for code, name, sitemap in _BLOG_SITES
    ]
    + [
        # ---- 9. 社交媒体（Bilibili/微博公开接口；其余 manual 台账）----
        _src(
            "social_bilibili",
            "Bilibili 公开搜索",
            CHANNEL_SOCIAL,
            adapter=ADAPTER_SOCIAL,
            endpoint="https://api.bilibili.com",
            config={"engine": "bilibili", "queries": ["网盘资源", "阿里云盘"]},
            priority=3,
            terms="公开搜索接口（buvid3 + WBI 签名），限速访问",
        ),
        _src(
            "social_weibo",
            "微博公开搜索",
            CHANNEL_SOCIAL,
            adapter=ADAPTER_SOCIAL,
            endpoint="https://m.weibo.cn",
            config={"engine": "weibo", "queries": ["阿里云盘", "夸克网盘"]},
            priority=3,
            terms="m.weibo.cn 公开容器接口，限速访问",
        ),
        _src(
            "social_xiaohongshu",
            "小红书",
            CHANNEL_SOCIAL,
            terms="无公开 API 且强反爬，仅台账登记；合作授权后接入",
        ),
        _src(
            "social_douyin",
            "抖音",
            CHANNEL_SOCIAL,
            terms="无公开搜索 API，仅台账登记；合作授权后接入",
        ),
        _src(
            "social_x",
            "X (Twitter)",
            CHANNEL_SOCIAL,
            terms="官方 API 付费订阅，仅台账登记；购置配额后接入",
        ),
        # ---- 10. 第三方网盘搜索插件（公开搜索页，启用前核验格式与条款）----
        _src(
            "plugin_mipan",
            "觅盘",
            CHANNEL_NETDISK_SEARCH,
            adapter=ADAPTER_NETDISK_SEARCH,
            endpoint="https://www.mipan.so/",
            config={"search_url_template": "", "method": "GET", "parse": "html"},
            priority=2,
            terms="实测有反爬 token/换链接机制（/api/v2/token+reveal），不绕过，保持禁用",
        ),
        _src(
            "plugin_panxiaozi",
            "盘小子",
            CHANNEL_NETDISK_SEARCH,
            adapter=ADAPTER_NETDISK_SEARCH,
            endpoint="https://pan.xiaozi.cc/",
            config={
                "search_url_template": "https://pan.xiaozi.cc/resource?q={q}",
                "method": "GET",
                "parse": "html",
                # SSR 负载内嵌 JS 对象：title:"..." ... url:"分享链接" ... new Date("更新时间")
                "pair_pattern": (
                    r'title:"(?P<title>[^"]+)"[\s\S]{0,1500}?url:"(?P<url>https?://[^"]+)"'
                    r'(?:[\s\S]{0,80}?new Date\("(?P<date>[^"]+)"\))?'
                ),
                "timeout_ms": 20000,
                "direct": True,
                "queries": [
                    "电影",
                    "电视剧",
                    "电子书",
                    "软件",
                    "课程",
                    "动漫",
                    "纪录片",
                    "音乐",
                    "游戏",
                    "小说",
                    "考研",
                    "综艺",
                ],
            },
            enabled=True,
            priority=2,
            terms="已核验：/resource?q= 公开搜索页含明文分享链接，robots Allow /",
        ),
        _src(
            "plugin_sopanya",
            "搜盘鸭",
            CHANNEL_NETDISK_SEARCH,
            adapter=ADAPTER_NETDISK_SEARCH,
            endpoint="https://sopanya.com/",
            config={
                "search_url_template": "https://sopanya.com/search.html?q={q}",
                "method": "GET",
                "parse": "html",
                "queries": ["电影", "电视剧", "电子书", "软件", "课程"],
                # SSR 内嵌 JSON 条目：title/code/url 相邻，times 为更新日期
                "pair_pattern": (
                    r'"title":"(?P<title>[^"]+)","is_type":\d+,"code":"(?P<code>[^"]*)",'
                    r'"url":"(?P<url>https?://[^"]+)"'
                    r'(?:[\s\S]{0,500}?"times":"(?P<date>[^"]+)")?'
                ),
                "timeout_ms": 25000,
                "direct": True,
            },
            enabled=True,
            priority=2,
            terms="已核验：search.html SSR 内嵌 JSON 链接；robots 禁 /api/，仅用公开搜索页；需直连",
        ),
        _src(
            "plugin_slot_1",
            "网盘搜索插件位 1",
            CHANNEL_NETDISK_SEARCH,
            adapter=ADAPTER_NETDISK_SEARCH,
            config={"search_url_template": "", "method": "GET", "parse": "json"},
            priority=4,
            terms="预留插件位：填入 search_url_template（{q} 占位）后启用",
        ),
        _src(
            "plugin_slot_2",
            "网盘搜索插件位 2",
            CHANNEL_NETDISK_SEARCH,
            adapter=ADAPTER_NETDISK_SEARCH,
            config={"search_url_template": "", "method": "GET", "parse": "json"},
            priority=4,
            terms="预留插件位：填入 search_url_template（{q} 占位）后启用",
        ),
        # ---- 11. 开放资源库（默认启用，官方开放 API）----
        _src(
            "open_archive",
            "Internet Archive",
            CHANNEL_OPEN_LIBRARY,
            adapter=ADAPTER_OPEN_LIBRARY,
            endpoint="https://archive.org/advancedsearch.php",
            config={
                "engine": "archive",
                "query": "mediatype:(audio OR texts) AND language:(Chinese OR chi)",
                "rows": 50,
                "max_pages": 4,
            },
            enabled=True,
            priority=1,
            terms="官方开放搜索 API；逐条核验 rights 字段",
        ),
        _src(
            "open_gutendex",
            "Project Gutenberg (Gutendex)",
            CHANNEL_OPEN_LIBRARY,
            adapter=ADAPTER_OPEN_LIBRARY,
            endpoint="https://gutendex.com/books/",
            config={"engine": "gutendex", "languages": "zh", "max_pages": 3},
            enabled=True,
            priority=1,
        ),
        _src(
            "open_zenodo",
            "Zenodo",
            CHANNEL_OPEN_LIBRARY,
            adapter=ADAPTER_OPEN_LIBRARY,
            endpoint="https://zenodo.org/api/records",
            config={"engine": "zenodo", "query": "open access", "size": 25, "max_pages": 2},
            enabled=True,
            priority=2,
        ),
        _src(
            "open_huggingface",
            "Hugging Face Datasets",
            CHANNEL_OPEN_LIBRARY,
            adapter=ADAPTER_OPEN_LIBRARY,
            endpoint="https://huggingface.co/api/datasets",
            config={"engine": "huggingface", "search": "chinese", "limit": 50},
            enabled=True,
            priority=2,
        ),
        _src(
            "open_commons",
            "Wikimedia Commons",
            CHANNEL_OPEN_LIBRARY,
            adapter=ADAPTER_OPEN_LIBRARY,
            endpoint="https://commons.wikimedia.org/w/api.php",
            config={"engine": "commons", "query": "Chinese audio", "limit": 50},
            enabled=True,
            priority=3,
        ),
        _src(
            "open_openculture",
            "Open Culture",
            CHANNEL_OPEN_LIBRARY,
            adapter=ADAPTER_OPEN_LIBRARY,
            endpoint="https://www.openculture.com/feed",
            config={"engine": "openculture_rss"},
            enabled=True,
            priority=3,
        ),
        # ---- 12. 网盘官方分享页解析器（兼探活探针）----
        _src(
            "netdisk_resolver",
            "网盘分享页解析器",
            CHANNEL_NETDISK_OFFICIAL,
            adapter=ADAPTER_NETDISK_OFFICIAL,
            config={
                "platforms": [
                    "baidu",
                    "quark",
                    "alipan",
                    "115",
                    "xunlei",
                    "uc",
                    "tianyi",
                    "123",
                    "cmcc",
                ]
            },
            enabled=True,
            priority=1,
            terms="仅解析公开分享页元数据与有效性，不下载文件",
        ),
    ]
)
