package com.universalcrawler.saas.lead;

import jakarta.persistence.Column;
import jakarta.persistence.Entity;
import jakarta.persistence.GeneratedValue;
import jakarta.persistence.GenerationType;
import jakarta.persistence.Id;
import jakarta.persistence.PrePersist;
import jakarta.persistence.PreUpdate;
import jakarta.persistence.Table;
import java.math.BigDecimal;
import java.time.OffsetDateTime;
import java.util.HashMap;
import java.util.Map;
import lombok.Getter;
import lombok.Setter;
import org.hibernate.annotations.JdbcTypeCode;
import org.hibernate.type.SqlTypes;

/** 销售线索（评分/报告由 Python 写入；Java 只流转 lead_status 与跟进时间）。 */
@Getter
@Setter
@Entity
@Table(name = "sales_lead")
public class SalesLead {

    @Id
    @GeneratedValue(strategy = GenerationType.IDENTITY)
    private Long id;

    @Column(name = "tenant_id", nullable = false)
    private Long tenantId;

    @Column(name = "campaign_id", nullable = false)
    private Long campaignId;

    @Column(name = "company_id", nullable = false)
    private Long companyId;

    @Column(name = "fit_score", precision = 5, scale = 2)
    private BigDecimal fitScore;

    @Column(name = "intent_score", precision = 5, scale = 2)
    private BigDecimal intentScore;

    @Column(name = "freshness_score", precision = 5, scale = 2)
    private BigDecimal freshnessScore;

    @Column(name = "total_score", precision = 5, scale = 2)
    private BigDecimal totalScore;

    @Column(name = "lead_level", length = 16)
    private String leadLevel;

    /** NEW|CONTACTED|QUALIFIED|DISQUALIFIED */
    @Column(name = "lead_status", nullable = false, length = 32)
    private String leadStatus = "NEW";

    @JdbcTypeCode(SqlTypes.JSON)
    @Column(name = "ai_analysis", nullable = false)
    private Map<String, Object> aiAnalysis = new HashMap<>();

    @Column(name = "assigned_at")
    private OffsetDateTime assignedAt;

    @Column(name = "followed_at")
    private OffsetDateTime followedAt;

    @Column(name = "created_at", nullable = false)
    private OffsetDateTime createdAt;

    @Column(name = "updated_at", nullable = false)
    private OffsetDateTime updatedAt;

    @PrePersist
    void prePersist() {
        OffsetDateTime now = OffsetDateTime.now();
        if (createdAt == null) {
            createdAt = now;
        }
        updatedAt = now;
    }

    @PreUpdate
    void preUpdate() {
        updatedAt = OffsetDateTime.now();
    }
}