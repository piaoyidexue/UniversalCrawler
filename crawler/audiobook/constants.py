"""有声书业务常量：授权等级、权利类型、地域、审核动作与状态机取值。"""

# ---- 版权授权等级（ab_audiobook.copyright_status）----
# L1 仅公开书目信息；L2 允许展示/链接/试听（不得据此收费提供音频）；
# L3 明确商业播放授权；L4 独家或完整发行授权。
COPYRIGHT_UNKNOWN = "UNKNOWN"
COPYRIGHT_PENDING_REVIEW = "PENDING_REVIEW"
COPYRIGHT_L1 = "L1"
COPYRIGHT_L2 = "L2"
COPYRIGHT_L3 = "L3"
COPYRIGHT_L4 = "L4"

COPYRIGHT_LEVELS = (
    COPYRIGHT_UNKNOWN,
    COPYRIGHT_PENDING_REVIEW,
    COPYRIGHT_L1,
    COPYRIGHT_L2,
    COPYRIGHT_L3,
    COPYRIGHT_L4,
)
# 允许在线播放的授权等级（仍须通过有效合同 + scope 校验）
STREAMABLE_LEVELS = frozenset({COPYRIGHT_L3, COPYRIGHT_L4})
# 审核定级可选目标等级
REVIEW_TARGET_LEVELS = (COPYRIGHT_L1, COPYRIGHT_L2, COPYRIGHT_L3, COPYRIGHT_L4)
# 允许提交审核的前置状态
SUBMITTABLE_STATUSES = frozenset({COPYRIGHT_UNKNOWN, COPYRIGHT_L1})

# ---- 权利类型（ab_license_scope.right_type）----
RIGHT_STREAMING = "information_network_streaming"  # 信息网络传播（在线播放）
RIGHT_PREVIEW = "preview"  # 试听片段
RIGHT_DOWNLOAD = "download"  # 下载/离线缓存
RIGHT_AI_PROCESSING = "ai_processing"  # 转录/摘要/合成等 AI 处理（须单独约定）

# allowed_actions JSONB 内的动作取值
ACTION_STREAM = "stream"
ACTION_PREVIEW = "preview"
ACTION_CACHE = "cache"
ACTION_DOWNLOAD = "download"

# ---- 地域（territory JSONB 数组元素，ISO 3166-1 alpha-2 或 WORLDWIDE）----
TERRITORY_WORLDWIDE = "WORLDWIDE"
TERRITORY_CN = "CN"

# ---- 合同 / 授权范围状态（字符串状态，与项目 task_status 风格一致）----
CONTRACT_DRAFT = "draft"
CONTRACT_ACTIVE = "active"
CONTRACT_EXPIRED = "expired"
CONTRACT_TERMINATED = "terminated"
CONTRACT_STATUSES = (CONTRACT_DRAFT, CONTRACT_ACTIVE, CONTRACT_EXPIRED, CONTRACT_TERMINATED)

SCOPE_ACTIVE = "active"
SCOPE_EXPIRED = "expired"
SCOPE_REVOKED = "revoked"
SCOPE_STATUSES = (SCOPE_ACTIVE, SCOPE_EXPIRED, SCOPE_REVOKED)

# ---- 审核动作（ab_review_log.action）----
REVIEW_SUBMIT = "submit_review"
REVIEW_APPROVE = "approve"
REVIEW_REJECT = "reject"
REVIEW_PUBLISH = "publish"
REVIEW_UNPUBLISH = "unpublish"
REVIEW_AUTO_TAKEDOWN = "auto_takedown"

# ---- 有声书音频类型 ----
AUDIO_TYPE_HUMAN = "human"  # 真人朗读
AUDIO_TYPE_MULTI_ROLE = "multi_role"  # 多人演播/广播剧
AUDIO_TYPE_AI = "ai"  # AI 朗读

# ---- 数据源适配器类型（ab_resource_source.adapter_type）----
ADAPTER_LIBRIVOX = "librivox"
ADAPTER_GOOGLE_BOOKS = "google_books"
ADAPTER_OPEN_LIBRARY = "open_library"
ADAPTER_MANUAL = "manual"  # 版权合作机构：无自动采集，仅台账

# Google Books 默认查询词（collection_policy.queries 可覆盖）
DEFAULT_GOOGLE_BOOKS_QUERIES = ("有声书", "小说", "文学", "历史", "管理")

# 采集器统一 User-Agent（声明式标识，遵守来源条款）
COLLECT_USER_AGENT = "UniversalCrawler-AudioBookCatalog/1.0"
