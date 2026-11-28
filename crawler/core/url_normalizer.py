"""URL 规范化：基于 w3lib.url.canonicalize_url，剔除跟踪参数、排序业务查询参数。

安全要求：禁止手写 `url.split("?")[0]` 丢弃所有查询参数（会破坏 `?id=1001` 等业务语义）。
"""

from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from w3lib.url import canonicalize_url

# 常见跟踪参数黑名单（大小写不敏感）
DEFAULT_TRACKING_PARAMS = {
    "utm_source",
    "utm_medium",
    "utm_campaign",
    "utm_term",
    "utm_content",
    "fbclid",
    "gclid",
    "spm",
    "from",
    "isappinstalled",
}

_DEFAULT_PORTS = {"http": 80, "https": 443}


def _strip_default_port(netloc: str, scheme: str) -> str:
    """剥离默认端口（w3lib 不做）：`example.com:443` -> `example.com`。

    兼容 IPv6 字面量（`[::1]:443`）与 userinfo（`user:pass@host:443`）。
    """
    host, sep, port_str = netloc.rpartition(":")
    if not sep or not port_str.isdigit():
        return netloc
    if int(port_str) == _DEFAULT_PORTS.get(scheme):
        return host
    return netloc


def normalize_url(url: str, extra_ignore_params: set[str] | None = None) -> str:
    """规范化 URL：

    1. `canonicalize_url(..., keep_fragments=False)` 处理大小写、默认端口、相对路径归一化；
    2. 剔除跟踪参数（默认黑名单 + 任务级追加参数），保留业务语义查询参数；
    3. 查询参数按键排序，保证参数顺序不同的 URL 归一为同一字符串。
    """
    canon = canonicalize_url(url, keep_fragments=False)
    parts = urlsplit(canon)
    netloc = _strip_default_port(parts.netloc, parts.scheme)

    if parts.query:
        ignore = DEFAULT_TRACKING_PARAMS | (extra_ignore_params or set())
        filtered_qs = [
            (k, v)
            for k, v in parse_qsl(parts.query, keep_blank_values=True)
            if k.lower() not in ignore
        ]
        filtered_qs.sort()
        query = urlencode(filtered_qs)
    else:
        query = ""

    path = parts.path or "/"
    return urlunsplit((parts.scheme, netloc, path, query, ""))
