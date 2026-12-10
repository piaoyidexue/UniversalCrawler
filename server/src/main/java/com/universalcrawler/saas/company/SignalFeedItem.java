package com.universalcrawler.saas.company;

import java.math.BigDecimal;
import java.time.OffsetDateTime;
import java.util.Map;

/** 信号流条目（信号 + 企业冗余字段，供 SignalMonitor 与预警扫描复用）。 */
public record SignalFeedItem(
        Long signalId,
        Long companyId,
        String companyName,
        String signalType,
        String signalTier,
        String signalTitle,
        String signalSummary,
        BigDecimal signalStrength,
        OffsetDateTime occurredAt,
        OffsetDateTime detectedAt,
        String industryCode,
        String province,
        Map<String, Object> evidence) {

    public String sourceUrl() {
        Object url = evidence == null ? null : evidence.get("source_url");
        return url == null ? null : url.toString();
    }
}