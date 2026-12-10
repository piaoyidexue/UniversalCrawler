package com.universalcrawler.saas.lead;

import com.universalcrawler.saas.common.CurrentUser;
import com.universalcrawler.saas.common.PageResponse;
import jakarta.validation.constraints.NotBlank;
import jakarta.validation.constraints.Size;
import java.util.Map;
import lombok.RequiredArgsConstructor;
import org.springframework.http.HttpHeaders;
import org.springframework.http.MediaType;
import org.springframework.http.ResponseEntity;
import org.springframework.security.core.annotation.AuthenticationPrincipal;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RequestParam;
import org.springframework.web.bind.annotation.RestController;

@RestController
@RequestMapping("/api/v1/leads")
@RequiredArgsConstructor
public class LeadController {

    private final LeadService leadService;
    private final LeadExportService leadExportService;

    public record StatusRequest(@NotBlank String status) {
    }

    public record FeedbackRequest(@NotBlank String verdict, @Size(max = 2000) String note) {
    }

    @GetMapping
    public PageResponse<Map<String, Object>> list(@AuthenticationPrincipal CurrentUser current,
            @RequestParam(name = "campaign_id", required = false) Long campaignId,
            @RequestParam(name = "lead_level", required = false) String leadLevel,
            @RequestParam(name = "lead_status", required = false) String leadStatus,
            @RequestParam(defaultValue = "1") int page,
            @RequestParam(defaultValue = "20") int size) {
        return leadService.list(current, campaignId, leadLevel, leadStatus, page, size);
    }

    @GetMapping("/export")
    public ResponseEntity<byte[]> export(@AuthenticationPrincipal CurrentUser current,
            @RequestParam(name = "campaign_id", required = false) Long campaignId) {
        byte[] data = leadExportService.export(current, campaignId);
        return ResponseEntity.ok()
                .header(HttpHeaders.CONTENT_DISPOSITION,
                        "attachment; filename=\"leads.xlsx\"")
                .contentType(MediaType.parseMediaType(
                        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"))
                .body(data);
    }

    @GetMapping("/{id}")
    public Map<String, Object> detail(@AuthenticationPrincipal CurrentUser current,
            @PathVariable long id) {
        return leadService.detail(current, id);
    }

    @PostMapping("/{id}/status")
    public SalesLead changeStatus(@AuthenticationPrincipal CurrentUser current,
            @PathVariable long id, @jakarta.validation.Valid @RequestBody StatusRequest request) {
        return leadService.changeStatus(current, id, request.status());
    }

    @PostMapping("/{id}/feedback")
    public BizLeadFeedback feedback(@AuthenticationPrincipal CurrentUser current,
            @PathVariable long id, @jakarta.validation.Valid @RequestBody FeedbackRequest request) {
        return leadService.feedback(current, id, request.verdict(), request.note());
    }
}