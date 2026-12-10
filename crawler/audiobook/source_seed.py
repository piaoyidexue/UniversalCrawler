"""全球 50 个中文有声书数据源注册 seed + 首批分类 seed。

数据源分五类：A 中国音频平台 / B、C 出版社及版权机构 / D 国际发行渠道 / E 开放资源。
仅 LibriVox、Google Books、Open Library 三个开放元数据源默认启用自动采集；
其余源为版权合作台账（adapter_type=manual），网站可访问不等于允许批量抓取，
接入前须逐一核验 API 权限、使用条款与商业授权。
"""

from crawler.audiobook.constants import (
    ADAPTER_GOOGLE_BOOKS,
    ADAPTER_LIBRIVOX,
    ADAPTER_MANUAL,
    ADAPTER_OPEN_LIBRARY,
    DEFAULT_GOOGLE_BOOKS_QUERIES,
)


def _src(
    code: str,
    name: str,
    domain: str,
    stype: str,
    adapter: str = ADAPTER_MANUAL,
    api: str | None = None,
    terms: str | None = None,
    enabled: bool = False,
    policy: dict | None = None,
) -> dict:
    return {
        "source_code": code,
        "source_name": name,
        "source_domain": domain,
        "source_type": stype,
        "adapter_type": adapter,
        "api_endpoint": api,
        "terms_url": terms,
        "collection_policy": policy or {},
        "enabled": enabled,
    }


