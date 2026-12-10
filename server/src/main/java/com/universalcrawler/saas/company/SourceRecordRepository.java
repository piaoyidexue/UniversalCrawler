package com.universalcrawler.saas.company;

import java.util.List;
import org.springframework.data.domain.Pageable;
import org.springframework.data.jpa.repository.JpaRepository;

public interface SourceRecordRepository extends JpaRepository<CompanySourceRecord, Long> {

    List<CompanySourceRecord> findByCompanyIdOrderByFetchedAtDesc(Long companyId, Pageable pageable);
}