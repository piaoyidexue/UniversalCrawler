package com.universalcrawler.saas.billing;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatCode;
import static org.assertj.core.api.Assertions.assertThatThrownBy;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.ArgumentMatchers.eq;
import static org.mockito.Mockito.when;

import com.universalcrawler.saas.auth.BizTenant;
import com.universalcrawler.saas.auth.TenantRepository;
import com.universalcrawler.saas.common.ApiException;
import com.universalcrawler.saas.lead.SalesLeadRepository;
import java.util.Optional;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.extension.ExtendWith;
import org.mockito.InjectMocks;
import org.mockito.Mock;
import org.mockito.junit.jupiter.MockitoExtension;
import org.springframework.http.HttpStatus;

/** 配额单测：FREE/PRO 边界、超限 402、订阅用量。 */
@ExtendWith(MockitoExtension.class)
class QuotaServiceTest {

    @Mock
    private TenantRepository tenantRepository;
    @Mock
    private SalesLeadRepository salesLeadRepository;
    @InjectMocks
    private QuotaService quotaService;

    private BizTenant tenant(String plan) {
        BizTenant tenant = new BizTenant();
        tenant.setId(1L);
        tenant.setName("甲公司");
        tenant.setPlan(plan);
        return tenant;
    }

    @Test
    void freeBelowQuotaPasses() {
        when(tenantRepository.findById(1L)).thenReturn(Optional.of(tenant("FREE")));
        when(salesLeadRepository.countByTenantIdAndCreatedAtGreaterThanEqual(eq(1L), any()))
                .thenReturn(99L);
        assertThatCode(() -> quotaService.checkQuota(1L)).doesNotThrowAnyException();
    }

    @Test
    void freeAtQuota402() {
        when(tenantRepository.findById(1L)).thenReturn(Optional.of(tenant("FREE")));
        when(salesLeadRepository.countByTenantIdAndCreatedAtGreaterThanEqual(eq(1L), any()))
                .thenReturn(100L);
        assertThatThrownBy(() -> quotaService.checkQuota(1L))
                .isInstanceOfSatisfying(ApiException.class,
                        ex -> assertThat(ex.getStatus()).isEqualTo(HttpStatus.PAYMENT_REQUIRED));
    }

    @Test
    void proHigherQuota() {
        when(tenantRepository.findById(1L)).thenReturn(Optional.of(tenant("PRO")));
        when(salesLeadRepository.countByTenantIdAndCreatedAtGreaterThanEqual(eq(1L), any()))
                .thenReturn(500L);
        assertThatCode(() -> quotaService.checkQuota(1L)).doesNotThrowAnyException();
    }

    @Test
    void unknownPlanFallsBackToFree() {
        when(tenantRepository.findById(1L)).thenReturn(Optional.of(tenant("LEGACY")));
        when(salesLeadRepository.countByTenantIdAndCreatedAtGreaterThanEqual(eq(1L), any()))
                .thenReturn(100L);
        assertThatThrownBy(() -> quotaService.checkQuota(1L))
                .isInstanceOf(ApiException.class);
    }

    @Test
    void subscriptionReportsUsage() {
        when(tenantRepository.findById(1L)).thenReturn(Optional.of(tenant("ENTERPRISE")));
        when(salesLeadRepository.countByTenantIdAndCreatedAtGreaterThanEqual(eq(1L), any()))
                .thenReturn(120L);
        var result = quotaService.subscription(1L);
        assertThat(result.get("plan")).isEqualTo("ENTERPRISE");
        assertThat(result.get("monthly_quota")).isEqualTo(10000);
        assertThat(result.get("used")).isEqualTo(120L);
        assertThat(result.get("remaining")).isEqualTo(9880L);
    }
}