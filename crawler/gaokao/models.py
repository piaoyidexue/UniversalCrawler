"""志愿填报业务数据模型（gaokao_* 表）。

数据来源：采集侧 crawl_page_content 中的掌上高考 JSON（eol_json / json_api 两类解析产物），
经 crawler.gaokao.syncers 的 ETL 变换后填充。所有表均为"全量重建"同步目标，
同步时先 DELETE 再批量 INSERT，不依赖自增主键语义。

设计约定：
- 源接口字段名（school_id / special_id / sg_info 等）原样保留为列名，便于溯源对账；
- 源数据中的 "-" 表示无值，ETL 时统一转 NULL；
- 数值类字段源数据为字符串（如 "22"、"1"），按语义转换为 INT/FLOAT/BOOL 存储。
"""

import datetime as dt

from sqlalchemy import (
    BigInteger,
    Boolean,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    SmallInteger,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from crawler.models.tables import Base


class GaokaoCollege(Base):
    """院校维表（源：api.eol.cn gk/school/lists，任务 617）。

    学科实力列（num_doctor 等）来自院校专业目录接口的 educational_strength，
    由同步器在院校专业同步后回填。
    """

    __tablename__ = "gaokao_college"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    school_id: Mapped[int] = mapped_column(Integer, nullable=False)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    code_enroll: Mapped[str | None] = mapped_column(Text)
    province_id: Mapped[str | None] = mapped_column(String(20))
    province_name: Mapped[str | None] = mapped_column(String(100))
    city_name: Mapped[str | None] = mapped_column(String(100))
    level_name: Mapped[str | None] = mapped_column(String(50))
    type_name: Mapped[str | None] = mapped_column(String(50))
    nature_name: Mapped[str | None] = mapped_column(String(50))
    f985: Mapped[bool | None] = mapped_column(Boolean)
    f211: Mapped[bool | None] = mapped_column(Boolean)
    dual_class_name: Mapped[str | None] = mapped_column(String(50))
    belong: Mapped[str | None] = mapped_column(String(100))
    # ---- 学科实力（educational_strength 回填，源值为字符串/整数）----
    num_doctor: Mapped[str | None] = mapped_column(String(20))
    num_master: Mapped[str | None] = mapped_column(String(20))
    a_subject: Mapped[str | None] = mapped_column(String(20))
    dualclass: Mapped[int | None] = mapped_column(Integer)
    nation_feature: Mapped[int | None] = mapped_column(Integer)
    # 原始 JSON 兜底（含 view_*、rank、special 等未建模字段）
    raw: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)

    __table_args__ = (
        UniqueConstraint("school_id", name="uk_gaokao_college_school"),
        Index("idx_gaokao_college_name", "name"),
        Index("idx_gaokao_college_province", "province_id"),
    )


class GaokaoSpecial(Base):
    """专业维表（从院校专业目录聚合 special_id 去重生成，任务 655）。"""

    __tablename__ = "gaokao_special"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    special_id: Mapped[int] = mapped_column(Integer, nullable=False)
    name: Mapped[str | None] = mapped_column(Text)
    level2_name: Mapped[str | None] = mapped_column(String(100))  # 门类（如 经济学）
    level3_name: Mapped[str | None] = mapped_column(String(100))  # 专业类（如 经济学类）
    code: Mapped[str | None] = mapped_column(String(20))  # 专业类代码（如 0201）

    __table_args__ = (
        UniqueConstraint("special_id", name="uk_gaokao_special_id"),
        Index("idx_gaokao_special_name", "name"),
    )


