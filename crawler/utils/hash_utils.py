"""哈希工具：SHA-256 文本与字节摘要（十六进制小写）。"""

import hashlib


def sha256_bytes(data: bytes) -> str:
    """计算字节数据的 SHA-256 摘要，返回 64 位小写十六进制字符串。"""
    return hashlib.sha256(data).hexdigest()


def sha256_text(text: str, encoding: str = "utf-8") -> str:
    """计算文本的 SHA-256 摘要（先按指定编码转为字节）。"""
    return sha256_bytes(text.encode(encoding))
