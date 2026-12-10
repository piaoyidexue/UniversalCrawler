"""SaaS 业务表（Java Spring Boot 服务所有，Alembic 统一建表）。

biz_tenant / biz_user / biz_alert_rule / biz_notification / biz_lead_feedback /
biz_audit_log。Java JPA ddl-auto=validate，禁止双头建表。
signal_id / company_id / lead_id 为逻辑引用（情报表由 Python 侧写入，
避免跨服务级联耦合），租户隔离由 Java API 层强制。

Revision ID: 0013
Revises: 0012
Create Date: 2026-12-09
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision = "0013"
down_revision = "0012"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # ---- biz_tenant 租户 ----
    op.create_table(
        "biz_tenant",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=True), primary_key=True),
        sa.Column("name", sa.String(length=255), nullable=False),
        # FREE|PRO|ENTERPRISE（月度线索配额见 Java billing 模块）
        sa.Column("plan", sa.String(length=16), nullable=False, server_default="FREE"),
        sa.Column(
            "created_at", sa.TIMESTAMP(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.Column(
            "updated_at", sa.TIMESTAMP(timezone=True), nullable=False, server_default=sa.func.now()
        ),
    )

    # ---- biz_user SaaS 用户 ----
    op.create_table(
        "biz_user",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=True), primary_key=True),
        sa.Column(
            "tenant_id",
            sa.BigInteger(),
            sa.ForeignKey("biz_tenant.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("username", sa.String(length=64), nullable=False),
        sa.Column("password_hash", sa.String(length=255), nullable=False),
        sa.Column("display_name", sa.String(length=100), nullable=True),
        # OWNER|MEMBER（v1 注册即 OWNER，协作邀请后置）
        sa.Column("role", sa.String(length=16), nullable=False, server_default="OWNER"),
        sa.Column(
            "created_at", sa.TIMESTAMP(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.UniqueConstraint("username", name="uk_biz_user_username"),
    )
    op.create_index("idx_biz_user_tenant", "biz_user", ["tenant_id"])

    # ---- biz_alert_rule 订阅预警规则 ----
    op.create_table(
        "biz_alert_rule",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=True), primary_key=True),
        sa.Column("tenant_id", sa.BigInteger(), nullable=False),
        sa.Column("rule_name", sa.String(length=255), nullable=False),
        # company|industry|region|keyword|signal_type
        sa.Column("rule_type", sa.String(length=32), nullable=False),
        sa.Column(
            "match_value", postgresql.JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")
        ),
        sa.Column(
            "signal_types",
            postgresql.JSONB(),
            nullable=False,
            server_default=sa.text("'[]'::jsonb"),
        ),
        # realtime|daily|weekly
        sa.Column("notify_mode", sa.String(length=16), nullable=False, server_default="realtime"),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("last_scanned_at", sa.TIMESTAMP(timezone=True), nullable=True),
        sa.Column(
            "created_at", sa.TIMESTAMP(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.Column(
            "updated_at", sa.TIMESTAMP(timezone=True), nullable=False, server_default=sa.func.now()
        ),
    )
    op.create_index("idx_alert_rule_tenant", "biz_alert_rule", ["tenant_id", "enabled"])

    # ---- biz_notification 站内通知 ----
    op.create_table(
        "biz_notification",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=True), primary_key=True),
        sa.Column("tenant_id", sa.BigInteger(), nullable=False),
        sa.Column("user_id", sa.BigInteger(), nullable=True),
        sa.Column(
            "rule_id",
            sa.BigInteger(),
            sa.ForeignKey("biz_alert_rule.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("signal_id", sa.BigInteger(), nullable=True),
        sa.Column("company_id", sa.BigInteger(), nullable=True),
        # realtime|daily_digest|weekly_digest
        sa.Column("notify_kind", sa.String(length=16), nullable=False, server_default="realtime"),
        sa.Column("title", sa.String(length=512), nullable=False),
        sa.Column("content", sa.Text(), nullable=True),
        sa.Column("is_read", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column(
            "created_at", sa.TIMESTAMP(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.UniqueConstraint("rule_id", "signal_id", name="uk_notification_rule_signal"),
    )
    op.create_index(
        "idx_notification_tenant", "biz_notification", ["tenant_id", "is_read", sa.text("id DESC")]
    )

    # ---- biz_lead_feedback 线索反馈（评分校准数据） ----
    op.create_table(
        "biz_lead_feedback",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=True), primary_key=True),
        sa.Column("lead_id", sa.BigInteger(), nullable=False),
        sa.Column("tenant_id", sa.BigInteger(), nullable=False),
        # useful|useless|converted
        sa.Column("verdict", sa.String(length=16), nullable=False),
        sa.Column("note", sa.Text(), nullable=True),
        sa.Column(
            "created_at", sa.TIMESTAMP(timezone=True), nullable=False, server_default=sa.func.now()
        ),
    )
    op.create_index("idx_lead_feedback_lead", "biz_lead_feedback", ["lead_id"])
    op.create_index("idx_lead_feedback_tenant", "biz_lead_feedback", ["tenant_id"])

    # ---- biz_audit_log 操作审计 ----
    op.create_table(
        "biz_audit_log",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=True), primary_key=True),
        sa.Column("tenant_id", sa.BigInteger(), nullable=True),
        sa.Column("user_id", sa.BigInteger(), nullable=True),
        sa.Column("action", sa.String(length=64), nullable=False),
        sa.Column("target", sa.String(length=255), nullable=True),
        sa.Column(
            "detail", postgresql.JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")
        ),
        sa.Column(
            "created_at", sa.TIMESTAMP(timezone=True), nullable=False, server_default=sa.func.now()
        ),
    )
    op.create_index(
        "idx_audit_tenant_time", "biz_audit_log", ["tenant_id", sa.text("created_at DESC")]
    )


def downgrade() -> None:
    op.drop_table("biz_audit_log")
    op.drop_table("biz_lead_feedback")
    op.drop_table("biz_notification")
    op.drop_table("biz_alert_rule")
    op.drop_table("biz_user")
    op.drop_table("biz_tenant")
