package com.universalcrawler.saas.campaign;

import java.util.Optional;
import org.springframework.data.domain.Page;
import org.springframework.data.domain.Pageable;
import org.springframework.data.jpa.repository.JpaRepository;

public interface CampaignRepository extends JpaRepository<LeadCampaign, Long> {

    Page<LeadCampaign> findByTenantId(Long tenantId, Pageable pageable);

    Optional<LeadCampaign> findByIdAndTenantId(Long id, Long tenantId);
}