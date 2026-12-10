package com.universalcrawler.saas.lead;

import com.universalcrawler.saas.audit.AuditService;
import com.universalcrawler.saas.common.ApiException;
import com.universalcrawler.saas.common.CurrentUser;
import com.universalcrawler.saas.common.PageResponse;
import com.universalcrawler.saas.company.CompanyRepository;
import com.universalcrawler.saas.company.EnterpriseCompany;
import java.time.OffsetDateTime;
import java.util.LinkedHashMap;
import java.util.Map;
import java.util.Set;
import lombok.RequiredArgsConstructor;
import org.springframework.data.domain.PageRequest;
import org.springframework.data.domain.Sort;
import org.springframework.http.HttpStatus;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

/** 线索中心：列表 / 详情报告（证据链）/ 状态机流转 / 反馈。 */
@Service
@RequiredArgsConstructor
public class LeadService {

    /** 状态机：NEW→CONTACTED→QUALIFIED/DISQUALIFIED（NEW 可直接 DISQUALIFIED）。 */
    static final Map<String, Set<String>> TRANSITIONS = Map.of(
            "NEW", Set.of("CONTACTED", "DISQUALIFIED"),
            "CONTACTED", Set.of("QUALIFIED", "DISQUALIFIED"),
            "QUALIFIED", Set.of(),
            "DISQUALIFIED", Set.of());

    static final Set<String> VERDICTS = Set.of("useful", "useless", "converted");

    private final SalesLeadRepository leadRepository;
    private final LeadEvidenceRepository evidenceRepository;
    private final LeadFeedbackRepository feedbackRepository;
    private final CompanyRepository companyRepository;
    private final AuditService auditService;

    @Transactional(readOnly = true)
    public PageResponse<Map<String, Object>> list(CurrentUser current, Long campaignId,
            String leadLevel, String leadStatus, int page, int size) {
        var pageable = PageRequest.of(Math.max(page - 1, 0), Math.min(Math.max(size, 1), 100),
                Sort.by(Sort.Direction.DESC, "totalScore").and(Sort.by("id")));
        var result = leadRepository.search(current.tenantId(), campaignId,
                blankToNull(leadLevel), blankToNull(leadStatus), pageable);
        // 批量补企业名，避免 N+1
        var companyIds = result.getContent().stream().map(SalesLead::getCompanyId).toList();
        Map<Long, String> names = new LinkedHashMap<>();
        companyRepository.findAllById(companyIds)
                .forEach(c -> names.put(c.getId(), c.getCompanyName()));
        return PageResponse.of(result, lead -> {
            Map<String, Object> item = new LinkedHashMap<>();
            item.put("id", lead.getId());
            item.put("campaign_id", lead.getCampaignId());
            item.put("company_id", lead.getCompanyId());
            item.put("company_name", names.get(lead.getCompanyId()));
            item.put("fit_score", lead.getFitScore());
            item.put("intent_score", lead.getIntentScore());
            item.put("freshness_score", lead.getFreshnessScore());
            item.put("total_score", lead.getTotalScore());
            item.put("lead_level", lead.getLeadLevel());
            item.put("lead_status", lead.getLeadStatus());
            item.put("created_at", lead.getCreatedAt());
            item.put("followed_at", lead.getFollowedAt());
            return item;
        });
    }

    @Transactional(readOnly = true)
    public Map<String, Object> detail(CurrentUser current, long id) {
        SalesLead lead = getOwned(current, id);
        EnterpriseCompany company = companyRepository.findById(lead.getCompanyId()).orElse(null);
        Map<String, Object> result = new LinkedHashMap<>();
        result.put("lead", lead);
        result.put("company", company);
        result.put("report", lead.getAiAnalysis());
        result.put("evidence", evidenceRepository.findByLeadIdOrderByIdAsc(id));
        return result;
    }

    @Transactional
    public SalesLead changeStatus(CurrentUser current, long id, String targetStatus) {
        SalesLead lead = getOwned(current, id);
        Set<String> allowed = TRANSITIONS.getOrDefault(lead.getLeadStatus(), Set.of());
        if (!allowed.contains(targetStatus)) {
            throw new ApiException(HttpStatus.CONFLICT,
                    "非法状态流转: " + lead.getLeadStatus() + " -> " + targetStatus);
        }
        OffsetDateTime now = OffsetDateTime.now();
        lead.setLeadStatus(targetStatus);
        if (lead.getAssignedAt() == null) {
            lead.setAssignedAt(now);
        }
        lead.setFollowedAt(now);
        auditService.log(current, "lead.status", "lead:" + id, Map.of("status", targetStatus));
        return lead;
    }

    @Transactional
    public BizLeadFeedback feedback(CurrentUser current, long id, String verdict, String note) {
        SalesLead lead = getOwned(current, id);
        if (!VERDICTS.contains(verdict)) {
            throw new ApiException(HttpStatus.UNPROCESSABLE_ENTITY,
                    "verdict 必须为 useful/useless/converted");
        }
        BizLeadFeedback feedback = new BizLeadFeedback();
        feedback.setLeadId(lead.getId());
        feedback.setTenantId(current.tenantId());
        feedback.setVerdict(verdict);
        feedback.setNote(note);
        feedbackRepository.save(feedback);
        auditService.log(current, "lead.feedback", "lead:" + id, Map.of("verdict", verdict));
        return feedback;
    }

    SalesLead getOwned(CurrentUser current, long id) {
        return leadRepository.findByIdAndTenantId(id, current.tenantId())
                .orElseThrow(() -> ApiException.notFound("线索不存在"));
    }

    private static String blankToNull(String value) {
        return value == null || value.isBlank() ? null : value.trim();
    }
}