class GaokaoCollegeSpecial(Base):
    """院校专业目录（源：pc_special.json，任务 655）。

    special[].special[] 与 special_detail 合并去重（按 school_id+special_id+year）。
    """

    __tablename__ = "gaokao_college_special"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    school_id: Mapped[int] = mapped_column(Integer, nullable=False)
    special_id: Mapped[int] = mapped_column(Integer, nullable=False)
    special_name: Mapped[str | None] = mapped_column(Text)
    level2_name: Mapped[str | None] = mapped_column(String(100))
    level3_name: Mapped[str | None] = mapped_column(String(100))
    code: Mapped[str | None] = mapped_column(String(20))
    limit_year: Mapped[str | None] = mapped_column(String(20))  # 学制（四年）
    year: Mapped[int | None] = mapped_column(Integer)  # 招生年份
    nation_feature: Mapped[str | None] = mapped_column(String(10))  # 国家级特色
    province_feature: Mapped[str | None] = mapped_column(String(10))  # 省级特色
    is_important: Mapped[str | None] = mapped_column(String(10))
    nation_first_class: Mapped[str | None] = mapped_column(String(10))  # 国家一流本科
    xueke_rank: Mapped[str | None] = mapped_column(String(20))  # 学科评估等级位次
    xueke_rank_score: Mapped[str | None] = mapped_column(String(20))  # 学科评估等级
    ruanke_rank: Mapped[str | None] = mapped_column(String(20))  # 软科排名
    ruanke_level: Mapped[str | None] = mapped_column(String(20))  # 软科等级

    __table_args__ = (
        UniqueConstraint("school_id", "special_id", "year", name="uk_gcs_school_special_year"),
        Index("idx_gcs_special_id", "special_id"),
        Index("idx_gcs_name", "special_name"),
    )


class GaokaoScoreSpecial(Base):
    """专业分数线（源：api.eol.cn gk/score/special，任务 618，含选科要求）。"""

    __tablename__ = "gaokao_score_special"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    source_id: Mapped[str | None] = mapped_column(String(64))  # gkspecialscore*
    school_id: Mapped[int | None] = mapped_column(Integer)
    spe_id: Mapped[int | None] = mapped_column(Integer)  # 专业库专业 id
    special_id: Mapped[int | None] = mapped_column(Integer)  # 招生专业条目 id
    special_group: Mapped[str | None] = mapped_column(String(50))  # 专业组
    spname: Mapped[str | None] = mapped_column(Text)  # 招生专业名称（含计划属性）
    level2_name: Mapped[str | None] = mapped_column(String(100))
    level3_name: Mapped[str | None] = mapped_column(String(100))
    local_province_name: Mapped[str | None] = mapped_column(String(100))  # 招生省份
    local_type_name: Mapped[str | None] = mapped_column(String(50))  # 科类（物理/历史）
    local_batch_name: Mapped[str | None] = mapped_column(String(100))  # 批次
    year: Mapped[int | None] = mapped_column(Integer)
    average: Mapped[float | None] = mapped_column(Float)
    min: Mapped[float | None] = mapped_column(Float)
    max: Mapped[float | None] = mapped_column(Float)
    min_section: Mapped[int | None] = mapped_column(Integer)  # 最低分位次
    proscore: Mapped[str | None] = mapped_column(String(50))  # 省控线
    sg_info: Mapped[str | None] = mapped_column(Text)  # 选科要求描述
    sg_name: Mapped[str | None] = mapped_column(String(50))
    sg_type: Mapped[int | None] = mapped_column(Integer)
    sg_sxk: Mapped[str | None] = mapped_column(String(100))  # 选科科目 id 串
    zslx_name: Mapped[str | None] = mapped_column(String(100))  # 招生类型
    info: Mapped[str | None] = mapped_column(Text)  # 备注

    __table_args__ = (
        UniqueConstraint("source_id", name="uk_gss_source"),
        Index("idx_gss_school", "school_id", "year"),
        Index("idx_gss_province", "local_province_name", "year"),
    )


class GaokaoScoreProvince(Base):
    """院校投档线（源：api.eol.cn gk/score/province，任务 619）。"""

    __tablename__ = "gaokao_score_province"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    school_id: Mapped[int | None] = mapped_column(Integer)
    name: Mapped[str | None] = mapped_column(Text)  # 院校名称
    local_province_name: Mapped[str | None] = mapped_column(String(100))
    local_type_name: Mapped[str | None] = mapped_column(String(50))
    local_batch_id: Mapped[str | None] = mapped_column(String(20))
    local_batch_name: Mapped[str | None] = mapped_column(String(100))
    year: Mapped[int | None] = mapped_column(Integer)
    average: Mapped[str | None] = mapped_column(String(50))  # 源值为 "-" 或数字
    min: Mapped[float | None] = mapped_column(Float)
    filing: Mapped[float | None] = mapped_column(Float)  # 投档线
    diff: Mapped[float | None] = mapped_column(Float)  # 与省控线差
    proscore: Mapped[float | None] = mapped_column(Float)  # 省控线
    min_section: Mapped[int | None] = mapped_column(Integer)  # 最低分位次
    sg_info: Mapped[str | None] = mapped_column(Text)
    sg_name: Mapped[str | None] = mapped_column(String(50))
    sg_type: Mapped[int | None] = mapped_column(Integer)
    sg_sxk: Mapped[str | None] = mapped_column(String(100))
    zslx_name: Mapped[str | None] = mapped_column(String(100))
    special_group: Mapped[str | None] = mapped_column(String(50))

    __table_args__ = (
        Index("idx_gsp_school", "school_id", "year"),
        Index("idx_gsp_province", "local_province_name", "year"),
    )


