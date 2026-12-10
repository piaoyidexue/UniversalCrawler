package com.universalcrawler.saas.alert;

import static org.assertj.core.api.Assertions.assertThat;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.ArgumentMatchers.anyLong;
import static org.mockito.ArgumentMatchers.anyString;
import static org.mockito.ArgumentMatchers.eq;
import static org.mockito.Mockito.never;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.when;

import com.universalcrawler.saas.company.SignalFeedItem;
import com.universalcrawler.saas.company.SignalRepository;
import com.universalcrawler.saas.config.SaasProperties;
import java.math.BigDecimal;
import java.time.OffsetDateTime;
import java.util.List;
import java.util.Map;
import java.util.Optional;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.extension.ExtendWith;
import org.mockito.Mock;
import org.mockito.junit.jupiter.MockitoExtension;
import org.mockito.junit.jupiter.MockitoSettings;
import org.mockito.quality.Strictness;

/** 预警扫描单测：规则匹配各维度 / realtime 幂等 / 摘要聚合与追加 / 水位推进。 */
@ExtendWith(MockitoExtension.class)
@MockitoSettings(strictness = Strictness.LENIENT)
class AlertScanServiceTest {

    @Mock
    private AlertRuleRepository ruleRepository;
    @Mock
    private NotificationRepository notificationRepository;
    @Mock
    private SignalRepository signalRepository;

    private AlertScanService scanService;

    @BeforeEach
    void setUp() {
        scanService = new AlertScanService(ruleRepository, notificationRepository,
                signalRepository, new SaasProperties());
    }

    private SignalFeedItem item(long signalId, long companyId, String type) {
        return new SignalFeedItem(signalId, companyId, "甲制造企业", type, "direct",
                "数控设备采购公告", "采购数控机床一批", new BigDecimal("90"),
                OffsetDateTime.now().minusDays(1), OffsetDateTime.now().minusHours(1),
                "C34", "辽宁省", Map.of("source_url", "https://example.com/notice/1"));
    }

    private BizAlertRule rule(String type, Map<String, Object> value, String mode) {
        BizAlertRule rule = new BizAlertRule();
        rule.setId(5L);
        rule.setTenantId(1L);
        rule.setRuleName("测试规则");
        rule.setRuleType(type);
        rule.setMatchValue(value);
        rule.setNotifyMode(mode);
        return rule;
    }

    @Test
    void matchesByRegionIndustryKeywordCompanyAndType() {
        var item = item(100L, 200L, "PROCUREMENT");
        assertThat(AlertScanService.matches(
                rule("region", Map.of("provinces", List.of("辽宁省")), "realtime"), item)).isTrue();
        assertThat(AlertScanService.matches(
                rule("region", Map.of("provinces", List.of("江苏省")), "realtime"), item)).isFalse();
        assertThat(AlertScanService.matches(
                rule("industry", Map.of("industry_codes", List.of("C34")), "realtime"), item)).isTrue();
        assertThat(AlertScanService.matches(
                rule("keyword", Map.of("keywords", List.of("数控")), "realtime"), item)).isTrue();
        assertThat(AlertScanService.matches(
                rule("keyword", Map.of("keywords", List.of("芯片")), "realtime"), item)).isFalse();
        assertThat(AlertScanService.matches(
                rule("company", Map.of("company_ids", List.of(200)), "realtime"), item)).isTrue();
        assertThat(AlertScanService.matches(
                rule("signal_type", Map.of("signal_types", List.of("PROCUREMENT")), "realtime"),
                item)).isTrue();
        assertThat(AlertScanService.matches(
                rule("unknown", Map.of(), "realtime"), item)).isFalse();
    }

    @Test
    void signalTypesFilterAppliesToAllRuleTypes() {
        var item = item(100L, 200L, "PROCUREMENT");
        var rule = rule("region", Map.of("provinces", List.of("辽宁省")), "realtime");
        rule.setSignalTypes(List.of("FINANCING"));
        assertThat(AlertScanService.matches(rule, item)).isFalse();
        rule.setSignalTypes(List.of("PROCUREMENT"));
        assertThat(AlertScanService.matches(rule, item)).isTrue();
    }

