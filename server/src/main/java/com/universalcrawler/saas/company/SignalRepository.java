package com.universalcrawler.saas.company;

import java.time.OffsetDateTime;
import java.util.List;
import org.springframework.data.domain.Page;
import org.springframework.data.domain.Pageable;
import org.springframework.data.jpa.repository.JpaRepository;
import org.springframework.data.jpa.repository.Query;
import org.springframework.data.repository.query.Param;

public interface SignalRepository extends JpaRepository<CompanySignal, Long> {

    List<CompanySignal> findTop50ByCompanyIdOrderByDetectedAtDesc(Long companyId);

    /** 信号流（SignalMonitor）：类型/层级/地区筛选，按发现时间倒序。 */
    @Query(value = """
            select new com.universalcrawler.saas.company.SignalFeedItem(
                s.id, s.companyId, c.companyName, s.signalType, s.signalTier,
                s.signalTitle, s.signalSummary, s.signalStrength, s.occurredAt,
                s.detectedAt, c.industryCode, c.province, s.evidence)
            from CompanySignal s join EnterpriseCompany c on c.id = s.companyId
            where (:signalType is null or s.signalType = :signalType)
              and (:tier is null or s.signalTier = :tier)
              and (:province is null or c.province = :province)
            order by s.detectedAt desc
            """, countQuery = """
            select count(s) from CompanySignal s join EnterpriseCompany c on c.id = s.companyId
            where (:signalType is null or s.signalType = :signalType)
              and (:tier is null or s.signalTier = :tier)
              and (:province is null or c.province = :province)
            """)
    Page<SignalFeedItem> feed(@Param("signalType") String signalType,
            @Param("tier") String tier,
            @Param("province") String province,
            Pageable pageable);

    /** 预警扫描：拉取水位之后的新信号（带企业冗余字段），按发现时间升序。 */
    @Query("""
            select new com.universalcrawler.saas.company.SignalFeedItem(
                s.id, s.companyId, c.companyName, s.signalType, s.signalTier,
                s.signalTitle, s.signalSummary, s.signalStrength, s.occurredAt,
                s.detectedAt, c.industryCode, c.province, s.evidence)
            from CompanySignal s join EnterpriseCompany c on c.id = s.companyId
            where s.detectedAt > :since
            order by s.detectedAt asc
            """)
    List<SignalFeedItem> findNewSignals(@Param("since") OffsetDateTime since, Pageable pageable);

    List<CompanySignal> findTop10ByOrderByDetectedAtDesc();
}