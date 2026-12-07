"""招生政策规则引擎四表：来源目录 / 政策文档 / 结构化规则 / 规则版本流水。

Revision ID: 0009
Revises: 0008
Create Date: 2026-12-05
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision = "0009"
down_revision = "0008"
branch_labels = None
depends_on = None

# 政策来源目录 seed：(name, url, source_level, source_type, province_id, note)
# source_level：A 官方 / B 官方平台 / C 资讯；source_type：national / provincial / university
# 高校招生网动态发现留 P2（SourceAdapter 模式），本迁移仅登记国家级与 31 省官方目录。
_SOURCE_SEED: list[tuple[str, str, str, str, int | None, str | None]] = [
    ("教育部", "https://www.moe.gov.cn", "A", "national", None, "国家级政策发文机关"),
    ("学信网", "https://www.chsi.com.cn", "A", "national", None, "教育部指定学历学籍平台"),
    ("阳光高考", "https://gaokao.chsi.com.cn", "B", "national", None, "教育部阳光高考信息平台"),
    (
        "掌上高考",
        "https://www.gaokao.cn",
        "B",
        "national",
        None,
        "gk_news 存量政策原料来源（B 级聚合）",
    ),
    ("北京教育考试院", "https://www.bjeea.cn", "A", "provincial", 11, None),
    ("天津招考资讯网", "http://www.zhaokao.net", "A", "provincial", 12, None),
    ("河北省教育考试院", "http://www.hebeea.edu.cn", "A", "provincial", 13, None),
    ("山西招生考试网", "http://www.sxkszx.cn", "A", "provincial", 14, None),
    ("内蒙古招生考试信息网", "https://www.nm.zsks.cn", "A", "provincial", 15, None),
    ("辽宁招生考试之窗", "https://www.lnzsks.com", "A", "provincial", 21, None),
    ("吉林省教育考试院", "http://www.jleea.com.cn", "A", "provincial", 22, None),
    ("黑龙江省招生考试信息港", "https://www.lzk.hl.cn", "A", "provincial", 23, None),
    ("上海市教育考试院", "https://www.shmeea.edu.cn", "A", "provincial", 31, None),
    ("江苏省教育考试院", "https://www.jseea.cn", "A", "provincial", 32, None),
    ("浙江省教育考试院", "https://www.zjzs.net", "A", "provincial", 33, None),
    ("安徽省教育招生考试院", "https://www.ahzsks.cn", "A", "provincial", 34, None),
    ("福建省教育考试院", "https://www.eeafj.cn", "A", "provincial", 35, None),
    ("江西省教育考试院", "http://www.jxeea.cn", "A", "provincial", 36, None),
    ("山东省教育招生考试院", "http://www.sdzk.cn", "A", "provincial", 37, None),
    ("河南省教育考试院", "http://www.haeea.cn", "A", "provincial", 41, None),
    ("湖北省教育考试院", "http://www.hbea.edu.cn", "A", "provincial", 42, None),
    ("湖南省教育考试院", "https://www.hneeb.cn", "A", "provincial", 43, None),
    ("广东省教育考试院", "https://eea.gd.gov.cn", "A", "provincial", 44, None),
    ("广西招生考试院", "https://www.gxeea.cn", "A", "provincial", 45, None),
    ("海南省考试局", "http://ea.hainan.gov.cn", "A", "provincial", 46, None),
    ("重庆市教育考试院", "https://www.cqksy.cn", "A", "provincial", 50, None),
    ("四川省教育考试院", "https://www.sceea.cn", "A", "provincial", 51, None),
    ("贵州省招生考试院", "http://zsksy.guizhou.gov.cn", "A", "provincial", 52, None),
    ("云南省招生考试院", "https://www.ynzs.cn", "A", "provincial", 53, None),
    ("西藏教育考试院", "http://zsks.edu.xizang.gov.cn", "A", "provincial", 54, None),
    ("陕西省教育考试院", "https://www.sneea.cn", "A", "provincial", 61, None),
    ("甘肃省教育考试院", "https://www.ganseea.cn", "A", "provincial", 62, None),
    ("青海省教育考试网", "http://www.qhjyks.com", "A", "provincial", 63, None),
    ("宁夏教育考试院", "https://www.nxjyks.cn", "A", "provincial", 64, None),
    ("新疆教育考试院", "http://www.xjzk.gov.cn", "A", "provincial", 65, None),
]


def upgrade() -> None:
    # ---- gaokao_policy_source 政策来源目录 ----
    op.create_table(
        "gaokao_policy_source",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=True), primary_key=True),
        sa.Column("name", sa.String(length=100), nullable=False),
        sa.Column("url", sa.Text(), nullable=False),
        sa.Column("source_level", sa.String(length=10), nullable=False),  # A/B/C
        # national/provincial/university
        sa.Column("source_type", sa.String(length=20), nullable=False),
        sa.Column("province_id", sa.Integer(), nullable=True),
        sa.Column("school_id", sa.Integer(), nullable=True),
        sa.Column("note", sa.Text(), nullable=True),
    )
    op.create_index("idx_gpsrc_level", "gaokao_policy_source", ["source_level"])
    source_table = sa.table(
        "gaokao_policy_source",
        sa.column("name", sa.String()),
        sa.column("url", sa.String()),
        sa.column("source_level", sa.String()),
        sa.column("source_type", sa.String()),
        sa.column("province_id", sa.Integer()),
        sa.column("note", sa.String()),
    )
    op.bulk_insert(
        source_table,
        [
            {
                "name": name,
                "url": url,
                "source_level": level,
                "source_type": stype,
                "province_id": pid,
                "note": note,
            }
            for name, url, level, stype, pid, note in _SOURCE_SEED
        ],
    )

    # ---- gaokao_policy_document 政策文档（HTML 已剥离纯文本，file_hash 去重）----
    op.create_table(
        "gaokao_policy_document",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=True), primary_key=True),
        sa.Column(
            "source_id",
            sa.BigInteger(),
            sa.ForeignKey("gaokao_policy_source.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("url", sa.Text(), nullable=False),
        sa.Column("title", sa.Text(), nullable=False),
        sa.Column("doc_type", sa.String(length=20), nullable=False, server_default="gk_news"),
        sa.Column("school_id", sa.Integer(), nullable=True),
        sa.Column("news_type", sa.String(length=20), nullable=True),  # 68002 章程等
        sa.Column("effective_year", sa.Integer(), nullable=True),
        sa.Column("publish_date", sa.Date(), nullable=True),
        sa.Column("file_hash", sa.String(length=64), nullable=False),  # sha256(content_text)
        sa.Column("content_text", sa.Text(), nullable=True),  # HTML 已剥离为纯文本
        sa.Column("origin_page_id", sa.BigInteger(), nullable=True),  # crawl_page_content.id 溯源
        sa.Column(
            "fetched_at", sa.TIMESTAMP(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.UniqueConstraint("file_hash", name="uk_gpd_file_hash"),
    )
    op.create_index("idx_gpd_school", "gaokao_policy_document", ["school_id"])
    op.create_index("idx_gpd_news", "gaokao_policy_document", ["news_type"])
    op.create_index("idx_gpd_year", "gaokao_policy_document", ["effective_year"])

    # ---- gaokao_policy_rule 结构化规则（rule_content JSONB 与 LLM 提取兼容）----
    op.create_table(
        "gaokao_policy_rule",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=True), primary_key=True),
        sa.Column("province_id", sa.Integer(), nullable=True),
        sa.Column("school_id", sa.Integer(), nullable=True),
        sa.Column("policy_type", sa.String(length=30), nullable=False),  # 六类枚举见 constants
        sa.Column("policy_name", sa.String(length=100), nullable=False),
        sa.Column("effective_year", sa.Integer(), nullable=True),
        sa.Column("rule_key", sa.String(length=50), nullable=False),  # 确定性去重键
        sa.Column("rule_content", postgresql.JSONB(), nullable=False, server_default="{}"),
        sa.Column(
            "source_document_id",
            sa.BigInteger(),
            sa.ForeignKey("gaokao_policy_document.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("confidence", sa.Numeric(5, 4), nullable=True),  # 模板命中度
        sa.Column("review_status", sa.SmallInteger(), nullable=False, server_default="0"),
        sa.Column(
            "created_at", sa.TIMESTAMP(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.Column(
            "updated_at", sa.TIMESTAMP(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.UniqueConstraint(
            "school_id",
            "province_id",
            "policy_type",
            "rule_key",
            "effective_year",
            name="uk_gpr_rule_key",
        ),
    )
    op.create_index("idx_gpr_type", "gaokao_policy_rule", ["policy_type"])
    op.create_index("idx_gpr_school", "gaokao_policy_rule", ["school_id"])

    # ---- gaokao_policy_rule_version 规则版本/变更流水 ----
    op.create_table(
        "gaokao_policy_rule_version",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=True), primary_key=True),
        sa.Column(
            "rule_id",
            sa.BigInteger(),
            sa.ForeignKey("gaokao_policy_rule.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("old_content", postgresql.JSONB(), nullable=True),
        sa.Column("new_content", postgresql.JSONB(), nullable=True),
        sa.Column("change_type", sa.String(length=10), nullable=False),  # add/modify/delete
        sa.Column(
            "detected_at", sa.TIMESTAMP(timezone=True), nullable=False, server_default=sa.func.now()
        ),
    )
    op.create_index("idx_gprv_rule", "gaokao_policy_rule_version", ["rule_id"])


def downgrade() -> None:
    op.drop_table("gaokao_policy_rule_version")
    op.drop_table("gaokao_policy_rule")
    op.drop_table("gaokao_policy_document")
    op.drop_table("gaokao_policy_source")
