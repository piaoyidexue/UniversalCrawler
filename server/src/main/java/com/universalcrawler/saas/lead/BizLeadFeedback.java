package com.universalcrawler.saas.lead;

import jakarta.persistence.Column;
import jakarta.persistence.Entity;
import jakarta.persistence.GeneratedValue;
import jakarta.persistence.GenerationType;
import jakarta.persistence.Id;
import jakarta.persistence.PrePersist;
import jakarta.persistence.Table;
import java.time.OffsetDateTime;
import lombok.Getter;
import lombok.Setter;

/** 线索反馈（评分校准数据；Alembic 0013 建表）。verdict: useful|useless|converted。 */
@Getter
@Setter
@Entity
@Table(name = "biz_lead_feedback")
public class BizLeadFeedback {

    @Id
    @GeneratedValue(strategy = GenerationType.IDENTITY)
    private Long id;

    @Column(name = "lead_id", nullable = false)
    private Long leadId;

    @Column(name = "tenant_id", nullable = false)
    private Long tenantId;

    @Column(name = "verdict", nullable = false, length = 16)
    private String verdict;

    @Column(name = "note")
    private String note;

    @Column(name = "created_at", nullable = false)
    private OffsetDateTime createdAt;

    @PrePersist
    void prePersist() {
        if (createdAt == null) {
            createdAt = OffsetDateTime.now();
        }
    }
}