"""资源发现渠道适配器注册表（res_source.adapter_type 分派依据，12 类全量）。"""

from crawler.resfinder.adapters.base import BaseResAdapter, UnifiedResource, resources_from_text
from crawler.resfinder.adapters.blog import BlogAdapter
from crawler.resfinder.adapters.discord import DiscordAdapter
from crawler.resfinder.adapters.forum import ForumAdapter
from crawler.resfinder.adapters.github import GithubAdapter
from crawler.resfinder.adapters.netdisk_official import NetdiskOfficialAdapter
from crawler.resfinder.adapters.netdisk_search import NetdiskSearchAdapter
from crawler.resfinder.adapters.open_library import OpenLibraryAdapter
from crawler.resfinder.adapters.reddit import RedditAdapter
from crawler.resfinder.adapters.rss import RssAdapter
from crawler.resfinder.adapters.search_engine import SearchEngineAdapter
from crawler.resfinder.adapters.social import SocialAdapter
from crawler.resfinder.adapters.telegram import TelegramAdapter
from crawler.resfinder.constants import (
    ADAPTER_BLOG,
    ADAPTER_DISCORD,
    ADAPTER_FORUM,
    ADAPTER_GITHUB,
    ADAPTER_NETDISK_OFFICIAL,
    ADAPTER_NETDISK_SEARCH,
    ADAPTER_OPEN_LIBRARY,
    ADAPTER_REDDIT,
    ADAPTER_RSS,
    ADAPTER_SEARCH_ENGINE,
    ADAPTER_SOCIAL,
    ADAPTER_TELEGRAM,
)

ADAPTERS: dict[str, type[BaseResAdapter]] = {
    ADAPTER_TELEGRAM: TelegramAdapter,
    ADAPTER_REDDIT: RedditAdapter,
    ADAPTER_GITHUB: GithubAdapter,
    ADAPTER_DISCORD: DiscordAdapter,
    ADAPTER_FORUM: ForumAdapter,
    ADAPTER_RSS: RssAdapter,
    ADAPTER_BLOG: BlogAdapter,
    ADAPTER_SEARCH_ENGINE: SearchEngineAdapter,
    ADAPTER_SOCIAL: SocialAdapter,
    ADAPTER_NETDISK_SEARCH: NetdiskSearchAdapter,
    ADAPTER_OPEN_LIBRARY: OpenLibraryAdapter,
    ADAPTER_NETDISK_OFFICIAL: NetdiskOfficialAdapter,
}

__all__ = [
    "ADAPTERS",
    "BaseResAdapter",
    "BlogAdapter",
    "DiscordAdapter",
    "ForumAdapter",
    "GithubAdapter",
    "NetdiskOfficialAdapter",
    "NetdiskSearchAdapter",
    "OpenLibraryAdapter",
    "RedditAdapter",
    "RssAdapter",
    "SearchEngineAdapter",
    "SocialAdapter",
    "TelegramAdapter",
    "UnifiedResource",
    "resources_from_text",
]
