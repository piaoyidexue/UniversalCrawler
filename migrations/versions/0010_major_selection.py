"""院校专业选择：志愿项意向专业列表 major_names（JSONB 字符串数组）。

专业级政策规则不加列——用 rule_key 内嵌专业名（"single_score-英语:临床医学"）区分，
rule_content 内嵌 major_name，UNIQUE(..., rule_key, ...) 保持不动。

Revision ID: 0010
Revises: 0009
Create Date: 2026-12-07
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision = "0010"
down_revision = "0009"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "gaokao_volunteer_item",
        sa.Column(
            "major_names",
            postgresql.JSONB(),
            nullable=False,
            server_default=sa.text("'[]'::jsonb"),
        ),
    )


def downgrade() -> None:
    op.drop_column("gaokao_volunteer_item", "major_names")
