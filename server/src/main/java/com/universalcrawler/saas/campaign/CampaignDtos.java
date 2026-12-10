package com.universalcrawler.saas.campaign;

import jakarta.validation.constraints.NotBlank;
import jakarta.validation.constraints.Size;
import java.util.List;
import java.util.Map;

/** campaign 模块请求 DTO。 */
public final class CampaignDtos {

    private CampaignDtos() {
    }

    public record CampaignUpsertRequest(
            @NotBlank @Size(max = 255) String campaignName,
            String productDescription,
            List<String> targetIndustries,
            List<String> targetRegions,
            Map<String, Object> targetCompanySize,
            Map<String, Object> customerProfile,
            Map<String, Object> scoringConfig) {
    }

    public record NlqParseRequest(@NotBlank @Size(max = 2000) String text) {
    }
}