package com.universalcrawler.saas.company;

import jakarta.persistence.Column;
import jakarta.persistence.Entity;
import jakarta.persistence.Id;
import jakarta.persistence.Table;
import java.math.BigDecimal;
import java.time.LocalDate;
import java.time.OffsetDateTime;
import java.util.ArrayList;
import java.util.List;
import lombok.Getter;
import lombok.Setter;
import org.hibernate.annotations.Immutable;
import org.hibernate.annotations.JdbcTypeCode;
import org.hibernate.type.SqlTypes;

/** 企业主数据（Python 情报侧写入，Java 只读；Alembic 0012 建表）。 */
@Getter
@Setter
@Entity
@Immutable
@Table(name = "enterprise_company")
public class EnterpriseCompany {

    @Id
    private Long id;

    @Column(name = "credit_code", length = 32)
    private String creditCode;

    @Column(name = "company_name", nullable = false, length = 255)
    private String companyName;

    @Column(name = "normalized_name", length = 255)
    private String normalizedName;

    @Column(name = "company_type", length = 100)
    private String companyType;

    @Column(name = "industry_code", length = 64)
    private String industryCode;

    @Column(name = "industry_name", length = 255)
    private String industryName;

    @Column(name = "province", length = 64)
    private String province;

    @Column(name = "city", length = 64)
    private String city;

    @Column(name = "district", length = 64)
    private String district;

    @Column(name = "registered_address")
    private String registeredAddress;

    @Column(name = "registered_capital", precision = 20, scale = 2)
    private BigDecimal registeredCapital;

    @Column(name = "establish_date")
    private LocalDate establishDate;

    @Column(name = "business_status", length = 64)
    private String businessStatus;

    @Column(name = "business_scope")
    private String businessScope;

    @Column(name = "official_website", length = 512)
    private String officialWebsite;

    @Column(name = "data_quality_score", precision = 5, scale = 2)
    private BigDecimal dataQualityScore;

    @JdbcTypeCode(SqlTypes.JSON)
    @Column(name = "merge_candidates", nullable = false)
    private List<Object> mergeCandidates = new ArrayList<>();

    @Column(name = "first_discovered_at")
    private OffsetDateTime firstDiscoveredAt;

    @Column(name = "last_verified_at")
    private OffsetDateTime lastVerifiedAt;

    @Column(name = "created_at", nullable = false)
    private OffsetDateTime createdAt;

    @Column(name = "updated_at", nullable = false)
    private OffsetDateTime updatedAt;
}