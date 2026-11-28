"""鉴权拦截与 SSRF 种子防护接口测试（T6.15）。

覆盖：
- 未携带 Token 的业务接口一律 401（统一错误体）；
- 登录签发 JWT；错误账密 401（不区分用户不存在/密码错误，防枚举）；
- 创建任务的 seed_urls 强制 SSRF 校验：私网/环回/链路本地/元数据地址一律 400。
"""

from httpx import AsyncClient


async def test_requires_auth(client: AsyncClient) -> None:
    """未携带 Token 访问业务接口返回 401 + 统一错误体。"""
    for path in ("/api/v1/tasks", "/api/v1/pages", "/api/v1/contents", "/api/v1/system/workers"):
        resp = await client.get(path)
        assert resp.status_code == 401, f"{path} -> {resp.status_code}"
        body = resp.json()
        assert body["code"] == "HTTP_401"
        assert "message" in body


async def test_invalid_token_rejected(client: AsyncClient) -> None:
    """伪造/篡改 Token 一律 401。"""
    resp = await client.get(
        "/api/v1/tasks", headers={"Authorization": "Bearer forged.invalid.token"}
    )
    assert resp.status_code == 401


async def test_login_ok(client: AsyncClient) -> None:
    """正确账密登录返回 JWT 与过期时间。"""
    from crawler.core.config import settings

    resp = await client.post(
        "/api/v1/auth/login",
        json={"username": settings.admin_username, "password": settings.admin_password},
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["access_token"]
    assert data["token_type"] == "bearer"
    assert data["expires_at"]


async def test_login_wrong_password(client: AsyncClient) -> None:
    """错误密码 401（与用户不存在同文案，防账号枚举）。"""
    resp = await client.post(
        "/api/v1/auth/login",
        json={"username": "admin", "password": "definitely_wrong_password"},
    )
    assert resp.status_code == 401
    assert "invalid" in resp.json()["message"].lower()


async def test_login_missing_fields(client: AsyncClient) -> None:
    """缺字段请求 422。"""
    resp = await client.post("/api/v1/auth/login", json={"username": "admin"})
    assert resp.status_code == 422


async def test_ssrf_private_ip_blocked(client: AsyncClient, auth_headers: dict) -> None:
    """私网 IP 种子一律 400（SSRF 拦截）。"""
    for seed in (
        "http://10.0.0.1/internal",
        "http://192.168.1.1/admin",
        "http://172.16.0.5/",
    ):
        resp = await client.post(
            "/api/v1/tasks",
            headers=auth_headers,
            json={"task_name": "it_ssrf_blocked", "seed_urls": [seed]},
        )
        assert resp.status_code == 400, f"{seed} -> {resp.status_code}"
        assert "SSRF" in resp.json()["message"]


async def test_ssrf_loopback_metadata_blocked(client: AsyncClient, auth_headers: dict) -> None:
    """环回与云元数据地址一律 400。"""
    for seed in ("http://127.0.0.1:8000/", "http://169.254.169.254/latest/meta-data/"):
        resp = await client.post(
            "/api/v1/tasks",
            headers=auth_headers,
            json={"task_name": "it_ssrf_loopback", "seed_urls": [seed]},
        )
        assert resp.status_code == 400, f"{seed} -> {resp.status_code}"
        assert "SSRF" in resp.json()["message"]


async def test_ssrf_non_http_scheme_rejected(client: AsyncClient, auth_headers: dict) -> None:
    """非 http/https 协议种子被拒绝（422/400 均可，绝不放行）。"""
    resp = await client.post(
        "/api/v1/tasks",
        headers=auth_headers,
        json={"task_name": "it_ssrf_scheme", "seed_urls": ["file:///etc/passwd"]},
    )
    assert resp.status_code in (400, 422)


async def test_public_seed_accepted(client: AsyncClient, auth_headers: dict) -> None:
    """公网合法种子创建成功（外网不可达时此用例由环境决定，失败即跳过）。"""
    resp = await client.post(
        "/api/v1/tasks",
        headers=auth_headers,
        json={"task_name": "it_public_seed", "seed_urls": ["https://example.com/"]},
    )
    if resp.status_code == 201:
        data = resp.json()
        assert data["task_status"] == "pending"
        assert data["normalized_seeds"] == ["https://example.com/"]
    else:
        assert resp.status_code in (400, 422), resp.text  # DNS 失败等环境问题
