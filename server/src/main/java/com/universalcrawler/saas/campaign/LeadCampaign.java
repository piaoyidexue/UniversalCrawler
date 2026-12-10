package com.universalcrawler.saas.campaign;

import jakarta.persistence.Column;
import jakarta.persistence.Entity;
import jakarta.persistence.GeneratedValue;
import jakarta.persistence.GenerationType;
import jakarta.persistence.Id;
import jakarta.persistence.PrePersist;
import jakarta.persistence.PreUpdate;
import jakarta.persistence.Table;
import java.time.OffsetDateTime;
import java.util.ArrayList;
import java.util.HashMap;
import java.util.List;
import java.util.Map;
import lombok.Getter;
import lombok.Setter;
import org.hibernate.annotations.JdbcTypeCode;
import org.hibernate.type.SqlTypes;

/** 销售获客活动（Java CRUD；match_* 字段由 Python intel_worker 回写）。 */
@Getter
@Setter
@Entity
@Table(name = "lead_campaign")
public class LeadCampaign {

    @Id
    @GeneratedValue(strategy = GenerationType.IDENTITY)
    private Long id;

    @Column(name = "tenant_id", nullable = false)
    private Long tenantId;

    @Column(name = "campaign_name", nullable = false, length = 255)
    private String campaignName;

    @Column(name = "product_description")
    private String productDescription;

    @JdbcTypeCode(SqlTypes.JSON)
    @Column(name = "target_industries", nullable = false)
    private List<String> targetIndustries = new ArrayList<>();

    @JdbcTypeCode(SqlTypes.JSON)
    @Column(name = "target_regions", nullable = false)
    private List<String> targetRegions = new ArrayList<>();

    @JdbcTypeCode(SqlTypes.JSON)
    @Column(name = "target_company_size", nullable = false)
    private Map<String, Object> targetCompanySize = new HashMap<>();

    @JdbcTypeCode(SqlTypes.JSON)
    @Column(name = "customer_profile", nullable = false)
    private Map<String, Object> customerProfile = new HashMap<>();

    @JdbcTypeCode(SqlTypes.JSON)
    @Column(name = "scoring_config", nullable = false)
    private Map<String, Object> scoringConfig = new HashMap<>();

    /** 1 启用 / 0 停用 */
    @Column(name = "campaign_status", nullable = false)
    private Short campaignStatus = 1;

    /** idle|queued|running|completed|failed（Python 回写） */
    @Column(name = "match_status", nullable = false, length = 16)
    private String matchStatus = "idle";

    @Column(name = "match_error")
    private String matchError;

    @Column(name = "last_matched_at")
    private OffsetDateTime lastMatchedAt;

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