class GaokaoScoreSection(Base):
    """一分一段表（源：section2021/{year}/{province}/{type}/{level}/lists.json，任务 653）。

    province_id/year/type_id/level_id 四元组从采集 URL 提取；
    appositive_fraction 存等位分数组（[{year, score, rank_range}, ...]）。
    """

    __tablename__ = "gaokao_score_section"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    province_id: Mapped[int] = mapped_column(Integer, nullable=False)
    year: Mapped[int] = mapped_column(Integer, nullable=False)
    type_id: Mapped[int] = mapped_column(Integer, nullable=False)  # 科类（物理/历史）
    level_id: Mapped[int] = mapped_column(Integer, nullable=False)  # 层次（本科/专科）
    batch_name: Mapped[str | None] = mapped_column(String(100))
    score: Mapped[str] = mapped_column(String(30), nullable=False)  # 分数段（681-750）
    num: Mapped[int | None] = mapped_column(Integer)  # 本段人数
    total: Mapped[int | None] = mapped_column(Integer)  # 累计人数
    rank_range: Mapped[str | None] = mapped_column(String(50))  # 位次区间（1-1255）
    controlscore: Mapped[str | None] = mapped_column(String(50))  # 该批次省控线
    appositive_fraction: Mapped[list | None] = mapped_column(JSONB)  # 等位分

    __table_args__ = (
        UniqueConstraint(
            "province_id",
            "year",
            "type_id",
            "level_id",
            "batch_name",
            "score",
            name="uk_gsec_tuple",
        ),
        Index("idx_gsec_lookup", "province_id", "year", "type_id", "level_id"),
    )


class GaokaoSyncJob(Base):
    """业务数据同步作业记录。"""

    __tablename__ = "gaokao_sync_job"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="running")
    trigger: Mapped[str] = mapped_column(String(20), nullable=False, default="manual")
    started_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    finished_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    error_message: Mapped[str | None] = mapped_column(Text)
    # 各域同步统计：{"college": {"rows": 3000, "seconds": 1.2}, ...}
    stats: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)

    __table_args__ = (Index("idx_gsync_job_started", "started_at"),)


class GaokaoSyncConfig(Base):
    """定期同步配置（单行表，id 固定为 1）。"""

    __tablename__ = "gaokao_sync_config"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    interval_hours: Mapped[int] = mapped_column(Integer, nullable=False, default=24)
    last_run_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    last_run_status: Mapped[str | None] = mapped_column(String(20))
    updated_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


# ---- 志愿填报助手（advisor P0）----


class GaokaoProvinceMode(Base):
    """省份投档模式元数据（静态 seed，数值可后台修订）。

    mode：院校专业组（江苏/广东等）| 专业+院校（浙江/山东等）| 院校+专业（老高考默认）。
    """

    __tablename__ = "gaokao_province_mode"

    province_id: Mapped[int] = mapped_column(Integer, primary_key=True)
    province_name: Mapped[str] = mapped_column(String(50), nullable=False)
    mode: Mapped[str] = mapped_column(String(20), nullable=False, default="院校+专业")
    volunteer_max: Mapped[int] = mapped_column(Integer, nullable=False, default=12)
    has_adjust: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)


