package com.universalcrawler.saas.audit;

import com.universalcrawler.saas.common.CurrentUser;
import java.util.Map;
import lombok.RequiredArgsConstructor;
import lombok.extern.slf4j.Slf4j;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Propagation;
import org.springframework.transaction.annotation.Transactional;

/** 关键操作审计：独立事务写入，失败不影响主流程。 */
@Slf4j
@Service
@RequiredArgsConstructor
public class AuditService {

    private final AuditLogRepository repository;

    @Transactional(propagation = Propagation.REQUIRES_NEW)
    public void log(CurrentUser user, String action, String target, Map<String, Object> detail) {
        try {
            BizAuditLog entry = new BizAuditLog();
            if (user != null) {
                entry.setTenantId(user.tenantId());
                entry.setUserId(user.userId());
            }
            entry.setAction(action);
            entry.setTarget(target);
            entry.setDetail(detail == null ? Map.of() : detail);
            repository.save(entry);
        } catch (Exception ex) {
            log.warn("审计写入失败 action={} target={}: {}", action, target, ex.getMessage());
        }
    }
}