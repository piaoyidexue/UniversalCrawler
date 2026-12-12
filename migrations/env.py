"""Alembic 迁移环境：使用 SQLAlchemy 异步引擎（asyncpg）。"""

import asyncio
from logging.config import fileConfig

# 注册业务模型到同一 metadata，autogenerate 才能识别（gaokao_* / ab_* 表）
import crawler.audiobook.models
import crawler.gaokao.models
import crawler.resfinder.models  # noqa: F401
from alembic import context
from crawler.core.config import settings
from crawler.models.tables import Base
from sqlalchemy import pool
from sqlalchemy.engine import Connection
from sqlalchemy.ext.asyncio import async_engine_from_config

# Alembic Config 对象，提供 .ini 中的配置值
config = context.config

# 从 pydantic-settings 注入数据库 DSN（覆盖 alembic.ini 占位）
config.set_main_option("sqlalchemy.url", str(settings.pg_dsn))

if config.config_file_name is not None:
    fileConfig(config.config_file_name)

# 所有 ORM 模型的元数据（autogenerate 支持）
target_metadata = Base.metadata


def run_migrations_offline() -> None:
    """离线模式：仅生成 SQL 而不建立数据库连接。"""
    url = config.get_main_option("sqlalchemy.url")
    context.configure(
        url=url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
    )

    with context.begin_transaction():
        context.run_migrations()


def do_run_migrations(connection: Connection) -> None:
    context.configure(connection=connection, target_metadata=target_metadata)

    with context.begin_transaction():
        context.run_migrations()


async def run_async_migrations() -> None:
    """异步模式：在当前事件循环中执行迁移。"""
    connectable = async_engine_from_config(
        config.get_section(config.config_ini_section, {}),
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )

    async with connectable.connect() as connection:
        await connection.run_sync(do_run_migrations)

    await connectable.dispose()


def run_migrations_online() -> None:
    asyncio.run(run_async_migrations())


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
