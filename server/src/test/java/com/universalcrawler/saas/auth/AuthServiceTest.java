package com.universalcrawler.saas.auth;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.Mockito.when;

import com.universalcrawler.saas.audit.AuditService;
import com.universalcrawler.saas.auth.AuthDtos.LoginRequest;
import com.universalcrawler.saas.auth.AuthDtos.RegisterRequest;
import com.universalcrawler.saas.common.ApiException;
import com.universalcrawler.saas.config.JwtService;
import com.universalcrawler.saas.config.SaasProperties;
import java.util.Optional;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.extension.ExtendWith;
import org.mockito.Mock;
import org.mockito.junit.jupiter.MockitoExtension;
import org.springframework.http.HttpStatus;
import org.springframework.security.crypto.bcrypt.BCryptPasswordEncoder;
import org.springframework.security.crypto.password.PasswordEncoder;

/** auth 服务单测：注册建 tenant+OWNER / 用户名冲突 / 登录校验。 */
@ExtendWith(MockitoExtension.class)
class AuthServiceTest {

    @Mock
    private TenantRepository tenantRepository;
    @Mock
    private UserRepository userRepository;
    @Mock
    private AuditService auditService;

    private final PasswordEncoder passwordEncoder = new BCryptPasswordEncoder();
    private AuthService authService;
    private JwtService jwtService;

    @BeforeEach
    void setUp() {
        SaasProperties properties = new SaasProperties();
        properties.getJwt().setSecret("unit_test_secret_at_least_32_bytes_long_ok");
        properties.getJwt().setExpireMinutes(60);
        jwtService = new JwtService(properties);
        authService = new AuthService(tenantRepository, userRepository, passwordEncoder,
                jwtService, auditService);
    }

    @Test
    void registerCreatesTenantAndOwner() {
        when(userRepository.existsByUsername("alice")).thenReturn(false);
        when(tenantRepository.save(any(BizTenant.class))).thenAnswer(inv -> {
            BizTenant tenant = inv.getArgument(0);
            tenant.setId(10L);
            return tenant;
        });
        when(userRepository.save(any(BizUser.class))).thenAnswer(inv -> {
            BizUser user = inv.getArgument(0);
            user.setId(20L);
            return user;
        });

        var response = authService.register(
                new RegisterRequest("甲公司", "alice", "password123", "Alice"));

        assertThat(response.tenant().id()).isEqualTo(10L);
        assertThat(response.tenant().plan()).isEqualTo("FREE");
        assertThat(response.user().role()).isEqualTo("OWNER");
        assertThat(response.user().tenantId()).isEqualTo(10L);
        assertThat(response.tokenType()).isEqualTo("bearer");
        // JWT 可解析回同一主体
        var principal = jwtService.parse(response.accessToken());
        assertThat(principal).isNotNull();
        assertThat(principal.userId()).isEqualTo(20L);
        assertThat(principal.tenantId()).isEqualTo(10L);
    }

    @Test
    void registerDuplicateUsername409() {
        when(userRepository.existsByUsername("alice")).thenReturn(true);
        assertThatThrownBy(() -> authService.register(
                new RegisterRequest("甲公司", "alice", "password123", null)))
                .isInstanceOfSatisfying(ApiException.class,
                        ex -> assertThat(ex.getStatus()).isEqualTo(HttpStatus.CONFLICT));
    }

    @Test
    void loginSuccess() {
        BizUser user = new BizUser();
        user.setId(20L);
        user.setTenantId(10L);
        user.setUsername("alice");
        user.setPasswordHash(passwordEncoder.encode("password123"));
        BizTenant tenant = new BizTenant();
        tenant.setId(10L);
        tenant.setName("甲公司");
        when(userRepository.findByUsername("alice")).thenReturn(Optional.of(user));
        when(tenantRepository.findById(10L)).thenReturn(Optional.of(tenant));

        var response = authService.login(new LoginRequest("alice", "password123"));
        assertThat(response.accessToken()).isNotBlank();
        assertThat(response.user().username()).isEqualTo("alice");
    }

    @Test
    void loginWrongPassword401() {
        BizUser user = new BizUser();
        user.setPasswordHash(passwordEncoder.encode("password123"));
        when(userRepository.findByUsername("alice")).thenReturn(Optional.of(user));
        assertThatThrownBy(() -> authService.login(new LoginRequest("alice", "wrongpass")))
                .isInstanceOfSatisfying(ApiException.class,
                        ex -> assertThat(ex.getStatus()).isEqualTo(HttpStatus.UNAUTHORIZED));
    }

    @Test
    void loginUnknownUser401() {
        when(userRepository.findByUsername("bob")).thenReturn(Optional.empty());
        assertThatThrownBy(() -> authService.login(new LoginRequest("bob", "password123")))
                .isInstanceOfSatisfying(ApiException.class,
                        ex -> assertThat(ex.getStatus()).isEqualTo(HttpStatus.UNAUTHORIZED));
    }
}