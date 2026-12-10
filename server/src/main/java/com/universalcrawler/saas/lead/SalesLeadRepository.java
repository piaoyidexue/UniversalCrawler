package com.universalcrawler.saas.lead;

import java.time.OffsetDateTime;
import java.util.List;
import org.springframework.data.domain.Page;
import org.springframework.data.domain.Pageable;
import org.springframework.data.jpa.repository.JpaRepository;
import org.springframework.data.jpa.repository.Query;
import org.springframework.data.repository.query.Param;

public interface SalesLeadRepository extends JpaRepository<SalesLead, Long> {

    java.util.Optional<SalesLead> findByIdAndTenantId(Long id, Long tenantId);

    @Query(value = """
            select l from SalesLead l
            where l.tenantId = :tenantId
              and (:campaignId is null or l.campaignId = :campaignId)
              and (:leadLevel is null or l.leadLevel = :leadLevel)
              and (:leadStatus is null or l.leadStatus = :leadStatus)
            """, countQuery = """
            select count(l) from SalesLead l
            where l.tenantId = :tenantId
              and (:campaignId is null or l.campaignId = :campaignId)
              and (:leadLevel is null or l.leadLevel = :leadLevel)
              and (:leadStatus is null or l.leadStatus = :leadStatus)
            """)
    Page<SalesLead> search(@Param("tenantId") Long tenantId,
            @Param("campaignId") Long campaignId,
            @Param("leadLevel") String leadLevel,
            @Param("leadStatus") String leadStatus,
            Pageable pageable);

    /** billing 配额：当月新增线索数。 */
    long countByTenantIdAndCreatedAtGreaterThanEqual(Long tenantId, OffsetDateTime monthStart);

    @Query("""
            select l.leadLevel, count(l) from SalesLead l
            where l.tenantId = :tenantId group by l.leadLevel
            """)
    List<Object[]> countByLevel(@Param("tenantId") Long tenantId);

    @Query("""
            select l.leadStatus, count(l) from SalesLead l
            where l.tenantId = :tenantId group by l.leadStatus
            """)
    List<Object[]> countByStatus(@Param("tenantId") Long tenantId);

    /** Excel 导出行（联企业主数据）。 */
    @Query("""
            select new com.universalcrawler.saas.lead.LeadExportRow(
                l.id, c.companyName, c.creditCode, c.industryName, c.province,
                l.totalScore, l.leadLevel, l.leadStatus)
            from SalesLead l join com.universalcrawler.saas.company.EnterpriseCompany c
                on c.id = l.companyId
            where l.tenantId = :tenantId
              and (:campaignId is null or l.campaignId = :campaignId)
            order by l.totalScore desc nulls last, l.id asc
            """)
    List<LeadExportRow> findForExport(@Param("tenantId") Long tenantId,
            @Param("campaignId") Long campaignId, Pageable pageable);
}