package com.universalcrawler.saas.lead;

import com.universalcrawler.saas.audit.AuditService;
import com.universalcrawler.saas.common.CurrentUser;
import java.io.ByteArrayOutputStream;
import java.io.IOException;
import java.io.UncheckedIOException;
import java.util.List;
import java.util.Map;
import java.util.stream.Collectors;
import lombok.RequiredArgsConstructor;
import org.apache.poi.ss.usermodel.Row;
import org.apache.poi.ss.usermodel.Sheet;
import org.apache.poi.xssf.usermodel.XSSFWorkbook;
import org.springframework.data.domain.PageRequest;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

/** POI Excel 导出：线索名单 + 评分 + 首要证据链接（上限 5000 行）。 */
@Service
@RequiredArgsConstructor
public class LeadExportService {

    private static final int MAX_ROWS = 5000;
    private static final String[] HEADERS = {
        "线索ID", "企业名称", "统一社会信用代码", "行业", "省份",
        "总评分", "等级", "状态", "关键证据", "来源链接"
    };

    private final SalesLeadRepository leadRepository;
    private final LeadEvidenceRepository evidenceRepository;
    private final AuditService auditService;

    @Transactional(readOnly = true)
    public byte[] export(CurrentUser current, Long campaignId) {
        List<LeadExportRow> rows = leadRepository.findForExport(
                current.tenantId(), campaignId, PageRequest.of(0, MAX_ROWS));
        // 每线索取首条证据（批量查询后分组）
        Map<Long, LeadEvidence> firstEvidence = evidenceRepository
                .findByLeadIdInOrderByLeadIdAscIdAsc(rows.stream().map(LeadExportRow::leadId).toList())
                .stream().collect(Collectors.toMap(LeadEvidence::getLeadId, e -> e, (a, b) -> a));

        try (XSSFWorkbook workbook = new XSSFWorkbook();
                ByteArrayOutputStream out = new ByteArrayOutputStream()) {
            Sheet sheet = workbook.createSheet("销售线索");
            Row header = sheet.createRow(0);
            for (int i = 0; i < HEADERS.length; i++) {
                header.createCell(i).setCellValue(HEADERS[i]);
            }
            int rowIdx = 1;
            for (LeadExportRow row : rows) {
                LeadEvidence evidence = firstEvidence.get(row.leadId());
                Row line = sheet.createRow(rowIdx++);
                line.createCell(0).setCellValue(row.leadId() == null ? "" : String.valueOf(row.leadId()));
                line.createCell(1).setCellValue(nullSafe(row.companyName()));
                line.createCell(2).setCellValue(nullSafe(row.creditCode()));
                line.createCell(3).setCellValue(nullSafe(row.industryName()));
                line.createCell(4).setCellValue(nullSafe(row.province()));
                line.createCell(5).setCellValue(row.totalScore() == null ? "" : row.totalScore().toPlainString());
                line.createCell(6).setCellValue(nullSafe(row.leadLevel()));
                line.createCell(7).setCellValue(nullSafe(row.leadStatus()));
                line.createCell(8).setCellValue(evidence == null ? "" : nullSafe(evidence.getEvidenceTitle()));
                line.createCell(9).setCellValue(evidence == null ? "" : nullSafe(evidence.getSourceUrl()));
            }
            workbook.write(out);
            auditService.log(current, "lead.export", "campaign:" + campaignId,
                    Map.of("rows", rows.size()));
            return out.toByteArray();
        } catch (IOException ex) {
            throw new UncheckedIOException("Excel 导出失败", ex);
        }
    }

    private static String nullSafe(String value) {
        return value == null ? "" : value;
    }
}