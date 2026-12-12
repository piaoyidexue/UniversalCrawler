"""DHT 网络观测三表（bt_dht_node / bt_dht_infohash / bt_dht_observation）+ bt_config 扩展。

设计对齐 BEP 5 / BEP 51 探索路线：
- 节点以 (ip, port) 唯一（响应方 Node ID 未必可知），node_id 学到后回填（部分唯一索引）；
- InfoHash 样本目录与资源主表分离：promoted_resource_id 标记已入册解析的样本；
- 观测留痕（哪个节点、何时、节点当时声称保存多少条），支撑覆盖率与历史变化分析；
- bt_config 单行表追加 DHT 观测开关 / 预算 / 速率 / _bootstrap 配置。

Revision ID: 0018
Revises: 0017
Create Date: 2026-12-11
"""

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision = "0018"
down_revision = "0017"
branch_labels = None
depends_on = None

BOOTSTRAP_DEFAULT = (
    "router.bittorrent.com:6881,dht.transmissionbt.com:6881,router.utorrent.com:6881"
)


def upgrade() -> None:
    # ---- bt_dht_node 节点台账 ----
    op.create_table(
        "bt_dht_node",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=True), primary_key=True),
        sa.Column("node_id", sa.String(length=40), nullable=True),
        sa.Column("ip", sa.String(length=45), nullable=False),
        sa.Column("port", sa.Integer(), nullable=False),
        sa.Column("bep51_support", sa.String(length=8), nullable=False, server_default="unknown"),
        sa.Column("sample_interval_seconds", sa.Integer(), nullable=False, server_default="1800"),
        sa.Column("num_infohashes", sa.Integer(), nullable=True),
        sa.Column("last_sample_at", sa.TIMESTAMP(timezone=True), nullable=True),
        sa.Column("next_sample_at", sa.TIMESTAMP(timezone=True), nullable=True),
        sa.Column("timeout_streak", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("sample_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("hash_yield", sa.Integer(), nullable=False, server_default="0"),
        sa.Column(
            "first_seen_at",
            sa.TIMESTAMP(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.Column(
            "last_seen_at",
            sa.TIMESTAMP(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.Column(
            "created_at", sa.TIMESTAMP(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.Column(
            "updated_at", sa.TIMESTAMP(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.UniqueConstraint("ip", "port", name="uk_bt_dht_node_endpoint"),
    )
    op.create_index(
        "uk_bt_dht_node_id",
        "bt_dht_node",
        ["node_id"],
        unique=True,
        postgresql_where=sa.text("node_id IS NOT NULL"),
    )
    op.create_index("idx_bt_dht_node_due", "bt_dht_node", ["next_sample_at", "bep51_support"])
    op.create_index("idx_bt_dht_node_seen", "bt_dht_node", ["last_seen_at"])

    # ---- bt_dht_infohash 样本目录（与资源主表分离）----
    op.create_table(
        "bt_dht_infohash",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=True), primary_key=True),
        sa.Column("info_hash", sa.String(length=40), nullable=False),
        sa.Column("seen_count", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("node_count", sa.Integer(), nullable=False, server_default="1"),
        sa.Column(
            "first_seen_at",
            sa.TIMESTAMP(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.Column(
            "last_seen_at",
            sa.TIMESTAMP(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.Column(
            "promoted_resource_id",
            sa.BigInteger(),
            sa.ForeignKey("bt_resource.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("promoted_at", sa.TIMESTAMP(timezone=True), nullable=True),
        sa.UniqueConstraint("info_hash", name="uk_bt_dht_infohash"),
    )
    op.create_index("idx_bt_dht_infohash_seen", "bt_dht_infohash", ["last_seen_at"])
    op.create_index("idx_bt_dht_infohash_count", "bt_dht_infohash", ["seen_count"])

    # ---- bt_dht_observation 采样留痕 ----
    op.create_table(
        "bt_dht_observation",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=True), primary_key=True),
        sa.Column(
            "info_hash",
            sa.String(length=40),
            sa.ForeignKey("bt_dht_infohash.info_hash", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "node_id",
            sa.BigInteger(),
            sa.ForeignKey("bt_dht_node.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("num_at_sample", sa.Integer(), nullable=True),
        sa.Column(
            "observed_at",
            sa.TIMESTAMP(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
    )
    op.create_index(
        "idx_bt_dht_obs_hash_time",
        "bt_dht_observation",
        ["info_hash", sa.text("observed_at DESC")],
    )
    op.create_index("idx_bt_dht_obs_time", "bt_dht_observation", ["observed_at"])

    # ---- bt_config 单行表扩展 DHT 观测配置 ----
    op.add_column(
        "bt_config",
        sa.Column("dht_enabled", sa.Boolean(), nullable=False, server_default=sa.false()),
    )
    op.add_column(
        "bt_config",
        sa.Column("dht_node_budget", sa.Integer(), nullable=False, server_default="500"),
    )
    op.add_column(
        "bt_config",
        sa.Column("dht_sample_batch", sa.Integer(), nullable=False, server_default="20"),
    )
    op.add_column(
        "bt_config",
        sa.Column("dht_request_delay_ms", sa.Integer(), nullable=False, server_default="200"),
    )
    op.add_column(
        "bt_config",
        sa.Column("dht_cycle_seconds", sa.Integer(), nullable=False, server_default="60"),
    )
    op.add_column(
        "bt_config",
        sa.Column(
            "dht_bootstrap_nodes", sa.Text(), nullable=False, server_default=BOOTSTRAP_DEFAULT
        ),
    )
    op.add_column(
        "bt_config", sa.Column("last_dht_run_at", sa.TIMESTAMP(timezone=True), nullable=True)
    )


def downgrade() -> None:
    op.drop_column("bt_config", "last_dht_run_at")
    op.drop_column("bt_config", "dht_bootstrap_nodes")
    op.drop_column("bt_config", "dht_cycle_seconds")
    op.drop_column("bt_config", "dht_request_delay_ms")
    op.drop_column("bt_config", "dht_sample_batch")
    op.drop_column("bt_config", "dht_node_budget")
    op.drop_column("bt_config", "dht_enabled")
    op.drop_table("bt_dht_observation")
    op.drop_table("bt_dht_infohash")
    op.drop_table("bt_dht_node")
