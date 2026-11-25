"""图书管理接口：列表 / 新增 / 编辑 / 删除。

数量与状态一律取自 v_book_status 视图，接口不接收、不存储 status，
保证前端看到的"可借数量""在架/借出/逾期"与借阅记录始终一致。
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from ..database import get_db
from ..models import Book, BorrowRecord
from ..schemas import (
    BOOK_STATUSES,
    BookCreate,
    BookListOut,
    BookOut,
    BookUpdate,
    CategoriesOut,
)

router = APIRouter(prefix="/api/books", tags=["图书"])

# 视图字段固定，抽成常量避免各处手写列名出错
_VIEW_COLUMNS = """
    id, title, author, isbn, category, total_copies,
    borrowed_copies, available_copies, overdue_copies, status, created_at
"""


def _get_book_or_404(db: Session, book_id: int) -> Book:
    """按主键取图书，不存在直接抛 404。"""
    book = db.get(Book, book_id)
    if book is None:
        raise HTTPException(status_code=404, detail="图书不存在")
    return book


def _view_row(db: Session, book_id: int) -> dict:
    """从视图取单本图书（含实时状态）。"""
    row = db.execute(
        text(f"SELECT {_VIEW_COLUMNS} FROM v_book_status WHERE id = :bid"),
        {"bid": book_id},
    ).mappings().first()
    if row is None:  # 理论上不会发生：插入后立刻可见
        raise HTTPException(status_code=500, detail="读取图书状态失败")
    return dict(row)


def _ensure_isbn_unique(db: Session, isbn: str, exclude_id: int | None = None) -> None:
    """ISBN 唯一性检查，重复时返回 409。"""
    stmt = select(Book.id).where(Book.isbn == isbn)
    if exclude_id is not None:
        stmt = stmt.where(Book.id != exclude_id)
    if db.scalar(stmt) is not None:
        raise HTTPException(status_code=409, detail="该 ISBN 已存在")


@router.get("/categories", response_model=CategoriesOut, summary="分类下拉列表")
def list_categories(db: Session = Depends(get_db)) -> CategoriesOut:
    """返回去重后的分类名，供搜索筛选栏的分类下拉使用（对应验收 4.4）。"""
    categories = db.scalars(
        select(Book.category).distinct().order_by(Book.category)
    ).all()
    return CategoriesOut(items=list(categories))


@router.get("", response_model=BookListOut, summary="图书列表（搜索 + 状态筛选）")
def list_books(
    keyword: str | None = Query(None, description="匹配书名/作者/ISBN 的片段"),
    status: str | None = Query(None, description="在架 / 借出 / 逾期"),
    category: str | None = Query(None, description="分类"),
    db: Session = Depends(get_db),
) -> BookListOut:
    """返回图书列表。

    - keyword：模糊匹配书名、作者、ISBN（三者任一命中即返回）
    - status：按视图算出的状态精确筛选
    - category：按分类精确筛选
    """
    if status is not None and status not in BOOK_STATUSES:
        raise HTTPException(
            status_code=400,
            detail="状态筛选值只能是：在架、借出、逾期",
        )

    conditions: list[str] = []
    params: dict[str, str] = {}

    if keyword and keyword.strip():
        conditions.append("(title LIKE :kw OR author LIKE :kw OR isbn LIKE :kw)")
        params["kw"] = f"%{keyword.strip()}%"
    if status:
        conditions.append("status = :status")
        params["status"] = status
    if category and category.strip():
        conditions.append("category = :category")
        params["category"] = category.strip()

    where_clause = " WHERE " + " AND ".join(conditions) if conditions else ""
    rows = db.execute(
        text(f"SELECT {_VIEW_COLUMNS} FROM v_book_status{where_clause} ORDER BY id DESC"),
        params,
    ).mappings().all()

    items = [BookOut.model_validate(dict(row)) for row in rows]
    return BookListOut(total=len(items), items=items)


@router.post("", response_model=BookOut, status_code=201, summary="新增图书")
def create_book(payload: BookCreate, db: Session = Depends(get_db)) -> BookOut:
    """新增图书。

    - 书名/作者/ISBN 为空 → 400（由 Pydantic 校验 + main.py 异常处理转中文）
    - 馆藏总数不是正整数 → 400
    - ISBN 与已有图书重复 → 409
    """
    _ensure_isbn_unique(db, payload.isbn)

    book = Book(
        title=payload.title,
        author=payload.author,
        isbn=payload.isbn,
        category=payload.category,
        total_copies=payload.total_copies,
    )
    db.add(book)
    db.commit()
    db.refresh(book)

    return BookOut.model_validate(_view_row(db, book.id))


@router.put("/{book_id}", response_model=BookOut, summary="编辑图书")
def update_book(
    book_id: int, payload: BookUpdate, db: Session = Depends(get_db)
) -> BookOut:
    """整体更新图书。

    - 图书不存在 → 404
    - ISBN 与其他图书重复 → 409
    - 馆藏总数小于当前在借册数 → 400（否则还书后可借数会变负）
    """
    book = _get_book_or_404(db, book_id)
    _ensure_isbn_unique(db, payload.isbn, exclude_id=book_id)

    borrowed = db.scalar(
        select(func.count())
        .select_from(BorrowRecord)
        .where(BorrowRecord.book_id == book_id, BorrowRecord.return_date.is_(None))
    )
    if payload.total_copies < borrowed:
        raise HTTPException(
            status_code=400,
            detail=f"馆藏总数不能小于当前在借册数（{borrowed} 册）",
        )

    book.title = payload.title
    book.author = payload.author
    book.isbn = payload.isbn
    book.category = payload.category
    book.total_copies = payload.total_copies
    db.commit()
    db.refresh(book)

    return BookOut.model_validate(_view_row(db, book_id))


@router.delete("/{book_id}", status_code=204, summary="删除图书")
def delete_book(book_id: int, db: Session = Depends(get_db)) -> Response:
    """删除图书。

    - 图书不存在 → 404
    - 存在借阅记录（含已归还的历史记录）→ 409，保留借阅历史不被破坏
    """
    book = _get_book_or_404(db, book_id)

    record_count = db.scalar(
        select(func.count())
        .select_from(BorrowRecord)
        .where(BorrowRecord.book_id == book_id)
    )
    if record_count:
        raise HTTPException(
            status_code=409,
            detail=f"该图书存在 {record_count} 条借阅记录，无法删除；如确需移除，请先清理相关记录",
        )

    db.delete(book)
    db.commit()
    return Response(status_code=204)
