package com.universalcrawler.saas.config;

import com.universalcrawler.saas.common.CurrentUser;
import io.jsonwebtoken.Claims;
import io.jsonwebtoken.JwtException;
import io.jsonwebtoken.Jwts;
import io.jsonwebtoken.security.Keys;
import java.nio.charset.StandardCharsets;
import java.time.Duration;
import java.time.Instant;
import java.util.Date;
import javax.crypto.SecretKey;
import org.springframework.stereotype.Service;

/** JWT 签发与校验（jjwt 0.12 API，HS256）。 */
@Service
public class JwtService {

    private final SecretKey key;
    private final Duration ttl;

    public JwtService(SaasProperties properties) {
        byte[] secretBytes = properties.getJwt().getSecret().getBytes(StandardCharsets.UTF_8);
        if (secretBytes.length < 32) {
            throw new IllegalStateException("SAAS_JWT_SECRET 至少 32 字节");
        }
        this.key = Keys.hmacShaKeyFor(secretBytes);
        this.ttl = Duration.ofMinutes(properties.getJwt().getExpireMinutes());
    }

    public String generate(CurrentUser user) {
        Instant now = Instant.now();
        return Jwts.builder()
                .subject(String.valueOf(user.userId()))
                .claim("tenant_id", user.tenantId())
                .claim("username", user.username())
                .claim("role", user.role())
                .issuedAt(Date.from(now))
                .expiration(Date.from(now.plus(ttl)))
                .signWith(key)
                .compact();
    }

    /** 解析失败（过期/篡改/格式错误）返回 null，由过滤器按未认证处理。 */
    public CurrentUser parse(String token) {
        try {
            Claims claims = Jwts.parser().verifyWith(key).build()
                    .parseSignedClaims(token).getPayload();
            return new CurrentUser(
                    Long.valueOf(claims.getSubject()),
                    claims.get("tenant_id", Number.class).longValue(),
                    claims.get("username", String.class),
                    claims.get("role", String.class));
        } catch (JwtException | IllegalArgumentException | NullPointerException ex) {
            return null;
        }
    }

    public long ttlSeconds() {
        return ttl.toSeconds();
    }
}