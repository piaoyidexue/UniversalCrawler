"""志愿填报同步集成测试：小范围 URL 拉取真实内容 -> 变换 -> 幂等 upsert。

- 仅拉取极少 URL 子集（page=1 / 单省 / 单校），不清空业务表（幂等 upsert，
  正式全量同步的 DELETE+INSERT 会覆盖测试写入）；
- 依赖 Docker PG（conftest 自动探测，不可达跳过）。
"""

import pytest
from crawler.core.config import settings
from crawler.gaokao import syncers
from crawler.gaokao.models import (
    GaokaoCollege,
    GaokaoCollegeSpecial,
    GaokaoScoreSection,
    GaokaoScoreSpecial,
    GaokaoSyncJob,
)
from crawler.gaokao.service import GaokaoSyncService
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection, create_async_engine
from sqlalchemy.pool import NullPool


async def _fetch_transform(
    conn: AsyncConnection, domain: str, extra_like: str
) -> tuple[list[dict], dict | None]:
    """拉取小范围 (url, content) 并按域变换，返回 (业务行, 学科实力)。

    统一走 DOMAIN_SPECS 的 transform（签名均为 (content, url)），
    院校专业域额外返回 educational_strength。
    """
    spec = syncers.DOMAIN_SPECS[domain]
    rows: list[dict] = []
    strength: dict | None = None
    async for batch in syncers.fetch_contents(conn, spec["patterns"], extra_like=extra_like):
        for url, content in batch:
            result = spec["transform"](content, url)
            if spec.get("returns_strength"):
                items, strength = result
                rows.extend(items)
            else:
                rows.extend(result)
    return rows, strength


@pytest.fixture
async def conn():
    """独立 NullPool 连接：避免绑定到测试事件循环。"""
    engine = create_async_engine(str(settings.pg_dsn), poolclass=NullPool)
    async with engine.connect() as conn:
        yield conn
    await engine.dispose()


class TestGaokaoSyncPipeline:
    async def test_college_pipeline(self, conn: AsyncConnection):
        rows, _ = await _fetch_transform(conn, "college", "%page=1%")
        assert len(rows) >= 20, "page=1 子集应拉取到整页院校"
        written = await syncers.upsert_rows(conn, GaokaoCollege, rows, ["school_id"])
        await conn.commit()
        assert written == len(rows)
        # 抽样验证：写入行可读且字段完整
        school_id = rows[0]["school_id"]
        stored = (
            await conn.execute(
                text("SELECT name, province_name FROM gaokao_college WHERE school_id = :s"),
                {"s": school_id},
            )
        ).fetchone()
        assert stored.name == rows[0]["name"]
        assert stored.province_name == rows[0]["province_name"]

    async def test_score_special_pipeline(self, conn: AsyncConnection):
        rows, _ = await _fetch_transform(conn, "score_special", "%page=1%")
        assert len(rows) >= 20
        written = await syncers.upsert_rows(conn, GaokaoScoreSpecial, rows, ["source_id"])
        await conn.commit()
        assert written == len(rows)
        source_id = rows[0]["source_id"]
        if source_id:  # 源记录缺失 id 时跳过抽样（正常数据均有 id）
            stored = (
                await conn.execute(
                    text("SELECT sg_info, year FROM gaokao_score_special WHERE source_id = :sid"),
                    {"sid": source_id},
                )
            ).fetchone()
            assert stored.year == rows[0]["year"]
            assert stored.sg_info == rows[0]["sg_info"]

    async def test_score_province_transform(self, conn: AsyncConnection):
        # score_province 无自然唯一键，仅验证拉取与变换（不落库）
        rows, _ = await _fetch_transform(conn, "score_province", "%page=1%")
        assert len(rows) >= 20
        sample = rows[0]
        assert sample["school_id"] is not None
        assert sample["name"]
        assert sample["local_province_name"]

    async def test_score_section_pipeline(self, conn: AsyncConnection):
        # 一分一段 URL 无 page 参数，按省份路径限定小范围（河北 province_id=13）
        rows, _ = await _fetch_transform(conn, "score_section", "%/13/%")
        assert len(rows) >= 100, "河北历年一分一段应产出大量分数段行"
        written = await syncers.upsert_rows(
            conn,
            GaokaoScoreSection,
            rows,
            ["province_id", "year", "type_id", "level_id", "batch_name", "score"],
        )
        await conn.commit()
        assert written == len(rows)
        # 抽样验证：四元组回填与位次字段
        first = rows[0]
        stored = (
            await conn.execute(
                text(
                    "SELECT num, total FROM gaokao_score_section WHERE province_id = :p "
                    "AND year = :y AND type_id = :t AND level_id = :l "
                    "AND batch_name IS NOT DISTINCT FROM :b AND score = :s"
                ),
                {
                    "p": first["province_id"],
                    "y": first["year"],
                    "t": first["type_id"],
                    "l": first["level_id"],
                    "b": first["batch_name"],
                    "s": first["score"],
                },
            )
        ).fetchone()
        assert stored is not None
        assert stored.num == first["num"]

    async def test_college_special_pipeline(self, conn: AsyncConnection):
        # 限定单校（school 30），pc_special 展开 + 学科实力回填样例
        rows, strength = await _fetch_transform(conn, "college_special", "%/school/30/%")
        assert len(rows) >= 1, "单校专业目录应展开出专业条目"
        assert strength is not None, "应携带 educational_strength"
        written = await syncers.upsert_rows(
            conn, GaokaoCollegeSpecial, rows, ["school_id", "special_id", "year"]
        )
        await conn.commit()
        assert written == len(rows)
        stored = (
            await conn.execute(
                text(
                    "SELECT special_name FROM gaokao_college_special "
                    "WHERE school_id = 30 AND special_id = :sp"
                ),
                {"sp": rows[0]["special_id"]},
            )
        ).fetchone()
        assert stored.special_name == rows[0]["special_name"]


