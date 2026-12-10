"""有声书数据源适配器（首批三个开放元数据源）。"""

from crawler.audiobook.sources.base import BaseAudiobookSource
from crawler.audiobook.sources.google_books import GoogleBooksSource
from crawler.audiobook.sources.librivox import LibriVoxSource
from crawler.audiobook.sources.open_library import OpenLibrarySource

# adapter_type -> 适配器类（ab_resource_source.adapter_type 分派依据）
ADAPTERS: dict[str, type[BaseAudiobookSource]] = {
    LibriVoxSource.source_code: LibriVoxSource,
    GoogleBooksSource.source_code: GoogleBooksSource,
    OpenLibrarySource.source_code: OpenLibrarySource,
}

__all__ = [
    "ADAPTERS",
    "BaseAudiobookSource",
    "GoogleBooksSource",
    "LibriVoxSource",
    "OpenLibrarySource",
]
