package com.universalcrawler.saas.config;

import java.util.List;
import lombok.Getter;
import lombok.Setter;
import org.springframework.boot.context.properties.ConfigurationProperties;

/** saas.* 配置项（env 注入见 application.yml）。 */
@Getter
@Setter
@ConfigurationProperties(prefix = "saas")
public class SaasProperties {

    private Jwt jwt = new Jwt();
    private List<String> corsOrigins = List.of();
    private Python python = new Python();
    private Alert alert = new Alert();

    @Getter
    @Setter
    public static class Jwt {
        private String secret;
        private long expireMinutes = 720;
    }

    @Getter
    @Setter
    public static class Python {
        private String baseUrl;
        private String serviceToken;
    }

    @Getter
    @Setter
    public static class Alert {
        private long scanFixedDelayMs = 300_000;
        private int initialLookbackDays = 7;
        private int maxSignalsPerScan = 5000;
    }
}