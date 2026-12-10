"""有声书业务数据模型（ab_* 表）。

六大业务域：书籍与作者、音频专辑与章节、全球资源来源、版权合同与授权、
用户书架与播放记录（首批仅建表）、同步/审核支撑。

设计约定：
- 共享库中裸名（book/author/category）有冲突风险，统一 ab_ 前缀；
- 项目无 users 表：user_id 为普通 BIGINT 逻辑引用，不建外键；
- ORM 属性名 metadata 与 DeclarativeBase.metadata 冲突，列名 metadata 映射为 metadata_json；
- 一本书（book）、一个版本（book_edition）、一套有声书（audiobook）、一个音频文件
  （audio_asset）是不同实体，同书异版/真人/AI 朗读分别建 audiobook 行。
"""

import datetime as dt

from sqlalchemy import (
    BigInteger,
    Boolean,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    SmallInteger,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from crawler.models.tables import Base


class AbCategory(Base):
    """有声书分类（树形，parent_id 自引用）。"""

    __tablename__ = "ab_category"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    parent_id: Mapped[int | None] = mapped_column(ForeignKey("ab_category.id"))
    sort_order: Mapped[int] = mapped_column(Integer, nullable=False, default=0)

    __table_args__ = (UniqueConstraint("name", name="uk_ab_category_name"),)


class AbPublisher(Base):
    """出版社及版权机构（兼作版权合作 CRM 台账）。"""

    __tablename__ = "ab_publisher"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    website: Mapped[str | None] = mapped_column(Text)
    country: Mapped[str | None] = mapped_column(String(64))
    contact_email: Mapped[str | None] = mapped_column(String(255))
    # 0 未接触 / 1 洽谈中 / 2 已合作 / 3 终止合作
    cooperation_status: Mapped[int] = mapped_column(SmallInteger, nullable=False, default=0)
    metadata_json: Mapped[dict] = mapped_column("metadata", JSONB, nullable=False, default=dict)

    __table_args__ = (UniqueConstraint("name", name="uk_ab_publisher_name"),)


class AbAuthor(Base):
    """作者 / 译者 / 朗读者（角色区分在 ab_book_author.role 与 audiobook.narrator_id）。"""

    __tablename__ = "ab_author"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    name_original: Mapped[str | None] = mapped_column(String(255))
    biography: Mapped[str | None] = mapped_column(Text)
    # author / translator / editor / narrator
    author_type: Mapped[str | None] = mapped_column(String(32))
    metadata_json: Mapped[dict] = mapped_column("metadata", JSONB, nullable=False, default=dict)

    __table_args__ = (UniqueConstraint("name", name="uk_ab_author_name"),)


class AbBook(Base):
    """书籍作品主表（同一作品的不同版本/朗读见 edition 与 audiobook）。"""

    __tablename__ = "ab_book"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    # 去重键：ISBN13 优先（isbn:xxx），否则标题+主作者确定性 hash（bk:xxx）
    book_code: Mapped[str] = mapped_column(String(64), nullable=False)
    title: Mapped[str] = mapped_column(String(500), nullable=False)
    subtitle: Mapped[str | None] = mapped_column(String(500))
    original_title: Mapped[str | None] = mapped_column(String(500))
    description: Mapped[str | None] = mapped_column(Text)
    language: Mapped[str | None] = mapped_column(String(32))
    category_id: Mapped[int | None] = mapped_column(ForeignKey("ab_category.id"))
    cover_url: Mapped[str | None] = mapped_column(Text)
    publication_year: Mapped[int | None] = mapped_column(Integer)
    metadata_json: Mapped[dict] = mapped_column("metadata", JSONB, nullable=False, default=dict)
    status: Mapped[int] = mapped_column(SmallInteger, nullable=False, default=1)
    created_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    __table_args__ = (
        UniqueConstraint("book_code", name="uk_ab_book_code"),
        Index("idx_ab_book_title", "title"),
        Index("idx_ab_book_category", "category_id"),
    )


class AbBookEdition(Base):
    """图书版本（语言 / ISBN / 出版社）。"""

    __tablename__ = "ab_book_edition"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    book_id: Mapped[int] = mapped_column(
        ForeignKey("ab_book.id", ondelete="CASCADE"), nullable=False
    )
    isbn: Mapped[str | None] = mapped_column(String(32))
    publisher_id: Mapped[int | None] = mapped_column(ForeignKey("ab_publisher.id"))
    edition_name: Mapped[str | None] = mapped_column(String(255))
    language: Mapped[str | None] = mapped_column(String(32))
    publication_date: Mapped[dt.date | None] = mapped_column(Date)
    format: Mapped[str | None] = mapped_column(String(32))
    metadata_json: Mapped[dict] = mapped_column("metadata", JSONB, nullable=False, default=dict)
    created_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    __table_args__ = (
        Index("idx_ab_edition_isbn", "isbn"),
        Index("idx_ab_edition_book", "book_id"),
    )


class AbBookAuthor(Base):
    """书籍-作者关系（role：author / translator / editor）。"""

    __tablename__ = "ab_book_author"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    book_id: Mapped[int] = mapped_column(
        ForeignKey("ab_book.id", ondelete="CASCADE"), nullable=False
    )
    author_id: Mapped[int] = mapped_column(
        ForeignKey("ab_author.id", ondelete="CASCADE"), nullable=False
    )
    role: Mapped[str] = mapped_column(String(32), nullable=False, default="author")
    sort_order: Mapped[int] = mapped_column(Integer, nullable=False, default=0)

    __table_args__ = (
        UniqueConstraint("book_id", "author_id", "role", name="uk_ab_book_author"),
        Index("idx_ab_book_author_author", "author_id"),
    )


class AbResourceSource(Base):
    """全球数据源注册表（50 源：A 音频平台 / B、C 出版社 / D 国际发行 / E 开放资源）。"""

    __tablename__ = "ab_resource_source"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    source_code: Mapped[str] = mapped_column(String(64), nullable=False)
    source_name: Mapped[str] = mapped_column(String(255), nullable=False)
    source_domain: Mapped[str] = mapped_column(String(255), nullable=False)
    # A / B / C / D / E
    source_type: Mapped[str] = mapped_column(String(8), nullable=False, default="E")
    # librivox / google_books / open_library / manual（版权合作机构仅台账）
    adapter_type: Mapped[str] = mapped_column(String(32), nullable=False, default="manual")
    api_endpoint: Mapped[str | None] = mapped_column(Text)
    terms_url: Mapped[str | None] = mapped_column(Text)
    # 采集策略：page_size / max_pages / queries / language_filter / incremental 等
    collection_policy: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    crawl_interval: Mapped[int] = mapped_column(Integer, nullable=False, default=86400)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    last_crawl_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    __table_args__ = (
        UniqueConstraint("source_code", name="uk_ab_source_code"),
        Index("idx_ab_source_type", "source_type", "enabled"),
    )


class AbResourceSourceItem(Base):
    """原始资源记录（元数据快照，幂等 upsert 目标；不存音频文件）。"""

    __tablename__ = "ab_resource_source_item"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    source_id: Mapped[int] = mapped_column(
        ForeignKey("ab_resource_source.id", ondelete="CASCADE"), nullable=False
    )
    external_id: Mapped[str] = mapped_column(String(255), nullable=False)
    external_url: Mapped[str] = mapped_column(Text, nullable=False)
    raw_data: Mapped[dict] = mapped_column(JSONB, nullable=False)
    content_hash: Mapped[str | None] = mapped_column(String(64))
    # 0 已入库 / 1 已标准化 / 2 标准化失败
    process_status: Mapped[int] = mapped_column(SmallInteger, nullable=False, default=0)
    collected_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    __table_args__ = (
        UniqueConstraint("source_id", "external_id", name="uk_ab_source_item"),
        Index("idx_ab_item_process", "process_status"),
    )


class AbAudiobook(Base):
    """有声书版本（同一书的不同朗读/演播/AI 版本各一行）。

    copyright_status 授权等级 UNKNOWN/PENDING_REVIEW/L1-L4；
    publish_status=1 仅代表已发布，播放仍须 LicenseService 全量校验。
    """

    __tablename__ = "ab_audiobook"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    book_id: Mapped[int] = mapped_column(
        ForeignKey("ab_book.id", ondelete="CASCADE"), nullable=False
    )
    edition_id: Mapped[int | None] = mapped_column(ForeignKey("ab_book_edition.id"))
    title: Mapped[str] = mapped_column(String(500), nullable=False)
    narrator_id: Mapped[int | None] = mapped_column(ForeignKey("ab_author.id"))
    # human / multi_role / ai
    audio_type: Mapped[str] = mapped_column(String(32), nullable=False, default="human")
    language: Mapped[str | None] = mapped_column(String(32))
    duration_seconds: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    chapter_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    cover_url: Mapped[str | None] = mapped_column(Text)
    copyright_status: Mapped[str] = mapped_column(String(32), nullable=False, default="UNKNOWN")
    publish_status: Mapped[int] = mapped_column(SmallInteger, nullable=False, default=0)
    # 采集溯源键（手动/合作入库可为空）
    source_id: Mapped[int | None] = mapped_column(ForeignKey("ab_resource_source.id"))
    external_id: Mapped[str | None] = mapped_column(String(255))
    metadata_json: Mapped[dict] = mapped_column("metadata", JSONB, nullable=False, default=dict)
    created_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    __table_args__ = (
        UniqueConstraint("source_id", "external_id", name="uk_ab_audiobook_source"),
        Index("idx_ab_audiobook_book", "book_id"),
        Index("idx_ab_audiobook_publish", "publish_status"),
        Index("idx_ab_audiobook_copyright", "copyright_status"),
    )


class AbAudioAsset(Base):
    """音频文件（首批仅建表：音频交付须走单独授权流程，采集器不写入）。"""

    __tablename__ = "ab_audio_asset"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    file_name: Mapped[str | None] = mapped_column(String(255))
    storage_provider: Mapped[str | None] = mapped_column(String(32))
    storage_key: Mapped[str] = mapped_column(Text, nullable=False)
    format: Mapped[str | None] = mapped_column(String(32))
    codec: Mapped[str | None] = mapped_column(String(32))
    bitrate: Mapped[int | None] = mapped_column(Integer)
    duration_seconds: Mapped[int | None] = mapped_column(Integer)
    file_size: Mapped[int | None] = mapped_column(BigInteger)
    checksum: Mapped[str | None] = mapped_column(String(128))
    processing_status: Mapped[int] = mapped_column(SmallInteger, nullable=False, default=0)
    created_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class AbAudioChapter(Base):
    """音频章节。"""

    __tablename__ = "ab_audio_chapter"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    audiobook_id: Mapped[int] = mapped_column(
        ForeignKey("ab_audiobook.id", ondelete="CASCADE"), nullable=False
    )
    chapter_no: Mapped[int] = mapped_column(Integer, nullable=False)
    title: Mapped[str] = mapped_column(String(500), nullable=False)
    duration_seconds: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    asset_id: Mapped[int | None] = mapped_column(ForeignKey("ab_audio_asset.id"))
    sort_order: Mapped[int] = mapped_column(Integer, nullable=False, default=0)

    __table_args__ = (UniqueConstraint("audiobook_id", "chapter_no", name="uk_ab_chapter_no"),)


class AbAudioTranscript(Base):
    """音频转录文本（ASR / 人工，供摘要与字幕；首批仅建表）。"""

    __tablename__ = "ab_audio_transcript"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    chapter_id: Mapped[int] = mapped_column(
        ForeignKey("ab_audio_chapter.id", ondelete="CASCADE"), nullable=False
    )
    text: Mapped[str] = mapped_column(Text, nullable=False)
    # asr / manual
    source: Mapped[str] = mapped_column(String(32), nullable=False, default="asr")
    metadata_json: Mapped[dict] = mapped_column("metadata", JSONB, nullable=False, default=dict)
    created_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    __table_args__ = (UniqueConstraint("chapter_id", "source", name="uk_ab_transcript_chapter"),)


class AbLicenseContract(Base):
    """版权合同（授权主体为出版社/版权机构，电子授权档案）。"""

    __tablename__ = "ab_license_contract"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    contract_no: Mapped[str] = mapped_column(String(128), nullable=False)
    licensor_id: Mapped[int] = mapped_column(ForeignKey("ab_publisher.id"), nullable=False)
    contract_file_key: Mapped[str | None] = mapped_column(Text)
    start_date: Mapped[dt.date] = mapped_column(Date, nullable=False)
    end_date: Mapped[dt.date | None] = mapped_column(Date)
    territory: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    # draft / active / expired / terminated
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="draft")
    created_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    __table_args__ = (
        UniqueConstraint("contract_no", name="uk_ab_contract_no"),
        Index("idx_ab_contract_status", "status"),
    )


