package com.universalcrawler.saas.lead;

import jakarta.persistence.Column;
import jakarta.persistence.Entity;
import jakarta.persistence.Id;
import jakarta.persistence.Table;
import java.math.BigDecimal;
import java.time.OffsetDateTime;
import lombok.Getter;
import lombok.Setter;
import org.hibernate.annotations.Immutable;

/** 线索证据链（Python 写入，只读；Alembic 0012 建表）。 */
@Getter
@Setter
@Entity
@Immutable
@Table(name = "lead_evidence")
public class LeadEvidence {

    @Id
    private Long id;

    @Column(name = "lead_id", nullable = false)
    private Long leadId;

    @Column(name = "signal_id")
    private Long signalId;

    @Column(name = "evidence_type", length = 64)
    private String evidenceType;

    @Column(name = "evidence_title", length = 512)
    private String evidenceTitle;

    @Column(name = "evidence_content")
    private String evidenceContent;

    @Column(name = "source_url")
    private String sourceUrl;

    @Column(name = "published_at")
    private OffsetDateTime publishedAt;

    @Column(name = "confidence", precision = 5, scale = 2)
    private BigDecimal confidence;

    @Column(name = "created_at", nullable = false)
    private OffsetDateTime createdAt;
}