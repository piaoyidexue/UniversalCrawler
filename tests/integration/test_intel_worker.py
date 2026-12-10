"""M3/M4 集成测试：IntelWorker extract 全链路 + match 评分交付链路。

连接 Docker 中的真实 PostgreSQL 运行（无需 MinIO：直接构造已解析内容）。
测试企业/活动名统一 it_ 前缀，模块级夹具自动清理。
"""

import datetime as dt
import json
from decimal import Decimal

import pytest
from crawler.intel.models import CompanySignal, EnterpriseCompany
from crawler.storage.repositories import TaskRepository
from crawler.utils.hash_utils import sha256_text
from crawler.workers.intel_worker import IntelWorker
from sqlalchemy import text

TEST_CREDIT_CODE = "91110000MA0TEC001X"
TEST_CREDIT_CODE_2 = "91110000MA0TEC002X"
COMPANY_NAME = "it_银隆机械制造有限公司"

SHOW_RECORD = {
    "entname": COMPANY_NAME,
    "uniscid": TEST_CREDIT_CODE,
    "dom": "辽宁省铁岭市银州区工人街1号",
    "opscope": "金属材料锻造，热加工处理，机械加工",
    "regcap": 300,
    "estdate": "2019-04-18",
    "regstatecn": "存续（在营、开业、在册）",
    "enttypecn": "有限责任公司（自然人独资）",
}


@pytest.fixture(autouse=True)
async def _intel_cleanup(nullpool_factory):
    """清理 it_ 前缀测试数据（先于 conftest 的任务级联清理执行）。"""
    yield
    async with nullpool_factory() as session:
        await session.execute(
            text(
                """
                DELETE FROM intel_process_task WHERE page_id IN (
                    SELECT p.id FROM crawl_page p JOIN crawl_task t ON p.task_id = t.id
                    WHERE t.task_name LIKE 'it_%'
                )
                """
            )
        )
        await session.execute(
            text(
                """
                DELETE FROM company_source_record WHERE crawl_page_id IN (
                    SELECT p.id FROM crawl_page p JOIN crawl_task t ON p.task_id = t.id
                    WHERE t.task_name LIKE 'it_%'
                )
                """
            )
        )
        await session.execute(text("DELETE FROM enterprise_company WHERE company_name LIKE 'it_%'"))
        await session.execute(
            text(
                """
                DELETE FROM intel_process_task WHERE campaign_id IN (
                    SELECT id FROM lead_campaign WHERE campaign_name LIKE 'it_%'
                )
                """
            )
        )
        await session.execute(text("DELETE FROM lead_campaign WHERE campaign_name LIKE 'it_%'"))
        await session.commit()


async def _seed_content_page(
    pg_session,
    *,
    task_name: str,
    url: str,
    page_type: str,
    content: str,
    metadata: dict,
    title: str | None = None,
    description: str | None = None,
    publish_time: dt.datetime | None = None,
) -> tuple[int, int]:
    """构造 crawl_task + crawl_page + crawl_page_content + extract 任务。"""
    task_id = await TaskRepository.create_task(
        pg_session,
        task_name=task_name,
        seed_urls=[url],
        allowed_domains=["intel.test"],
    )
    url_id = (
        await pg_session.execute(
            text("SELECT id FROM crawl_url WHERE task_id = :tid AND url_hash = :h"),
            {"tid": task_id, "h": sha256_text(url)},
        )
    ).scalar()
    page_id = (
        await pg_session.execute(
            text(
                """
                INSERT INTO crawl_page (
                    task_id, url_id, final_url, status_code, content_type,
                    encoding, content_length, content_hash, compression,
                    raw_storage_key, is_truncated, response_headers, fetch_method
                ) VALUES (
                    :task_id, :url_id, :url, 200, 'application/json',
                    'utf-8', :len, :hash, 'gzip', 'it/dummy', false, '{}', 'scrapy_http'
                ) RETURNING id
                """
            ),
            {
                "task_id": task_id,
                "url_id": url_id,
                "url": url,
                "len": len(content),
                "hash": sha256_text(content),
            },
        )
    ).scalar()
    await pg_session.execute(
        text(
            """
            INSERT INTO crawl_page_content (
                page_id, page_type, confidence, title, description,
                content, metadata, parser_version, publish_time
            ) VALUES (
                :pid, :pt, 1.0, :title, :descr, :content, CAST(:meta AS jsonb),
                'it-test-v1', :pub
            )
            """
        ),
        {
            "pid": page_id,
            "pt": page_type,
            "title": title,
            "descr": description,
            "content": content,
            "meta": json.dumps(metadata, ensure_ascii=False),
            "pub": publish_time,
        },
    )
    await pg_session.execute(
        text(
            "INSERT INTO intel_process_task (job_type, page_id, status) "
            "VALUES ('extract', :pid, 'pending')"
        ),
        {"pid": page_id},
    )
    await pg_session.commit()
    return task_id, page_id


