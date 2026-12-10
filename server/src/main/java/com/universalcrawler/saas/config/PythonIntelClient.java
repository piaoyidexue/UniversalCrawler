package com.universalcrawler.saas.config;

import com.universalcrawler.saas.common.ApiException;
import java.time.Duration;
import java.util.Map;
import org.springframework.http.HttpStatus;
import org.springframework.http.client.SimpleClientHttpRequestFactory;
import org.springframework.stereotype.Component;
import org.springframework.web.client.RestClient;
import org.springframework.web.client.RestClientResponseException;

/**
 * Python 情报服务内部 REST 客户端（X-Service-Token 鉴权）。
 *
 * <p>POST /api/v1/internal/campaigns/{id}/match：入队匹配任务（202，幂等）；
 * POST /api/v1/internal/nlq/parse：自然语言→结构化筛选草稿。
 */
@Component
public class PythonIntelClient {

    private final RestClient restClient;

    public PythonIntelClient(SaasProperties properties) {
        SimpleClientHttpRequestFactory factory = new SimpleClientHttpRequestFactory();
        factory.setConnectTimeout(Duration.ofSeconds(5));
        factory.setReadTimeout(Duration.ofSeconds(30));
        this.restClient = RestClient.builder()
                .baseUrl(properties.getPython().getBaseUrl())
                .defaultHeader("X-Service-Token", properties.getPython().getServiceToken())
                .requestFactory(factory)
                .build();
    }

    @SuppressWarnings("unchecked")
    public Map<String, Object> triggerMatch(long campaignId) {
        try {
            return restClient.post()
                    .uri("/api/v1/internal/campaigns/{id}/match", campaignId)
                    .retrieve()
                    .body(Map.class);
        } catch (RestClientResponseException ex) {
            throw translate(ex, "触发匹配失败");
        } catch (Exception ex) {
            throw new ApiException(HttpStatus.BAD_GATEWAY, "情报服务不可达: " + ex.getMessage());
        }
    }

    @SuppressWarnings("unchecked")
    public Map<String, Object> parseNlq(String text) {
        try {
            return restClient.post()
                    .uri("/api/v1/internal/nlq/parse")
                    .body(Map.of("text", text))
                    .retrieve()
                    .body(Map.class);
        } catch (RestClientResponseException ex) {
            throw translate(ex, "NLQ 解析失败");
        } catch (Exception ex) {
            throw new ApiException(HttpStatus.BAD_GATEWAY, "情报服务不可达: " + ex.getMessage());
        }
    }

    private ApiException translate(RestClientResponseException ex, String prefix) {
        if (ex.getStatusCode().value() == 404) {
            return ApiException.notFound("活动不存在");
        }
        if (ex.getStatusCode().value() == 422) {
            return new ApiException(HttpStatus.UNPROCESSABLE_ENTITY, prefix + ": 参数校验失败");
        }
        return new ApiException(HttpStatus.BAD_GATEWAY,
                prefix + ": 情报服务返回 " + ex.getStatusCode().value());
    }
}