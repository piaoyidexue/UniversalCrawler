package com.universalcrawler.saas.company;

import com.universalcrawler.saas.common.ApiException;
import com.universalcrawler.saas.common.PageResponse;
import java.time.OffsetDateTime;
import java.util.List;
import java.util.Map;
import lombok.RequiredArgsConstructor;
import org.springframework.data.domain.PageRequest;
import org.springframework.data.domain.Sort;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

/** 企业库只读查询：搜索 / 详情（画像+产品+信号时间线+来源追溯）/ 信号流。 */
@Service
@RequiredArgsConstructor
public class CompanyService {

    private final CompanyRepository companyRepository;
    private final ProductRepository productRepository;
    private final SignalRepository signalRepository;
    private final SourceRecordRepository sourceRecordRepository;

    @Transactional(readOnly = true)
    public PageResponse<EnterpriseCompany> search(String keyword, String industryCode,
            String province, String businessStatus, int page, int size) {
        var pageable = PageRequest.of(Math.max(page - 1, 0), Math.min(Math.max(size, 1), 100),
                Sort.by(Sort.Direction.DESC, "id"));
        String keywordValue = blankToNull(keyword);
        String keywordPattern = keywordValue == null ? null : "%" + keywordValue + "%";
        return PageResponse.of(companyRepository.search(
                keywordPattern, blankToNull(industryCode),
                blankToNull(province), blankToNull(businessStatus), pageable));
    }

    @Transactional(readOnly = true)
    public Map<String, Object> detail(long id) {
        EnterpriseCompany company = companyRepository.findById(id)
                .orElseThrow(() -> ApiException.notFound("企业不存在"));
        List<CompanySourceRecord> sources = sourceRecordRepository
                .findByCompanyIdOrderByFetchedAtDesc(id, PageRequest.of(0, 20));
        // 来源追溯瘦身：不带 raw_content 大字段
        List<Map<String, Object>> sourceItems = sources.stream().map(r -> {
            Map<String, Object> item = new java.util.LinkedHashMap<>();
            item.put("id", r.getId());
            item.put("source_code", r.getSourceCode());
            item.put("external_id", r.getExternalId());
            item.put("source_url", r.getSourceUrl());
            item.put("content_type", r.getContentType());
            item.put("crawl_page_id", r.getCrawlPageId());
            item.put("published_at", r.getPublishedAt());
            item.put("fetched_at", r.getFetchedAt());
            item.put("license_reference", r.getLicenseReference());
            return item;
        }).toList();
        return Map.of(
                "company", company,
                "products", productRepository.findByCompanyIdOrderByIdAsc(id),
                "signals", signalRepository.findTop50ByCompanyIdOrderByDetectedAtDesc(id),
                "sources", sourceItems);
    }

    @Transactional(readOnly = true)
    public PageResponse<SignalFeedItem> signalFeed(String signalType, String tier,
            String province, int page, int size) {
        var pageable = PageRequest.of(Math.max(page - 1, 0), Math.min(Math.max(size, 1), 100));
        return PageResponse.of(signalRepository.feed(
                blankToNull(signalType), blankToNull(tier), blankToNull(province), pageable));
    }

    private static String blankToNull(String value) {
        return value == null || value.isBlank() ? null : value.trim();
    }

    /** 供 dashboard 复用：最新信号（带企业名）。 */
    @Transactional(readOnly = true)
    public List<Map<String, Object>> latestSignals(int limit) {
        return signalRepository.feed(null, null, null, PageRequest.of(0, limit))
                .getContent().stream().map(item -> {
                    Map<String, Object> m = new java.util.LinkedHashMap<>();
                    m.put("signal_id", item.signalId());
                    m.put("company_id", item.companyId());
                    m.put("company_name", item.companyName());
                    m.put("signal_type", item.signalType());
                    m.put("signal_tier", item.signalTier());
                    m.put("signal_title", item.signalTitle());
                    m.put("detected_at", item.detectedAt());
                    return m;
                }).toList();
    }

    /** 供 dashboard 复用：信号水位（最新 detected_at）。 */
    @Transactional(readOnly = true)
    public OffsetDateTime latestDetectedAt() {
        return signalRepository.findTop10ByOrderByDetectedAtDesc().stream()
                .findFirst().map(CompanySignal::getDetectedAt).orElse(null);
    }
}