"""常驻情报处理 Worker（FOR UPDATE SKIP LOCKED 消费 intel_process_task）。

extract 任务链路（M3）：
    crawl_page_content（最新解析快照）-> extraction 规则抽取（LLM 可插拔增强）
    -> entity 实体关联（credit_code 优先，候选不自动合并）
    -> profile 画像富集（行业/地区/状态/质量分）
    -> signals 信号识别 -> company_signal / company_product / company_source_record
    幂等落库（dedup_key / UNIQUE 约束），异常重试至多 N 次后转 failed。

match 任务链路（M4）：
    lead_campaign 画像 -> 候选企业过滤（负向状态/行业/地区/规模/截止）
    -> matching 评分（整数阈值 A~D）-> report 事实/推断分区报告
    -> sales_lead / lead_evidence 幂等 upsert -> 回写 campaign.match_status。

运行：`uv run python -m crawler.workers.intel_worker`
"""

import asyncio
import contextlib
import datetime as dt
import logging
import signal
from decimal import Decimal
from urllib.parse import urlsplit

from sqlalchemy import or_, select, text
from sqlalchemy.dialects.postgresql import insert as pg_insert

from crawler.core.config import settings
from crawler.intel import extraction, matching, profile, signals
from crawler.intel import report as report_mod
from crawler.intel.entity import (
    looks_like_org,
    normalize_name,
    resolve_company,
    upsert_source_record,
)
from crawler.intel.extraction import CompanyFacts, ExtractedPage
from crawler.intel.llm import build_llm_client
from crawler.intel.models import (
    CompanyProduct,
    CompanySignal,
    EnterpriseCompany,
    LeadCampaign,
    LeadEvidence,
    SalesLead,
)
from crawler.storage.postgres import session_factory as default_session_factory

logger = logging.getLogger(__name__)

MAX_ERROR_LEN = 1000

# match 任务单次扫描候选企业上限（防大活动拖垮 worker，超出部分下轮再匹配）
MAX_CANDIDATES = 5000
# 单企业参与评分的最新信号条数上限
MAX_SIGNALS_PER_COMPANY = 50
# 单活动线索产出上限（scoring_config.max_leads 可覆盖）
DEFAULT_MAX_LEADS = 200


