"""解析器抽象基类：完全离线，仅接受 HTML 字符串与 final_url。"""

from abc import ABC, abstractmethod


class BaseParser(ABC):
    """所有解析器的基类。禁止发起任何网络请求。"""

    # 解析器版本标识（如 "article-v1"）
    parser_version: str = "base-v0"

    @abstractmethod
    def parse(self, html: str, url: str) -> dict | None:
        """解析 HTML，返回可直接通过 ParsedPageContent 校验的字典；失败返回 None。"""
        raise NotImplementedError
