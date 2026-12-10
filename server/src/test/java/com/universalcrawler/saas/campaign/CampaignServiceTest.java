package com.universalcrawler.saas.campaign;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatCode;
import static org.assertj.core.api.Assertions.assertThatThrownBy;
import static org.mockito.Mockito.doThrow;
import static org.mockito.Mockito.never;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.when;

import com.universalcrawler.saas.audit.AuditService;
import com.universalcrawler.saas.billing.QuotaService;
import com.universalcrawler.saas.common.ApiException;
import com.universalcrawler.saas.common.CurrentUser;
import com.universalcrawler.saas.config.PythonIntelClient;
import java.util.Map;
import java.util.Optional;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.extension.ExtendWith;
import org.mockito.InjectMocks;
import org.mockito.Mock;
import org.mockito.junit.jupiter.MockitoExtension;
import org.springframework.http.HttpStatus;

/** campaign 单测：权重校验（与 Python resolve_weights 同规则）/ 触发匹配防重与配额。 */
@ExtendWith(MockitoExtension.class)
class CampaignServiceTest {

    @Mock
    private CampaignRepository campaignRepository;
    @Mock
    private PythonIntelClient pythonIntelClient;
    @Mock
    private QuotaService quotaService;
    @Mock
    private AuditService auditService;
    @InjectMocks
    private CampaignService campaignService;

    private final CurrentUser current = new CurrentUser(20L, 10L, "alice", "OWNER");

    private LeadCampaign campaign(String matchStatus) {
        LeadCampaign campaign = new LeadCampaign();
        campaign.setId(1L);
        campaign.setTenantId(10L);
        campaign.setCampaignName("测试活动");
        campaign.setMatchStatus(matchStatus);
        return campaign;
    }

    @Test
    void validWeightsAccepted() {
        assertThatCode(() -> CampaignService.validateScoringConfig(Map.of(
                "weights", Map.of("fit", 40, "intent", 30, "freshness", 20, "quality", 10))))
                .doesNotThrowAnyException();
        assertThatCode(() -> CampaignService.validateScoringConfig(Map.of())).doesNotThrowAnyException();
        assertThatCode(() -> CampaignService.validateScoringConfig(null)).doesNotThrowAnyException();
    }

    @Test
    void weightsMustSumTo100() {
        assertThatThrownBy(() -> CampaignService.validateScoringConfig(Map.of(
                "weights", Map.of("fit", 50, "intent", 40, "freshness", 5, "quality", 0))))
                .isInstanceOfSatisfying(ApiException.class,
                        ex -> assertThat(ex.getStatus())
                                .isEqualTo(HttpStatus.UNPROCESSABLE_ENTITY));
    }

    @Test
    void weightsMissingKeyRejected() {
        assertThatThrownBy(() -> CampaignService.validateScoringConfig(Map.of(
                "weights", Map.of("fit", 50, "intent", 50))))
                .isInstanceOf(ApiException.class);
    }

    @Test
    void weightsOutOfRangeRejected() {
        assertThatThrownBy(() -> CampaignService.validateScoringConfig(Map.of(
                "weights", Map.of("fit", 120, "intent", -20, "freshness", 50, "quality", 50))))
                .isInstanceOf(ApiException.class);
    }

    @Test
    void triggerMatchSuccessSetsQueued() {
        LeadCampaign campaign = campaign("idle");
        when(campaignRepository.findByIdAndTenantId(1L, 10L)).thenReturn(Optional.of(campaign));
        when(pythonIntelClient.triggerMatch(1L)).thenReturn(Map.of(
                "task_id", 99, "campaign_id", 1, "status", "queued"));

        var result = campaignService.triggerMatch(current, 1L);

        assertThat(result.get("status")).isEqualTo("queued");
        assertThat(campaign.getMatchStatus()).isEqualTo("queued");
        verify(quotaService).checkQuota(10L);
    }

    @Test
    void triggerMatchInProgress409() {
        when(campaignRepository.findByIdAndTenantId(1L, 10L))
                .thenReturn(Optional.of(campaign("running")));
        assertThatThrownBy(() -> campaignService.triggerMatch(current, 1L))
                .isInstanceOfSatisfying(ApiException.class,
                        ex -> assertThat(ex.getStatus()).isEqualTo(HttpStatus.CONFLICT));
        verify(pythonIntelClient, never()).triggerMatch(1L);
    }

    @Test
    void triggerMatchQuotaExceeded402() {
        when(campaignRepository.findByIdAndTenantId(1L, 10L))
                .thenReturn(Optional.of(campaign("completed")));
        doThrow(ApiException.paymentRequired("额度已用完")).when(quotaService).checkQuota(10L);
        assertThatThrownBy(() -> campaignService.triggerMatch(current, 1L))
                .isInstanceOfSatisfying(ApiException.class,
                        ex -> assertThat(ex.getStatus()).isEqualTo(HttpStatus.PAYMENT_REQUIRED));
        verify(pythonIntelClient, never()).triggerMatch(1L);
    }

    @Test
    void foreignTenantCampaign404() {
        when(campaignRepository.findByIdAndTenantId(1L, 10L)).thenReturn(Optional.empty());
        assertThatThrownBy(() -> campaignService.get(current, 1L))
                .isInstanceOfSatisfying(ApiException.class,
                        ex -> assertThat(ex.getStatus()).isEqualTo(HttpStatus.NOT_FOUND));
    }
}