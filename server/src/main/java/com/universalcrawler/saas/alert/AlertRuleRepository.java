package com.universalcrawler.saas.alert;

import java.util.List;
import java.util.Optional;
import org.springframework.data.domain.Page;
import org.springframework.data.domain.Pageable;
import org.springframework.data.jpa.repository.JpaRepository;

public interface AlertRuleRepository extends JpaRepository<BizAlertRule, Long> {

    List<BizAlertRule> findByEnabledTrue();

    Page<BizAlertRule> findByTenantId(Long tenantId, Pageable pageable);

    Optional<BizAlertRule> findByIdAndTenantId(Long id, Long tenantId);
}