class AbLicenseScope(Base):
    """版权授权范围（权利 / 地域 / 期限 / 使用方式，逐书逐权利约定）。"""

    __tablename__ = "ab_license_scope"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    contract_id: Mapped[int] = mapped_column(
        ForeignKey("ab_license_contract.id", ondelete="CASCADE"), nullable=False
    )
    audiobook_id: Mapped[int | None] = mapped_column(ForeignKey("ab_audiobook.id"))
    right_type: Mapped[str] = mapped_column(String(64), nullable=False)
    allowed_actions: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    territory: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    commercial_allowed: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    sublicensing_allowed: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    effective_from: Mapped[dt.date] = mapped_column(Date, nullable=False)
    effective_until: Mapped[dt.date | None] = mapped_column(Date)
    # active / expired / revoked
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="active")

    __table_args__ = (
        Index("idx_ab_license_audiobook", "audiobook_id", "status"),
        Index("idx_ab_license_contract", "contract_id"),
    )


class AbUserLibrary(Base):
    """用户书架（user_id 逻辑引用，项目无 users 表，不建外键）。"""

    __tablename__ = "ab_user_library"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    audiobook_id: Mapped[int] = mapped_column(
        ForeignKey("ab_audiobook.id", ondelete="CASCADE"), nullable=False
    )
    created_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    __table_args__ = (UniqueConstraint("user_id", "audiobook_id", name="uk_ab_user_library"),)


