package com.universalcrawler.saas.alert;

import com.universalcrawler.saas.audit.AuditService;
import com.universalcrawler.saas.common.ApiException;
import com.universalcrawler.saas.common.CurrentUser;
import com.universalcrawler.saas.common.PageResponse;
import jakarta.validation.constraints.NotBlank;
import jakarta.validation.constraints.Size;
import java.util.List;
import java.util.Map;
import java.util.Set;
import lombok.RequiredArgsConstructor;
import org.springframework.data.domain.PageRequest;
import org.springframework.data.domain.Sort;
import org.springframework.http.HttpStatus;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

/** 预警规则 CRUD（tenant 隔离）。 */
@Service
@RequiredArgsConstructor
public class AlertRuleService {

    private static final Set<String> RULE_TYPES =
            Set.of("company", "industry", "region", "keyword", "signal_type");
    private static final Set<String> NOTIFY_MODES = Set.of("realtime", "daily", "weekly");

    private final AlertRuleRepository ruleRepository;
    private final AuditService auditService;

    public record RuleUpsertRequest(
            @NotBlank @Size(max = 255) String ruleName,
            @NotBlank String ruleType,
            Map<String, Object> matchValue,
            List<String> signalTypes,
            String notifyMode,
            Boolean enabled) {
    }

    @Transactional
    public BizAlertRule create(CurrentUser current, RuleUpsertRequest request) {
        validate(request);
        BizAlertRule rule = new BizAlertRule();
        rule.setTenantId(current.tenantId());
        apply(rule, request);
        ruleRepository.save(rule);
        auditService.log(current, "alert.create", "rule:" + rule.getId(),
                Map.of("type", rule.getRuleType()));
        return rule;
    }

    @Transactional(readOnly = true)
    public PageResponse<BizAlertRule> list(CurrentUser current, int page, int size) {
        var pageable = PageRequest.of(Math.max(page - 1, 0), Math.min(Math.max(size, 1), 100),
                Sort.by(Sort.Direction.DESC, "id"));
        return PageResponse.of(ruleRepository.findByTenantId(current.tenantId(), pageable));
    }

    @Transactional
    public BizAlertRule update(CurrentUser current, long id, RuleUpsertRequest request) {
        validate(request);
        BizAlertRule rule = ruleRepository.findByIdAndTenantId(id, current.tenantId())
                .orElseThrow(() -> ApiException.notFound("规则不存在"));
        apply(rule, request);
        return rule;
    }

    @Transactional
    public void delete(CurrentUser current, long id) {
        BizAlertRule rule = ruleRepository.findByIdAndTenantId(id, current.tenantId())
                .orElseThrow(() -> ApiException.notFound("规则不存在"));
        ruleRepository.delete(rule);
        auditService.log(current, "alert.delete", "rule:" + id, Map.of());
    }

    private void apply(BizAlertRule rule, RuleUpsertRequest request) {
        rule.setRuleName(request.ruleName());
        rule.setRuleType(request.ruleType());
        rule.setMatchValue(request.matchValue() == null ? Map.of() : request.matchValue());
        rule.setSignalTypes(request.signalTypes() == null ? List.of() : request.signalTypes());
        rule.setNotifyMode(request.notifyMode() == null ? "realtime" : request.notifyMode());
        rule.setEnabled(request.enabled() == null || request.enabled());
    }

    private void validate(RuleUpsertRequest request) {
        if (!RULE_TYPES.contains(request.ruleType())) {
            throw new ApiException(HttpStatus.UNPROCESSABLE_ENTITY,
                    "rule_type 必须为 company/industry/region/keyword/signal_type");
        }
        if (request.notifyMode() != null && !NOTIFY_MODES.contains(request.notifyMode())) {
            throw new ApiException(HttpStatus.UNPROCESSABLE_ENTITY,
                    "notify_mode 必须为 realtime/daily/weekly");
        }
    }
}