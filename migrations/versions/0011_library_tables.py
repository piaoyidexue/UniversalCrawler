"""静态内容库 P1：专业百科 / 职业反推 / 生活标签。

数据为通用生涯规划知识人工整理（低频更新、后台可修订），seed 来自
crawler.advisor.library_seed；gaokao_major_wiki.special_id 按名称回填
gaokao_special.special_id（名称匹配不上为 NULL，不影响百科展示）。

Revision ID: 0011
Revises: 0010
Create Date: 2026-12-08
"""

import sqlalchemy as sa
from alembic import op
from crawler.advisor.library_seed import (
    CAREER_SEED,
    MAJOR_WIKI_SEED,
    build_life_tag_seed,
)
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision = "0011"
down_revision = "0010"
branch_labels = None
depends_on = None


def _wiki_row(item: dict) -> dict:
    return {
        "name": item["name"],
        "category": item["category"],
        "subcategory": item["subcategory"],
        "intro": item["intro"],
        "courses": list(item["courses"]),
        "jobs": list(item["jobs"]),
        "postgrad": list(item["postgrad"]),
        "traits": list(item["traits"]),
    }


def upgrade() -> None:
    # ---- gaokao_major_wiki ----
    op.create_table(
        "gaokao_major_wiki",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=True), primary_key=True),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("special_id", sa.Integer(), nullable=True),
        sa.Column("category", sa.String(length=50), nullable=False),
        sa.Column("subcategory", sa.String(length=50), nullable=True),
        sa.Column("intro", sa.Text(), nullable=True),
        sa.Column(
            "courses", postgresql.JSONB(), nullable=False, server_default=sa.text("'[]'::jsonb")
        ),
        sa.Column(
            "jobs", postgresql.JSONB(), nullable=False, server_default=sa.text("'[]'::jsonb")
        ),
        sa.Column(
            "postgrad", postgresql.JSONB(), nullable=False, server_default=sa.text("'[]'::jsonb")
        ),
        sa.Column(
            "traits", postgresql.JSONB(), nullable=False, server_default=sa.text("'[]'::jsonb")
        ),
        sa.Column(
            "updated_at", sa.TIMESTAMP(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.UniqueConstraint("name", name="uk_gmw_name"),
    )
    op.create_index("idx_gmw_category", "gaokao_major_wiki", ["category"])
    op.create_index("idx_gmw_special", "gaokao_major_wiki", ["special_id"])
    wiki_table = sa.table(
        "gaokao_major_wiki",
        sa.column("name", sa.Text()),
        sa.column("special_id", sa.Integer()),
        sa.column("category", sa.String()),
        sa.column("subcategory", sa.String()),
        sa.column("intro", sa.Text()),
        sa.column("courses", postgresql.JSONB()),
        sa.column("jobs", postgresql.JSONB()),
        sa.column("postgrad", postgresql.JSONB()),
        sa.column("traits", postgresql.JSONB()),
    )
    op.bulk_insert(wiki_table, [_wiki_row(item) for item in MAJOR_WIKI_SEED])
    # 按名称回填专业库 special_id（名称匹配不上的保持 NULL）
    op.execute(
        "UPDATE gaokao_major_wiki mw SET special_id = s.special_id "
        "FROM gaokao_special s WHERE s.name = mw.name"
    )

    # ---- gaokao_career ----
    op.create_table(
        "gaokao_career",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=True), primary_key=True),
        sa.Column("name", sa.String(length=100), nullable=False),
        sa.Column("category", sa.String(length=50), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column(
            "majors", postgresql.JSONB(), nullable=False, server_default=sa.text("'[]'::jsonb")
        ),
        sa.Column(
            "updated_at", sa.TIMESTAMP(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.UniqueConstraint("name", name="uk_gc_name"),
    )
    op.create_index("idx_gc_category", "gaokao_career", ["category"])
    career_table = sa.table(
        "gaokao_career",
        sa.column("name", sa.String()),
        sa.column("category", sa.String()),
        sa.column("description", sa.Text()),
        sa.column("majors", postgresql.JSONB()),
    )
    op.bulk_insert(
        career_table,
        [
            {
                "name": item["name"],
                "category": item["category"],
                "description": item["description"],
                "majors": list(item["majors"]),
            }
            for item in CAREER_SEED
        ],
    )

    # ---- gaokao_life_tag ----
    op.create_table(
        "gaokao_life_tag",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=True), primary_key=True),
        sa.Column("key", sa.String(length=50), nullable=False),
        sa.Column("name", sa.String(length=50), nullable=False),
        sa.Column("icon", sa.String(length=20), nullable=True),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column(
            "majors", postgresql.JSONB(), nullable=False, server_default=sa.text("'[]'::jsonb")
        ),
        sa.Column(
            "updated_at", sa.TIMESTAMP(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.UniqueConstraint("key", name="uk_glt_key"),
        sa.UniqueConstraint("name", name="uk_glt_name"),
    )
    tag_table = sa.table(
        "gaokao_life_tag",
        sa.column("key", sa.String()),
        sa.column("name", sa.String()),
        sa.column("icon", sa.String()),
        sa.column("description", sa.Text()),
        sa.column("majors", postgresql.JSONB()),
    )
    op.bulk_insert(
        tag_table,
        [
            {
                "key": item["key"],
                "name": item["name"],
                "icon": item["icon"],
                "description": item["description"],
                "majors": list(item["majors"]),
            }
            for item in build_life_tag_seed()
        ],
    )


def downgrade() -> None:
    op.drop_table("gaokao_life_tag")
    op.drop_table("gaokao_career")
    op.drop_table("gaokao_major_wiki")
