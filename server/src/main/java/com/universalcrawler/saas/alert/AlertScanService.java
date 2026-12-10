package com.universalcrawler.saas.alert;

import com.universalcrawler.saas.company.SignalFeedItem;
import com.universalcrawler.saas.company.SignalRepository;
import com.universalcrawler.saas.config.SaasProperties;
import java.time.DayOfWeek;
import java.time.LocalDate;
import java.time.OffsetDateTime;
import java.time.ZoneId;
import java.util.ArrayList;
import java.util.List;
import java.util.Map;
import lombok.RequiredArgsConstructor;
import lombok.extern.slf4j.Slf4j;
import org.springframework.data.domain.PageRequest;
import org.springframework.scheduling.annotation.Scheduled;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

/**
 * 预警扫描：每 5 分钟扫描新 company_signal × 启用规则 → biz_notification。
 * realtime 逐条幂等插入（UNIQUE(rule_id, signal_id)）；daily/weekly 按周期聚合摘要，
 * 同周期追加内容并重置未读。
 */
@Slf4j
@Service
@RequiredArgsConstructor
public class AlertScanService {

    private static final int MAX_TITLE = 512;
    private static final int MAX_CONTENT = 8000;
    private static final int DIGEST_LINES = 20;

    private final AlertRuleRepository ruleRepository;
    private final NotificationRepository notificationRepository;
    private final SignalRepository signalRepository;
    private final SaasProperties properties;

    @Scheduled(fixedDelayString = "${saas.alert.scan-fixed-delay-ms:300000}")
    @Transactional
    public void scan() {
        List<BizAlertRule> rules = ruleRepository.findByEnabledTrue();
        if (rules.isEmpty()) {
            return;
        }
        OffsetDateTime now = OffsetDateTime.now();
        OffsetDateTime fallback = now.minusDays(properties.getAlert().getInitialLookbackDays());
        OffsetDateTime since = rules.stream()
                .map(r -> r.getLastScannedAt() == null ? fallback : r.getLastScannedAt())
                .min(OffsetDateTime::compareTo).orElse(fallback);
        List<SignalFeedItem> items = signalRepository.findNewSignals(since,
                PageRequest.of(0, properties.getAlert().getMaxSignalsPerScan()));

        int created = 0;
        for (BizAlertRule rule : rules) {
            OffsetDateTime ruleSince = rule.getLastScannedAt() == null ? fallback : rule.getLastScannedAt();
            List<SignalFeedItem> matched = items.stream()
                    .filter(item -> item.detectedAt().isAfter(ruleSince))
                    .filter(item -> matches(rule, item))
                    .toList();
            if (!matched.isEmpty()) {
                if ("realtime".equals(rule.getNotifyMode())) {
                    for (SignalFeedItem item : matched) {
                        created += notificationRepository.insertRealtime(
                                rule.getTenantId(), rule.getId(), item.signalId(), item.companyId(),
                                truncate(realtimeTitle(rule, item), MAX_TITLE),
                                item.signalSummary());
                    }
                } else {
                    created += upsertDigest(rule, matched, now);
                }
            }
            rule.setLastScannedAt(now);
        }
        if (created > 0) {
            log.info("预警扫描完成：{} 条规则，新增/更新 {} 条通知", rules.size(), created);
        }
    }

    /** 规则匹配（纯函数，供单测）：signal_types 过滤 + rule_type 维度命中。 */
    static boolean matches(BizAlertRule rule, SignalFeedItem item) {
        List<String> types = rule.getSignalTypes();
        if (types != null && !types.isEmpty() && !types.contains(item.signalType())) {
            return false;
        }
        Map<String, Object> value = rule.getMatchValue() == null ? Map.of() : rule.getMatchValue();
        return switch (rule.getRuleType()) {
            case "company" -> longList(value.get("company_ids")).contains(item.companyId());
            case "industry" -> item.industryCode() != null
                    && stringList(value.get("industry_codes")).contains(item.industryCode());
            case "region" -> item.province() != null
                    && stringList(value.get("provinces")).contains(item.province());
            case "keyword" -> keywordHit(stringList(value.get("keywords")), item);
            case "signal_type" -> {
                List<String> wanted = stringList(value.get("signal_types"));
                yield wanted.isEmpty()
                        ? types != null && types.contains(item.signalType())
                        : wanted.contains(item.signalType());
            }
            default -> false;
        };
    }

