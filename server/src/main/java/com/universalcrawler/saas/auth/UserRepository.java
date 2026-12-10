package com.universalcrawler.saas.auth;

import java.util.Optional;
import org.springframework.data.jpa.repository.JpaRepository;

public interface UserRepository extends JpaRepository<BizUser, Long> {

    Optional<BizUser> findByUsername(String username);

    boolean existsByUsername(String username);
}