package com.universalcrawler.saas.company;

import jakarta.persistence.Column;
import jakarta.persistence.Entity;
import jakarta.persistence.Id;
import jakarta.persistence.Table;
import java.math.BigDecimal;
import java.time.OffsetDateTime;
import java.util.ArrayList;
import java.util.List;
import lombok.Getter;
import lombok.Setter;
import org.hibernate.annotations.Immutable;
import org.hibernate.annotations.JdbcTypeCode;
import org.hibernate.type.SqlTypes;

/** 企业产品与业务（只读；Alembic 0012 建表）。 */
@Getter
@Setter
@Entity
@Immutable
@Table(name = "company_product")
public class CompanyProduct {

    @Id
    private Long id;

    @Column(name = "company_id", nullable = false)
    private Long companyId;

    @Column(name = "product_name", nullable = false, length = 255)
    private String productName;

    @Column(name = "product_category", length = 128)
    private String productCategory;

    @Column(name = "product_description")
    private String productDescription;

    @JdbcTypeCode(SqlTypes.JSON)
    @Column(name = "target_industries", nullable = false)
    private List<String> targetIndustries = new ArrayList<>();

    @JdbcTypeCode(SqlTypes.JSON)
    @Column(name = "product_features", nullable = false)
    private List<String> productFeatures = new ArrayList<>();

    @Column(name = "source_record_id")
    private Long sourceRecordId;

    @Column(name = "confidence", precision = 5, scale = 2)
    private BigDecimal confidence;

    @Column(name = "created_at", nullable = false)
    private OffsetDateTime createdAt;

    @Column(name = "updated_at", nullable = false)
    private OffsetDateTime updatedAt;
}