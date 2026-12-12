"""有声书分类管理 API：分类树 CRUD 与书籍归类（列表查询在 catalog.py）。"""

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import text

from crawler.api.deps import DbSession, get_current_user
from crawler.api.routers.audiobook.schemas import (
    AbBookCategoryRequest,
    AbCategoryCreateRequest,
    AbCategoryItem,
    AbCategoryUpdateRequest,
)
from crawler.api.schemas import MessageResponse

router = APIRouter(
    prefix="/api/v1/ab",
    tags=["audiobook-categories"],
    dependencies=[Depends(get_current_user)],
)


async def _get_category(session: DbSession, category_id: int) -> dict:
    row = (
        await session.execute(
            text("SELECT id, name, parent_id, sort_order FROM ab_category WHERE id = :cid"),
            {"cid": category_id},
        )
    ).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail="category not found")
    return dict(row._mapping)


async def _check_parent(session: DbSession, parent_id: int, self_id: int | None = None) -> None:
    """父级存在性（不存在 422）+ 环检测：新父级不得为自身或自身的后代。"""
    exists = (
        await session.execute(
            text("SELECT id FROM ab_category WHERE id = :cid"), {"cid": parent_id}
        )
    ).fetchone()
    if exists is None:
        raise HTTPException(status_code=422, detail="parent category not found")
    if self_id is None:
        return
    current: int | None = parent_id
    seen: set[int] = set()
    while current is not None and current not in seen:
        if current == self_id:
            raise HTTPException(
                status_code=422, detail="parent would create a cycle (self or descendant)"
            )
        seen.add(current)
        current = (
            await session.execute(
                text("SELECT parent_id FROM ab_category WHERE id = :cid"), {"cid": current}
            )
        ).scalar_one_or_none()


@router.post("/categories", response_model=AbCategoryItem, status_code=201)
async def create_category(session: DbSession, body: AbCategoryCreateRequest) -> AbCategoryItem:
    existing = (
        await session.execute(
            text("SELECT id FROM ab_category WHERE name = :name"), {"name": body.name}
        )
    ).fetchone()
    if existing is not None:
        raise HTTPException(status_code=409, detail="category name already exists")
    if body.parent_id is not None:
        await _check_parent(session, body.parent_id)
    row = (
        await session.execute(
            text(
                "INSERT INTO ab_category (name, parent_id, sort_order) "
                "VALUES (:name, :parent_id, :sort_order) RETURNING id"
            ),
            {"name": body.name, "parent_id": body.parent_id, "sort_order": body.sort_order},
        )
    ).fetchone()
    await session.commit()
    return AbCategoryItem(**await _get_category(session, dict(row._mapping)["id"]))


@router.put("/categories/{category_id}", response_model=AbCategoryItem)
async def update_category(
    session: DbSession, category_id: int, body: AbCategoryUpdateRequest
) -> AbCategoryItem:
    await _get_category(session, category_id)
    sets: list[str] = []
    params: dict = {"cid": category_id}
    if body.name is not None:
        dup = (
            await session.execute(
                text("SELECT id FROM ab_category WHERE name = :name AND id != :cid"),
                {"name": body.name, "cid": category_id},
            )
        ).fetchone()
        if dup is not None:
            raise HTTPException(status_code=409, detail="category name already exists")
        sets.append("name = :name")
        params["name"] = body.name
    if body.clear_parent:
        sets.append("parent_id = NULL")
    elif body.parent_id is not None:
        await _check_parent(session, body.parent_id, self_id=category_id)
        sets.append("parent_id = :parent_id")
        params["parent_id"] = body.parent_id
    if body.sort_order is not None:
        sets.append("sort_order = :sort_order")
        params["sort_order"] = body.sort_order
    if sets:
        await session.execute(
            text(f"UPDATE ab_category SET {', '.join(sets)} WHERE id = :cid"), params
        )
        await session.commit()
    return AbCategoryItem(**await _get_category(session, category_id))


@router.delete("/categories/{category_id}", response_model=MessageResponse)
async def delete_category(session: DbSession, category_id: int) -> MessageResponse:
    await _get_category(session, category_id)
    children = (
        await session.execute(
            text("SELECT COUNT(*) FROM ab_category WHERE parent_id = :cid"), {"cid": category_id}
        )
    ).scalar_one()
    if children:
        raise HTTPException(status_code=409, detail="category has children, move them first")
    books = (
        await session.execute(
            text("SELECT COUNT(*) FROM ab_book WHERE category_id = :cid"), {"cid": category_id}
        )
    ).scalar_one()
    if books:
        raise HTTPException(status_code=409, detail="category has books, reassign them first")
    await session.execute(text("DELETE FROM ab_category WHERE id = :cid"), {"cid": category_id})
    await session.commit()
    return MessageResponse(message="category deleted")


@router.put("/books/{book_id}/category", response_model=MessageResponse)
async def assign_book_category(
    session: DbSession, book_id: int, body: AbBookCategoryRequest
) -> MessageResponse:
    book = (
        await session.execute(text("SELECT id FROM ab_book WHERE id = :bid"), {"bid": book_id})
    ).fetchone()
    if book is None:
        raise HTTPException(status_code=404, detail="book not found")
    if body.category_id is not None:
        exists = (
            await session.execute(
                text("SELECT id FROM ab_category WHERE id = :cid"), {"cid": body.category_id}
            )
        ).fetchone()
        if exists is None:
            raise HTTPException(status_code=422, detail="category not found")
    await session.execute(
        text("UPDATE ab_book SET category_id = :cid, updated_at = NOW() WHERE id = :bid"),
        {"cid": body.category_id, "bid": book_id},
    )
    await session.commit()
    return MessageResponse(message="book category updated")
