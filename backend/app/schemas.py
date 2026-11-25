"""接口层的 Pydantic 模型：入参校验 + 出参序列化。

约定：
- 入参模型负责"字符串去空格、必填非空、册数为正整数"这类字段级校验；
- 出参里的 available_copies / status 全部来自数据库视图，不在 Python 里二次计算；
- 校验失败统一由 main.py 的异常处理器转成 400 + 中文提示。
"""

from __future__ import annotations

from datetime import date, datetime

from pydantic import BaseModel, ConfigDict, Field, field_validator

# 字段中文名：异常处理器据此把 Pydantic 报错翻译成可读提示
FIELD_LABELS = {
    "title": "书名",
    "author": "作者",
    "isbn": "ISBN",
    "category": "分类",
    "total_copies": "馆藏总数",
    "borrower": "借阅人",
}

# 图书状态只允许这三值；与 v_book_status 视图的输出保持一致
BOOK_STATUSES = ("在架", "借出", "逾期")


class BookBase(BaseModel):
    """新增与编辑共用的字段定义。"""

    title: str = Field(..., max_length=200, description="书名，必填")
    author: str = Field(..., max_length=100, description="作者，必填")
    isbn: str = Field(..., max_length=20, description="ISBN，必填且唯一")
    category: str = Field("未分类", max_length=50, description="分类，可空，默认未分类")
    total_copies: int = Field(..., ge=1, le=100_000, description="馆藏总册数，正整数")

    @field_validator("title", "author", "isbn")
    @classmethod
    def not_blank(cls, value: str, info) -> str:
        """去掉首尾空格后不能为空，避免只输入空格也能通过。"""
        value = value.strip()
        if not value:
            raise ValueError(f"{FIELD_LABELS[info.field_name]}不能为空")
        return value

    @field_validator("category")
    @classmethod
    def normalize_category(cls, value: str) -> str:
        """分类留空时归入"未分类"。"""
        return value.strip() or "未分类"


class BookCreate(BookBase):
    """POST /api/books 的请求体。"""


class BookUpdate(BookBase):
    """PUT /api/books/{id} 的请求体（整体更新，字段与新增一致）。"""


class BookOut(BaseModel):
    """图书出参：包含由视图实时算出的可借数量与状态。"""

    model_config = ConfigDict(from_attributes=True)

    id: int
    title: str
    author: str
    isbn: str
    category: str
    total_copies: int
    borrowed_copies: int
    available_copies: int
    overdue_copies: int
    status: str
    created_at: datetime


class BookListOut(BaseModel):
    """图书列表出参。"""

    total: int
    items: list[BookOut]


class BorrowCreate(BaseModel):
    """POST /api/books/{id}/borrow 的请求体：只需要借阅人姓名。"""

    borrower: str = Field(..., max_length=50, description="借阅人姓名，必填")

    @field_validator("borrower")
    @classmethod
    def not_blank(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("借阅人不能为空")
        return value


class BorrowRecordOut(BaseModel):
    """借阅记录出参（归还接口返回），含按 30 天借期算出的逾期天数。"""

    model_config = ConfigDict(from_attributes=True)

    id: int
    book_id: int
    title: str
    borrower: str
    borrow_date: date
    due_date: date
    return_date: date | None
    overdue_days: int
    status: str


class StatsOut(BaseModel):
    """看板统计（册级口径，对齐需求分析 4.5）。

    - 总册数 = 全部图书 total_copies 之和
    - 在借册数 = 未归还借阅记录条数（一册书 = 一条未归还记录）
    - 可借册数 = 总册数 - 在借册数
    - 逾期记录数 = 未归还且借出超过 30 天的记录条数

    注意：这里按"册"统计，而 /api/books 的 status 筛选按"图书行"计数，
    两者口径不同，不再要求数值相等。
    """

    total_copies: int
    borrowed_copies: int
    available_copies: int
    overdue_records: int


class BorrowListOut(BaseModel):
    """借阅记录列表出参。"""

    total: int
    items: list[BorrowRecordOut]


class PopularItem(BaseModel):
    """热门图书条目：按历史借阅次数统计。"""

    book_id: int
    title: str
    borrow_count: int


class PopularListOut(BaseModel):
    """热门图书出参。"""

    items: list[PopularItem]


class CategoriesOut(BaseModel):
    """分类下拉出参（去重后的分类名）。"""

    items: list[str]
