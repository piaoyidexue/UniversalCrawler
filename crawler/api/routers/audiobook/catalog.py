"""有声书目录 API：书籍/有声书/章节/作者/出版社/分类查询（admin JWT）。"""

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import text

from crawler.api.deps import DbSession, get_current_user
from crawler.api.routers.audiobook.schemas import (
    AbAudiobookDetail,
    AbAudiobookItem,
    AbAuthorItem,
    AbBookAuthorItem,
    AbBookDetail,
    AbBookItem,
    AbCategoryItem,
    AbChapterItem,
    AbEditionItem,
    AbPublisherItem,
)
from crawler.api.schemas import PageResponse

router = APIRouter(
    prefix="/api/v1/ab",
    tags=["audiobook-catalog"],
    dependencies=[Depends(get_current_user)],
)

_BOOK_COLUMNS = """
    b.id, b.book_code, b.title, b.subtitle, b.language, b.category_id, b.cover_url,
    b.publication_year, b.created_at
"""


@router.get("/books", response_model=PageResponse[AbBookItem])
async def list_books(
    session: DbSession,
    q: str | None = Query(default=None, max_length=200, description="书名模糊搜索"),
    author: str | None = Query(default=None, max_length=200, description="作者名模糊搜索"),
    language: str | None = Query(default=None, max_length=32),
    category_id: int | None = None,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
) -> PageResponse[AbBookItem]:
    where = ["b.status = 1"]
    params: dict = {"limit": page_size, "offset": (page - 1) * page_size}
    if q:
        where.append("b.title ILIKE :q")
        params["q"] = f"%{q}%"
    if language:
        where.append("b.language = :language")
        params["language"] = language
    if category_id is not None:
        where.append("b.category_id = :category_id")
        params["category_id"] = category_id
    join = ""
    if author:
        join = (
            " JOIN ab_book_author ba ON ba.book_id = b.id JOIN ab_author a ON a.id = ba.author_id"
        )
        where.append("a.name ILIKE :author")
        params["author"] = f"%{author}%"
    where_sql = " AND ".join(where)
    total = (
        await session.execute(
            text(f"SELECT COUNT(DISTINCT b.id) FROM ab_book b{join} WHERE {where_sql}"), params
        )
    ).scalar_one()
    rows = (
        await session.execute(
            text(
                f"SELECT DISTINCT {_BOOK_COLUMNS} "
                f"FROM ab_book b{join} WHERE {where_sql} "
                "ORDER BY b.id DESC LIMIT :limit OFFSET :offset"
            ),
            params,
        )
    ).fetchall()
    return PageResponse(
        items=[AbBookItem(**dict(r._mapping)) for r in rows],
        total=total,
        page=page,
        page_size=page_size,
    )


@router.get("/books/{book_id}", response_model=AbBookDetail)
async def get_book(session: DbSession, book_id: int) -> AbBookDetail:
    row = (
        await session.execute(
            text(
                "SELECT id, book_code, title, subtitle, original_title, description, language, "
                "category_id, cover_url, publication_year, metadata, created_at "
                "FROM ab_book WHERE id = :bid"
            ),
            {"bid": book_id},
        )
    ).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail="book not found")
    data = dict(row._mapping)
    editions = (
        await session.execute(
            text(
                "SELECT e.id, e.isbn, e.publisher_id, p.name AS publisher_name, "
                "e.edition_name, e.language, e.publication_date, e.format "
                "FROM ab_book_edition e LEFT JOIN ab_publisher p ON p.id = e.publisher_id "
                "WHERE e.book_id = :bid ORDER BY e.id"
            ),
            {"bid": book_id},
        )
    ).fetchall()
    authors = (
        await session.execute(
            text(
                "SELECT ba.author_id, a.name, ba.role, ba.sort_order "
                "FROM ab_book_author ba JOIN ab_author a ON a.id = ba.author_id "
                "WHERE ba.book_id = :bid ORDER BY ba.sort_order, ba.id"
            ),
            {"bid": book_id},
        )
    ).fetchall()
    return AbBookDetail(
        **data,
        editions=[AbEditionItem(**dict(r._mapping)) for r in editions],
        authors=[AbBookAuthorItem(**dict(r._mapping)) for r in authors],
    )


_AUDIOBOOK_SELECT = """
    SELECT ab.id, ab.book_id, b.title AS book_title, ab.title, ab.audio_type, ab.language,
           ab.duration_seconds, ab.chapter_count, ab.cover_url, ab.copyright_status,
           ab.publish_status, n.name AS narrator_name, ab.source_id, ab.external_id,
           ab.created_at, ab.updated_at
    FROM ab_audiobook ab
    JOIN ab_book b ON b.id = ab.book_id
    LEFT JOIN ab_author n ON n.id = ab.narrator_id
"""


