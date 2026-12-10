package com.universalcrawler.saas.common;

/** JWT 解析后的当前登录主体（Authentication principal）。 */
public record CurrentUser(Long userId, Long tenantId, String username, String role) {
}