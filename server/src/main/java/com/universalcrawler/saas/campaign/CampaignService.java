package com.universalcrawler.saas.campaign;

import com.universalcrawler.saas.audit.AuditService;
import com.universalcrawler.saas.billing.QuotaService;
import com.universalcrawler.saas.campaign.CampaignDtos.CampaignUpsertRequest;
import com.universalcrawler.saas.common.ApiException;
import com.universalcrawler.saas.common.CurrentUser;
import com.universalcrawler.saas.common.PageResponse;
import com.universalcrawler.saas.config.PythonIntelClient;
import java.util.List;
import java.util.Map;
import java.util.Set;
import lombok.RequiredArgsConstructor;
import org.springframework.data.domain.PageRequest;
import org.springframework.data.domain.Sort;
import org.springframework.http.HttpStatus;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

/** 获客活动 CRUD（tenant 隔离）+ 触发匹配（配额校验 → Python 内部 API）。 */
@Service
@RequiredArgsConstructor
public class CampaignService {

    private static final Set<String> WEIGHT_KEYS = Set.of("fit", "intent", "freshness", "quality");
    private static final Set<String> MATCH_IN_PROGRESS = Set.of("queued", "running");

    private final CampaignRepository campaignRepository;
    private final PythonIntelClient pythonIntelClient;
    private final QuotaService quotaService;
    private final AuditService auditService;

    @Transactional
    public LeadCampaign create(CurrentUser current, CampaignUpsertRequest request) {
        validateScoringConfig(request.scoringConfig());
        LeadCampaign campaign = new LeadCampaign();
        campaign.setTenantId(current.tenantId());
        apply(campaign, request);
        campaignRepository.save(campaign);
        auditService.log(current, "campaign.create", "campaign:" + campaign.getId(),
                Map.of("name", campaign.getCampaignName()));
        return campaign;
    }

    @Transactional(readOnly = true)
    public PageResponse<LeadCampaign> list(CurrentUser current, int page, int size) {
        var pageable = PageRequest.of(Math.max(page - 1, 0), Math.min(Math.max(size, 1), 100),
                Sort.by(Sort.Direction.DESC, "id"));
        return PageResponse.of(campaignRepository.findByTenantId(current.tenantId(), pageable));
    }

    @Transactional(readOnly = true)
    public LeadCampaign get(CurrentUser current, long id) {
        return campaignRepository.findByIdAndTenantId(id, current.tenantId())
                .orElseThrow(() -> ApiException.notFound("活动不存在"));
    }

    @Transactional
    public LeadCampaign update(CurrentUser current, long id, CampaignUpsertRequest request) {
        validateScoringConfig(request.scoringConfig());
        LeadCampaign campaign = get(current, id);
        apply(campaign, request);
        return campaign;
    }

    @Transactional
    public void delete(CurrentUser current, long id) {
        LeadCampaign campaign = get(current, id);
        campaignRepository.delete(campaign);
        auditService.log(current, "campaign.delete", "campaign:" + id, Map.of());
    }

    /**
     * 触发匹配：配额校验（402）→ 在队防重（409）→ Python 入队（202）。
     * match_status 由 Python 侧回写，前端轮询 GET /campaigns/{id}。
     */
    @Transactional
    public Map<String, Object> triggerMatch(CurrentUser current, long id) {
        LeadCampaign campaign = get(current, id);
        if (MATCH_IN_PROGRESS.contains(campaign.getMatchStatus())) {
            throw ApiException.conflict("匹配任务进行中（" + campaign.getMatchStatus() + "）");
        }
        quotaService.checkQuota(current.tenantId());
        Map<String, Object> result = pythonIntelClient.triggerMatch(id);
        // 本地先行标记 queued，避免 Python 回写前的轮询空窗
        campaign.setMatchStatus("queued");
        campaign.setMatchError(null);
        auditService.log(current, "campaign.match", "campaign:" + id, Map.of());
        return result;
    }

    @Transactional(readOnly = true)
    public Map<String, Object> parseNlq(String text) {
        return pythonIntelClient.parseNlq(text);
    }

    private void apply(LeadCampaign campaign, CampaignUpsertRequest request) {
        campaign.setCampaignName(request.campaignName());
        campaign.setProductDescription(request.productDescription());
        campaign.setTargetIndustries(orEmpty(request.targetIndustries()));
        campaign.setTargetRegions(orEmpty(request.targetRegions()));
        campaign.setTargetCompanySize(orEmpty(request.targetCompanySize()));
        campaign.setCustomerProfile(orEmpty(request.customerProfile()));
        campaign.setScoringConfig(orEmpty(request.scoringConfig()));
    }

    /** 与 Python resolve_weights 同规则：weights 四键齐全、整数 0~100、和为 100。 */
    static void validateScoringConfig(Map<String, Object> scoringConfig) {
        if (scoringConfig == null || !(scoringConfig.get("weights") instanceof Map<?, ?> weights)) {
            return;
        }
        if (!weights.keySet().equals(WEIGHT_KEYS)) {
            throw new ApiException(HttpStatus.UNPROCESSABLE_ENTITY,
                    "scoring_config.weights 必须包含 fit/intent/freshness/quality");
        }
        int sum = 0;
        for (Object value : weights.values()) {
            if (!(value instanceof Number number) || number.doubleValue() != number.intValue()
                    || number.intValue() < 0 || number.intValue() > 100) {
                throw new ApiException(HttpStatus.UNPROCESSABLE_ENTITY,
                        "权重必须为 0~100 整数: " + value);
            }
            sum += number.intValue();
        }
        if (sum != 100) {
            throw new ApiException(HttpStatus.UNPROCESSABLE_ENTITY, "权重之和必须为 100");
        }
    }

    private static List<String> orEmpty(List<String> value) {
        return value == null ? List.of() : value;
    }

    private static Map<String, Object> orEmpty(Map<String, Object> value) {
        return value == null ? Map.of() : value;
    }
}