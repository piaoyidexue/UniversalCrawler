package com.universalcrawler.saas.lead;

import java.util.Collection;
import java.util.List;
import org.springframework.data.jpa.repository.JpaRepository;

public interface LeadEvidenceRepository extends JpaRepository<LeadEvidence, Long> {

    List<LeadEvidence> findByLeadIdOrderByIdAsc(Long leadId);

    List<LeadEvidence> findByLeadIdInOrderByLeadIdAscIdAsc(Collection<Long> leadIds);
}