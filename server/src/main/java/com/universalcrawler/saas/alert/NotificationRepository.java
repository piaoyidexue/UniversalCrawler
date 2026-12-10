package com.universalcrawler.saas.alert;

import java.time.OffsetDateTime;
import java.util.Optional;
import org.springframework.data.domain.Page;
import org.springframework.data.domain.Pageable;
import org.springframework.data.jpa.repository.JpaRepository;
import org.springframework.data.jpa.repository.Modifying;
import org.springframework.data.jpa.repository.Query;
import org.springframework.data.repository.query.Param;

public interface NotificationRepository extends JpaRepository<BizNotification, Long> {

    /**
     * 实时通知幂等插入：UNIQUE(rule_id, signal_id) 冲突跳过。
     * 返回受影响行数（0=已存在，1=新插入）。
     */
    @Modifying
    @Query(value = """
            INSERT INTO biz_notification
                (tenant_id, rule_id, signal_id, company_id, notify_kind, title, content)
            VALUES (:tenantId, :ruleId, :signalId, :companyId, 'realtime', :title, :content)
            ON CONFLICT (rule_id, signal_id) DO NOTHING
            """, nativeQuery = true)
    int insertRealtime(@Param("tenantId") Long tenantId,
            @Param("ruleId") Long ruleId,
            @Param("signalId") Long signalId,
            @Param("companyId") Long companyId,
            @Param("title") String title,
            @Param("content") String content);

    Optional<BizNotification> findFirstByRuleIdAndNotifyKindAndCreatedAtGreaterThanEqualOrderByIdDesc(
            Long ruleId, String notifyKind, OffsetDateTime periodStart);

    @Query("""
            select n from BizNotification n
            where n.tenantId = :tenantId and (:isRead is null or n.isRead = :isRead)
            """)
    Page<BizNotification> search(@Param("tenantId") Long tenantId,
            @Param("isRead") Boolean isRead, Pageable pageable);

    long countByTenantIdAndIsReadFalse(Long tenantId);

    Optional<BizNotification> findByIdAndTenantId(Long id, Long tenantId);

    @Modifying
    @Query("update BizNotification n set n.isRead = true where n.tenantId = :tenantId and n.isRead = false")
    int markAllRead(@Param("tenantId") Long tenantId);
}