class GaokaoUserProfile(Base):
    """个人防雷档案（单行表 id=1：系统为单 admin 账号，无多用户体系）。

    色觉/身高/语种/单科成绩/学费上限用于红黄牌预警；三门选科用于专业级选科屏蔽。
    """

    __tablename__ = "gaokao_user_profile"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    color_vision: Mapped[str | None] = mapped_column(String(20))  # 正常/色弱/色盲
    height: Mapped[str | None] = mapped_column(String(20))
    foreign_language: Mapped[str | None] = mapped_column(String(20))
    english_score: Mapped[int | None] = mapped_column(Integer)
    math_score: Mapped[int | None] = mapped_column(Integer)
    tuition_limit: Mapped[int | None] = mapped_column(Integer)  # 学费上限（元/年）
    subject1: Mapped[str | None] = mapped_column(String(20))
    subject2: Mapped[str | None] = mapped_column(String(20))
    subject3: Mapped[str | None] = mapped_column(String(20))
    updated_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class GaokaoVolunteerPlan(Base):
    """志愿方案（多套草稿：如"求稳留省内"vs"冲一线城市"）。"""

    __tablename__ = "gaokao_volunteer_plan"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    province_id: Mapped[int | None] = mapped_column(Integer)
    province_name: Mapped[str | None] = mapped_column(String(50))
    type_id: Mapped[int | None] = mapped_column(Integer)  # 科类（一分一段 type_id）
    score: Mapped[int | None] = mapped_column(Integer)
    rank: Mapped[int | None] = mapped_column(Integer)  # 诊断位次
    share_token: Mapped[str | None] = mapped_column(String(64))
    created_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    __table_args__ = (UniqueConstraint("share_token", name="uk_gvp_share_token"),)


class GaokaoVolunteerItem(Base):
    """志愿项（粒度：院校 + 可选专业组 + 意向专业列表 major_names）。

    probability/tag/min_section 为加入时的推荐快照，体检与一键理顺以此为准。
    """

    __tablename__ = "gaokao_volunteer_item"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    plan_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("gaokao_volunteer_plan.id", ondelete="CASCADE"), nullable=False
    )
    sort_order: Mapped[int] = mapped_column(Integer, nullable=False)
    school_id: Mapped[int] = mapped_column(Integer, nullable=False)
    school_name: Mapped[str | None] = mapped_column(Text)
    code_enroll: Mapped[str | None] = mapped_column(String(20))  # 院校招生代码
    special_group: Mapped[str | None] = mapped_column(String(50))
    major_names: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)  # 意向专业名列表
    adjust: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)  # 服从调剂
    probability: Mapped[int | None] = mapped_column(Integer)
    tag: Mapped[str | None] = mapped_column(String(10))  # 冲/稳/保
    min_section: Mapped[int | None] = mapped_column(Integer)
    created_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    __table_args__ = (
        UniqueConstraint("plan_id", "sort_order", name="uk_gvi_plan_order"),
        Index("idx_gvi_plan", "plan_id"),
    )


# ---- 招生政策规则引擎（policy P1）----


class GaokaoPolicySource(Base):
    """政策来源目录（迁移 0009 seed：国家级 + 31 省考试院，A/B/C 三级）。

    高校招生网（university 级）动态发现留 P2（SourceAdapter 模式）。
    """

    __tablename__ = "gaokao_policy_source"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    url: Mapped[str] = mapped_column(Text, nullable=False)
    source_level: Mapped[str] = mapped_column(String(10), nullable=False)  # A 官方/B 平台/C 资讯
    source_type: Mapped[str] = mapped_column(String(20), nullable=False)  # 国家/省/校
    province_id: Mapped[int | None] = mapped_column(Integer)
    school_id: Mapped[int | None] = mapped_column(Integer)
    note: Mapped[str | None] = mapped_column(Text)

    __table_args__ = (Index("idx_gpsrc_level", "source_level"),)


class GaokaoPolicyDocument(Base):
    """政策文档（gk_news 章程 HTML 剥离为纯文本，file_hash 幂等去重）。"""

    __tablename__ = "gaokao_policy_document"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    source_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("gaokao_policy_source.id", ondelete="SET NULL")
    )
    url: Mapped[str] = mapped_column(Text, nullable=False)
    title: Mapped[str] = mapped_column(Text, nullable=False)
    doc_type: Mapped[str] = mapped_column(String(20), nullable=False, default="gk_news")
    school_id: Mapped[int | None] = mapped_column(Integer)
    news_type: Mapped[str | None] = mapped_column(String(20))  # 68002 章程等
    effective_year: Mapped[int | None] = mapped_column(Integer)
    publish_date: Mapped[dt.date | None] = mapped_column(Date)
    file_hash: Mapped[str] = mapped_column(String(64), nullable=False)  # sha256(content_text)
    content_text: Mapped[str | None] = mapped_column(Text)
    origin_page_id: Mapped[int | None] = mapped_column(BigInteger)  # crawl_page_content.id 溯源
    fetched_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    __table_args__ = (
        UniqueConstraint("file_hash", name="uk_gpd_file_hash"),
        Index("idx_gpd_school", "school_id"),
        Index("idx_gpd_news", "news_type"),
        Index("idx_gpd_year", "effective_year"),
    )