    @Test
    void realtimeScanInsertsAndAdvancesWatermark() {
        var rule = rule("region", Map.of("provinces", List.of("辽宁省")), "realtime");
        var item = item(100L, 200L, "PROCUREMENT");
        when(ruleRepository.findByEnabledTrue()).thenReturn(List.of(rule));
        when(signalRepository.findNewSignals(any(), any())).thenReturn(List.of(item));
        when(notificationRepository.insertRealtime(anyLong(), anyLong(), anyLong(), anyLong(),
                anyString(), any())).thenReturn(1);

        scanService.scan();

        verify(notificationRepository).insertRealtime(eq(1L), eq(5L), eq(100L), eq(200L),
                anyString(), any());
        assertThat(rule.getLastScannedAt()).isNotNull();
    }

    @Test
    void realtimeDuplicateInsertCountedZero() {
        var rule = rule("region", Map.of("provinces", List.of("辽宁省")), "realtime");
        when(ruleRepository.findByEnabledTrue()).thenReturn(List.of(rule));
        when(signalRepository.findNewSignals(any(), any()))
                .thenReturn(List.of(item(100L, 200L, "PROCUREMENT")));
        // ON CONFLICT DO NOTHING：重复信号返回 0，不抛错
        when(notificationRepository.insertRealtime(anyLong(), anyLong(), anyLong(), anyLong(),
                anyString(), any())).thenReturn(0);
        scanService.scan();
        verify(notificationRepository).insertRealtime(anyLong(), anyLong(), anyLong(), anyLong(),
                anyString(), any());
    }

    @Test
    void dailyDigestCreatedOnceThenAppended() {
        var rule = rule("region", Map.of("provinces", List.of("辽宁省")), "daily");
        var item = item(100L, 200L, "PROCUREMENT");
        when(ruleRepository.findByEnabledTrue()).thenReturn(List.of(rule));
        when(signalRepository.findNewSignals(any(), any())).thenReturn(List.of(item));
        when(notificationRepository
                .findFirstByRuleIdAndNotifyKindAndCreatedAtGreaterThanEqualOrderByIdDesc(
                        eq(5L), eq("daily_digest"), any()))
                .thenReturn(Optional.empty());

        scanService.scan();
        verify(notificationRepository).save(any(BizNotification.class));

        // 同周期第二次扫描：追加内容并重置未读，不新建（重置水位模拟后续新信号到达）
        rule.setLastScannedAt(null);
        BizNotification existing = new BizNotification();
        existing.setContent("旧内容");
        existing.setIsRead(true);
        when(notificationRepository
                .findFirstByRuleIdAndNotifyKindAndCreatedAtGreaterThanEqualOrderByIdDesc(
                        eq(5L), eq("daily_digest"), any()))
                .thenReturn(Optional.of(existing));
        scanService.scan();
        assertThat(existing.getContent()).startsWith("旧内容\n");
        assertThat(existing.getContent()).contains("甲制造企业");
        assertThat(existing.getIsRead()).isFalse();
    }

    @Test
    void noRulesNoSignalQuery() {
        when(ruleRepository.findByEnabledTrue()).thenReturn(List.of());
        scanService.scan();
        verify(signalRepository, never()).findNewSignals(any(), any());
    }

    @Test
    void unmatchedSignalsProduceNoNotification() {
        var rule = rule("region", Map.of("provinces", List.of("广东省")), "realtime");
        when(ruleRepository.findByEnabledTrue()).thenReturn(List.of(rule));
        when(signalRepository.findNewSignals(any(), any()))
                .thenReturn(List.of(item(100L, 200L, "PROCUREMENT")));
        scanService.scan();
        verify(notificationRepository, never()).insertRealtime(anyLong(), anyLong(), anyLong(),
                anyLong(), anyString(), any());
        assertThat(rule.getLastScannedAt()).isNotNull();
    }
}