@router.get("/audiobooks", response_model=PageResponse[AbAudiobookItem])
async def list_audiobooks(
    session: DbSession,
    q: str | None = Query(default=None, max_length=200),
    book_id: int | None = None,
    language: str | None = Query(default=None, max_length=32),
    copyright_status: str | None = Query(default=None, max_length=32),
    publish_status: int | None = Query(default=None, ge=0, le=1),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
) -> PageResponse[AbAudiobookItem]:
    where = ["1=1"]
    params: dict = {"limit": page_size, "offset": (page - 1) * page_size}
    if q:
        where.append("ab.title ILIKE :q")
        params["q"] = f"%{q}%"
    if book_id is not None:
        where.append("ab.book_id = :book_id")
        params["book_id"] = book_id
    if language:
        where.append("ab.language = :language")
        params["language"] = language
    if copyright_status:
        where.append("ab.copyright_status = :copyright_status")
        params["copyright_status"] = copyright_status
    if publish_status is not None:
        where.append("ab.publish_status = :publish_status")
        params["publish_status"] = publish_status
    where_sql = " AND ".join(where)
    total = (
        await session.execute(
            text(
                f"SELECT COUNT(*) FROM ab_audiobook ab JOIN ab_book b ON b.id = ab.book_id "
                f"WHERE {where_sql}"
            ),
            params,
        )
    ).scalar_one()
    rows = (
        await session.execute(
            text(
                f"{_AUDIOBOOK_SELECT} WHERE {where_sql} ORDER BY ab.id DESC "
                "LIMIT :limit OFFSET :offset"
            ),
            params,
        )
    ).fetchall()
    return PageResponse(
        items=[AbAudiobookItem(**dict(r._mapping)) for r in rows],
        total=total,
        page=page,
        page_size=page_size,
    )


@router.get("/audiobooks/{audiobook_id}", response_model=AbAudiobookDetail)
async def get_audiobook(session: DbSession, audiobook_id: int) -> AbAudiobookDetail:
    row = (
        await session.execute(
            text(
                "SELECT ab.id, ab.book_id, b.title AS book_title, ab.title, ab.audio_type, "
                "ab.language, ab.duration_seconds, ab.chapter_count, ab.cover_url, "
                "ab.copyright_status, ab.publish_status, n.name AS narrator_name, "
                "ab.source_id, ab.external_id, ab.created_at, ab.updated_at, "
                "ab.edition_id, ab.narrator_id, ab.metadata "
                "FROM ab_audiobook ab JOIN ab_book b ON b.id = ab.book_id "
                "LEFT JOIN ab_author n ON n.id = ab.narrator_id WHERE ab.id = :aid"
            ),
            {"aid": audiobook_id},
        )
    ).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail="audiobook not found")
    return AbAudiobookDetail(**dict(row._mapping))


@router.get("/audiobooks/{audiobook_id}/chapters", response_model=list[AbChapterItem])
async def list_chapters(session: DbSession, audiobook_id: int) -> list[AbChapterItem]:
    exists = (
        await session.execute(
            text("SELECT id FROM ab_audiobook WHERE id = :aid"), {"aid": audiobook_id}
        )
    ).fetchone()
    if exists is None:
        raise HTTPException(status_code=404, detail="audiobook not found")
    rows = (
        await session.execute(
            text(
                "SELECT id, chapter_no, title, duration_seconds, asset_id, sort_order "
                "FROM ab_audio_chapter WHERE audiobook_id = :aid "
                "ORDER BY chapter_no, sort_order"
            ),
            {"aid": audiobook_id},
        )
    ).fetchall()
    return [AbChapterItem(**dict(r._mapping)) for r in rows]


@router.get("/authors", response_model=PageResponse[AbAuthorItem])
async def list_authors(
    session: DbSession,
    q: str | None = Query(default=None, max_length=200),
    author_type: str | None = Query(default=None, max_length=32),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
) -> PageResponse[AbAuthorItem]:
    where = ["1=1"]
    params: dict = {"limit": page_size, "offset": (page - 1) * page_size}
    if q:
        where.append("name ILIKE :q")
        params["q"] = f"%{q}%"
    if author_type:
        where.append("author_type = :author_type")
        params["author_type"] = author_type
    where_sql = " AND ".join(where)
    total = (
        await session.execute(text(f"SELECT COUNT(*) FROM ab_author WHERE {where_sql}"), params)
    ).scalar_one()
    rows = (
        await session.execute(
            text(
                f"SELECT id, name, name_original, author_type FROM ab_author "
                f"WHERE {where_sql} ORDER BY id DESC LIMIT :limit OFFSET :offset"
            ),
            params,
        )
    ).fetchall()
    return PageResponse(
        items=[AbAuthorItem(**dict(r._mapping)) for r in rows],
        total=total,
        page=page,
        page_size=page_size,
    )


@router.get("/publishers", response_model=PageResponse[AbPublisherItem])
async def list_publishers(
    session: DbSession,
    q: str | None = Query(default=None, max_length=200),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
) -> PageResponse[AbPublisherItem]:
    where = ["1=1"]
    params: dict = {"limit": page_size, "offset": (page - 1) * page_size}
    if q:
        where.append("name ILIKE :q")
        params["q"] = f"%{q}%"
    where_sql = " AND ".join(where)
    total = (
        await session.execute(text(f"SELECT COUNT(*) FROM ab_publisher WHERE {where_sql}"), params)
    ).scalar_one()
    rows = (
        await session.execute(
            text(
                f"SELECT id, name, website, country, contact_email, cooperation_status "
                f"FROM ab_publisher WHERE {where_sql} ORDER BY id DESC LIMIT :limit OFFSET :offset"
            ),
            params,
        )
    ).fetchall()
    return PageResponse(
        items=[AbPublisherItem(**dict(r._mapping)) for r in rows],
        total=total,
        page=page,
        page_size=page_size,
    )


@router.get("/categories", response_model=list[AbCategoryItem])
async def list_categories(session: DbSession) -> list[AbCategoryItem]:
    rows = (
        await session.execute(
            text("SELECT id, name, parent_id, sort_order FROM ab_category ORDER BY sort_order, id")
        )
    ).fetchall()
    return [AbCategoryItem(**dict(r._mapping)) for r in rows]
