"""BT 数据源种子台账（迁移 0017 幂等写入）。

红线：只登记公开、合法可分发的资源渠道（官方发行版 / 公有领域 / 学术开放数据）；
全部默认 enabled=False，启用前须人工确认端点可用性与授权范围（terms_note）。
"""

SOURCE_SEED: list[dict] = [
    {
        "source_code": "fedora_torrents",
        "source_name": "Fedora 官方发行版 Torrents",
        "channel_type": "rss",
        "adapter_type": "rss",
        "endpoint": "https://torrent.fedoraproject.org/rss20.xml",
        "config": {"feed_url": "https://torrent.fedoraproject.org/rss20.xml"},
        "enabled": False,
        "priority": 1,
        "collect_interval_minutes": 1440,
        "terms_note": "Fedora 官方镜像分发渠道，ISO 可自由再分发；启用前验证 RSS 端点。",
    },
    {
        "source_code": "academic_torrents",
        "source_name": "Academic Torrents（学术开放数据）",
        "channel_type": "rss",
        "adapter_type": "rss",
        "endpoint": "https://academictorrents.com/rss.xml",
        "config": {"feed_url": "https://academictorrents.com/rss.xml"},
        "enabled": False,
        "priority": 2,
        "collect_interval_minutes": 1440,
        "terms_note": "学术数据集共享平台，各数据集授权条款不一；启用前逐条核对许可。",
    },
    {
        "source_code": "linuxtracker",
        "source_name": "LinuxTracker（开源系统镜像）",
        "channel_type": "rss",
        "adapter_type": "rss",
        "endpoint": "https://linuxtracker.org/rss.xml",
        "config": {"feed_url": "https://linuxtracker.org/rss.xml"},
        "enabled": False,
        "priority": 3,
        "collect_interval_minutes": 1440,
        "terms_note": (
            "开源发行版索引；实测 rss.xml 返回 404（2026-12），"
            "启用前须重新确认端点，仅收录开源许可镜像。"
        ),
    },
    {
        "source_code": "public_domain_movies",
        "source_name": "Internet Archive 公有领域影像（登记）",
        "channel_type": "index",
        "adapter_type": "manual",
        "endpoint": "https://archive.org/details/feature_films",
        "config": {},
        "enabled": False,
        "priority": 5,
        "collect_interval_minutes": 1440,
        "terms_note": "公有领域影片集合；条目页提供 .torrent 下载，自动适配器留待后续版本。",
    },
]
