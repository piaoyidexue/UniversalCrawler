package com.universalcrawler.saas.auth;

import jakarta.validation.constraints.NotBlank;
import jakarta.validation.constraints.Pattern;
import jakarta.validation.constraints.Size;

/** auth 模块请求/响应 DTO。 */
public final class AuthDtos {

    private AuthDtos() {
    }

    public record RegisterRequest(
            @NotBlank @Size(max = 255) String tenantName,
            @NotBlank @Size(min = 3, max = 64)
            @Pattern(regexp = "^[a-zA-Z0-9_@.\\-]+$", message = "仅允许字母数字及 _@.-") String username,
            @NotBlank @Size(min = 8, max = 128) String password,
            @Size(max = 100) String displayName) {
    }

    public record LoginRequest(@NotBlank String username, @NotBlank String password) {
    }

    public record UserInfo(Long id, Long tenantId, String username, String displayName, String role) {
        static UserInfo of(BizUser user) {
            return new UserInfo(user.getId(), user.getTenantId(), user.getUsername(),
                    user.getDisplayName(), user.getRole());
        }
    }

    public record TenantInfo(Long id, String name, String plan) {
        static TenantInfo of(BizTenant tenant) {
            return new TenantInfo(tenant.getId(), tenant.getName(), tenant.getPlan());
        }
    }

    public record AuthResponse(String accessToken, String tokenType, long expiresIn,
            UserInfo user, TenantInfo tenant) {
    }

    public record MeResponse(UserInfo user, TenantInfo tenant) {
    }
}