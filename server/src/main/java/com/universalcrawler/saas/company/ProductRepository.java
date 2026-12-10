package com.universalcrawler.saas.company;

import java.util.List;
import org.springframework.data.jpa.repository.JpaRepository;

public interface ProductRepository extends JpaRepository<CompanyProduct, Long> {

    List<CompanyProduct> findByCompanyIdOrderByIdAsc(Long companyId);
}