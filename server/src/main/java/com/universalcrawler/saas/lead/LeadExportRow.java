package com.universalcrawler.saas.lead;

import java.math.BigDecimal;

/** Excel 导出行（线索 + 企业冗余字段）。 */
public record LeadExportRow(
        Long leadId,
        String companyName,
        String creditCode,
        String industryName,
        String province,
        BigDecimal totalScore,
        String leadLevel,
        String leadStatus) {
}