package com.universalcrawler.saas.company;

import jakarta.persistence.Column;
import jakarta.persistence.Entity;
import jakarta.persistence.Id;
import jakarta.persistence.Table;
import java.math.BigDecimal;
import java.time.OffsetDateTime;
import java.util.HashMap;
import java.util.Map;
import lombok.Getter;
import lombok.Setter;
import org.hibernate.annotations.Immutable;
import org.hibernate.annotations.JdbcTypeCode;
import org.hibernate.type.SqlTypes;

/** 企业商业信号（只读；Alembic 0012 建表）。signal_tier: direct|indirect|weak。 */
@Getter
@Setter
@Entity
@Immutable
@Table(name = "company_signal")
public class CompanySignal {

    @Id
    private Long id;

    @Column(name = "company_id", nullable = false)
    private Long companyId;

    @Column(name = "signal_type", nullable = false, length = 64)
    private String signalType;

    @Column(name = "signal_tier", nullable = false, length = 16)
    private String signalTier;

    @Column(name = "signal_title", length = 512)
    private String signalTitle;

    @Column(name = "signal_summary")
    private String signalSummary;

    @Column(name = "signal_strength", precision = 5, scale = 2)
    private BigDecimal signalStrength;

    @Column(name = "occurred_at")
    private OffsetDateTime occurredAt;

    @Column(name = "detected_at", nullable = false)
    private OffsetDateTime detectedAt;

    @Column(name = "source_record_id")
    private Long sourceRecordId;

    @Column(name = "confidence", precision = 5, scale = 2)
    private BigDecimal confidence;

    @JdbcTypeCode(SqlTypes.JSON)
    @Column(name = "evidence", nullable = false)
    private Map<String, Object> evidence = new HashMap<>();

    @Column(name = "dedup_key", length = 255)
    private String dedupKey;

    @Column(name = "created_at", nullable = false)
    private OffsetDateTime createdAt;
}