class GaokaoPolicyRule(Base):
    """结构化规则（三层：national 双空 / provincial 省 / university 校）。

    rule_content JSONB 与 LLM 提取 schema 兼容，后续配置 LLM 仅替换提取实现。
    """

    __tablename__ = "gaokao_policy_rule"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    province_id: Mapped[int | None] = mapped_column(Integer)
    school_id: Mapped[int | None] = mapped_column(Integer)
    policy_type: Mapped[str] = mapped_column(String(30), nullable=False)  # 六类见 advisor.constants
    policy_name: Mapped[str] = mapped_column(String(100), nullable=False)
    effective_year: Mapped[int | None] = mapped_column(Integer)
    rule_key: Mapped[str] = mapped_column(String(50), nullable=False)  # 确定性去重键
    rule_content: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    source_document_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("gaokao_policy_document.id", ondelete="SET NULL")
    )
    confidence: Mapped[float | None] = mapped_column(Numeric(5, 4))  # 模板命中度
    review_status: Mapped[int] = mapped_column(SmallInteger, nullable=False, default=0)
    created_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    __table_args__ = (
        UniqueConstraint(
            "school_id",
            "province_id",
            "policy_type",
            "rule_key",
            "effective_year",
            name="uk_gpr_rule_key",
        ),
        Index("idx_gpr_type", "policy_type"),
        Index("idx_gpr_school", "school_id"),
    )


class GaokaoPolicyRuleVersion(Base):
    """规则版本/变更流水（同键规则内容变化时记录 modify）。"""

    __tablename__ = "gaokao_policy_rule_version"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    rule_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("gaokao_policy_rule.id", ondelete="CASCADE"), nullable=False
    )
    old_content: Mapped[dict | None] = mapped_column(JSONB)
    new_content: Mapped[dict | None] = mapped_column(JSONB)
    change_type: Mapped[str] = mapped_column(String(10), nullable=False)  # add/modify/delete
    detected_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    __table_args__ = (Index("idx_gprv_rule", "rule_id"),)


# ---- 静态内容库（advisor P1：专业百科 / 职业反推 / 生活标签）----


class GaokaoMajorWiki(Base):
    """专业百科（seed 见 crawler.advisor.library_seed，后台可修订）。

    special_id 按名称回填 gaokao_special.special_id（匹配不上为 NULL），
    不建外键：gaokao_special 是聚合表，测试环境可能被削减为子集。
    """

    __tablename__ = "gaokao_major_wiki"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    special_id: Mapped[int | None] = mapped_column(Integer)
    category: Mapped[str] = mapped_column(String(50), nullable=False)
    subcategory: Mapped[str | None] = mapped_column(String(50))
    intro: Mapped[str | None] = mapped_column(Text)
    courses: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    jobs: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    postgrad: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    traits: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    updated_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    __table_args__ = (
        UniqueConstraint("name", name="uk_gmw_name"),
        Index("idx_gmw_category", "category"),
        Index("idx_gmw_special", "special_id"),
    )


class GaokaoCareer(Base):
    """职业条目（职业反推：majors 为专业名列表，指向 GaokaoMajorWiki.name）。"""

    __tablename__ = "gaokao_career"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    category: Mapped[str] = mapped_column(String(50), nullable=False)
    description: Mapped[str | None] = mapped_column(Text)
    majors: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    updated_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    __table_args__ = (
        UniqueConstraint("name", name="uk_gc_name"),
        Index("idx_gc_category", "category"),
    )


class GaokaoLifeTag(Base):
    """生活标签（majors 由专业百科 traits 反推，见 build_life_tag_seed）。"""

    __tablename__ = "gaokao_life_tag"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    key: Mapped[str] = mapped_column(String(50), nullable=False)
    name: Mapped[str] = mapped_column(String(50), nullable=False)
    icon: Mapped[str | None] = mapped_column(String(20))
    description: Mapped[str | None] = mapped_column(Text)
    majors: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    updated_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    __table_args__ = (
        UniqueConstraint("key", name="uk_glt_key"),
        UniqueConstraint("name", name="uk_glt_name"),
    )
