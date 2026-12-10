package com.universalcrawler.saas.alert;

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

/** 订阅预警规则（Alembic 0013 建表）。rule_type: company|industry|region|keyword|signal_type。 */
@Getter
@Setter
@Entity
@Table(name = "biz_alert_rule")
public class BizAlertRule {

    @Id
    @GeneratedValue(strategy = GenerationType.IDENTITY)
    private Long id;

    @Column(name = "tenant_id", nullable = false)
    private Long tenantId;

    @Column(name = "rule_name", nullable = false, length = 255)
    private String ruleName;

    @Column(name = "rule_type", nullable = false, length = 32)
    private String ruleType;

    @JdbcTypeCode(SqlTypes.JSON)
    @Column(name = "match_value", nullable = false)
    private Map<String, Object> matchValue = new HashMap<>();

    @JdbcTypeCode(SqlTypes.JSON)
    @Column(name = "signal_types", nullable = false)
    private List<String> signalTypes = new ArrayList<>();

    /** realtime|daily|weekly */
    @Column(name = "notify_mode", nullable = false, length = 16)
    private String notifyMode = "realtime";

    @Column(name = "enabled", nullable = false)
    private Boolean enabled = true;

    @Column(name = "last_scanned_at")
    private OffsetDateTime lastScannedAt;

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