class TestGaokaoServiceRegression:
    """部署阶段暴露的 service 层缺陷回归：回填批量 UPDATE 与 run_sync 编排。"""

    async def test_backfill_strength_update(self, nullpool_factory):
        """批量 UPDATE 带 WHERE + executemany 经 AsyncSession 必须可执行。

        生产路径中 rebuild_domain 在 AsyncSession 内执行回填，ORM update 会触发
        session 同步机制报错；回归验证 Core 表级 update 在 session 下正常。
        """
        async with nullpool_factory() as session:
            await syncers.upsert_rows(
                session,
                GaokaoCollege,
                [{"school_id": 999999, "name": "回填测试校", "province_name": "测试省"}],
                ["school_id"],
            )
            await session.commit()
            await syncers._backfill_strength(
                session,
                {
                    999999: {
                        "num_doctor": "12",
                        "num_master": "34",
                        "a_subject": "5",
                        "dualclass": "1",
                        "nation_feature": "2",
                    }
                },
            )
            await session.commit()
            stored = (
                await session.execute(
                    text(
                        "SELECT num_doctor, num_master, a_subject, dualclass, nation_feature "
                        "FROM gaokao_college WHERE school_id = 999999"
                    )
                )
            ).fetchone()
            assert stored.num_doctor == "12"
            assert stored.num_master == "34"
            assert stored.a_subject == "5"
            assert stored.dualclass == 1
            assert stored.nation_feature == 2
            # 清理测试行
            await session.execute(text("DELETE FROM gaokao_college WHERE school_id = 999999"))
            await session.commit()

    async def test_service_run_sync_end_to_end(self, nullpool_factory):
        """service.run_sync 小范围端到端：建作业、六域重建、stats、config 时间戳。

        注意：run_sync 为全量重建语义（DELETE + INSERT 子集），本测试会清空
        业务表并仅重建 page=1 子集；测试后需全量同步恢复。放本文件最后执行。
        服务注入 NullPool 工厂，避免全局引擎连接池绑定其他事件循环。
        """
        svc = GaokaoSyncService(session_factory=nullpool_factory)
        job_id = await svc.run_sync("manual", url_subset="%page=1%")
        async with nullpool_factory() as session:
            job = await session.get(GaokaoSyncJob, job_id)
            assert job.status == "success", f"sync failed: {job.error_message}"
            stats = job.stats or {}
            assert set(stats) == set(syncers.DOMAIN_ORDER) | {"total_seconds"}
            config = (
                await session.execute(
                    text("SELECT last_run_at FROM gaokao_sync_config WHERE id = 1")
                )
            ).fetchone()
            assert config.last_run_at is not None
        overview = await svc.overview()
        assert overview["counts"]["college"] >= 20, "page=1 子集应重建出整页院校"
