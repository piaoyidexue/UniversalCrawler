package com.universalcrawler.saas.audit;

import org.springframework.data.jpa.repository.JpaRepository;

public interface AuditLogRepository extends JpaRepository<BizAuditLog, Long> {
}