"""从 www.gaokao.cn 的 JS bundle 中定位 signsafe 签名算法实现。

抓 SPA 页面 -> 提取并下载 JS -> grep signsafe 上下文，
输出签名函数源码片段，用于移植到采集器。

用法：uv run python scripts/probe_gaokao_signjs.py [--page URL]
"""

import argparse
import asyncio
import re
from urllib.parse import urljoin

import httpx

SPA_BASE = "https://www.gaokao.cn"
MAX_JS = 80
MAX_BYTES = 10 * 1024 * 1024
CTX = 600  # 命中上下文字符数


async def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--page", default="https://www.gaokao.cn/school/140/provinceline")
    args = parser.parse_args()

    async with httpx.AsyncClient() as client:
        resp = await client.get(
            args.page, headers={"User-Agent": "UniversalCrawler/1.2"}, timeout=60
        )
        scripts = re.findall(r'(?:src|href)="([^"]+\.js)"', resp.text)
        scripts = [urljoin(SPA_BASE, s) for s in scripts if s]
        print(f"页面 {args.page} 引用 {len(scripts)} 个 JS，逐个扫描 signsafe ...")

        seen: set[str] = set()
        pool = list(scripts)
        idx = 0
        while idx < len(pool) and len(seen) < MAX_JS * 4:
            js_url = pool[idx]
            idx += 1
            if js_url in seen:
                continue
            seen.add(js_url)
            try:
                js = await client.get(
                    js_url, headers={"User-Agent": "UniversalCrawler/1.2"}, timeout=60
                )
            except httpx.HTTPError:
                continue
            if js.status_code != 200 or len(js.content) > MAX_BYTES:
                continue
            text = js.text
            if "signsafe" not in text and "sign_safe" not in text and "md5" not in text.lower():
                # 提取动态 import chunk 继续递归
                for m in re.findall(r'(?:import\()["\'](\.[\w./-]+\.js)["\']', text):
                    nxt = urljoin(js_url, m)
                    if nxt not in seen:
                        pool.append(nxt)
                continue
            print(f"\n命中 JS: {js_url} ({len(text)} 字符)")
            for m in re.finditer(r"signsafe", text):
                start = max(0, m.start() - 200)
                end = min(len(text), m.end() + CTX)
                print("  ---- 上下文 ----")
                print(text[start:end])
                print()
            # 提取签名相关全局配置：SIGN 密钥、白名单、md5/u 函数
            for pattern, label in (
                (r'SIGN[:=]\s*["\']([^"\']{4,64})["\']', "SIGN 密钥"),
                (r'SIGN\s*=\s*([\w.$]+)', "SIGN 变量引用"),
                (r'whitelist|WHITE_LIST', "白名单关键字"),
            ):
                for m in re.finditer(pattern, text):
                    s = max(0, m.start() - 150)
                    e = min(len(text), m.end() + 300)
                    print(f"  ---- {label} 上下文 ----")
                    print(text[s:e])
                    print()
                    break
    return 0


if __name__ == "__main__":
    asyncio.run(main())
