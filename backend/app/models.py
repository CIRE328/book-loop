"""ORM 模型：Book（图书目录）与 BorrowRecord（借阅记录）。

与 sql/init.sql 的表结构一一对应。要点：
1. 不存 status / available_copies —— 状态与可借数量由 v_book_status 视图实时计算，
   避免"库存字段"与借阅记录不一致。
2. return_date 为 NULL 表示未归还，不另设 is_returned 字段。
3. 约束（CHECK、唯一索引、外键 RESTRICT）与建表脚本保持一致，这里再声明一遍，
   是为了让模型本身可读、也便于将来用 metadata 生成结构时不会丢约束。
"""

from __future__ import annotations

from datetime import date, datetime

from sqlalchemy import (
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Index,
    String,
    func,
    text,
)
from sqlalchemy.dialects.mysql import BIGINT, INTEGER
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .database import Base

# 借期：借出 30 天内不算逾期（业务规则单点定义，接口与模型共用）
LOAN_DAYS = 30


class Book(Base):
    """图书目录：一行代表一种书，total_copies 为馆藏总册数。"""

    __tablename__ = "books"
    __table_args__ = (
        CheckConstraint("total_copies > 0", name="chk_books_total_copies"),
        Index("idx_books_title", "title"),
        Index("idx_books_category", "category"),
        {"comment": "图书目录（不含库存状态字段）"},
    )

    id: Mapped[int] = mapped_column(
        BIGINT(unsigned=True),
        primary_key=True,
        autoincrement=True,
        comment="主键",
    )
    title: Mapped[str] = mapped_column(
        String(200), nullable=False, comment="书名"
    )
    author: Mapped[str] = mapped_column(
        String(100), nullable=False, comment="作者"
    )
    isbn: Mapped[str] = mapped_column(
        String(20), nullable=False, unique=True, comment="ISBN，唯一"
    )
    category: Mapped[str] = mapped_column(
        String(50),
        nullable=False,
        default="未分类",
        server_default=text("'未分类'"),
        comment="分类",
    )
    total_copies: Mapped[int] = mapped_column(
        INTEGER(unsigned=True),
        nullable=False,
        default=1,
        server_default=text("1"),
        comment="馆藏总册数",
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime,
        nullable=False,
        server_default=func.now(),
        comment="入库时间",
    )

    borrows: Mapped[list["BorrowRecord"]] = relationship(
        back_populates="book",
        cascade="save-update",
        passive_deletes=True,
    )

    def __repr__(self) -> str:  # 调试时打印更直观
        return f"<Book id={self.id} title={self.title!r}>"


class BorrowRecord(Base):
    """借阅记录：一行代表某一册书的一次借阅，return_date 为空即仍在借。"""

    __tablename__ = "borrow_records"
    __table_args__ = (
        CheckConstraint("due_date >= borrow_date", name="chk_borrow_due_date"),
        CheckConstraint(
            "return_date IS NULL OR return_date >= borrow_date",
            name="chk_borrow_return_date",
        ),
        Index("idx_borrow_book", "book_id"),
        Index("idx_borrow_borrower", "borrower"),
        Index("idx_borrow_return", "return_date"),
        {"comment": "借阅记录（return_date 为空即未归还）"},
    )

    id: Mapped[int] = mapped_column(
        BIGINT(unsigned=True),
        primary_key=True,
        autoincrement=True,
        comment="主键",
    )
    book_id: Mapped[int] = mapped_column(
        BIGINT(unsigned=True),
        ForeignKey("books.id", ondelete="RESTRICT", onupdate="CASCADE"),
        nullable=False,
        comment="外键，指向 books.id",
    )
    borrower: Mapped[str] = mapped_column(
        String(50), nullable=False, comment="借阅人姓名"
    )
    borrow_date: Mapped[date] = mapped_column(
        Date,
        nullable=False,
        server_default=text("(CURRENT_DATE)"),
        comment="借出日期",
    )
    due_date: Mapped[date] = mapped_column(
        Date, nullable=False, comment="应还日期（借出日 + 30 天，用于展示）"
    )
    return_date: Mapped[date | None] = mapped_column(
        Date, nullable=True, default=None, comment="归还日期，NULL 表示未归还"
    )

    book: Mapped[Book] = relationship(back_populates="borrows")

    @property
    def is_returned(self) -> bool:
        """是否已归还：只读派生属性，不落库。"""
        return self.return_date is not None

    @property
    def overdue_days(self) -> int:
        """超过 30 天借期的天数；未超期为 0。

        已归还的按归还日期算，未归还的按今天算。
        """
        end_date = self.return_date or date.today()
        return max(0, (end_date - self.borrow_date).days - LOAN_DAYS)

    @property
    def is_overdue(self) -> bool:
        """是否逾期：未归还且借期超过 30 天。"""
        return self.return_date is None and self.overdue_days > 0

    def __repr__(self) -> str:
        return (
            f"<BorrowRecord id={self.id} book_id={self.book_id} "
            f"borrower={self.borrower!r} returned={self.is_returned}>"
        )
