package com.universalcrawler.saas.config;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;

import com.universalcrawler.saas.common.CurrentUser;
import org.junit.jupiter.api.Test;

/** JWT 签发/解析/篡改/过期/短密钥。 */
class JwtServiceTest {

    private JwtService service(long expireMinutes) {
        SaasProperties properties = new SaasProperties();
        properties.getJwt().setSecret("unit_test_secret_at_least_32_bytes_long_ok");
        properties.getJwt().setExpireMinutes(expireMinutes);
        return new JwtService(properties);
    }

    @Test
    void roundTrip() {
        JwtService jwt = service(60);
        CurrentUser user = new CurrentUser(1L, 2L, "alice", "OWNER");
        CurrentUser parsed = jwt.parse(jwt.generate(user));
        assertThat(parsed).isEqualTo(user);
    }

    @Test
    void tamperedTokenReturnsNull() {
        JwtService jwt = service(60);
        String token = jwt.generate(new CurrentUser(1L, 2L, "alice", "OWNER"));
        assertThat(jwt.parse(token.substring(0, token.length() - 2) + "xx")).isNull();
        assertThat(jwt.parse("not-a-jwt")).isNull();
    }

    @Test
    void expiredTokenReturnsNull() {
        JwtService jwt = service(-1);
        String token = jwt.generate(new CurrentUser(1L, 2L, "alice", "OWNER"));
        assertThat(jwt.parse(token)).isNull();
    }

    @Test
    void foreignSecretReturnsNull() {
        String token = service(60).generate(new CurrentUser(1L, 2L, "alice", "OWNER"));
        SaasProperties other = new SaasProperties();
        other.getJwt().setSecret("another_secret_at_least_32_bytes_long_ok!!");
        assertThat(new JwtService(other).parse(token)).isNull();
    }

    @Test
    void shortSecretRejected() {
        SaasProperties properties = new SaasProperties();
        properties.getJwt().setSecret("too_short");
        assertThatThrownBy(() -> new JwtService(properties))
                .isInstanceOf(IllegalStateException.class);
    }
}