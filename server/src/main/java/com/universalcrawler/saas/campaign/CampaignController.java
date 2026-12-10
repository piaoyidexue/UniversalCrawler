package com.universalcrawler.saas.campaign;

import com.universalcrawler.saas.campaign.CampaignDtos.CampaignUpsertRequest;
import com.universalcrawler.saas.campaign.CampaignDtos.NlqParseRequest;
import com.universalcrawler.saas.common.CurrentUser;
import com.universalcrawler.saas.common.PageResponse;
import jakarta.validation.Valid;
import java.util.Map;
import lombok.RequiredArgsConstructor;
import org.springframework.http.HttpStatus;
import org.springframework.security.core.annotation.AuthenticationPrincipal;
import org.springframework.web.bind.annotation.DeleteMapping;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.PutMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RequestParam;
import org.springframework.web.bind.annotation.ResponseStatus;
import org.springframework.web.bind.annotation.RestController;

@RestController
@RequestMapping("/api/v1/campaigns")
@RequiredArgsConstructor
public class CampaignController {

    private final CampaignService campaignService;

    @PostMapping
    @ResponseStatus(HttpStatus.CREATED)
    public LeadCampaign create(@AuthenticationPrincipal CurrentUser current,
            @Valid @RequestBody CampaignUpsertRequest request) {
        return campaignService.create(current, request);
    }

    @GetMapping
    public PageResponse<LeadCampaign> list(@AuthenticationPrincipal CurrentUser current,
            @RequestParam(defaultValue = "1") int page,
            @RequestParam(defaultValue = "20") int size) {
        return campaignService.list(current, page, size);
    }

    @GetMapping("/{id}")
    public LeadCampaign get(@AuthenticationPrincipal CurrentUser current, @PathVariable long id) {
        return campaignService.get(current, id);
    }

    @PutMapping("/{id}")
    public LeadCampaign update(@AuthenticationPrincipal CurrentUser current, @PathVariable long id,
            @Valid @RequestBody CampaignUpsertRequest request) {
        return campaignService.update(current, id, request);
    }

    @DeleteMapping("/{id}")
    @ResponseStatus(HttpStatus.NO_CONTENT)
    public void delete(@AuthenticationPrincipal CurrentUser current, @PathVariable long id) {
        campaignService.delete(current, id);
    }

    @PostMapping("/{id}/match")
    @ResponseStatus(HttpStatus.ACCEPTED)
    public Map<String, Object> triggerMatch(@AuthenticationPrincipal CurrentUser current,
            @PathVariable long id) {
        return campaignService.triggerMatch(current, id);
    }

    @PostMapping("/nlq-parse")
    public Map<String, Object> parseNlq(@Valid @RequestBody NlqParseRequest request) {
        return campaignService.parseNlq(request.text());
    }
}