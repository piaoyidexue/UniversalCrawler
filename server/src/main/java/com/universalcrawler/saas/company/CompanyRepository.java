package com.universalcrawler.saas.company;

import org.springframework.data.domain.Page;
import org.springframework.data.domain.Pageable;
import org.springframework.data.jpa.repository.JpaRepository;
import org.springframework.data.jpa.repository.Query;
import org.springframework.data.repository.query.Param;

public interface CompanyRepository extends JpaRepository<EnterpriseCompany, Long> {

    /** pg_trgm GIN 加速的 ILIKE 模糊搜索 + 行业/地区/状态筛选。
     * keywordPattern 由服务层预拼 %（避免 null 参数在 concat 中被 PG 推断为 bytea）。 */
    @Query("""
            select c from EnterpriseCompany c
            where (:keywordPattern is null or c.companyName ilike :keywordPattern
                   or c.normalizedName ilike :keywordPattern)
              and (:industryCode is null or c.industryCode = :industryCode)
              and (:province is null or c.province = :province)
              and (:businessStatus is null or c.businessStatus = :businessStatus)
            """)
    Page<EnterpriseCompany> search(@Param("keywordPattern") String keywordPattern,
            @Param("industryCode") String industryCode,
            @Param("province") String province,
            @Param("businessStatus") String businessStatus,
            Pageable pageable);

    @Query("""
            select c.industryName, count(c) from EnterpriseCompany c
            where c.industryName is not null
            group by c.industryName order by count(c) desc
            """)
    java.util.List<Object[]> industryDistribution(Pageable pageable);
}