class AbPlayHistory(Base):
    """播放记录（首批仅建表，播放服务后续批次接入）。"""

    __tablename__ = "ab_play_history"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    audiobook_id: Mapped[int] = mapped_column(
        ForeignKey("ab_audiobook.id", ondelete="CASCADE"), nullable=False
    )
    chapter_id: Mapped[int] = mapped_column(
        ForeignKey("ab_audio_chapter.id", ondelete="CASCADE"), nullable=False
    )
    position_seconds: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    played_seconds: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    last_played_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    __table_args__ = (Index("idx_ab_play_history_user", "user_id", last_played_at.desc()),)


class AbSyncJob(Base):
    """采集同步作业（仿 gaokao_sync_job）。"""

    __tablename__ = "ab_sync_job"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="running")
    trigger: Mapped[str] = mapped_column(String(20), nullable=False, default="manual")
    started_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    finished_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    error_message: Mapped[str | None] = mapped_column(Text)
    stats: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)

    __table_args__ = (Index("idx_ab_sync_job_started", "started_at"),)


class AbSyncConfig(Base):
    """定期同步配置（单行表，固定 id=1，仿 gaokao_sync_config）。"""

    __tablename__ = "ab_sync_config"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    interval_hours: Mapped[int] = mapped_column(Integer, nullable=False, default=24)
    last_run_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    last_run_status: Mapped[str | None] = mapped_column(String(20))
    updated_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class AbReviewLog(Base):
    """审核与上下架审计流水（含到期自动下架）。"""

    __tablename__ = "ab_review_log"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    audiobook_id: Mapped[int] = mapped_column(
        ForeignKey("ab_audiobook.id", ondelete="CASCADE"), nullable=False
    )
    # submit_review / approve / reject / publish / unpublish / auto_takedown
    action: Mapped[str] = mapped_column(String(32), nullable=False)
    from_status: Mapped[str | None] = mapped_column(String(32))
    to_status: Mapped[str | None] = mapped_column(String(32))
    operator: Mapped[str] = mapped_column(String(100), nullable=False, default="system")
    reason: Mapped[str | None] = mapped_column(Text)
    context: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    created_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    __table_args__ = (Index("idx_ab_review_log_audiobook", "audiobook_id", "id"),)
