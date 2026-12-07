"""志愿填报业务数据模型：院校/专业/院校专业/专业分数线/院校投档线/一分一段 + 同步作业与配置。

Revision ID: 0007
Revises: 0006
Create Date: 2026-12-04
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # ---- gaokao_college ----
    op.create_table(
        "gaokao_college",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=True), primary_key=True),
        sa.Column("school_id", sa.Integer(), nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("code_enroll", sa.Text(), nullable=True),
        sa.Column("province_id", sa.String(length=20), nullable=True),
        sa.Column("province_name", sa.String(length=100), nullable=True),
        sa.Column("city_name", sa.String(length=100), nullable=True),
        sa.Column("level_name", sa.String(length=50), nullable=True),
        sa.Column("type_name", sa.String(length=50), nullable=True),
        sa.Column("nature_name", sa.String(length=50), nullable=True),
        sa.Column("f985", sa.Boolean(), nullable=True),
        sa.Column("f211", sa.Boolean(), nullable=True),
        sa.Column("dual_class_name", sa.String(length=50), nullable=True),
        sa.Column("belong", sa.String(length=100), nullable=True),
        sa.Column("num_doctor", sa.String(length=20), nullable=True),
        sa.Column("num_master", sa.String(length=20), nullable=True),
        sa.Column("a_subject", sa.String(length=20), nullable=True),
        sa.Column("dualclass", sa.Integer(), nullable=True),
        sa.Column("nation_feature", sa.Integer(), nullable=True),
        sa.Column("raw", postgresql.JSONB(), nullable=False, server_default="{}"),
        sa.UniqueConstraint("school_id", name="uk_gaokao_college_school"),
    )
    op.create_index("idx_gaokao_college_name", "gaokao_college", ["name"])
    op.create_index("idx_gaokao_college_province", "gaokao_college", ["province_id"])

    # ---- gaokao_special ----
    op.create_table(
        "gaokao_special",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=True), primary_key=True),
        sa.Column("special_id", sa.Integer(), nullable=False),
        sa.Column("name", sa.Text(), nullable=True),
        sa.Column("level2_name", sa.String(length=100), nullable=True),
        sa.Column("level3_name", sa.String(length=100), nullable=True),
        sa.Column("code", sa.String(length=20), nullable=True),
        sa.UniqueConstraint("special_id", name="uk_gaokao_special_id"),
    )
    op.create_index("idx_gaokao_special_name", "gaokao_special", ["name"])

    # ---- gaokao_college_special ----
    op.create_table(
        "gaokao_college_special",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=True), primary_key=True),
        sa.Column("school_id", sa.Integer(), nullable=False),
        sa.Column("special_id", sa.Integer(), nullable=False),
        sa.Column("special_name", sa.Text(), nullable=True),
        sa.Column("level2_name", sa.String(length=100), nullable=True),
        sa.Column("level3_name", sa.String(length=100), nullable=True),
        sa.Column("code", sa.String(length=20), nullable=True),
        sa.Column("limit_year", sa.String(length=20), nullable=True),
        sa.Column("year", sa.Integer(), nullable=True),
        sa.Column("nation_feature", sa.String(length=10), nullable=True),
        sa.Column("province_feature", sa.String(length=10), nullable=True),
        sa.Column("is_important", sa.String(length=10), nullable=True),
        sa.Column("nation_first_class", sa.String(length=10), nullable=True),
        sa.Column("xueke_rank", sa.String(length=20), nullable=True),
        sa.Column("xueke_rank_score", sa.String(length=20), nullable=True),
        sa.Column("ruanke_rank", sa.String(length=20), nullable=True),
        sa.Column("ruanke_level", sa.String(length=20), nullable=True),
        sa.UniqueConstraint("school_id", "special_id", "year", name="uk_gcs_school_special_year"),
    )
    op.create_index("idx_gcs_special_id", "gaokao_college_special", ["special_id"])
    op.create_index("idx_gcs_name", "gaokao_college_special", ["special_name"])

    # ---- gaokao_score_special ----
    op.create_table(
        "gaokao_score_special",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=True), primary_key=True),
        sa.Column("source_id", sa.String(length=64), nullable=True),
        sa.Column("school_id", sa.Integer(), nullable=True),
        sa.Column("spe_id", sa.Integer(), nullable=True),
        sa.Column("special_id", sa.Integer(), nullable=True),
        sa.Column("special_group", sa.String(length=50), nullable=True),
        sa.Column("spname", sa.Text(), nullable=True),
        sa.Column("level2_name", sa.String(length=100), nullable=True),
        sa.Column("level3_name", sa.String(length=100), nullable=True),
        sa.Column("local_province_name", sa.String(length=100), nullable=True),
        sa.Column("local_type_name", sa.String(length=50), nullable=True),
        sa.Column("local_batch_name", sa.String(length=100), nullable=True),
        sa.Column("year", sa.Integer(), nullable=True),
        sa.Column("average", sa.Float(), nullable=True),
        sa.Column("min", sa.Float(), nullable=True),
        sa.Column("max", sa.Float(), nullable=True),
        sa.Column("min_section", sa.Integer(), nullable=True),
        sa.Column("proscore", sa.String(length=50), nullable=True),
        sa.Column("sg_info", sa.Text(), nullable=True),
        sa.Column("sg_name", sa.String(length=50), nullable=True),
        sa.Column("sg_type", sa.Integer(), nullable=True),
        sa.Column("sg_sxk", sa.String(length=100), nullable=True),
        sa.Column("zslx_name", sa.String(length=100), nullable=True),
        sa.Column("info", sa.Text(), nullable=True),
        sa.UniqueConstraint("source_id", name="uk_gss_source"),
    )
    op.create_index("idx_gss_school", "gaokao_score_special", ["school_id", "year"])
    op.create_index("idx_gss_province", "gaokao_score_special", ["local_province_name", "year"])

    # ---- gaokao_score_province ----
    op.create_table(
        "gaokao_score_province",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=True), primary_key=True),
        sa.Column("school_id", sa.Integer(), nullable=True),
        sa.Column("name", sa.Text(), nullable=True),
        sa.Column("local_province_name", sa.String(length=100), nullable=True),
        sa.Column("local_type_name", sa.String(length=50), nullable=True),
        sa.Column("local_batch_id", sa.String(length=20), nullable=True),
        sa.Column("local_batch_name", sa.String(length=100), nullable=True),
        sa.Column("year", sa.Integer(), nullable=True),
        sa.Column("average", sa.String(length=50), nullable=True),
        sa.Column("min", sa.Float(), nullable=True),
        sa.Column("filing", sa.Float(), nullable=True),
        sa.Column("diff", sa.Float(), nullable=True),
        sa.Column("proscore", sa.Float(), nullable=True),
        sa.Column("min_section", sa.Integer(), nullable=True),
        sa.Column("sg_info", sa.Text(), nullable=True),
        sa.Column("sg_name", sa.String(length=50), nullable=True),
        sa.Column("sg_type", sa.Integer(), nullable=True),
        sa.Column("sg_sxk", sa.String(length=100), nullable=True),
        sa.Column("zslx_name", sa.String(length=100), nullable=True),
        sa.Column("special_group", sa.String(length=50), nullable=True),
    )
    op.create_index("idx_gsp_school", "gaokao_score_province", ["school_id", "year"])
    op.create_index("idx_gsp_province", "gaokao_score_province", ["local_province_name", "year"])

    # ---- gaokao_score_section ----
    op.create_table(
        "gaokao_score_section",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=True), primary_key=True),
        sa.Column("province_id", sa.Integer(), nullable=False),
        sa.Column("year", sa.Integer(), nullable=False),
        sa.Column("type_id", sa.Integer(), nullable=False),
        sa.Column("level_id", sa.Integer(), nullable=False),
        sa.Column("batch_name", sa.String(length=100), nullable=True),
        sa.Column("score", sa.String(length=30), nullable=False),
        sa.Column("num", sa.Integer(), nullable=True),
        sa.Column("total", sa.Integer(), nullable=True),
        sa.Column("rank_range", sa.String(length=50), nullable=True),
        sa.Column("controlscore", sa.String(length=50), nullable=True),
        sa.Column("appositive_fraction", postgresql.JSONB(), nullable=True),
        sa.UniqueConstraint(
            "province_id",
            "year",
            "type_id",
            "level_id",
            "batch_name",
            "score",
            name="uk_gsec_tuple",
        ),
    )
    op.create_index(
        "idx_gsec_lookup", "gaokao_score_section", ["province_id", "year", "type_id", "level_id"]
    )

    # ---- gaokao_sync_job ----
    op.create_table(
        "gaokao_sync_job",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=True), primary_key=True),
        sa.Column("status", sa.String(length=20), nullable=False, server_default="running"),
        sa.Column("trigger", sa.String(length=20), nullable=False, server_default="manual"),
        sa.Column(
            "started_at", sa.TIMESTAMP(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.Column("finished_at", sa.TIMESTAMP(timezone=True), nullable=True),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("stats", postgresql.JSONB(), nullable=False, server_default="{}"),
    )
    op.create_index("idx_gsync_job_started", "gaokao_sync_job", ["started_at"])

    # ---- gaokao_sync_config（单行表）----
    op.create_table(
        "gaokao_sync_config",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("interval_hours", sa.Integer(), nullable=False, server_default="24"),
        sa.Column("last_run_at", sa.TIMESTAMP(timezone=True), nullable=True),
        sa.Column("last_run_status", sa.String(length=20), nullable=True),
        sa.Column(
            "updated_at", sa.TIMESTAMP(timezone=True), nullable=False, server_default=sa.func.now()
        ),
    )
    op.execute("INSERT INTO gaokao_sync_config (id, enabled, interval_hours) VALUES (1, false, 24)")


def downgrade() -> None:
    op.drop_table("gaokao_sync_config")
    op.drop_index("idx_gsync_job_started", table_name="gaokao_sync_job")
    op.drop_table("gaokao_sync_job")
    op.drop_index("idx_gsec_lookup", table_name="gaokao_score_section")
    op.drop_table("gaokao_score_section")
    op.drop_index("idx_gsp_province", table_name="gaokao_score_province")
    op.drop_index("idx_gsp_school", table_name="gaokao_score_province")
    op.drop_table("gaokao_score_province")
    op.drop_index("idx_gss_province", table_name="gaokao_score_special")
    op.drop_index("idx_gss_school", table_name="gaokao_score_special")
    op.drop_table("gaokao_score_special")
    op.drop_index("idx_gcs_name", table_name="gaokao_college_special")
    op.drop_index("idx_gcs_special_id", table_name="gaokao_college_special")
    op.drop_table("gaokao_college_special")
    op.drop_index("idx_gaokao_special_name", table_name="gaokao_special")
    op.drop_table("gaokao_special")
    op.drop_index("idx_gaokao_college_province", table_name="gaokao_college")
    op.drop_index("idx_gaokao_college_name", table_name="gaokao_college")
    op.drop_table("gaokao_college")