SOURCE_SEED: list[dict] = [
    # ---- A 类：中国有声书及音频平台（1-10，版权合作导向）----
    _src(
        "ximalaya",
        "喜马拉雅",
        "ximalaya.com",
        "A",
        terms="https://www.ximalaya.com/",
        policy={"cooperation": "A+ 有声出版平台 xpy.ximalaya.com"},
    ),
    _src("qingting", "蜻蜓 FM", "qingting.fm", "A"),
    _src(
        "lrts",
        "懒人听书",
        "lrts.me",
        "A",
        terms="https://www.lrts.me/",
        policy={"cooperation": "商务合作入口"},
    ),
    _src("dragonfm", "龙卷风收音机", "dragonfm.cn", "A"),
    _src("lizhi", "荔枝", "lizhi.fm", "A"),
    _src("weread", "微信读书", "weread.qq.com", "A"),
    _src("dedao", "得到", "dedao.cn", "A"),
    _src("fanqie", "番茄小说", "fanqienovel.com", "A"),
    _src("qqmusic", "QQ 音乐", "y.qq.com", "A"),
    _src("netease_music", "网易云音乐", "music.163.com", "A"),
    # ---- B 类：中国出版社及版权机构（11-20）----
    _src("citicpub", "中信出版集团", "citicpub.com", "B"),
    _src("duke", "读客文化", "duke.com", "B"),
    _src("newclassic", "新经典文化", "99read.com", "B"),
    _src("bojimedia", "博集天卷", "bojimedia.com", "B"),
    _src("motie", "磨铁图书", "motie.com", "B"),
    _src("cnpubg", "中国出版集团", "cnpubg.com", "B"),
    _src("rw_cn", "人民文学出版社", "rw-cn.com", "B"),
    _src("yiwen", "上海译文出版社", "yiwen.com.cn", "B"),
    _src("cp", "商务印书馆", "cp.com.cn", "B"),
    _src("cmpbook", "机械工业出版社", "cmpbook.com", "B"),
    # ---- C 类：更多出版社及出版机构（21-30）----
    _src("bph", "北京联合出版公司", "bph.com.cn", "C"),
    _src("zjwenyi", "浙江文艺出版社", "zjwenyi.com", "C"),
    _src("phoenixjuvenile", "江苏凤凰少年儿童出版社", "phoenixjuvenile.com", "C"),
    _src("ccppg", "中国少年儿童新闻出版总社", "ccppg.com.cn", "C"),
    _src("tup", "清华大学出版社", "tup.com.cn", "C"),
    _src("phei", "电子工业出版社", "phei.com.cn", "C"),
    _src("ptpress", "人民邮电出版社", "ptpress.com.cn", "C"),
    _src("crup", "中国人民大学出版社", "crup.com.cn", "C"),
    _src("ecph", "中国大百科全书出版社", "ecph.com.cn", "C"),
    _src("yilin", "译林出版社", "yilin.com", "C"),
    # ---- D 类：国际有声书平台及发行渠道（31-40）----
    _src("audible", "Audible", "audible.com", "D"),
    _src("spotify", "Spotify Audiobooks", "spotify.com", "D"),
    _src("apple_books", "Apple Books", "books.apple.com", "D"),
    _src("google_play_books", "Google Play Books", "play.google.com", "D"),
    _src("kobo", "Kobo", "kobo.com", "D"),
    _src("storytel", "Storytel", "storytel.com", "D"),
    _src("overdrive", "OverDrive", "overdrive.com", "D"),
    _src("hoopla", "Hoopla", "hoopladigital.com", "D"),
    _src("authors_republic", "Author's Republic", "authorsrepublic.com", "D"),
    _src("findaway", "Findaway / Spotify for Authors", "authors.spotify.com", "D"),
    # ---- E 类：开放资源、公共图书馆和元数据（41-50）----
    _src(
        "librivox",
        "LibriVox",
        "librivox.org",
        "E",
        adapter=ADAPTER_LIBRIVOX,
        api="https://librivox.org/api/feed/audiobooks",
        terms="https://librivox.org/api/info",
        enabled=True,
        policy={"page_size": 50, "max_pages": 20, "incremental": True},
    ),
    _src(
        "archive_org",
        "Internet Archive",
        "archive.org",
        "E",
        api="https://archive.org/advancedsearch.php",
    ),
    _src("gutenberg", "Project Gutenberg", "gutenberg.org", "E"),
    _src("loyalbooks", "Loyal Books", "loyalbooks.com", "E"),
    _src("openculture", "Open Culture", "openculture.com", "E"),
    _src(
        "open_library",
        "Open Library",
        "openlibrary.org",
        "E",
        adapter=ADAPTER_OPEN_LIBRARY,
        api="https://openlibrary.org/search.json",
        terms="https://openlibrary.org/developers/api",
        enabled=True,
        # API 条款禁止作为第三方商业批量数据后端：低频小页数、仅元数据
        policy={"query": "language:chi", "page_size": 100, "max_pages": 5},
    ),
    _src(
        "google_books",
        "Google Books API",
        "googleapis.com",
        "E",
        adapter=ADAPTER_GOOGLE_BOOKS,
        api="https://www.googleapis.com/books/v1/volumes",
        terms="https://developers.google.com/books/terms",
        enabled=True,
        policy={
            "queries": list(DEFAULT_GOOGLE_BOOKS_QUERIES),
            "page_size": 40,
            "max_pages": 3,
            "lang_restrict": "zh",
        },
    ),
    _src(
        "calis",
        "CALIS 联合目录",
        "opac2.calis.edu.cn",
        "E",
        policy={"cooperation": "合作、授权数据服务"},
    ),
    _src(
        "olcc_nlc",
        "全国图书馆联合编目中心",
        "olcc.nlc.cn",
        "E",
        policy={"cooperation": "书目数据版权归国家图书馆所有，须正规数据服务获取"},
    ),
    _src("nlc", "国家图书馆", "nlc.cn", "E"),
]

# 首批分类（树形预留 parent_id，首批为平铺一级分类）
CATEGORY_SEED: list[dict] = [
    {"name": "小说", "sort_order": 1},
    {"name": "文学", "sort_order": 2},
    {"name": "历史", "sort_order": 3},
    {"name": "商业", "sort_order": 4},
    {"name": "管理", "sort_order": 5},
    {"name": "个人成长", "sort_order": 6},
    {"name": "少儿", "sort_order": 7},
    {"name": "科普", "sort_order": 8},
    {"name": "传记", "sort_order": 9},
    {"name": "语言学习", "sort_order": 10},
    {"name": "哲学宗教", "sort_order": 11},
    {"name": "艺术", "sort_order": 12},
]
