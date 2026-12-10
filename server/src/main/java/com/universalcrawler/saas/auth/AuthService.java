package com.universalcrawler.saas.auth;

import com.universalcrawler.saas.audit.AuditService;
import com.universalcrawler.saas.auth.AuthDtos.AuthResponse;
import com.universalcrawler.saas.auth.AuthDtos.LoginRequest;
import com.universalcrawler.saas.auth.AuthDtos.MeResponse;
import com.universalcrawler.saas.auth.AuthDtos.RegisterRequest;
import com.universalcrawler.saas.auth.AuthDtos.TenantInfo;
import com.universalcrawler.saas.auth.AuthDtos.UserInfo;
import com.universalcrawler.saas.common.ApiException;
import com.universalcrawler.saas.common.CurrentUser;
import com.universalcrawler.saas.config.JwtService;
import java.util.Map;
import lombok.RequiredArgsConstructor;
import org.springframework.security.crypto.password.PasswordEncoder;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

/** 注册（建 tenant + OWNER 用户）/ 登录（BCrypt + JWT）/ me。 */
@Service
@RequiredArgsConstructor
public class AuthService {

    private final TenantRepository tenantRepository;
    private final UserRepository userRepository;
    private final PasswordEncoder passwordEncoder;
    private final JwtService jwtService;
    private final AuditService auditService;

    @Transactional
    public AuthResponse register(RegisterRequest request) {
        if (userRepository.existsByUsername(request.username())) {
            throw ApiException.conflict("用户名已存在");
        }
        BizTenant tenant = new BizTenant();
        tenant.setName(request.tenantName());
        tenant.setPlan("FREE");
        tenantRepository.save(tenant);

        BizUser user = new BizUser();
        user.setTenantId(tenant.getId());
        user.setUsername(request.username());
        user.setPasswordHash(passwordEncoder.encode(request.password()));
        user.setDisplayName(request.displayName());
        user.setRole("OWNER");
        userRepository.save(user);

        auditService.log(null, "auth.register", "user:" + user.getId(),
                Map.of("tenant_id", tenant.getId(), "username", user.getUsername()));
        return buildAuthResponse(user, tenant);
    }

    @Transactional(readOnly = true)
    public AuthResponse login(LoginRequest request) {
        BizUser user = userRepository.findByUsername(request.username())
                .orElseThrow(() -> ApiException.unauthorized("用户名或密码错误"));
        if (!passwordEncoder.matches(request.password(), user.getPasswordHash())) {
            throw ApiException.unauthorized("用户名或密码错误");
        }
        BizTenant tenant = tenantRepository.findById(user.getTenantId())
                .orElseThrow(() -> ApiException.unauthorized("租户不存在"));
        return buildAuthResponse(user, tenant);
    }

    @Transactional(readOnly = true)
    public MeResponse me(CurrentUser current) {
        BizUser user = userRepository.findById(current.userId())
                .orElseThrow(() -> ApiException.unauthorized("用户不存在"));
        BizTenant tenant = tenantRepository.findById(user.getTenantId())
                .orElseThrow(() -> ApiException.unauthorized("租户不存在"));
        return new MeResponse(UserInfo.of(user), TenantInfo.of(tenant));
    }

    private AuthResponse buildAuthResponse(BizUser user, BizTenant tenant) {
        CurrentUser principal = new CurrentUser(user.getId(), tenant.getId(),
                user.getUsername(), user.getRole());
        String token = jwtService.generate(principal);
        return new AuthResponse(token, "bearer", jwtService.ttlSeconds(),
                UserInfo.of(user), TenantInfo.of(tenant));
    }
}