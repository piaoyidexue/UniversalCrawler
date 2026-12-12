"""BT 采集适配器注册表（adapter_type -> 类；manual 无采集器不注册）。"""

from crawler.bt.adapters.base import BaseBtAdapter, BtItem, items_from_magnets
from crawler.bt.adapters.rss import RssAdapter
from crawler.bt.adapters.torznab import TorznabAdapter
from crawler.bt.constants import ADAPTER_RSS, ADAPTER_TORZNAB

ADAPTERS: dict[str, type[BaseBtAdapter]] = {
    ADAPTER_RSS: RssAdapter,
    ADAPTER_TORZNAB: TorznabAdapter,
}

__all__ = [
    "ADAPTERS",
    "BaseBtAdapter",
    "BtItem",
    "RssAdapter",
    "TorznabAdapter",
    "items_from_magnets",
]
