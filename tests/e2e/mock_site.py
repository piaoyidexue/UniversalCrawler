"""E2E 靶场站点：本地轻量 HTTP 服务（标准库 http.server，无外部依赖）。

覆盖场景：
- 多级超链接文章页（验证 max_depth 与 CLOSESPIDER_PAGECOUNT）
- 302 站内重定向（验证 final_url 落地记录）
- 302 跳外域 / 内网云元数据（验证越界与 SSRF 拦截）
- 纯 JS 动态渲染 SPA 空壳（验证 auto 模式自动切换 Playwright）
- 含恶意 fetch 内网元数据的空壳页面（验证浏览器层 abort）
- /gkcx/api/ JSON 分页接口（验证 EolApiSpider 分页采集与 JSON 解析链路）
"""

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qsl, urlsplit

# 靶场服务只监听 127.0.0.1；E2E 测试通过 SSRF_ALLOWED_HOSTS 显式豁免

# JSON 接口模拟数据：45 条院校记录（按 page/size 分页，与 api.eol.cn 结构一致）
EOL_API_NUM_FOUND = 45


def article_html(n: int, links: str = "") -> str:
    return (
        f"<html><head><title>E2E 靶场文章 {n}</title></head>"
        f"<body><article><h1>E2E 靶场文章 {n}</h1>"
        f"<p>这是第 {n} 篇靶场文章的正文段落，包含足够多的文字内容用于验证"
        "端到端采集与离线解析全链路。</p>"
        "<p>第二段正文补充更多细节，确保正文提取器能够获得有效内容。</p>"
        f"</article>{links}</body></html>"
    )


INDEX_HTML = """
<html><head><title>E2E 靶场首页</title></head><body>
<h1>靶场导航</h1>
<ul>
  <li><a href="/article/1">文章一</a></li>
  <li><a href="/article/2">文章二</a></li>
  <li><a href="/redirect-internal">站内重定向</a></li>
  <li><a href="/redirect-external">跳外域</a></li>
  <li><a href="/redirect-metadata">跳内网元数据</a></li>
  <li><a href="/spa">SPA 动态页面</a></li>
  <li><a href="/malicious">恶意子请求页面</a></li>
</ul>
</body></html>
"""

SPA_HTML = """
<html><head><title>SPA 动态页面</title></head>
<body><div id="app"></div>
<script>
document.getElementById("app").innerHTML =
  "<h1>动态渲染正文标题</h1>" +
  "<p>这是 JS 动态渲染出的完整正文内容，用于验证 auto 模式自动切换 Playwright 渲染采集。</p>";
</script>
</body></html>
"""

MALICIOUS_HTML = """
<html><head><title>恶意子请求页面</title></head>
<body><div id="app"></div>
<script>
// 恶意子请求：目标为云元数据地址，必须被浏览器层 abort
fetch("http://169.254.169.254/latest/meta-data/");
// 正文同步渲染，避免依赖 abort 回调的竞态
document.getElementById("app").innerHTML =
  "<h1>恶意页正文标题</h1>" +
  "<p>这是包含恶意内网子请求页面的正文内容，用于验证浏览器层 SSRF 拦截。</p>";
</script>
</body></html>
"""

ROBOTS_TXT = "User-agent: *\nDisallow:\n"


class _Handler(BaseHTTPRequestHandler):
    """靶场路由处理器；记录请求路径供测试断言。"""

    server_version = "E2EMockSite/1.0"

    def log_message(self, fmt, *args):  # 静默访问日志
        return

    def _send(self, status: int, body: str, headers: dict | None = None) -> None:
        data = body.encode("utf-8")
        content_type = "text/html; charset=utf-8"
        if headers and "Content-Type" in headers:
            content_type = headers.pop("Content-Type")
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        for key, value in (headers or {}).items():
            self.send_header(key, value)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        self.server.request_log.append(self.path)

        # JSON 分页接口（模拟 api.eol.cn/gkcx/api/，按 page/size 返回 item + numFound）
        if self.path.startswith("/gkcx/api/?"):
            params = dict(parse_qsl(urlsplit(self.path).query, keep_blank_values=True))
            try:
                page = int(params.get("page", "1"))
                size = int(params.get("size", "20"))
            except ValueError:
                page, size = 1, 20
            start = (page - 1) * size
            items = [
                {"school_id": i, "name": f"EOL院校{i}", "province_name": "测试省"}
                for i in range(start, min(start + size, EOL_API_NUM_FOUND))
            ]
            body = json.dumps(
                {
                    "code": "0000",
                    "message": "成功",
                    "data": {"item": items, "numFound": EOL_API_NUM_FOUND},
                },
                ensure_ascii=False,
            )
            self._send(200, body, {"Content-Type": "application/json; charset=utf-8"})
            return

        if self.path == "/robots.txt":
            self._send(200, ROBOTS_TXT)
            return
        if self.path == "/":
            self._send(200, INDEX_HTML)
            return
        if self.path.startswith("/article/"):
            n = int(self.path.rsplit("/", 1)[1])
            links = ""
            if n == 1:
                links = '<a href="/deep/page">深层页面</a>'
            if n == 2:
                links = '<a href="/article/3">文章三</a>'
            self._send(200, article_html(n, links))
            return
        if self.path == "/deep/page":
            self._send(200, article_html(4, '<a href="/deep/page2">更深一层</a>'))
            return
        if self.path == "/deep/page2":
            self._send(200, article_html(5))
            return
        if self.path == "/redirect-internal":
            self._send(302, "", {"Location": "/article/3"})
            return
        if self.path == "/redirect-external":
            self._send(302, "", {"Location": "http://evil.example.org/steal"})
            return
        if self.path == "/redirect-metadata":
            self._send(302, "", {"Location": "http://169.254.169.254/latest/meta-data/"})
            return
        if self.path == "/spa":
            self._send(200, SPA_HTML)
            return
        if self.path == "/malicious":
            self._send(200, MALICIOUS_HTML)
            return
        self._send(404, "<html><body>not found</body></html>")


class MockSite:
    """线程化靶场服务：start() 监听随机端口，stop() 关闭。"""

    def __init__(self) -> None:
        self._server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
        self._server.request_log = []  # type: ignore[attr-defined]
        self._thread: threading.Thread | None = None

    @property
    def base_url(self) -> str:
        host, port = self._server.server_address[:2]
        return f"http://{host}:{port}"

    @property
    def request_log(self) -> list[str]:
        return self._server.request_log  # type: ignore[attr-defined]

    def start(self) -> None:
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._server.shutdown()
        self._server.server_close()
        if self._thread is not None:
            self._thread.join(timeout=5)
