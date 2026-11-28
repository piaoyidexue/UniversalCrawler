"""SQLAlchemy 异步引擎与会话工厂（asyncpg 驱动，禁止同步阻塞）。"""

from collections.abc import AsyncIterator

from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from crawler.core.config import settings

# 异步引擎（全局单例），echo=False 避免日志噪音
engine: AsyncEngine = create_async_engine(
    str(settings.pg_dsn),
    echo=False,
    pool_pre_ping=True,
    pool_size=10,
    max_overflow=20,
)

# 会话工厂
session_factory: async_sessionmaker[AsyncSession] = async_sessionmaker(
    engine,
    expire_on_commit=False,
    autoflush=False,
)


async def get_session() -> AsyncIterator[AsyncSession]:
    """依赖注入式会话上下文管理器。"""
    async with session_factory() as session:
        yield session
