"""有声书平台 API Pydantic Schema（本域独立，避免通用 schemas.py 继续膨胀）。"""

import datetime as dt
from typing import Literal

from pydantic import BaseModel, Field

# ---- 数据源注册表 ----


class AbSourceItem(BaseModel):
    id: int
    source_code: str
    source_name: str
    source_domain: str
    source_type: str
    adapter_type: str
    api_endpoint: str | None
    terms_url: str | None
    collection_policy: dict
    crawl_interval: int
    enabled: bool
    last_crawl_at: dt.datetime | None
    created_at: dt.datetime
    updated_at: dt.datetime


class AbSourceCreateRequest(BaseModel):
    source_code: str = Field(pattern=r"^[a-z0-9_]{1,64}$")
    source_name: str = Field(min_length=1, max_length=255)
    source_domain: str = Field(min_length=1, max_length=255)
    source_type: Literal["A", "B", "C", "D", "E"] = "E"
    adapter_type: str = Field(default="manual", max_length=32)
    api_endpoint: str | None = None
    terms_url: str | None = None
    collection_policy: dict = Field(default_factory=dict)
    crawl_interval: int = Field(default=86400, ge=60)
    enabled: bool = False


class AbSourceUpdateRequest(BaseModel):
    source_name: str | None = Field(default=None, min_length=1, max_length=255)
    source_domain: str | None = Field(default=None, min_length=1, max_length=255)
    api_endpoint: str | None = None
    terms_url: str | None = None
    collection_policy: dict | None = None
    crawl_interval: int | None = Field(default=None, ge=60)
    enabled: bool | None = None


class AbSyncConfigRequest(BaseModel):
    enabled: bool
    interval_hours: int = Field(ge=1, le=720)


class AbSyncJobItem(BaseModel):
    id: int
    status: str
    trigger: str
    started_at: dt.datetime
    finished_at: dt.datetime | None
    error_message: str | None
    stats: dict


# ---- 书目与有声书 ----


class AbBookItem(BaseModel):
    id: int
    book_code: str
    title: str
    subtitle: str | None
    language: str | None
    category_id: int | None
    cover_url: str | None
    publication_year: int | None
    created_at: dt.datetime


class AbEditionItem(BaseModel):
    id: int
    isbn: str | None
    publisher_id: int | None
    publisher_name: str | None
    edition_name: str | None
    language: str | None
    publication_date: dt.date | None
    format: str | None


class AbBookAuthorItem(BaseModel):
    author_id: int
    name: str
    role: str
    sort_order: int


class AbBookDetail(AbBookItem):
    original_title: str | None
    description: str | None
    metadata: dict
    editions: list[AbEditionItem]
    authors: list[AbBookAuthorItem]


class AbAudiobookItem(BaseModel):
    id: int
    book_id: int
    book_title: str | None
    title: str
    audio_type: str
    language: str | None
    duration_seconds: int
    chapter_count: int
    cover_url: str | None
    copyright_status: str
    publish_status: int
    narrator_name: str | None
    source_id: int | None
    external_id: str | None
    created_at: dt.datetime
    updated_at: dt.datetime


class AbAudiobookDetail(AbAudiobookItem):
    edition_id: int | None
    narrator_id: int | None
    metadata: dict


class AbChapterItem(BaseModel):
    id: int
    chapter_no: int
    title: str
    duration_seconds: int
    asset_id: int | None
    sort_order: int


class AbAuthorItem(BaseModel):
    id: int
    name: str
    name_original: str | None
    author_type: str | None


class AbPublisherItem(BaseModel):
    id: int
    name: str
    website: str | None
    country: str | None
    contact_email: str | None
    cooperation_status: int


class AbCategoryItem(BaseModel):
    id: int
    name: str
    parent_id: int | None
    sort_order: int


# ---- 版权合同与授权范围 ----


class AbContractItem(BaseModel):
    id: int
    contract_no: str
    licensor_id: int
    licensor_name: str | None
    contract_file_key: str | None
    start_date: dt.date
    end_date: dt.date | None
    territory: list
    status: str
    created_at: dt.datetime


class AbContractCreateRequest(BaseModel):
    contract_no: str = Field(min_length=1, max_length=128)
    licensor_id: int
    start_date: dt.date
    end_date: dt.date | None = None
    territory: list[str] = Field(min_length=1, description="如 ['CN'] 或 ['WORLDWIDE']")
    contract_file_key: str | None = None
    status: Literal["draft", "active"] = "draft"


class AbContractUpdateRequest(BaseModel):
    end_date: dt.date | None = None
    territory: list[str] | None = Field(default=None, min_length=1)
    contract_file_key: str | None = None
    status: Literal["draft", "active", "expired", "terminated"] | None = None


class AbScopeItem(BaseModel):
    id: int
    contract_id: int
    audiobook_id: int | None
    right_type: str
    allowed_actions: list
    territory: list
    commercial_allowed: bool
    sublicensing_allowed: bool
    effective_from: dt.date
    effective_until: dt.date | None
    status: str


class AbScopeCreateRequest(BaseModel):
    audiobook_id: int | None = None
    right_type: str = Field(min_length=1, max_length=64)
    allowed_actions: list[str] = Field(default_factory=list)
    territory: list[str] = Field(min_length=1)
    commercial_allowed: bool = False
    sublicensing_allowed: bool = False
    effective_from: dt.date
    effective_until: dt.date | None = None


class AbScopeUpdateRequest(BaseModel):
    audiobook_id: int | None = None
    right_type: str | None = Field(default=None, min_length=1, max_length=64)
    allowed_actions: list[str] | None = None
    territory: list[str] | None = Field(default=None, min_length=1)
    commercial_allowed: bool | None = None
    sublicensing_allowed: bool | None = None
    effective_from: dt.date | None = None
    effective_until: dt.date | None = None
    status: Literal["active", "revoked"] | None = None


# ---- 审核与播放授权 ----


class AbReviewRequest(BaseModel):
    decision: Literal["approve", "reject"]
    level: Literal["L1", "L2", "L3", "L4"] | None = None
    contract_id: int | None = None
    reason: str | None = Field(default=None, max_length=2000)


class AbStreamCheckResponse(BaseModel):
    allowed: bool
    reasons: list[str]


class AbReviewLogItem(BaseModel):
    id: int
    audiobook_id: int
    action: str
    from_status: str | None
    to_status: str | None
    operator: str
    reason: str | None
    context: dict
    created_at: dt.datetime


# ---- 分类管理 ----


class AbCategoryCreateRequest(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    parent_id: int | None = None
    sort_order: int = 0


class AbCategoryUpdateRequest(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=100)
    parent_id: int | None = None
    # parent_id=None 语义为"不修改"，移回顶级须显式置 clear_parent=True
    clear_parent: bool = False
    sort_order: int | None = None


class AbBookCategoryRequest(BaseModel):
    category_id: int | None = None


# ---- 音频资产与播放 ----


class AbAssetItem(BaseModel):
    id: int
    file_name: str | None
    storage_provider: str | None
    storage_key: str
    format: str | None
    duration_seconds: int | None
    file_size: int | None
    checksum: str | None
    processing_status: int
    created_at: dt.datetime
    chapter_id: int | None = None
    chapter_no: int | None = None
    chapter_title: str | None = None


class AbPlayTokenRequest(BaseModel):
    chapter_id: int | None = None
    region: str = Field(default="CN", max_length=16)


class AbPlayTokenResponse(BaseModel):
    token: str
    expires_at: dt.datetime
