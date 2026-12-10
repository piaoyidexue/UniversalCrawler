package com.universalcrawler.saas.auth;

import org.springframework.data.jpa.repository.JpaRepository;

public interface TenantRepository extends JpaRepository<BizTenant, Long> {
}