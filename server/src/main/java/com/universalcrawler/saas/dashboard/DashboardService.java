package com.universalcrawler.saas.dashboard;

import com.universalcrawler.saas.common.CurrentUser;
import com.universalcrawler.saas.company.CompanyRepository;
import com.universalcrawler.saas.company.CompanyService;
import com.universalcrawler.saas.lead.LeadFeedbackRepository;
import com.universalcrawler.saas.lead.SalesLeadRepository;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import lombok.RequiredArgsConstructor;
import org.springframework.data.domain.PageRequest;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

/** 情报驾驶舱：企业总量 / 行业分布 / 最新信号 / 线索等级与转化统计。 */
@Service
@RequiredArgsConstructor
public class DashboardService {

    private final CompanyRepository companyRepository;
    private final CompanyService companyService;
    private final SalesLeadRepository salesLeadRepository;
    private final LeadFeedbackRepository leadFeedbackRepository;

    @Transactional(readOnly = true)
    public Map<String, Object> overview(CurrentUser current) {
        List<Map<String, Object>> industries = companyRepository
                .industryDistribution(PageRequest.of(0, 10)).stream().map(row -> {
                    Map<String, Object> item = new LinkedHashMap<>();
                    item.put("industry_name", row[0]);
                    item.put("count", row[1]);
                    return item;
                }).toList();

        Map<String, Object> result = new LinkedHashMap<>();
        result.put("company_total", companyRepository.count());
        result.put("industry_distribution", industries);
        result.put("latest_signals", companyService.latestSignals(10));
        result.put("lead_level_distribution", toCountMap(
                salesLeadRepository.countByLevel(current.tenantId())));
        result.put("lead_status_distribution", toCountMap(
                salesLeadRepository.countByStatus(current.tenantId())));
        result.put("lead_total", salesLeadRepository.search(current.tenantId(), null, null, null,
                PageRequest.of(0, 1)).getTotalElements());
        result.put("converted_count",
                leadFeedbackRepository.countByTenantIdAndVerdict(current.tenantId(), "converted"));
        return result;
    }

    private static Map<String, Long> toCountMap(List<Object[]> rows) {
        Map<String, Long> result = new LinkedHashMap<>();
        for (Object[] row : rows) {
            result.put(row[0] == null ? "UNKNOWN" : row[0].toString(), ((Number) row[1]).longValue());
        }
        return result;
    }
}