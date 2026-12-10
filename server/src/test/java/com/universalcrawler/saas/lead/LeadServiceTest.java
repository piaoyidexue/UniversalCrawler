package com.universalcrawler.saas.lead;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.when;

import com.universalcrawler.saas.audit.AuditService;
import com.universalcrawler.saas.common.ApiException;
import com.universalcrawler.saas.common.CurrentUser;
import com.universalcrawler.saas.company.CompanyRepository;
import java.util.Optional;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.extension.ExtendWith;
import org.mockito.InjectMocks;
import org.mockito.Mock;
import org.mockito.junit.jupiter.MockitoExtension;
import org.springframework.http.HttpStatus;

/** 线索状态机与反馈单测（含租户隔离 404）。 */
@ExtendWith(MockitoExtension.class)
class LeadServiceTest {

    @Mock
    private SalesLeadRepository leadRepository;
    @Mock
    private LeadEvidenceRepository evidenceRepository;
    @Mock
    private LeadFeedbackRepository feedbackRepository;
    @Mock
    private CompanyRepository companyRepository;
    @Mock
    private AuditService auditService;
    @InjectMocks
    private LeadService leadService;

    private final CurrentUser current = new CurrentUser(20L, 10L, "alice", "OWNER");

    private SalesLead lead(String status) {
        SalesLead lead = new SalesLead();
        lead.setId(1L);
        lead.setTenantId(10L);
        lead.setCampaignId(2L);
        lead.setCompanyId(3L);
        lead.setLeadStatus(status);
        return lead;
    }

    @Test
    void newToContactedSetsTimestamps() {
        SalesLead lead = lead("NEW");
        when(leadRepository.findByIdAndTenantId(1L, 10L)).thenReturn(Optional.of(lead));
        SalesLead updated = leadService.changeStatus(current, 1L, "CONTACTED");
        assertThat(updated.getLeadStatus()).isEqualTo("CONTACTED");
        assertThat(updated.getAssignedAt()).isNotNull();
        assertThat(updated.getFollowedAt()).isNotNull();
    }

    @Test
    void contactedToQualifiedAllowed() {
        SalesLead lead = lead("CONTACTED");
        when(leadRepository.findByIdAndTenantId(1L, 10L)).thenReturn(Optional.of(lead));
        assertThat(leadService.changeStatus(current, 1L, "QUALIFIED").getLeadStatus())
                .isEqualTo("QUALIFIED");
    }

    @Test
    void newToQualifiedRejected409() {
        SalesLead lead = lead("NEW");
        when(leadRepository.findByIdAndTenantId(1L, 10L)).thenReturn(Optional.of(lead));
        assertThatThrownBy(() -> leadService.changeStatus(current, 1L, "QUALIFIED"))
                .isInstanceOfSatisfying(ApiException.class,
                        ex -> assertThat(ex.getStatus()).isEqualTo(HttpStatus.CONFLICT));
    }

    @Test
    void terminalStatesRejectAnyTransition() {
        for (String terminal : new String[] {"QUALIFIED", "DISQUALIFIED"}) {
            SalesLead lead = lead(terminal);
            when(leadRepository.findByIdAndTenantId(1L, 10L)).thenReturn(Optional.of(lead));
            assertThatThrownBy(() -> leadService.changeStatus(current, 1L, "CONTACTED"))
                    .isInstanceOf(ApiException.class);
        }
    }

    @Test
    void foreignTenantLead404() {
        when(leadRepository.findByIdAndTenantId(1L, 10L)).thenReturn(Optional.empty());
        assertThatThrownBy(() -> leadService.changeStatus(current, 1L, "CONTACTED"))
                .isInstanceOfSatisfying(ApiException.class,
                        ex -> assertThat(ex.getStatus()).isEqualTo(HttpStatus.NOT_FOUND));
    }

    @Test
    void feedbackValidVerdictSaved() {
        when(leadRepository.findByIdAndTenantId(1L, 10L)).thenReturn(Optional.of(lead("CONTACTED")));
        BizLeadFeedback feedback = leadService.feedback(current, 1L, "converted", "已成交");
        assertThat(feedback.getVerdict()).isEqualTo("converted");
        assertThat(feedback.getTenantId()).isEqualTo(10L);
        verify(feedbackRepository).save(any(BizLeadFeedback.class));
    }

    @Test
    void feedbackInvalidVerdict422() {
        when(leadRepository.findByIdAndTenantId(1L, 10L)).thenReturn(Optional.of(lead("NEW")));
        assertThatThrownBy(() -> leadService.feedback(current, 1L, "maybe", null))
                .isInstanceOfSatisfying(ApiException.class,
                        ex -> assertThat(ex.getStatus())
                                .isEqualTo(HttpStatus.UNPROCESSABLE_ENTITY));
    }
}