async def _seed_show(pg_session, task_name: str, record: dict) -> int:
    _, page_id = await _seed_content_page(
        pg_session,
        task_name=task_name,
        url=f"https://data.ggzy.gov.cn/yjcx/index/show?uniscid={record['uniscid']}",
        page_type="ggzy_json",
        content=json.dumps(record, ensure_ascii=False),
        metadata={"endpoint": "show"},
        title=record["entname"],
    )
    return page_id


async def test_extract_show_full_chain(pg_session, nullpool_factory):
    """show 页 -> 企业实体 + 画像（行业/地区/资本换算/质量分）+ 来源记录 + completed。"""
    page_id = await _seed_show(pg_session, "it_intel_show", SHOW_RECORD)
    worker = IntelWorker(session_factory=nullpool_factory, page_ids=[page_id])
    assert await worker.process_batch() == 1

    company = (
        await pg_session.execute(
            text("SELECT * FROM enterprise_company WHERE credit_code = :c"),
            {"c": TEST_CREDIT_CODE},
        )
    ).fetchone()
    assert company is not None
    assert company.company_name == COMPANY_NAME
    assert company.industry_code == "C34"
    assert company.province == "辽宁省"
    assert company.city == "铁岭市"
    assert company.district == "银州区"
    assert float(company.registered_capital) == 3_000_000
    assert company.business_status == "存续"
    assert float(company.data_quality_score) > 0

    record = (
        await pg_session.execute(
            text(
                "SELECT * FROM company_source_record "
                "WHERE source_code = 'ggzy_data' AND external_id = :c"
            ),
            {"c": TEST_CREDIT_CODE},
        )
    ).fetchone()
    assert record is not None
    assert record.company_id == company.id
    assert record.crawl_page_id == page_id

    task = (
        await pg_session.execute(
            text("SELECT status FROM intel_process_task WHERE page_id = :p"),
            {"p": page_id},
        )
    ).fetchone()
    assert task.status == "completed"


async def test_extract_idempotent_rerun(pg_session, nullpool_factory):
    """重复消费同一页面：企业/来源记录不重复（UNIQUE 约束幂等）。"""
    page_id = await _seed_show(pg_session, "it_intel_idem", SHOW_RECORD)
    worker = IntelWorker(session_factory=nullpool_factory, page_ids=[page_id])
    await worker.process_batch()
    # 模拟重处理：任务重置 pending 再消费
    await pg_session.execute(
        text("UPDATE intel_process_task SET status = 'pending' WHERE page_id = :p"),
        {"p": page_id},
    )
    await pg_session.commit()
    await worker.process_batch()

    count = (
        await pg_session.execute(
            text("SELECT count(*) FROM enterprise_company WHERE credit_code = :c"),
            {"c": TEST_CREDIT_CODE},
        )
    ).scalar()
    assert count == 1
    records = (
        await pg_session.execute(
            text(
                "SELECT count(*) FROM company_source_record "
                "WHERE source_code = 'ggzy_data' AND external_id = :c"
            ),
            {"c": TEST_CREDIT_CODE},
        )
    ).scalar()
    assert records == 1


