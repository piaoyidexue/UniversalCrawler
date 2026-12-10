package com.universalcrawler.saas.lead;

import org.springframework.data.jpa.repository.JpaRepository;

public interface LeadFeedbackRepository extends JpaRepository<BizLeadFeedback, Long> {

    long countByTenantIdAndVerdict(Long tenantId, String verdict);
}