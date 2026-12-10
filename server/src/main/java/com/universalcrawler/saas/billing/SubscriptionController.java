package com.universalcrawler.saas.billing;

import com.universalcrawler.saas.common.CurrentUser;
import java.util.Map;
import lombok.RequiredArgsConstructor;
import org.springframework.security.core.annotation.AuthenticationPrincipal;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RestController;

@RestController
@RequestMapping("/api/v1/subscription")
@RequiredArgsConstructor
public class SubscriptionController {

    private final QuotaService quotaService;

    @GetMapping
    public Map<String, Object> subscription(@AuthenticationPrincipal CurrentUser current) {
        return quotaService.subscription(current.tenantId());
    }
}