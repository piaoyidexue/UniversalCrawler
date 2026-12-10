package com.universalcrawler.saas.company;

import jakarta.persistence.Column;
import jakarta.persistence.Entity;
import jakarta.persistence.Id;
import jakarta.persistence.Table;
import java.time.OffsetDateTime;
import java.util.Map;
import lombok.Getter;
import lombok.Setter;
import org.hibernate.annotations.Immutable;
import org.hibernate.annotations.JdbcTypeCode;
import org.hibernate.type.SqlTypes;

/** 企业原始数据与来源追溯（只读；Alembic 0012 建表）。 */
@Getter
@Setter
@Entity
@Immutable
@Table(name = "company_source_record")
public class CompanySourceRecord {

    @Id
    private Long id;

    @Column(name = "company_id")
    private Long companyId;

    @Column(name = "source_code", nullable = false, length = 100)
    private String sourceCode;

    @Column(name = "external_id", length = 255)
    private String externalId;

    @Column(name = "source_url")
    private String sourceUrl;

    @Column(name = "content_type", length = 50)
    private String contentType;

    @JdbcTypeCode(SqlTypes.JSON)
    @Column(name = "raw_content")
    private Map<String, Object> rawContent;

    @Column(name = "content_hash", length = 128)
    private String contentHash;

    @Column(name = "crawl_page_id")
    private Long crawlPageId;

    @Column(name = "published_at")
    private OffsetDateTime publishedAt;

    @Column(name = "fetched_at", nullable = false)
    private OffsetDateTime fetchedAt;

    @Column(name = "license_reference", length = 255)
    private String licenseReference;

    @Column(name = "processing_status", nullable = false)
    private Short processingStatus;

    @Column(name = "created_at", nullable = false)
    private OffsetDateTime createdAt;
}