async def test_bid_event_signals_and_parties(pg_session, nullpool_factory):
    """bid_list：归属企业 BIDDING 信号 + 采购人/供应商实体解析。"""
    show_page = await _seed_show(pg_session, "it_intel_bid_show", SHOW_RECORD)
    bid_record = {
        "id": "it-bid-1",
        "projectName": "某设备采购项目",
        "title": "某设备采购项目成交公示",
        "areaCode": "铁岭市",
        "bidPrice": "342.00",
        "addTime": "2026-12-01",
        "tenderOrgName": "it_测试采购局",
        "bidOrgName": COMPANY_NAME,
    }
    _, bid_page = await _seed_content_page(
        pg_session,
        task_name="it_intel_bid_list",
        url=f"https://data.ggzy.gov.cn/yjcx/index/bid_list?uniscid={TEST_CREDIT_CODE}",
        page_type="ggzy_json",
        content=json.dumps([bid_record], ensure_ascii=False),
        metadata={"endpoint": "bid_list", "uniscid": TEST_CREDIT_CODE},
    )
    worker = IntelWorker(session_factory=nullpool_factory, page_ids=[show_page, bid_page])
    # 两页任务一批消费
    assert await worker.process_batch() == 2

    company = (
        await pg_session.execute(
            text("SELECT id FROM enterprise_company WHERE credit_code = :c"),
            {"c": TEST_CREDIT_CODE},
        )
    ).scalar()
    signal = (
        await pg_session.execute(
            text("SELECT * FROM company_signal WHERE company_id = :c AND signal_type = 'BIDDING'"),
            {"c": company},
        )
    ).fetchone()
    assert signal is not None
    assert signal.signal_tier == "indirect"
    assert signal.evidence["source_record_id"] is not None
    # 采购人机构自动建档
    purchaser = (
        await pg_session.execute(
            text("SELECT id FROM enterprise_company WHERE company_name = 'it_测试采购局'")
        )
    ).scalar()
    assert purchaser is not None


async def test_ccgp_procurement_direct_signal(pg_session, nullpool_factory):
    """ccgp 招标公告：采购人 PROCUREMENT direct 信号（含预算/截止证据）。"""
    metadata = {
        "notice_type": "招标",
        "purchaser": "it_测试人民医院",
        "supplier": None,
        "project_name": "医疗设备采购项目",
        "region": "山东省",
        "budget_amount": "150.5",
        "budget_unit": "万元",
        "deadline": "2026年12月20日",
    }
    _, page_id = await _seed_content_page(
        pg_session,
        task_name="it_intel_ccgp",
        url="http://www.ccgp.gov.cn/cggg/dfgg/gkzb/202612/t_it_1.htm",
        page_type="ccgp_notice",
        content="采购人：it_测试人民医院 预算金额：150.5万元",
        metadata=metadata,
        title="it_测试人民医院医疗设备采购公开招标公告",
        publish_time=dt.datetime(2026, 12, 1, tzinfo=dt.UTC),
    )
    worker = IntelWorker(session_factory=nullpool_factory, page_ids=[page_id])
    await worker.process_batch()

    signal = (
        await pg_session.execute(
            text(
                """
                SELECT s.* FROM company_signal s
                JOIN enterprise_company c ON s.company_id = c.id
                WHERE c.company_name = 'it_测试人民医院' AND s.signal_type = 'PROCUREMENT'
                """
            )
        )
    ).fetchone()
    assert signal is not None
    assert signal.signal_tier == "direct"
    assert signal.evidence["budget_amount_yuan"] == "1505000.0"
    assert signal.evidence["deadline"] == "2026年12月20日"


async def test_same_name_different_code_not_merged(pg_session, nullpool_factory):
    """同名不同信用代码：不自动合并，互写 merge_candidates 候选标记。"""
    record_a = dict(SHOW_RECORD)
    record_b = dict(SHOW_RECORD, uniscid=TEST_CREDIT_CODE_2, dom="山东省青岛市市南区某路2号")
    page_a = await _seed_show(pg_session, "it_intel_dup_a", record_a)
    page_b = await _seed_show(pg_session, "it_intel_dup_b", record_b)
    worker = IntelWorker(session_factory=nullpool_factory, page_ids=[page_a, page_b])
    await worker.process_batch()

    companies = (
        await pg_session.execute(
            text("SELECT * FROM enterprise_company WHERE company_name = :n ORDER BY credit_code"),
            {"n": COMPANY_NAME},
        )
    ).fetchall()
    assert len(companies) == 2
    for company in companies:
        assert len(company.merge_candidates) == 1
        assert company.merge_candidates[0]["reason"] == "credit_code_conflict"


