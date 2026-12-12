"""BT 模块常量：状态机 / 渠道类型 / 分类 / 限速与熔断阈值。"""

# ---- 元数据获取状态（bt_resource.metadata_status）----
META_PENDING = "pending"  # 已收录，等待获取元数据
META_READY = "ready"  # 元数据完整（名称/文件列表/大小）
META_FAILED = "failed"  # 重试耗尽仍无法获取
METADATA_STATUSES = (META_PENDING, META_READY, META_FAILED)

# ---- 元数据任务状态（bt_metadata_task.status，沿用 intel_process_task 状态机）----
TASK_PENDING = "pending"
TASK_RUNNING = "running"
TASK_RETRY = "retry"
TASK_COMPLETED = "completed"
TASK_FAILED = "failed"
TASK_ACTIVE_STATUSES = (TASK_PENDING, TASK_RUNNING, TASK_RETRY)

# ---- 资源活跃状态（观测结论；一次查不到 Peer 不代表永久失效）----
ALIVE_UNKNOWN = "unknown"
ALIVE_ACTIVE = "active"
ALIVE_INACTIVE = "inactive"
ALIVE_STATUSES = (ALIVE_UNKNOWN, ALIVE_ACTIVE, ALIVE_INACTIVE)

# ---- 采集渠道适配器（bt_source.adapter_type）----
ADAPTER_RSS = "rss"  # 公开 RSS/Atom feed
ADAPTER_TORZNAB = "torznab"  # Torznab/Newznab 兼容 API（Jackett 等公开索引代理）
ADAPTER_MANUAL = "manual"  # 仅登记，无自动采集器

# ---- 资源分类（按文件扩展名多数决）----
CATEGORY_VIDEO = "视频"
CATEGORY_AUDIO = "音频"
CATEGORY_DOC = "文档"
CATEGORY_SOFTWARE = "软件"
CATEGORY_GAME = "游戏"
CATEGORY_IMAGE = "图片"
CATEGORY_ARCHIVE = "压缩包"
CATEGORY_OTHER = "其他"
CATEGORIES = (
    CATEGORY_VIDEO,
    CATEGORY_AUDIO,
    CATEGORY_DOC,
    CATEGORY_SOFTWARE,
    CATEGORY_GAME,
    CATEGORY_IMAGE,
    CATEGORY_ARCHIVE,
    CATEGORY_OTHER,
)

CATEGORY_EXTENSIONS: dict[str, tuple[str, ...]] = {
    CATEGORY_VIDEO: (".mp4", ".mkv", ".avi", ".mov", ".wmv", ".flv", ".webm", ".ts", ".m2ts"),
    CATEGORY_AUDIO: (".mp3", ".flac", ".wav", ".aac", ".ogg", ".m4a", ".wma", ".ape", ".opus"),
    CATEGORY_DOC: (".pdf", ".epub", ".mobi", ".azw3", ".txt", ".doc", ".docx", ".djvu"),
    CATEGORY_SOFTWARE: (".exe", ".msi", ".apk", ".dmg", ".pkg", ".deb", ".rpm", ".appimage"),
    CATEGORY_GAME: (".iso", ".cso", ".wbfs", ".nds", ".gba", ".nsp", ".xci"),
    CATEGORY_IMAGE: (".jpg", ".jpeg", ".png", ".gif", ".bmp", ".webp", ".svg", ".psd"),
    CATEGORY_ARCHIVE: (".zip", ".rar", ".7z", ".tar", ".gz", ".bz2", ".xz"),
}

# ---- BT v2 multihash 前缀（sha2-256, 32 字节）----
BT_V2_MULTIHASH_PREFIX = "1220"

# ---- 公开 Tracker（magnet 无 tr 参数时补充，提高 Peer 发现成功率）----
DEFAULT_TRACKERS: tuple[str, ...] = (
    "udp://tracker.opentrackr.org:1337/announce",
    "udp://open.tracker.cl:1337/announce",
    "udp://tracker.openbittorrent.com:6969/announce",
    "udp://exodus.desync.com:6969/announce",
)

# ---- 采集与熔断 ----
COLLECT_USER_AGENT = "UniversalCrawler/1.2 (+bt-resource-index)"
CIRCUIT_FAIL_THRESHOLD = 3  # 连续失败 N 次熔断
CIRCUIT_COOLDOWN_MINUTES = 60  # 熔断冷却时长
MAX_NAME_LEN = 500
MAX_ERROR_LEN = 1000
MAX_FILES_PER_RESOURCE = 20000  # 文件列表入库上限（防异常元数据撑爆库）
MAX_MAGNET_LEN = 8192

# ---- DHT 网络观测（BEP 5 / BEP 51）----
DHT_SUPPORT_YES = "yes"  # sample_infohashes 成功响应过
DHT_SUPPORT_NO = "no"  # 连续超时达阈值（统计性不支持；不代表没有资源）
DHT_SUPPORT_UNKNOWN = "unknown"  # 尚未探测 / 偶发超时
DHT_SUPPORT_STATUSES = (DHT_SUPPORT_YES, DHT_SUPPORT_NO, DHT_SUPPORT_UNKNOWN)
DHT_TIMEOUT_MARK_NO = 3  # 连续超时 N 次标记 no
DHT_MIN_SAMPLE_INTERVAL = 300  # 尊重节点 interval 的下限（防高频骚扰）
DHT_MAX_SAMPLE_INTERVAL = 86400  # interval 上限（防节点返回异常大值后永不再采）
DHT_TIMEOUT_BACKOFF_BASE = 900  # 超时退避基数（秒），指数递增
DHT_OBSERVATION_RETENTION_DAYS = 30  # 采样留痕保留天数
DHT_BOOTSTRAP_WAIT_SECONDS = 20  # 等待 DHT bootstrap 完成上限
DHT_REQUEST_TIMEOUT_SECONDS = 5  # 单节点直请求等待上限
DHT_LIVE_NODES_ROUNDS = 3  # 每轮 find_node 式路由表观测次数
