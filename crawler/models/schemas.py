"""Pydantic v2 解析结果校验模型。

入库前的最后一道关卡：非法结构（confidence 越界、缺失 parser_version 等）直接拦截。
"""

import datetime as dt

from pydantic import BaseModel, ConfigDict, Field, field_validator

# 允许的页面类型
PAGE_TYPES = {
    "article",
    "product",
    "list",
    "generic",
    "unknown",
    "eol_json",
    "gk_news",
    "json_api",
    "ggzy_json",
    "ccgp_list",
    "ccgp_notice",
    "company_site",
}


class ParsedPageContent(BaseModel):
    """页面结构化解析结果（与 crawl_page_content 表对应）。"""

    model_config = ConfigDict(extra="forbid")

    page_type: str = Field(default="unknown", description="页面分类类型")
    confidence: float = Field(default=1.0, ge=0.0, le=1.0, description="分类置信度 [0,1]")
    title: str | None = None
    description: str | None = None
    content: str | None = None
    author: str | None = None
    publish_time: dt.datetime | None = None
    language: str | None = None
    metadata: dict = Field(default_factory=dict)
    parser_version: str = Field(..., description="解析器版本，如 article-v1")

    @field_validator("page_type")
    @classmethod
    def _check_page_type(cls, v: str) -> str:
        if v not in PAGE_TYPES:
            raise ValueError(f"invalid page_type: {v}")
        return v

    @field_validator("confidence")
    @classmethod
    def _check_confidence(cls, v: float) -> float:
        if not 0.0 <= v <= 1.0:
            raise ValueError(f"confidence out of range: {v}")
        return v
