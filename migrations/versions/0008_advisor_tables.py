"""志愿填报助手 P0：省份投档模式 / 防雷档案 / 志愿方案与志愿项。

Revision ID: 0008
Revises: 0007
Create Date: 2026-12-05
"""

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision = "0008"
down_revision = "0007"
branch_labels = None
depends_on = None

# 省份投档模式 seed（2025 现行政策，数值可在后台修订；未列省份用保守默认）
# (province_id, province_name, mode, volunteer_max, has_adjust)
_PROVINCE_MODE_SEED = [
    (11, "北京", "院校专业组", 30, True),
    (12, "天津", "院校专业组", 50, True),
    (13, "河北", "院校专业组", 96, True),
    (14, "山西", "院校+专业", 12, True),
    (15, "内蒙古", "院校+专业", 12, True),
    (21, "辽宁", "专业+院校", 112, False),
    (22, "吉林", "院校+专业", 12, True),
    (23, "黑龙江", "院校+专业", 12, True),
    (31, "上海", "院校专业组", 24, True),
    (32, "江苏", "院校专业组", 40, True),
    (33, "浙江", "专业+院校", 80, False),
    (34, "安徽", "院校专业组", 45, True),
    (35, "福建", "院校专业组", 40, True),
    (36, "江西", "院校专业组", 45, True),
    (37, "山东", "专业+院校", 96, False),
    (41, "河南", "院校+专业", 12, True),
    (42, "湖北", "院校专业组", 45, True),
    (43, "湖南", "院校专业组", 45, True),
    (44, "广东", "院校专业组", 45, True),
    (45, "广西", "院校专业组", 40, True),
    (46, "海南", "院校专业组", 30, True),
    (50, "重庆", "专业+院校", 96, False),
    (51, "四川", "院校+专业", 12, True),
    (52, "贵州", "院校专业组", 45, True),
    (53, "云南", "院校+专业", 12, True),
    (54, "西藏", "院校+专业", 12, True),
    (61, "陕西", "院校+专业", 12, True),
    (62, "甘肃", "院校专业组", 45, True),
    (63, "青海", "院校+专业", 12, True),
    (64, "宁夏", "院校+专业", 12, True),
    (65, "新疆", "院校+专业", 12, True),
]


def upgrade() -> None:
    # ---- gaokao_province_mode ----
    op.create_table(
        "gaokao_province_mode",
        sa.Column("province_id", sa.Integer(), primary_key=True),
        sa.Column("province_name", sa.String(length=50), nullable=False),
        sa.Column("mode", sa.String(length=20), nullable=False, server_default="院校+专业"),
        sa.Column("volunteer_max", sa.Integer(), nullable=False, server_default="12"),
        sa.Column("has_adjust", sa.Boolean(), nullable=False, server_default=sa.true()),
    )
    mode_table = sa.table(
        "gaokao_province_mode",
        sa.column("province_id", sa.Integer()),
        sa.column("province_name", sa.String()),
        sa.column("mode", sa.String()),
        sa.column("volunteer_max", sa.Integer()),
        sa.column("has_adjust", sa.Boolean()),
    )
    op.bulk_insert(
        mode_table,
        [
            {
                "province_id": pid,
                "province_name": pname,
                "mode": mode,
                "volunteer_max": vmax,
                "has_adjust": adjust,
            }
            for pid, pname, mode, vmax, adjust in _PROVINCE_MODE_SEED
        ],
    )

    # ---- gaokao_user_profile（单行表 id=1）----
    op.create_table(
        "gaokao_user_profile",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("color_vision", sa.String(length=20), nullable=True),
        sa.Column("height", sa.String(length=20), nullable=True),
        sa.Column("foreign_language", sa.String(length=20), nullable=True),
        sa.Column("english_score", sa.Integer(), nullable=True),
        sa.Column("math_score", sa.Integer(), nullable=True),
        sa.Column("tuition_limit", sa.Integer(), nullable=True),
        sa.Column("subject1", sa.String(length=20), nullable=True),
        sa.Column("subject2", sa.String(length=20), nullable=True),
        sa.Column("subject3", sa.String(length=20), nullable=True),
        sa.Column(
            "updated_at", sa.TIMESTAMP(timezone=True), nullable=False, server_default=sa.func.now()
        ),
    )
    op.execute("INSERT INTO gaokao_user_profile (id) VALUES (1)")

    # ---- gaokao_volunteer_plan ----
    op.create_table(
        "gaokao_volunteer_plan",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=True), primary_key=True),
        sa.Column("name", sa.String(length=100), nullable=False),
        sa.Column("province_id", sa.Integer(), nullable=True),
        sa.Column("province_name", sa.String(length=50), nullable=True),
        sa.Column("type_id", sa.Integer(), nullable=True),
        sa.Column("score", sa.Integer(), nullable=True),
        sa.Column("rank", sa.Integer(), nullable=True),
        sa.Column("share_token", sa.String(length=64), nullable=True),
        sa.Column(
            "created_at", sa.TIMESTAMP(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.Column(
            "updated_at", sa.TIMESTAMP(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.UniqueConstraint("share_token", name="uk_gvp_share_token"),
    )

    # ---- gaokao_volunteer_item ----
    op.create_table(
        "gaokao_volunteer_item",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=True), primary_key=True),
        sa.Column(
            "plan_id",
            sa.BigInteger(),
            sa.ForeignKey("gaokao_volunteer_plan.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("sort_order", sa.Integer(), nullable=False),
        sa.Column("school_id", sa.Integer(), nullable=False),
        sa.Column("school_name", sa.Text(), nullable=True),
        sa.Column("code_enroll", sa.String(length=20), nullable=True),
        sa.Column("special_group", sa.String(length=50), nullable=True),
        sa.Column("adjust", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("probability", sa.Integer(), nullable=True),
        sa.Column("tag", sa.String(length=10), nullable=True),
        sa.Column("min_section", sa.Integer(), nullable=True),
        sa.Column(
            "created_at", sa.TIMESTAMP(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.UniqueConstraint("plan_id", "sort_order", name="uk_gvi_plan_order"),
    )
    op.create_index("idx_gvi_plan", "gaokao_volunteer_item", ["plan_id"])


def downgrade() -> None:
    op.drop_table("gaokao_volunteer_item")
    op.drop_table("gaokao_volunteer_plan")
    op.drop_table("gaokao_user_profile")
    op.drop_table("gaokao_province_mode")