async def test_missing_content_retries_then_failed(pg_session, nullpool_factory):
    """无解析内容：重试至上限后转 failed，记录 last_error。"""
    task_id = await TaskRepository.create_task(
        pg_session,
        task_name="it_intel_missing",
        seed_urls=["https://intel.test/missing"],
        allowed_domains=["intel.test"],
    )
    url_id = (
        await pg_session.execute(
            text("SELECT id FROM crawl_url WHERE task_id = :tid"), {"tid": task_id}
        )
    ).scalar()
    page_id = (
        await pg_session.execute(
            text(
                """
                INSERT INTO crawl_page (
                    task_id, url_id, final_url, status_code, content_type,
                    encoding, content_length, content_hash, compression,
                    raw_storage_key, is_truncated, response_headers, fetch_method
                ) VALUES (
                    :tid, :uid, 'https://intel.test/missing', 200, 'text/html',
                    'utf-8', 1, 'it', 'gzip', 'it/dummy', false, '{}', 'scrapy_http'
                ) RETURNING id
                """
            ),
            {"tid": task_id, "uid": url_id},
        )
    ).scalar()
    await pg_session.execute(
        text(
            "INSERT INTO intel_process_task (job_type, page_id, status) "
            "VALUES ('extract', :pid, 'pending')"
        ),
        {"pid": page_id},
    )
    await pg_session.commit()

    worker = IntelWorker(session_factory=nullpool_factory, page_ids=[page_id])
    for _ in range(4):
        await worker.process_batch()
    task = (
        await pg_session.execute(
            text(
                "SELECT status, retry_count, last_error FROM intel_process_task WHERE page_id = :p"
            ),
            {"p": page_id},
        )
    ).fetchone()
    assert task.status == "failed"
    assert task.retry_count == 4
    assert "missing parsed content" in task.last_error


async def test_company_site_products_and_recruitment(pg_session, nullpool_factory):
    """官网富集：域名关联企业 + 产品库 upsert + 招聘聚集信号。"""
    async with nullpool_factory() as session:
        session.add(
            EnterpriseCompany(
                company_name="it_官网机械制造有限公司",
                normalized_name="it_官网机械制造有限公司",
                official_website="https://www.it-intel-site.test",
                merge_candidates=[],
            )
        )
        await session.commit()

    _, product_page = await _seed_content_page(
        pg_session,
        task_name="it_intel_site_product",
        url="https://www.it-intel-site.test/product/",
        page_type="company_site",
        content=json.dumps({"text": "数控车床与加工中心产品列表", "page_category": "product"}),
        metadata={"page_category": "product", "products": ["数控车床", "加工中心"]},
        title="产品中心 - it_官网机械制造有限公司",
    )
    _, jobs_page = await _seed_content_page(
        pg_session,
        task_name="it_intel_site_jobs",
        url="https://www.it-intel-site.test/jobs/",
        page_type="company_site",
        content=json.dumps({"text": "诚聘英才", "page_category": "jobs"}),
        metadata={
            "page_category": "jobs",
            "job_titles": [f"工程师岗位{i}" for i in range(6)],
        },
        title="招聘 - it_官网机械制造有限公司",
    )
    worker = IntelWorker(session_factory=nullpool_factory, page_ids=[product_page, jobs_page])
    await worker.process_batch()

    company_id = (
        await pg_session.execute(
            text("SELECT id FROM enterprise_company WHERE company_name = 'it_官网机械制造有限公司'")
        )
    ).scalar()
    products = (
        (
            await pg_session.execute(
                text("SELECT product_name FROM company_product WHERE company_id = :c ORDER BY id"),
                {"c": company_id},
            )
        )
        .scalars()
        .all()
    )
    assert products == ["数控车床", "加工中心"]
    signal = (
        await pg_session.execute(
            text(
                "SELECT * FROM company_signal "
                "WHERE company_id = :c AND signal_type = 'RECRUITMENT_GROWTH'"
            ),
            {"c": company_id},
        )
    ).fetchone()
    assert signal is not None
    assert signal.evidence["job_count"] == 6


