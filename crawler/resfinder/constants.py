"""资源发现模块常量：渠道类型 / 网盘平台 / 分类 / 状态枚举与熔断参数。"""

# ---- 12 大类数据渠道（res_source.channel_type）----
CHANNEL_TELEGRAM = "telegram"
CHANNEL_REDDIT = "reddit"
CHANNEL_GITHUB = "github"
CHANNEL_DISCORD = "discord"
CHANNEL_FORUM = "forum"
CHANNEL_SEARCH_ENGINE = "search_engine"
CHANNEL_RSS = "rss"
CHANNEL_BLOG = "blog"
CHANNEL_SOCIAL = "social"
CHANNEL_NETDISK_SEARCH = "netdisk_search"
CHANNEL_OPEN_LIBRARY = "open_library"
CHANNEL_NETDISK_OFFICIAL = "netdisk_official"

CHANNEL_TYPES = (
    CHANNEL_TELEGRAM,
    CHANNEL_REDDIT,
    CHANNEL_GITHUB,
    CHANNEL_DISCORD,
    CHANNEL_FORUM,
    CHANNEL_SEARCH_ENGINE,
    CHANNEL_RSS,
    CHANNEL_BLOG,
    CHANNEL_SOCIAL,
    CHANNEL_NETDISK_SEARCH,
    CHANNEL_OPEN_LIBRARY,
    CHANNEL_NETDISK_OFFICIAL,
)

CHANNEL_LABELS = {
    CHANNEL_TELEGRAM: "Telegram 频道",
    CHANNEL_REDDIT: "Reddit 社区",
    CHANNEL_GITHUB: "GitHub 项目",
    CHANNEL_DISCORD: "Discord 社区",
    CHANNEL_FORUM: "国内论坛",
    CHANNEL_SEARCH_ENGINE: "搜索引擎",
    CHANNEL_RSS: "RSS 订阅",
    CHANNEL_BLOG: "博客/资源站",
    CHANNEL_SOCIAL: "社交媒体",
    CHANNEL_NETDISK_SEARCH: "网盘搜索插件",
    CHANNEL_OPEN_LIBRARY: "开放资源库",
    CHANNEL_NETDISK_OFFICIAL: "网盘官方分享",
}

# ---- 适配器类型（res_source.adapter_type；manual = 仅台账无采集器）----
ADAPTER_MANUAL = "manual"
ADAPTER_TELEGRAM = "telegram"
ADAPTER_REDDIT = "reddit"
ADAPTER_GITHUB = "github"
ADAPTER_DISCORD = "discord"
ADAPTER_FORUM = "forum"
ADAPTER_SEARCH_ENGINE = "search_engine"
ADAPTER_RSS = "rss"
ADAPTER_BLOG = "blog"
ADAPTER_SOCIAL = "social"
ADAPTER_NETDISK_SEARCH = "netdisk_search"
ADAPTER_OPEN_LIBRARY = "open_library"
ADAPTER_NETDISK_OFFICIAL = "netdisk_official"

# ---- 网盘平台（res_resource.platform）----
PLATFORMS = (
    "baidu",
    "quark",
    "alipan",
    "115",
    "xunlei",
    "uc",
    "tianyi",
    "123",
    "cmcc",
    "magnet",
    "gdrive",
    "onedrive",
    "dropbox",
    "direct",
    "other",
)

PLATFORM_LABELS = {
    "baidu": "百度网盘",
    "quark": "夸克网盘",
    "alipan": "阿里云盘",
    "115": "115 网盘",
    "xunlei": "迅雷网盘",
    "uc": "UC 网盘",
    "tianyi": "天翼云盘",
    "123": "123 网盘",
    "cmcc": "移动云盘",
    "magnet": "磁力链接",
    "gdrive": "Google Drive",
    "onedrive": "OneDrive",
    "dropbox": "Dropbox",
    "direct": "官方直链",
    "other": "其他",
}

# 需要提取码的平台（quality_score 与前端提示依据）
CODE_REQUIRED_PLATFORMS = {"baidu", "115", "xunlei", "tianyi", "123", "cmcc"}

# ---- 资源分类（启发式关键词归类）----
CATEGORIES = ("影视", "电子书", "软件", "课程", "音频", "其他")

# ---- 探活状态 ----
ALIVE_UNKNOWN = "unknown"
ALIVE_ALIVE = "alive"
ALIVE_DEAD = "dead"
ALIVE_STATUSES = (ALIVE_UNKNOWN, ALIVE_ALIVE, ALIVE_DEAD)

# ---- 采集作业状态 ----
JOB_RUNNING = "running"
JOB_SUCCESS = "success"
JOB_FAILED = "failed"

# ---- 下架请求状态 ----
TAKEDOWN_PENDING = "pending"
TAKEDOWN_ACCEPTED = "accepted"
TAKEDOWN_REJECTED = "rejected"

# ---- 熔断参数：连续失败 N 次停用冷却 M 分钟 ----
CIRCUIT_FAIL_THRESHOLD = 3
CIRCUIT_COOLDOWN_MINUTES = 30

# ---- 搜索缓存 TTL（秒）----
SEARCH_CACHE_TTL_SECONDS = 300
