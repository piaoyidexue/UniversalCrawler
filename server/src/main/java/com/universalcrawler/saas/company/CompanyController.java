package com.universalcrawler.saas.company;

import com.universalcrawler.saas.common.PageResponse;
import java.util.Map;
import lombok.RequiredArgsConstructor;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RequestParam;
import org.springframework.web.bind.annotation.RestController;

@RestController
@RequestMapping("/api/v1")
@RequiredArgsConstructor
public class CompanyController {

    private final CompanyService companyService;

    @GetMapping("/companies")
    public PageResponse<EnterpriseCompany> search(
            @RequestParam(required = false) String keyword,
            @RequestParam(name = "industry_code", required = false) String industryCode,
            @RequestParam(required = false) String province,
            @RequestParam(name = "business_status", required = false) String businessStatus,
            @RequestParam(defaultValue = "1") int page,
            @RequestParam(defaultValue = "20") int size) {
        return companyService.search(keyword, industryCode, province, businessStatus, page, size);
    }

    @GetMapping("/companies/{id}")
    public Map<String, Object> detail(@PathVariable long id) {
        return companyService.detail(id);
    }

    @GetMapping("/signals")
    public PageResponse<SignalFeedItem> signals(
            @RequestParam(name = "signal_type", required = false) String signalType,
            @RequestParam(required = false) String tier,
            @RequestParam(required = false) String province,
            @RequestParam(defaultValue = "1") int page,
            @RequestParam(defaultValue = "20") int size) {
        return companyService.signalFeed(signalType, tier, province, page, size);
    }
}