# ---- M4 match 链路 ----

MATCH_TENANT_ID = 999901


async def _seed_match_campaign(pg_session, name: str = "it_匹配活动") -> int:
    """构造获客活动（目标 C34 + 辽宁省，产品描述命中行业关键词）。"""
    campaign_id = (
        await pg_session.execute(
            text(
                """
                INSERT INTO lead_campaign (
                    tenant_id, campaign_name, product_description,
                    target_industries, target_regions
                ) VALUES (
                    :tid, :name, '销售机械制造与数控设备',
                    CAST('[\"C34\"]' AS jsonb), CAST('[\"辽宁省\"]' AS jsonb)
                ) RETURNING id
                """
            ),
            {"tid": MATCH_TENANT_ID, "name": name},
        )
    ).scalar_one()
    await pg_session.commit()
    return campaign_id


async def _seed_match_companies(pg_session) -> tuple[int, int]:
    """好企业（存续 + C34 + 辽宁 + PROCUREMENT direct）与注销企业各一。"""
    async with pg_session.begin():
        good = EnterpriseCompany(
            company_name="it_匹配机械制造有限公司",
            normalized_name="it_匹配机械制造有限公司",
            industry_code="C34",
            industry_name="通用设备制造业",
            province="辽宁省",
            city="铁岭市",
            business_status="存续",
            business_scope="机械制造、数控设备加工",
            registered_capital=Decimal("5000000"),
            merge_candidates=[],
        )
        bad = EnterpriseCompany(
            company_name="it_注销机械有限公司",
            normalized_name="it_注销机械有限公司",
            industry_code="C34",
            province="辽宁省",
            business_status="注销",
            merge_candidates=[],
        )
        pg_session.add_all([good, bad])
        await pg_session.flush()
        now = dt.datetime.now(dt.UTC)
        pg_session.add_all(
            [
                CompanySignal(
                    company_id=good.id,
                    signal_type="PROCUREMENT",
                    signal_tier="direct",
                    signal_title="it_采购公告：数控设备",
                    signal_summary="采购数控设备一批",
                    signal_strength=Decimal(95),
                    confidence=Decimal(90),
                    occurred_at=now,
                    evidence={
                        "source_url": "https://intel.test/notice/1",
                        "snippet": "采购数控设备",
                    },
                    dedup_key="it-match-sig-good",
                ),
                CompanySignal(
                    company_id=bad.id,
                    signal_type="BIDDING",
                    signal_tier="indirect",
                    signal_title="it_历史中标",
                    signal_strength=Decimal(70),
                    confidence=Decimal(80),
                    occurred_at=now,
                    evidence={},
                    dedup_key="it-match-sig-bad",
                ),
            ]
        )
        return good.id, bad.id


async def _enqueue_match_task(pg_session, campaign_id: int) -> int:
    task_id = (
        await pg_session.execute(
            text(
                "INSERT INTO intel_process_task (job_type, campaign_id, tenant_id, status) "
                "VALUES ('match', :cid, :tid, 'pending') RETURNING id"
            ),
            {"cid": campaign_id, "tid": MATCH_TENANT_ID},
        )
    ).scalar_one()
    await pg_session.commit()
    return task_id


