"""借还接口：借出 / 归还。

业务规则（多册模式，与 v_book_status 视图一致）：
- 可借册数 = 馆藏总数 - 未归还记录数
- 状态优先级：逾期（有未归还记录超过 30 天） > 借出（可借册数为 0） > 在架（仍有可借册数）
- 借出：可借册数 > 0 才允许，否则拒绝（全借出 / 已逾期返回不同提示）
- 归还：图书必须处于"借出"或"逾期"，把其未归还记录的归还日期设为当天
"""

from __future__ import annotations

from datetime import date, timedelta

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from ..database import get_db
from ..models import LOAN_DAYS, Book, BorrowRecord
from ..schemas import BookOut, BorrowCreate, BorrowListOut, BorrowRecordOut
from .books import _view_row

router = APIRouter(prefix="/api/books", tags=["借还"])

# 借阅记录列表单独一只 router：资源是"记录"，与按图书操作的借还分开
records_router = APIRouter(prefix="/api/borrows", tags=["借阅记录"])


def _lock_book(db: Session, book_id: int) -> Book:
    """取图书并加行锁，避免同一本书并发借出/归还时状态判断失效。"""
    book = db.execute(
        select(Book).where(Book.id == book_id).with_for_update()
    ).scalar_one_or_none()
    if book is None:
        raise HTTPException(status_code=404, detail="图书不存在")
    return book


@router.post("/{book_id}/borrow", response_model=BookOut, status_code=201, summary="借出图书")
def borrow_book(
    book_id: int, payload: BorrowCreate, db: Session = Depends(get_db)
) -> BookOut:
    """借出一本书。

    - 图书不存在 → 404
    - 可借册数为 0（未归还册数已达馆藏总数）→ 409，并说明借阅人与逾期情况
    - 借出成功：新建借阅记录，借出日期=当天，应还日期=当天+30 天
    """
    book = _lock_book(db, book_id)

    active_records = db.scalars(
        select(BorrowRecord)
        .where(
            BorrowRecord.book_id == book_id,
            BorrowRecord.return_date.is_(None),
        )
        .order_by(BorrowRecord.borrow_date)
    ).all()

    borrowed = len(active_records)
    available = book.total_copies - borrowed

    if available <= 0:
        overdue_days = max((r.overdue_days for r in active_records), default=0)
        if overdue_days > 0:
            raise HTTPException(
                status_code=409,
                detail=(
                    f"该书 {book.total_copies} 册已全部借出，其中存在逾期记录"
                    f"（最长 {overdue_days} 天），请先归还后再借"
                ),
            )
        names = "、".join(r.borrower for r in active_records)
        raise HTTPException(
            status_code=409,
            detail=(
                f"该书已全部借出（共 {book.total_copies} 册，在借 {borrowed} 册；"
                f"借阅人：{names}）"
            ),
        )

    today = date.today()
    db.add(
        BorrowRecord(
            book_id=book_id,
            borrower=payload.borrower,
            borrow_date=today,                          # 借出日期固定为当天
            due_date=today + timedelta(days=LOAN_DAYS),  # 应还日期 = 当天 + 30 天
            return_date=None,
        )
    )
    db.commit()

    return BookOut.model_validate(_view_row(db, book_id))


@router.post("/{book_id}/return", response_model=BorrowRecordOut, summary="归还图书")
def return_book(book_id: int, db: Session = Depends(get_db)) -> BorrowRecordOut:
    """归还一本书。

    - 图书不存在 → 404
    - 该书没有任何未归还记录（即"在架"）→ 409，无需归还
    - 归还成功：把未归还记录的归还日期设为当天，返回该记录与逾期天数
    """
    book = _lock_book(db, book_id)

    record = db.scalars(
        select(BorrowRecord)
        .where(
            BorrowRecord.book_id == book_id,
            BorrowRecord.return_date.is_(None),
        )
        .order_by(BorrowRecord.borrow_date)  # 多条时优先结清最早借出的
    ).first()

    if record is None:
        raise HTTPException(status_code=409, detail="该图书当前处于在架状态，无需归还")

    record.return_date = date.today()
    overdue_days = record.overdue_days  # 归还日期已写入，按实际借期计算
    db.commit()
    db.refresh(record)

    return BorrowRecordOut(
        id=record.id,
        book_id=record.book_id,
        title=book.title,
        borrower=record.borrower,
        borrow_date=record.borrow_date,
        due_date=record.due_date,
        return_date=record.return_date,
        overdue_days=overdue_days,
        status="逾期归还" if overdue_days > 0 else "已归还",
    )


# 记录状态筛选：与需求分析 4.2「在借阅记录列表中查询」对应
_RECORD_FILTERS = ("active", "returned", "overdue")


def _record_status(record: BorrowRecord) -> tuple[str, int]:
    """把一条记录翻译成展示用的状态与逾期天数。

    - 未归还：超过 30 天 → 逾期；否则 → 在借
    - 已归还：归还时已超 30 天 → 逾期归还；否则 → 已归还
    """
    overdue_days = record.overdue_days
    if record.return_date is None:
        return ("逾期" if overdue_days > 0 else "在借"), overdue_days
    return ("逾期归还" if overdue_days > 0 else "已归还"), overdue_days


@records_router.get("", response_model=BorrowListOut, summary="借阅记录列表")
def list_borrow_records(
    status: str | None = Query(None, description="active（在借）/ returned（已归还）/ overdue（逾期）"),
    q: str | None = Query(None, description="匹配借阅人或书名的片段"),
    book_id: int | None = Query(None, description="只看某本书的记录"),
    db: Session = Depends(get_db),
) -> BorrowListOut:
    """借阅记录列表，支持按状态、关键词（借阅人/书名）、图书筛选。

    逾期口径与 v_book_status 视图一致：未归还且借出满 30 天以上。
    """
    if status is not None and status not in _RECORD_FILTERS:
        raise HTTPException(
            status_code=400,
            detail="记录状态筛选值只能是：active、returned、overdue",
        )

    stmt = (
        select(BorrowRecord, Book.title)
        .join(Book, Book.id == BorrowRecord.book_id)
        .order_by(BorrowRecord.id.desc())
    )

    if status == "returned":
        stmt = stmt.where(BorrowRecord.return_date.is_not(None))
    elif status == "active":
        stmt = stmt.where(
            BorrowRecord.return_date.is_(None),
            func.datediff(func.curdate(), BorrowRecord.borrow_date) <= LOAN_DAYS,
        )
    elif status == "overdue":
        stmt = stmt.where(
            BorrowRecord.return_date.is_(None),
            func.datediff(func.curdate(), BorrowRecord.borrow_date) > LOAN_DAYS,
        )

    if q and q.strip():
        like = f"%{q.strip()}%"
        stmt = stmt.where(
            or_(BorrowRecord.borrower.like(like), Book.title.like(like))
        )
    if book_id is not None:
        stmt = stmt.where(BorrowRecord.book_id == book_id)

    rows = db.execute(stmt).all()

    items = []
    for record, title in rows:
        status_text, overdue_days = _record_status(record)
        items.append(
            BorrowRecordOut(
                id=record.id,
                book_id=record.book_id,
                title=title,
                borrower=record.borrower,
                borrow_date=record.borrow_date,
                due_date=record.due_date,
                return_date=record.return_date,
                overdue_days=overdue_days,
                status=status_text,
            )
        )

    return BorrowListOut(total=len(items), items=items)
