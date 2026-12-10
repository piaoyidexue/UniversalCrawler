package com.universalcrawler.saas.billing;

import com.universalcrawler.saas.auth.BizTenant;
import com.universalcrawler.saas.auth.TenantRepository;
import com.universalcrawler.saas.common.ApiException;
import com.universalcrawler.saas.lead.SalesLeadRepository;
import java.time.LocalDate;
import java.time.OffsetDateTime;
import java.time.ZoneId;
import java.util.LinkedHashMap;
import java.util.Map;
import lombok.RequiredArgsConstructor;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

/**
 * 简化订阅配额：plan 月度线索额度 FREE 100 / PRO 1000 / ENTERPRISE 10000。
 * 触发匹配前校验当月用量，超限 402；无支付集成（v1）。
 */
@Service
@RequiredArgsConstructor
public class QuotaService {

    public static final Map<String, Integer> PLAN_QUOTAS =
            Map.of("FREE", 100, "PRO", 1000, "ENTERPRISE", 10000);

    private final TenantRepository tenantRepository;
    private final SalesLeadRepository salesLeadRepository;

    /** 校验当月额度，超限抛 402。 */
    @Transactional(readOnly = true)
    public void checkQuota(Long tenantId) {
        BizTenant tenant = tenantRepository.findById(tenantId)
                .orElseThrow(() -> ApiException.notFound("租户不存在"));
        int quota = PLAN_QUOTAS.getOrDefault(tenant.getPlan(), PLAN_QUOTAS.get("FREE"));
        long used = salesLeadRepository.countByTenantIdAndCreatedAtGreaterThanEqual(
                tenantId, monthStart());
        if (used >= quota) {
            throw ApiException.paymentRequired(
                    "本月线索额度已用完（" + used + "/" + quota + "），请升级套餐");
        }
    }

    /** 当前套餐与用量（Subscription 页）。 */
    @Transactional(readOnly = true)
    public Map<String, Object> subscription(Long tenantId) {
        BizTenant tenant = tenantRepository.findById(tenantId)
                .orElseThrow(() -> ApiException.notFound("租户不存在"));
        int quota = PLAN_QUOTAS.getOrDefault(tenant.getPlan(), PLAN_QUOTAS.get("FREE"));
        long used = salesLeadRepository.countByTenantIdAndCreatedAtGreaterThanEqual(
                tenantId, monthStart());
        Map<String, Object> result = new LinkedHashMap<>();
        result.put("plan", tenant.getPlan());
        result.put("monthly_quota", quota);
        result.put("used", used);
        result.put("remaining", Math.max(quota - used, 0));
        result.put("month", LocalDate.now().withDayOfMonth(1).toString());
        result.put("plan_quotas", PLAN_QUOTAS);
        return result;
    }

    static OffsetDateTime monthStart() {
        return LocalDate.now().withDayOfMonth(1).atStartOfDay(ZoneId.systemDefault())
                .toOffsetDateTime();
    }
}