async def test_match_full_chain(pg_session, nullpool_factory):
    """match 任务：负向过滤 + 评分 + 线索/证据落库 + campaign 回写。"""
    campaign_id = await _seed_match_campaign(pg_session)
    good_id, bad_id = await _seed_match_companies(pg_session)
    await _enqueue_match_task(pg_session, campaign_id)

    worker = IntelWorker(
        session_factory=nullpool_factory,
        page_ids=[],
        campaign_ids=[campaign_id],
        company_ids=[good_id, bad_id],
    )
    assert await worker.process_batch() == 1

    campaign = (
        await pg_session.execute(
            text("SELECT * FROM lead_campaign WHERE id = :c"), {"c": campaign_id}
        )
    ).fetchone()
    assert campaign.match_status == "completed"
    assert campaign.last_matched_at is not None

    leads = (
        await pg_session.execute(
            text("SELECT * FROM sales_lead WHERE campaign_id = :c"), {"c": campaign_id}
        )
    ).fetchall()
    assert len(leads) == 1  # 注销企业被负向过滤
    lead = leads[0]
    assert lead.company_id == good_id
    assert lead.tenant_id == MATCH_TENANT_ID
    # F=80 I=95 R=100 Q=90 -> (35*80+35*95+15*100+15*90)//100 = 89
    assert float(lead.total_score) == 89
    assert lead.lead_level == "A"
    assert lead.lead_status == "NEW"
    assert lead.ai_analysis["facts"]["company_name"] == "it_匹配机械制造有限公司"
    assert lead.ai_analysis["inference"]["suggestions"]
    assert lead.ai_analysis["evidence_chain"]

    evidence = (
        await pg_session.execute(
            text("SELECT * FROM lead_evidence WHERE lead_id = :l"), {"l": lead.id}
        )
    ).fetchall()
    assert len(evidence) == 1
    assert evidence[0].evidence_type == "PROCUREMENT"
    assert evidence[0].source_url == "https://intel.test/notice/1"

    task = (
        await pg_session.execute(
            text(
                "SELECT status FROM intel_process_task "
                "WHERE job_type = 'match' AND campaign_id = :c"
            ),
            {"c": campaign_id},
        )
    ).scalar()
    assert task == "completed"


async def test_match_idempotent_preserves_status(pg_session, nullpool_factory):
    """重跑 match：线索不重复、证据不累积，人工流转状态保留。"""
    campaign_id = await _seed_match_campaign(pg_session, "it_匹配幂等")
    good_id, bad_id = await _seed_match_companies(pg_session)
    await _enqueue_match_task(pg_session, campaign_id)
    worker = IntelWorker(
        session_factory=nullpool_factory,
        page_ids=[],
        campaign_ids=[campaign_id],
        company_ids=[good_id, bad_id],
    )
    await worker.process_batch()

    await pg_session.execute(
        text("UPDATE sales_lead SET lead_status = 'CONTACTED' WHERE campaign_id = :c"),
        {"c": campaign_id},
    )
    await pg_session.execute(
        text(
            "UPDATE intel_process_task SET status = 'pending' "
            "WHERE job_type = 'match' AND campaign_id = :c"
        ),
        {"c": campaign_id},
    )
    await pg_session.commit()
    await worker.process_batch()

    lead = (
        await pg_session.execute(
            text("SELECT * FROM sales_lead WHERE campaign_id = :c"), {"c": campaign_id}
        )
    ).fetchone()
    assert lead.lead_status == "CONTACTED"
    evidence_count = (
        await pg_session.execute(
            text("SELECT count(*) FROM lead_evidence WHERE lead_id = :l"), {"l": lead.id}
        )
    ).scalar()
    assert evidence_count == 1
    lead_count = (
        await pg_session.execute(
            text("SELECT count(*) FROM sales_lead WHERE campaign_id = :c"), {"c": campaign_id}
        )
    ).scalar()
    assert lead_count == 1


async def test_match_missing_campaign_fails(pg_session, nullpool_factory):
    """活动不存在：重试至上限转 failed（不产生线索）。"""
    missing_id = 999999999
    await pg_session.execute(
        text(
            "INSERT INTO intel_process_task (job_type, campaign_id, tenant_id, status) "
            "VALUES ('match', :cid, :tid, 'pending')"
        ),
        {"cid": missing_id, "tid": MATCH_TENANT_ID},
    )
    await pg_session.commit()
    worker = IntelWorker(session_factory=nullpool_factory, page_ids=[], campaign_ids=[missing_id])
    for _ in range(4):
        await worker.process_batch()
    task = (
        await pg_session.execute(
            text(
                "SELECT status, last_error FROM intel_process_task "
                "WHERE job_type = 'match' AND campaign_id = :c"
            ),
            {"c": missing_id},
        )
    ).fetchone()
    assert task.status == "failed"
    assert "campaign not found" in task.last_error
    await pg_session.execute(
        text("DELETE FROM intel_process_task WHERE campaign_id = :c"), {"c": missing_id}
    )
    await pg_session.commit()