class IntelWorker:
    """常驻情报 Worker，支持多实例安全并发（SKIP LOCKED）。"""

    def __init__(
        self,
        batch_size: int | None = None,
        session_factory=None,
        llm=None,
        page_ids: list[int] | None = None,
        campaign_ids: list[int] | None = None,
        company_ids: list[int] | None = None,
    ) -> None:
        self.batch_size = batch_size or settings.intel_worker_batch_size
        self.max_retries = settings.intel_worker_max_retries
        self.session_factory = session_factory or default_session_factory
        self.llm = llm if llm is not None else build_llm_client()
        # 定向重处理/测试隔离：仅消费指定页面/活动的任务（None 表示全量）
        self.page_ids = page_ids
        self.campaign_ids = campaign_ids
        # match 候选企业白名单（None 表示全库扫描；测试/定向重匹配用）
        self.company_ids = company_ids

    # ---- 任务领取（原子、防重复；extract + match 两类）----

    async def _claim_batch(self, session) -> list:
        where = "status IN ('pending', 'retry') AND job_type IN ('extract', 'match')"
        params: dict = {"limit": self.batch_size}
        if self.page_ids is not None:
            where += " AND (job_type <> 'extract' OR page_id = ANY(:page_ids))"
            params["page_ids"] = self.page_ids
            if self.campaign_ids is None:
                # 仅指定页面时默认不碰 match 任务（测试隔离语义不变）
                where += " AND job_type = 'extract'"
        if self.campaign_ids is not None:
            where += " AND (job_type <> 'match' OR campaign_id = ANY(:campaign_ids))"
            params["campaign_ids"] = self.campaign_ids
        rows = (
            await session.execute(
                text(
                    f"""
                    WITH picked AS (
                        SELECT id
                        FROM intel_process_task
                        WHERE {where}
                        ORDER BY id
                        LIMIT :limit
                        FOR UPDATE SKIP LOCKED
                    )
                    UPDATE intel_process_task t
                    SET status = 'running', started_at = NOW()
                    FROM picked
                    WHERE t.id = picked.id
                    RETURNING t.id, t.job_type, t.page_id, t.campaign_id, t.tenant_id
                    """
                ),
                params,
            )
        ).fetchall()
        await session.commit()
        return rows

    # ---- 落库工具（幂等）----

    async def _upsert_signal(self, session, company_id: int, draft: signals.SignalDraft) -> None:
        stmt = (
            pg_insert(CompanySignal)
            .values(
                company_id=company_id,
                signal_type=draft.signal_type,
                signal_tier=draft.signal_tier,
                signal_title=draft.signal_title,
                signal_summary=draft.signal_summary,
                signal_strength=draft.strength,
                occurred_at=draft.occurred_at,
                source_record_id=draft.evidence.get("source_record_id"),
                confidence=draft.confidence,
                evidence=draft.evidence,
                dedup_key=draft.dedup_key[:255],
            )
            .on_conflict_do_nothing(constraint="uk_signal_company_dedup")
        )
        await session.execute(stmt)

    async def _upsert_product(
        self, session, company_id: int, name: str, category: str, record_id: int | None
    ) -> None:
        now = dt.datetime.now(dt.UTC)
        stmt = (
            pg_insert(CompanyProduct)
            .values(
                company_id=company_id,
                product_name=name[:255],
                product_category=category,
                source_record_id=record_id,
                confidence=Decimal(70),
            )
            .on_conflict_do_update(
                constraint="uk_product_company_name",
                set_={
                    "product_category": category,
                    "source_record_id": record_id,
                    "updated_at": now,
                },
            )
        )
        await session.execute(stmt)

    async def _resolve_org_by_name(
        self, session, name: str | None, region_text: str | None
    ) -> EnterpriseCompany | None:
        """公告主体按名解析：已有企业直接复用；机构名才新建（防占位文本污染）。"""
        if not name:
            return None
        normalized = normalize_name(name)
        existing = (
            await session.execute(
                select(EnterpriseCompany)
                .where(EnterpriseCompany.normalized_name == normalized)
                .limit(1)
            )
        ).scalar_one_or_none()
        if existing is not None:
            profile.enrich_company(existing)
            return existing
        if not looks_like_org(name):
            return None
        company = await resolve_company(
            session,
            CompanyFacts(company_name=name, region_text=region_text, raw={"name": name}),
        )
        profile.enrich_company(company)
        return company

    # ---- 抽取结果落库 ----

    async def _persist_companies(
        self, session, extracted: ExtractedPage, page_id: int, url: str
    ) -> dict[str, EnterpriseCompany]:
        """企业主体：实体关联 + 画像 + 来源记录 + 负向信号。返回名称索引。"""
        by_name: dict[str, EnterpriseCompany] = {}
        for facts in extracted.companies:
            company = await resolve_company(session, facts)
            profile.enrich_company(company)
            record_id = await upsert_source_record(
                session,
                company_id=company.id,
                source_code=extracted.source_code,
                external_id=facts.external_id,
                source_url=url,
                content_type=extracted.content_type,
                raw_content=facts.raw or facts.model_dump(mode="json"),
                crawl_page_id=page_id,
            )
            risk = signals.risk_signal(
                company.business_status, facts.business_scope, record_id, url
            )
            if risk:
                await self._upsert_signal(session, company.id, risk)
            by_name[normalize_name(facts.company_name)] = company
        return by_name

    async def _persist_events(
        self,
        session,
        extracted: ExtractedPage,
        by_name: dict[str, EnterpriseCompany],
        page_id: int,
        url: str,
    ) -> None:
        """事件：主体解析（subject/purchaser/supplier）+ 来源记录 + 分层信号。"""
        for event in extracted.events:
            subject = None
            if event.subject_credit_code:
                subject = (
                    await session.execute(
                        select(EnterpriseCompany).where(
                            EnterpriseCompany.credit_code == event.subject_credit_code
                        )
                    )
                ).scalar_one_or_none()
            purchaser = by_name.get(normalize_name(event.purchaser or ""))
            if purchaser is None:
                purchaser = await self._resolve_org_by_name(
                    session, event.purchaser, event.region_text
                )
            supplier = by_name.get(normalize_name(event.supplier or ""))
            if supplier is None:
                supplier = await self._resolve_org_by_name(
                    session, event.supplier, event.region_text
                )

            primary = subject or purchaser or supplier
            record_id = await upsert_source_record(
                session,
                company_id=primary.id if primary else None,
                source_code=extracted.source_code,
                external_id=event.external_id,
                source_url=event.source_url or url,
                content_type=extracted.content_type,
                raw_content=event.raw or event.model_dump(mode="json"),
                crawl_page_id=page_id,
                published_at=event.occurred_at,
            )
            for role, org in (
                ("subject", subject),
                ("purchaser", purchaser),
                ("supplier", supplier),
            ):
                if org is None:
                    continue
                for draft in signals.event_signals(event, role, record_id, event.source_url or url):
                    await self._upsert_signal(session, org.id, draft)

    async def _persist_site(
        self, session, extracted: ExtractedPage, page_id: int, url: str
    ) -> None:
        """官网富集：按官网域名/名称 hint 关联企业，产品库 + 官网信号。"""
        site = extracted.site
        if site is None:
            return
        site = await extraction.llm_enrich_site(self.llm, site)
        host = (urlsplit(url).hostname or "").lower()
        origin = f"{urlsplit(url).scheme}://{urlsplit(url).netloc}" if host else None

        company = None
        if host:
            company = (
                await session.execute(
                    select(EnterpriseCompany)
                    .where(EnterpriseCompany.official_website.ilike(f"%{host}%"))
                    .limit(1)
                )
            ).scalar_one_or_none()
        if company is None and site.company_name_hint:
            company = await self._resolve_org_by_name(session, site.company_name_hint, None)
            if company is not None and company.official_website is None and origin:
                company.official_website = origin

        record_id = await upsert_source_record(
            session,
            company_id=company.id if company else None,
            source_code=extracted.source_code,
            external_id=url or None,
            source_url=url,
            content_type="company_site",
            raw_content={
                "page_category": site.page_category,
                "description": site.description,
                "products": site.products,
                "job_titles": site.job_titles,
                "contact": site.contact,
            },
            crawl_page_id=page_id,
        )
        if company is None:
            return
        if company.official_website is None and origin:
            company.official_website = origin
        for name in site.products:
            await self._upsert_product(session, company.id, name, site.page_category, record_id)
        for draft in signals.site_signals(site, record_id, url):
            await self._upsert_signal(session, company.id, draft)
        risk = signals.risk_signal(company.business_status, site.text, record_id, url)
        if risk:
            await self._upsert_signal(session, company.id, risk)
        profile.enrich_company(company)

    # ---- 单条处理 ----

    async def _handle_extract(self, task_id: int, page_id: int) -> None:
        async with self.session_factory() as session:
            try:
                page = (
                    await session.execute(
                        text("SELECT final_url FROM crawl_page WHERE id = :pid"),
                        {"pid": page_id},
                    )
                ).fetchone()
                content = (
                    await session.execute(
                        text(
                            """
                            SELECT page_type, title, description, content,
                                   metadata, publish_time
                            FROM crawl_page_content
                            WHERE page_id = :pid
                            ORDER BY parsed_at DESC LIMIT 1
                            """
                        ),
                        {"pid": page_id},
                    )
                ).fetchone()
                if content is None:
                    raise ValueError("missing parsed content")

                url = (page.final_url if page else None) or ""
                extracted = extraction.extract_page(
                    content.page_type,
                    content.title,
                    content.description,
                    content.content,
                    content.metadata or {},
                    url,
                    content.publish_time,
                )
                if extracted is not None:
                    by_name = await self._persist_companies(session, extracted, page_id, url)
                    await self._persist_events(session, extracted, by_name, page_id, url)
                    await self._persist_site(session, extracted, page_id, url)
                    await session.execute(
                        text(
                            "UPDATE crawl_source SET last_crawled_at = NOW(), updated_at = NOW() "
                            "WHERE source_code = :sc"
                        ),
                        {"sc": extracted.source_code},
                    )
                await session.execute(
                    text(
                        "UPDATE intel_process_task SET status = 'completed', "
                        "completed_at = NOW(), last_error = NULL WHERE id = :id"
                    ),
                    {"id": task_id},
                )
                await session.commit()
            except Exception as exc:
                await session.rollback()
                logger.exception("Intel extract failed task=%s page=%s", task_id, page_id)
                await session.execute(
                    text(
                        """
                        UPDATE intel_process_task
                        SET status = CASE WHEN retry_count < :max_retries
                                          THEN 'retry' ELSE 'failed' END,
                            retry_count = retry_count + 1,
                            last_error = :err,
                            completed_at = CASE WHEN retry_count >= :max_retries
                                                THEN NOW() ELSE NULL END
                        WHERE id = :id
                        """
                    ),
                    {
                        "id": task_id,
                        "max_retries": self.max_retries,
                        "err": str(exc)[:MAX_ERROR_LEN],
                    },
                )
                await session.commit()

    # ---- match 任务：候选过滤 + 评分 + 线索/证据幂等落库 ----

    async def _upsert_lead(self, session, campaign, company, score, analysis: dict) -> int:
        """sales_lead 幂等 upsert（保留 lead_status 人工流转状态），返回 lead_id。"""
        now = dt.datetime.now(dt.UTC)
        stmt = (
            pg_insert(SalesLead)
            .values(
                tenant_id=campaign.tenant_id,
                campaign_id=campaign.id,
                company_id=company.id,
                fit_score=Decimal(score.fit),
                intent_score=Decimal(score.intent),
                freshness_score=Decimal(score.freshness),
                total_score=Decimal(score.total),
                lead_level=score.level,
                ai_analysis=analysis,
            )
            .on_conflict_do_update(
                constraint="uk_lead_tenant_campaign_company",
                set_={
                    "fit_score": Decimal(score.fit),
                    "intent_score": Decimal(score.intent),
                    "freshness_score": Decimal(score.freshness),
                    "total_score": Decimal(score.total),
                    "lead_level": score.level,
                    "ai_analysis": analysis,
                    "updated_at": now,
                },
            )
            .returning(SalesLead.id)
        )
        return (await session.execute(stmt)).scalar_one()

    async def _replace_evidence(self, session, lead_id: int, signal_rows: list) -> None:
        """证据链全量重建（先删后插，重跑幂等）。"""
        await session.execute(
            text("DELETE FROM lead_evidence WHERE lead_id = :lid"), {"lid": lead_id}
        )
        for sig in signal_rows[:10]:
            evidence = sig.evidence or {}
            await session.execute(
                pg_insert(LeadEvidence).values(
                    lead_id=lead_id,
                    signal_id=sig.id,
                    evidence_type=sig.signal_type,
                    evidence_title=sig.signal_title,
                    evidence_content=sig.signal_summary or evidence.get("snippet"),
                    source_url=evidence.get("source_url"),
                    published_at=sig.occurred_at,
                    confidence=sig.confidence,
                )
            )

    async def _handle_match(self, task_id: int, campaign_id: int, tenant_id: int | None) -> None:
        async with self.session_factory() as session:
            try:
                query = select(LeadCampaign).where(LeadCampaign.id == campaign_id)
                if tenant_id is not None:
                    query = query.where(LeadCampaign.tenant_id == tenant_id)
                campaign = (await session.execute(query)).scalar_one_or_none()
                if campaign is None:
                    raise ValueError("campaign not found")
                campaign.match_status = "running"
                campaign.match_error = None
                await session.flush()

                # 候选企业：SQL 预过滤（负向状态/行业/地区，未知值保留待评分层判定）
                cand_q = select(EnterpriseCompany).where(
                    or_(
                        EnterpriseCompany.business_status.is_(None),
                        EnterpriseCompany.business_status.not_in(matching.NEGATIVE_STATUSES),
                    )
                )
                if campaign.target_industries:
                    cand_q = cand_q.where(
                        or_(
                            EnterpriseCompany.industry_code.in_(campaign.target_industries),
                            EnterpriseCompany.industry_code.is_(None),
                        )
                    )
                if campaign.target_regions:
                    cand_q = cand_q.where(
                        or_(
                            EnterpriseCompany.province.in_(campaign.target_regions),
                            EnterpriseCompany.province.is_(None),
                        )
                    )
                if self.company_ids is not None:
                    cand_q = cand_q.where(EnterpriseCompany.id.in_(self.company_ids))
                companies = (
                    (
                        await session.execute(
                            cand_q.order_by(EnterpriseCompany.id).limit(MAX_CANDIDATES)
                        )
                    )
                    .scalars()
                    .all()
                )

                scored: list[tuple] = []
                for company in companies:
                    sig_rows = (
                        (
                            await session.execute(
                                select(CompanySignal)
                                .where(CompanySignal.company_id == company.id)
                                .order_by(
                                    CompanySignal.occurred_at.desc().nulls_last(),
                                    CompanySignal.id.desc(),
                                )
                                .limit(MAX_SIGNALS_PER_COMPANY)
                            )
                        )
                        .scalars()
                        .all()
                    )
                    if matching.filter_company(company, sig_rows, campaign) is not None:
                        continue
                    product_names = (
                        (
                            await session.execute(
                                select(CompanyProduct.product_name).where(
                                    CompanyProduct.company_id == company.id
                                )
                            )
                        )
                        .scalars()
                        .all()
                    )
                    score = matching.score_company(company, sig_rows, campaign, list(product_names))
                    analysis = report_mod.build_report(company, score, sig_rows, campaign)
                    analysis = await report_mod.polish_report(self.llm, analysis)
                    positives = matching.positive_signals(sig_rows)
                    scored.append((company, score, analysis, positives))

                scored.sort(key=lambda item: (-item[1].total, item[0].id))
                max_leads = int((campaign.scoring_config or {}).get("max_leads", DEFAULT_MAX_LEADS))
                max_leads = max(1, min(max_leads, 1000))
                for company, score, analysis, positives in scored[:max_leads]:
                    lead_id = await self._upsert_lead(session, campaign, company, score, analysis)
                    await self._replace_evidence(session, lead_id, positives)

                campaign.match_status = "completed"
                campaign.match_error = None
                campaign.last_matched_at = dt.datetime.now(dt.UTC)
                await session.execute(
                    text(
                        "UPDATE intel_process_task SET status = 'completed', "
                        "completed_at = NOW(), last_error = NULL WHERE id = :id"
                    ),
                    {"id": task_id},
                )
                await session.commit()
                logger.info(
                    "Intel match done campaign=%s leads=%s/%s",
                    campaign_id,
                    min(len(scored), max_leads),
                    len(scored),
                )
            except Exception as exc:
                await session.rollback()
                logger.exception("Intel match failed task=%s campaign=%s", task_id, campaign_id)
                await session.execute(
                    text(
                        "UPDATE lead_campaign SET match_status = 'failed', "
                        "match_error = :err, updated_at = NOW() WHERE id = :cid"
                    ),
                    {"cid": campaign_id, "err": str(exc)[:MAX_ERROR_LEN]},
                )
                await session.execute(
                    text(
                        """
                        UPDATE intel_process_task
                        SET status = CASE WHEN retry_count < :max_retries
                                          THEN 'retry' ELSE 'failed' END,
                            retry_count = retry_count + 1,
                            last_error = :err,
                            completed_at = CASE WHEN retry_count >= :max_retries
                                                THEN NOW() ELSE NULL END
                        WHERE id = :id
                        """
                    ),
                    {
                        "id": task_id,
                        "max_retries": self.max_retries,
                        "err": str(exc)[:MAX_ERROR_LEN],
                    },
                )
                await session.commit()

    # ---- 批处理循环 ----

    async def process_batch(self) -> int:
        async with self.session_factory() as session:
            rows = await self._claim_batch(session)
        for task_id, job_type, page_id, campaign_id, tenant_id in rows:
            if job_type == "match":
                if campaign_id is not None:
                    await self._handle_match(task_id, campaign_id, tenant_id)
                continue
            if page_id is None:
                continue
            await self._handle_extract(task_id, page_id)
        return len(rows)

    async def run_forever(self) -> None:
        logger.info(
            "IntelWorker started: batch=%s poll=%.1fs llm_enabled=%s",
            self.batch_size,
            settings.intel_worker_poll_interval,
            self.llm.enabled,
        )
        while True:
            processed = await self.process_batch()
            if processed == 0:
                await asyncio.sleep(settings.intel_worker_poll_interval)


async def _main() -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s [%(name)s] %(message)s",
    )
    worker = IntelWorker()
    stop = asyncio.Event()

    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        with contextlib.suppress(NotImplementedError):  # Windows 不支持 SIGTERM
            loop.add_signal_handler(sig, stop.set)

    run_task = asyncio.create_task(worker.run_forever())
    await stop.wait()
    run_task.cancel()
    with contextlib.suppress(asyncio.CancelledError):
        await run_task
    logger.info("IntelWorker stopped")


if __name__ == "__main__":
    asyncio.run(_main())
