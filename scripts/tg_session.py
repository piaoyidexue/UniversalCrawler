"""Telegram StringSession 生成助手（资源发现模块前置依赖）。

用法（项目根目录，交互式）：
  uv run python scripts/tg_session.py

步骤：
1. 到 https://my.telegram.org 登录 → API development tools 创建应用，
   取得 api_id / api_hash；
2. 运行本脚本，按提示输入 api_id / api_hash / 手机号 / 验证码；
3. 输出的 StringSession 写入 .env 的 RES_TG_STRING_SESSION（连同 API_ID/HASH）。

注意：StringSession 等同账号登录凭据，严禁提交仓库或分享给他人。
"""

import asyncio

from telethon import TelegramClient
from telethon.sessions import StringSession


async def main() -> None:
    api_id = int(input("api_id: ").strip())
    api_hash = input("api_hash: ").strip()
    async with TelegramClient(StringSession(), api_id, api_hash) as client:
        session_str = client.session.save()
        me = await client.get_me()
        print(f"\n登录成功：{me.first_name} (@{me.username or '-'})")
        print("\n将以下三行写入项目根 .env（凭据勿提交仓库）：")
        print(f"RES_TG_API_ID={api_id}")
        print(f"RES_TG_API_HASH={api_hash}")
        print(f"RES_TG_STRING_SESSION={session_str}")


if __name__ == "__main__":
    asyncio.run(main())