    private static boolean keywordHit(List<String> keywords, SignalFeedItem item) {
        String corpus = ((item.signalTitle() == null ? "" : item.signalTitle()) + " "
                + (item.signalSummary() == null ? "" : item.signalSummary())).toLowerCase();
        return keywords.stream().anyMatch(kw -> !kw.isBlank() && corpus.contains(kw.toLowerCase()));
    }

    private static String realtimeTitle(BizAlertRule rule, SignalFeedItem item) {
        String signal = item.signalTitle() == null || item.signalTitle().isBlank()
                ? item.signalType() : item.signalTitle();
        return "[" + rule.getRuleName() + "] " + item.companyName() + "：" + signal;
    }

    /** 周期摘要：同周期已有摘要则追加内容并重置未读，否则新建。返回新增数（0/1）。 */
    private int upsertDigest(BizAlertRule rule, List<SignalFeedItem> matched, OffsetDateTime now) {
        boolean weekly = "weekly".equals(rule.getNotifyMode());
        String kind = weekly ? "weekly_digest" : "daily_digest";
        OffsetDateTime periodStart = periodStart(weekly, now);
        String lines = digestLines(matched);
        var existing = notificationRepository
                .findFirstByRuleIdAndNotifyKindAndCreatedAtGreaterThanEqualOrderByIdDesc(
                        rule.getId(), kind, periodStart);
        if (existing.isPresent()) {
            BizNotification digest = existing.get();
            String merged = (digest.getContent() == null ? "" : digest.getContent() + "\n") + lines;
            digest.setContent(truncate(merged, MAX_CONTENT));
            digest.setIsRead(false);
            return 0;
        }
        BizNotification digest = new BizNotification();
        digest.setTenantId(rule.getTenantId());
        digest.setRuleId(rule.getId());
        digest.setNotifyKind(kind);
        digest.setTitle(truncate("[" + rule.getRuleName() + "] "
                + (weekly ? "每周" : "每日") + "预警摘要：" + matched.size() + " 条新信号", MAX_TITLE));
        digest.setContent(truncate(lines, MAX_CONTENT));
        notificationRepository.save(digest);
        return 1;
    }

    private static String digestLines(List<SignalFeedItem> matched) {
        List<String> lines = new ArrayList<>();
        for (SignalFeedItem item : matched.stream().limit(DIGEST_LINES).toList()) {
            String title = item.signalTitle() == null ? item.signalType() : item.signalTitle();
            String url = item.sourceUrl() == null ? "" : " " + item.sourceUrl();
            lines.add("[" + item.signalType() + "] " + item.companyName() + "：" + title + url);
        }
        if (matched.size() > DIGEST_LINES) {
            lines.add("…等共 " + matched.size() + " 条信号");
        }
        return String.join("\n", lines);
    }

    static OffsetDateTime periodStart(boolean weekly, OffsetDateTime now) {
        LocalDate date = now.atZoneSameInstant(ZoneId.systemDefault()).toLocalDate();
        if (weekly) {
            date = date.with(DayOfWeek.MONDAY);
        }
        return date.atStartOfDay(ZoneId.systemDefault()).toOffsetDateTime();
    }

    private static String truncate(String value, int max) {
        if (value == null) {
            return null;
        }
        return value.length() <= max ? value : value.substring(0, max);
    }

    private static List<String> stringList(Object value) {
        if (!(value instanceof List<?> list)) {
            return List.of();
        }
        return list.stream().filter(java.util.Objects::nonNull).map(Object::toString).toList();
    }

    private static List<Long> longList(Object value) {
        if (!(value instanceof List<?> list)) {
            return List.of();
        }
        return list.stream().filter(v -> v instanceof Number)
                .map(v -> ((Number) v).longValue()).toList();
    }
}