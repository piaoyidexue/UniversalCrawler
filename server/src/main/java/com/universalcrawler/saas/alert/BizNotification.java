package com.universalcrawler.saas.alert;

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

/** 站内通知（Alembic 0013 建表）。UNIQUE(rule_id, signal_id) 防重。 */
@Getter
@Setter
@Entity
@Table(name = "biz_notification")
public class BizNotification {

    @Id
    @GeneratedValue(strategy = GenerationType.IDENTITY)
    private Long id;

    @Column(name = "tenant_id", nullable = false)
    private Long tenantId;

    @Column(name = "user_id")
    private Long userId;

    @Column(name = "rule_id")
    private Long ruleId;

    @Column(name = "signal_id")
    private Long signalId;

    @Column(name = "company_id")
    private Long companyId;

    /** realtime|daily_digest|weekly_digest */
    @Column(name = "notify_kind", nullable = false, length = 16)
    private String notifyKind = "realtime";

    @Column(name = "title", nullable = false, length = 512)
    private String title;

    @Column(name = "content")
    private String content;

    @Column(name = "is_read", nullable = false)
    private Boolean isRead = false;

    @Column(name = "created_at", nullable = false)
    private OffsetDateTime createdAt;

    @PrePersist
    void prePersist() {
        if (createdAt == null) {
            createdAt = OffsetDateTime.now();
        }
    }
}