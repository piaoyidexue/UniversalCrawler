package com.universalcrawler.saas;

import org.springframework.boot.SpringApplication;
import org.springframework.boot.autoconfigure.SpringBootApplication;
import org.springframework.boot.context.properties.ConfigurationPropertiesScan;
import org.springframework.scheduling.annotation.EnableScheduling;

/**
 * 企业商业情报与 AI 销售线索平台 SaaS 业务服务。
 *
 * <p>模块化单体（package-by-feature）：auth / company / campaign / lead /
 * alert / billing / dashboard / audit。共享 PostgreSQL，DDL 由 Alembic
 * 单一所有权创建，JPA 仅 validate。
 */
@SpringBootApplication
@ConfigurationPropertiesScan
@EnableScheduling
public class SaasApplication {

    public static void main(String[] args) {
        SpringApplication.run(SaasApplication.class, args);
    }
}