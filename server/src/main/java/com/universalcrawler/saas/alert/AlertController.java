package com.universalcrawler.saas.alert;

import com.universalcrawler.saas.alert.AlertRuleService.RuleUpsertRequest;
import com.universalcrawler.saas.common.CurrentUser;
import com.universalcrawler.saas.common.PageResponse;
import jakarta.validation.Valid;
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
@RequestMapping("/api/v1/alerts")
@RequiredArgsConstructor
public class AlertController {

    private final AlertRuleService alertRuleService;

    @PostMapping
    @ResponseStatus(HttpStatus.CREATED)
    public BizAlertRule create(@AuthenticationPrincipal CurrentUser current,
            @Valid @RequestBody RuleUpsertRequest request) {
        return alertRuleService.create(current, request);
    }

    @GetMapping
    public PageResponse<BizAlertRule> list(@AuthenticationPrincipal CurrentUser current,
            @RequestParam(defaultValue = "1") int page,
            @RequestParam(defaultValue = "20") int size) {
        return alertRuleService.list(current, page, size);
    }

    @PutMapping("/{id}")
    public BizAlertRule update(@AuthenticationPrincipal CurrentUser current, @PathVariable long id,
            @Valid @RequestBody RuleUpsertRequest request) {
        return alertRuleService.update(current, id, request);
    }

    @DeleteMapping("/{id}")
    @ResponseStatus(HttpStatus.NO_CONTENT)
    public void delete(@AuthenticationPrincipal CurrentUser current, @PathVariable long id) {
        alertRuleService.delete(current, id);
    }
}