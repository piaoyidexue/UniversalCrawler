"""GitHub 资源索引项目适配器：Search API + README raw 拉取 → linkparse。

- config.queries 逐词搜索 repositories（sort=updated），since 转 pushed:> 过滤；
- README 经 GET /repos/{full_name}/readme（Accept: application/vnd.github.raw）
  官方接口拉取原文，不猜 raw.githubusercontent 分支；
- RES_GITHUB_TOKEN 可选：匿名 Search 10 req/min，token 提升限额。
"""

import datetime as dt
from collections.abc import AsyncIterator

import httpx

from crawler.core.config import settings
from crawler.resfinder.adapters.base import BaseResAdapter, UnifiedResource, resources_from_text
from crawler.resfinder.constants import ADAPTER_GITHUB


class GithubAdapter(BaseResAdapter):
    adapter_type = ADAPTER_GITHUB

    BASE_URL = "https://api.github.com"

    def _headers(self, accept: str = "application/vnd.github+json") -> dict:
        headers = {"Accept": accept, "User-Agent": "UniversalCrawler/1.0"}
        if settings.res_github_token:
            headers["Authorization"] = f"Bearer {settings.res_github_token}"
        return headers

    async def fetch_items(self, since: dt.datetime | None = None) -> AsyncIterator[dict]:
        queries = self.config.get("queries") or []
        per_page = min(int(self.config.get("per_page", 30)), 100)
        max_pages = int(self.config.get("max_pages", 2))
        seen: set[str] = set()
        for query in queries:
            q = query
            if since:
                q += f" pushed:>{since.date().isoformat()}"
            for page in range(1, max_pages + 1):
                data = await self._get_json(
                    f"{self.BASE_URL}/search/repositories",
                    {"q": q, "sort": "updated", "per_page": per_page, "page": page},
                    self._headers(),
                )
                items = data.get("items") or [] if isinstance(data, dict) else []
                if not items:
                    break
                for repo in items:
                    full_name = repo.get("full_name")
                    if not full_name or full_name in seen:
                        continue
                    seen.add(full_name)
                    readme = ""
                    try:
                        readme = await self._get_text(
                            f"{self.BASE_URL}/repos/{full_name}/readme",
                            headers=self._headers("application/vnd.github.raw"),
                        )
                    except httpx.HTTPStatusError as exc:
                        if exc.response.status_code != 404:  # 无 README 跳过即可
                            raise
                    yield {
                        "full_name": full_name,
                        "html_url": repo.get("html_url") or "",
                        "description": repo.get("description") or "",
                        "pushed_at": repo.get("pushed_at"),
                        "readme": readme,
                    }
                if len(items) < per_page:
                    break

    def normalize(self, raw: dict) -> list[UnifiedResource]:
        pushed = raw.get("pushed_at")
        publish = dt.datetime.fromisoformat(pushed) if pushed else None
        text = "\n".join(part for part in (raw.get("description"), raw.get("readme")) if part)
        return resources_from_text(
            text,
            title_hint=raw.get("full_name") or "",
            publish_time=publish,
            raw_ref=raw.get("html_url") or "",
        )
