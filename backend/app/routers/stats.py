"""统计接口：GET /api/stats（册级口径）与 GET /api/stats/popular（借阅次数）。

看板按"册"统计，对齐需求分析 4.5：
    总册数 = SUM(books.total_copies)
    在借册数 = 未归还借阅记录条数
    可借册数 = 总册数 - 在借册数
    逾期记录数 = 未归还且借出超过 30 天的记录条数
GET /api/books 的 status 筛选仍按"图书行"计数，两者口径不同，不再要求数值相等。
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from sqlalchemy import text
from sqlalchemy.orm import Session

from ..database import get_db
from ..models import LOAN_DAYS
from ..schemas import PopularItem, PopularListOut, StatsOut

router = APIRouter(prefix="/api", tags=["统计"])


@router.get("/stats", response_model=StatsOut, summary="看板统计（册级）")
def get_stats(db: Session = Depends(get_db)) -> StatsOut:
    """返回总册数、在借册数、可借册数、逾期记录数。"""
    row = db.execute(
        text(
            """
            SELECT
              COALESCE((SELECT SUM(total_copies) FROM books), 0) AS total_copies,
              COALESCE((
                SELECT COUNT(*) FROM borrow_records WHERE return_date IS NULL
              ), 0) AS borrowed_copies,
              COALESCE((
                SELECT COUNT(*) FROM borrow_records
                WHERE return_date IS NULL
                  AND DATEDIFF(CURDATE(), borrow_date) > :loan_days
              ), 0) AS overdue_records
            """
        ),
        {"loan_days": LOAN_DAYS},
    ).mappings().one()

    total_copies = int(row["total_copies"])
    borrowed_copies = int(row["borrowed_copies"])

    return StatsOut(
        total_copies=total_copies,
        borrowed_copies=borrowed_copies,
        available_copies=total_copies - borrowed_copies,
        overdue_records=int(row["overdue_records"]),
    )


@router.get("/stats/popular", response_model=PopularListOut, summary="热门图书")
def get_popular_books(
    limit: int = Query(5, ge=1, le=50, description="返回条数，默认 5"),
    db: Session = Depends(get_db),
) -> PopularListOut:
    """按历史借阅次数降序返回热门图书（含已归还记录）。

    没有任何借阅记录时返回空列表，由前端显示"暂无数据"（对应 TC-DASH-04）。
    """
    rows = db.execute(
        text(
            """
            SELECT b.id AS book_id, b.title, COUNT(r.id) AS borrow_count
            FROM books b
            JOIN borrow_records r ON r.book_id = b.id
            GROUP BY b.id, b.title
            ORDER BY borrow_count DESC, b.id DESC
            LIMIT :limit
            """
        ),
        {"limit": limit},
    ).mappings().all()

    return PopularListOut(items=[PopularItem(**dict(row)) for row in rows])
