package com.universalcrawler.saas.common;

import java.util.List;
import org.springframework.data.domain.Page;

/** 统一分页响应（与 Python 侧列表接口 {items,total,page,size} 风格一致）。 */
public record PageResponse<T>(List<T> items, long total, int page, int size) {

    public static <T> PageResponse<T> of(Page<T> page) {
        // Spring Data 页码 0 基，对外统一 1 基
        return new PageResponse<>(page.getContent(), page.getTotalElements(),
                page.getNumber() + 1, page.getSize());
    }

    public static <T, R> PageResponse<R> of(Page<T> page, java.util.function.Function<T, R> mapper) {
        return new PageResponse<>(page.getContent().stream().map(mapper).toList(),
                page.getTotalElements(), page.getNumber() + 1, page.getSize());
    }
}