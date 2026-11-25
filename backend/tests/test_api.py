"""BookLoop 后端接口测试（仅依赖标准库，不需要 pip 安装任何包）。

运行前：conda 环境 bookloop 已就绪、MySQL 可连接。
运行方式（在 backend 目录）：
    python -m unittest discover -s tests -v

说明：
- 测试会在 8010 端口自行启动一个 uvicorn 子进程，不会影响你手动开的 8000；
- 测试数据统一用 ISBN 前缀 "TEST-" 标记，每个用例前后自动清理，不会动到真实数据；
- 逾期用例直接改库把借出日期推到 31/35 天前，用于验证状态与天数的计算。
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
import unittest
import urllib.error
import urllib.parse
import urllib.request
from datetime import date, timedelta
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND_DIR))

from sqlalchemy import text  # noqa: E402

from app.database import engine  # noqa: E402

HOST = "127.0.0.1"
PORT = int(os.environ.get("BOOKLOOP_TEST_PORT", "8010"))
BASE = f"http://{HOST}:{PORT}"
TEST_ISBN_PREFIX = "TEST-"


# --------------------------------------------------------------------------
# HTTP 与进程辅助
# --------------------------------------------------------------------------
def http(method: str, path: str, payload: dict | None = None) -> tuple[int, dict | list | None]:
    """发请求，返回 (状态码, JSON 或 None)，4xx/5xx 不抛异常。"""
    url = f"{BASE}{path}"
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    request = urllib.request.Request(
        url,
        data=data,
        method=method,
        headers={"Content-Type": "application/json; charset=utf-8"},
    )
    try:
        with urllib.request.urlopen(request, timeout=10) as response:
            raw = response.read().decode("utf-8")
            return response.status, (json.loads(raw) if raw else None)
    except urllib.error.HTTPError as error:
        raw = error.read().decode("utf-8")
        try:
            body = json.loads(raw)
        except json.JSONDecodeError:
            body = raw
        return error.code, body


def get(path: str) -> tuple[int, dict | list | None]:
    return http("GET", path)


def post(path: str, payload: dict | None = None) -> tuple[int, dict | list | None]:
    return http("POST", path, payload)


def put(path: str, payload: dict) -> tuple[int, dict | list | None]:
    return http("PUT", path, payload)


def delete(path: str) -> tuple[int, dict | list | None]:
    return http("DELETE", path)


def q(value: str) -> str:
    """查询参数编码（中文必须编码）。"""
    return urllib.parse.quote(str(value))


class ServerProcess:
    """在测试端口上拉起/停止 uvicorn。"""

    def __init__(self) -> None:
        self.proc: subprocess.Popen | None = None

    def start(self) -> None:
        if self.is_ready():
            return
        self.proc = subprocess.Popen(
            [
                sys.executable,
                "-m",
                "uvicorn",
                "app.main:app",
                "--host",
                HOST,
                "--port",
                str(PORT),
            ],
            cwd=str(BACKEND_DIR),
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        deadline = time.time() + 30
        while time.time() < deadline:
            if self.is_ready():
                return
            time.sleep(0.4)
        raise RuntimeError(f"后端未能在 {PORT} 端口启动")

    def stop(self) -> None:
        if self.proc is None:
            return
        self.proc.terminate()
        try:
            self.proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            self.proc.kill()
        self.proc = None
        # 等待端口释放
        deadline = time.time() + 10
        while time.time() < deadline and self.is_ready():
            time.sleep(0.2)

    @staticmethod
    def is_ready() -> bool:
        try:
            status, _ = http("GET", "/api/health")
            return status == 200
        except (urllib.error.URLError, ConnectionError, TimeoutError):
            return False


def clean_test_data() -> None:
    """只清理 ISBN 以 TEST- 开头的测试数据，不碰真实数据。"""
    with engine.begin() as conn:
        conn.execute(
            text(
                "DELETE r FROM borrow_records r "
                "JOIN books b ON b.id = r.book_id "
                "WHERE b.isbn LIKE :p"
            ),
            {"p": f"{TEST_ISBN_PREFIX}%"},
        )
        conn.execute(
            text("DELETE FROM books WHERE isbn LIKE :p"),
            {"p": f"{TEST_ISBN_PREFIX}%"},
        )


def set_unreturned_borrow_date(book_id: int, days_ago: int) -> None:
    """把某书当前未归还记录的借出日期改到 N 天前（用于逾期用例）。"""
    with engine.begin() as conn:
        conn.execute(
            text(
                "UPDATE borrow_records "
                "SET borrow_date = DATE_SUB(CURDATE(), INTERVAL :d DAY), "
                "    due_date = DATE_SUB(CURDATE(), INTERVAL :d - 30 DAY) "
                "WHERE book_id = :b AND return_date IS NULL"
            ),
            {"d": days_ago, "b": book_id},
        )


def count_books() -> int:
    with engine.connect() as conn:
        return int(
            conn.execute(
                text("SELECT COUNT(*) FROM books WHERE isbn LIKE :p"),
                {"p": f"{TEST_ISBN_PREFIX}%"},
            ).scalar()
        )


def stats_snapshot() -> dict:
    """看板是全局口径，测试用"前后差值"断言，避免受库里真实数据影响。"""
    status, body = get("/api/stats")
    assert status == 200
    return body


# --------------------------------------------------------------------------
# 基类
# --------------------------------------------------------------------------
class ApiTestCase(unittest.TestCase):
    server = ServerProcess()

    @classmethod
    def setUpClass(cls) -> None:
        cls.server.start()
        clean_test_data()

    @classmethod
    def tearDownClass(cls) -> None:
        clean_test_data()
        cls.server.stop()

    def setUp(self) -> None:
        clean_test_data()

    # ---- 常用构造 ----
    def create_book(
        self,
        title: str = "测试图书",
        isbn: str = "TEST-0001",
        copies: int = 1,
        author: str = "测试作者",
        category: str = "测试分类",
    ) -> int:
        status, body = post(
            "/api/books",
            {
                "title": title,
                "author": author,
                "isbn": isbn,
                "category": category,
                "total_copies": copies,
            },
        )
        self.assertEqual(status, 201, body)
        return body["id"]

    def get_book(self, book_id: int) -> dict:
        status, body = get("/api/books")
        self.assertEqual(status, 200)
        for item in body["items"]:
            if item["id"] == book_id:
                return item
        self.fail(f"图书 {book_id} 不在列表中")

    def borrow(self, book_id: int, borrower: str = "张三") -> tuple[int, dict]:
        return post(f"/api/books/{book_id}/borrow", {"borrower": borrower})


# --------------------------------------------------------------------------
# 1. 图书入库 / 编辑 / 删除（TC-BOOK-01 ~ 14）
# --------------------------------------------------------------------------
class TestBooks(ApiTestCase):
    def test_book_01_create_ok(self) -> None:
        """TC-BOOK-01：正常新增，可借数量=录入册数。"""
        status, body = post(
            "/api/books",
            {
                "title": "红楼梦",
                "author": "曹雪芹",
                "isbn": "TEST-BOOK-01",
                "category": "文学",
                "total_copies": 2,
            },
        )
        self.assertEqual(status, 201)
        self.assertEqual(body["available_copies"], 2)
        self.assertEqual(body["status"], "在架")

    def test_book_02_title_empty(self) -> None:
        """TC-BOOK-02：书名为空 → 400，图书数不变。"""
        before = count_books()
        status, body = post(
            "/api/books",
            {"title": "", "author": "某人", "isbn": "TEST-BOOK-02", "total_copies": 1},
        )
        self.assertEqual(status, 400)
        self.assertIn("书名不能为空", body["detail"])
        self.assertEqual(count_books(), before)

    def test_book_03_title_spaces(self) -> None:
        """TC-BOOK-03：书名全空格 → 400（同时验证 TC-COMMON-03 不写库）。"""
        before = count_books()
        status, body = post(
            "/api/books",
            {"title": "   ", "author": "某人", "isbn": "TEST-BOOK-03", "total_copies": 1},
        )
        self.assertEqual(status, 400)
        self.assertIn("书名不能为空", body["detail"])
        self.assertEqual(count_books(), before)

    def test_book_04_copies_zero(self) -> None:
        """TC-BOOK-04：册数 0 → 400。"""
        status, body = post(
            "/api/books",
            {"title": "测试书A", "author": "某人", "isbn": "TEST-BOOK-04", "total_copies": 0},
        )
        self.assertEqual(status, 400)
        self.assertIn("馆藏总数", body["detail"])

    def test_book_05_copies_negative(self) -> None:
        """TC-BOOK-05：册数 -1 → 400。"""
        status, body = post(
            "/api/books",
            {"title": "测试书B", "author": "某人", "isbn": "TEST-BOOK-05", "total_copies": -1},
        )
        self.assertEqual(status, 400)

    def test_book_06_copies_not_int(self) -> None:
        """TC-BOOK-06：册数为非数字 → 400。"""
        status, body = post(
            "/api/books",
            {"title": "测试书C", "author": "某人", "isbn": "TEST-BOOK-06", "total_copies": "三"},
        )
        self.assertEqual(status, 400)
        self.assertIn("馆藏总数", body["detail"])

    def test_book_07_copies_one(self) -> None:
        """TC-BOOK-07：册数边界 1 → 可借 1。"""
        book_id = self.create_book(isbn="TEST-BOOK-07", copies=1)
        self.assertEqual(self.get_book(book_id)["available_copies"], 1)

    def test_book_08_duplicate_isbn(self) -> None:
        """TC-BOOK-08：ISBN 重复 → 409。"""
        self.create_book(isbn="TEST-BOOK-08")
        status, body = post(
            "/api/books",
            {"title": "另一本", "author": "某人", "isbn": "TEST-BOOK-08", "total_copies": 1},
        )
        self.assertEqual(status, 409)
        self.assertIn("ISBN", body["detail"])

    def test_book_11_update_ok(self) -> None:
        """TC-BOOK-11：编辑成功 → 200 且字段已更新。"""
        book_id = self.create_book(title="红楼梦", isbn="TEST-BOOK-11", copies=2)
        status, body = put(
            f"/api/books/{book_id}",
            {
                "title": "红楼梦（修订版）",
                "author": "曹雪芹",
                "isbn": "TEST-BOOK-11",
                "category": "文学",
                "total_copies": 3,
            },
        )
        self.assertEqual(status, 200)
        self.assertEqual(body["title"], "红楼梦（修订版）")
        self.assertEqual(body["total_copies"], 3)

    def test_book_12_update_duplicate_isbn(self) -> None:
        """TC-BOOK-12：编辑时 ISBN 与他人重复 → 409。"""
        self.create_book(isbn="TEST-BOOK-12A")
        book_id = self.create_book(isbn="TEST-BOOK-12B")
        status, body = put(
            f"/api/books/{book_id}",
            {
                "title": "改名",
                "author": "作者",
                "isbn": "TEST-BOOK-12A",
                "category": "测试分类",
                "total_copies": 1,
            },
        )
        self.assertEqual(status, 409)
        self.assertIn("ISBN", body["detail"])

    def test_book_13_delete_with_records(self) -> None:
        """TC-BOOK-13：有借阅记录的图书删除 → 409。"""
        book_id = self.create_book(isbn="TEST-BOOK-13")
        self.borrow(book_id)
        status, body = delete(f"/api/books/{book_id}")
        self.assertEqual(status, 409)
        self.assertIn("借阅记录", body["detail"])

    def test_book_14_delete_without_records(self) -> None:
        """TC-BOOK-14：无借阅记录的图书删除 → 204 且列表不再包含。"""
        book_id = self.create_book(isbn="TEST-BOOK-14")
        status, _ = delete(f"/api/books/{book_id}")
        self.assertEqual(status, 204)
        _, body = get("/api/books")
        self.assertNotIn(book_id, [item["id"] for item in body["items"]])

    def test_update_total_less_than_borrowed(self) -> None:
        """补充用例：编辑时馆藏总数小于在借数 → 400。"""
        book_id = self.create_book(isbn="TEST-BOOK-15", copies=2)
        self.borrow(book_id)
        self.borrow(book_id, "李四")
        status, body = put(
            f"/api/books/{book_id}",
            {
                "title": "测试图书",
                "author": "测试作者",
                "isbn": "TEST-BOOK-15",
                "category": "测试分类",
                "total_copies": 1,
            },
        )
        self.assertEqual(status, 400)
        self.assertIn("在借", body["detail"])


# --------------------------------------------------------------------------
# 2. 借出与归还（TC-BORROW-01 ~ 09、TC-RETURN-01 ~ 07）
# --------------------------------------------------------------------------
class TestBorrowReturn(ApiTestCase):
    def test_borrow_01_normal(self) -> None:
        """TC-BORROW-01：正常借出，可借 -1，记录状态在借。"""
        book_id = self.create_book(isbn="TEST-BRW-01", copies=3)
        status, body = self.borrow(book_id, "张三")
        self.assertEqual(status, 201)
        self.assertEqual(body["available_copies"], 2)
        self.assertEqual(body["status"], "在架")  # 多册模式：仍有可借，故在架

    def test_borrow_02_full_blocked(self) -> None:
        """TC-BORROW-02：可借为 0 再借 → 409，记录只增 1 条。"""
        book_id = self.create_book(isbn="TEST-BRW-02", copies=1)
        self.assertEqual(self.borrow(book_id, "张三")[0], 201)
        status, body = self.borrow(book_id, "李四")
        self.assertEqual(status, 409)
        self.assertIn("已全部借出", body["detail"])

        _, borrows = get(f"/api/borrows?book_id={book_id}")
        self.assertEqual(borrows["total"], 1)

    def test_borrow_03_until_full(self) -> None:
        """TC-BORROW-03：连续借 3 次到 0，第 4 次被拒。"""
        book_id = self.create_book(isbn="TEST-BRW-03", copies=3)
        for index, name in enumerate(["张三", "李四", "王五"]):
            status, body = self.borrow(book_id, name)
            self.assertEqual(status, 201)
            self.assertEqual(body["available_copies"], 2 - index)
        status, _ = self.borrow(book_id, "赵六")
        self.assertEqual(status, 409)

    def test_borrow_04_borrower_empty(self) -> None:
        """TC-BORROW-04：借阅人为空 → 400，可借数不变。"""
        book_id = self.create_book(isbn="TEST-BRW-04", copies=1)
        status, body = self.borrow(book_id, "")
        self.assertEqual(status, 400)
        self.assertIn("借阅人不能为空", body["detail"])
        self.assertEqual(self.get_book(book_id)["available_copies"], 1)

    def test_borrow_05_borrower_spaces(self) -> None:
        """TC-BORROW-05：借阅人全空格 → 400。"""
        book_id = self.create_book(isbn="TEST-BRW-05", copies=1)
        status, body = self.borrow(book_id, "   ")
        self.assertEqual(status, 400)
        self.assertIn("借阅人不能为空", body["detail"])

    def test_borrow_06_due_date_auto(self) -> None:
        """TC-BORROW-06：借出日期=今天，应还日期=今天+30 天。"""
        book_id = self.create_book(isbn="TEST-BRW-06", copies=1)
        self.borrow(book_id)
        _, borrows = get(f"/api/borrows?book_id={book_id}")
        record = borrows["items"][0]
        self.assertEqual(record["borrow_date"], date.today().isoformat())
        self.assertEqual(
            record["due_date"], (date.today() + timedelta(days=30)).isoformat()
        )

    def test_borrow_07_status_when_full(self) -> None:
        """TC-BORROW-07：借满后状态变为借出。"""
        book_id = self.create_book(isbn="TEST-BRW-07", copies=1)
        self.borrow(book_id)
        self.assertEqual(self.get_book(book_id)["status"], "借出")

    def test_borrow_08_query_record(self) -> None:
        """TC-BORROW-08：按借阅人查询记录 → 能查到且状态在借。"""
        book_id = self.create_book(isbn="TEST-BRW-08", copies=1)
        self.borrow(book_id, "张三")
        status, body = get(f"/api/borrows?q={q('张三')}")
        self.assertEqual(status, 200)
        self.assertGreaterEqual(body["total"], 1)
        record = body["items"][0]
        self.assertEqual(record["status"], "在借")
        self.assertEqual(record["borrower"], "张三")

    def test_return_01_normal(self) -> None:
        """TC-RETURN-01：正常归还，可借回补、状态已归还。"""
        book_id = self.create_book(isbn="TEST-RET-01", copies=3)
        self.borrow(book_id)
        status, body = post(f"/api/books/{book_id}/return")
        self.assertEqual(status, 200)
        self.assertEqual(body["status"], "已归还")
        self.assertEqual(body["return_date"], date.today().isoformat())
        self.assertEqual(self.get_book(book_id)["available_copies"], 3)

    def test_return_02_double(self) -> None:
        """TC-RETURN-02：重复归还 → 409，可借数不再变化。"""
        book_id = self.create_book(isbn="TEST-RET-02", copies=1)
        self.borrow(book_id)
        self.assertEqual(post(f"/api/books/{book_id}/return")[0], 200)
        status, body = post(f"/api/books/{book_id}/return")
        self.assertEqual(status, 409)
        self.assertIn("在架", body["detail"])
        self.assertEqual(self.get_book(book_id)["available_copies"], 1)

    def test_return_03_restore(self) -> None:
        """TC-RETURN-03：借满后归还，状态恢复在架。"""
        book_id = self.create_book(isbn="TEST-RET-03", copies=1)
        self.borrow(book_id)
        self.assertEqual(self.get_book(book_id)["status"], "借出")
        post(f"/api/books/{book_id}/return")
        self.assertEqual(self.get_book(book_id)["status"], "在架")


# --------------------------------------------------------------------------
# 3. 逾期计算（TC-RETURN-04 ~ 06、TC-DASH-02）
# --------------------------------------------------------------------------
class TestOverdue(ApiTestCase):
    def test_overdue_31_days(self) -> None:
        """借出 31 天：状态逾期、逾期 1 天、再借被拒、归还标逾期归还。"""
        book_id = self.create_book(isbn="TEST-OVD-01", copies=1)
        self.borrow(book_id, "王五")
        set_unreturned_borrow_date(book_id, 31)

        book = self.get_book(book_id)
        self.assertEqual(book["status"], "逾期")
        self.assertEqual(book["overdue_copies"], 1)

        _, borrows = get(f"/api/borrows?status=overdue&book_id={book_id}")
        self.assertEqual(borrows["total"], 1)
        self.assertEqual(borrows["items"][0]["overdue_days"], 1)

        status, body = self.borrow(book_id, "李四")
        self.assertEqual(status, 409)
        self.assertIn("逾期", body["detail"])

        status, body = post(f"/api/books/{book_id}/return")
        self.assertEqual(status, 200)
        self.assertEqual(body["status"], "逾期归还")
        self.assertEqual(body["overdue_days"], 1)
        self.assertEqual(self.get_book(book_id)["status"], "在架")

    def test_overdue_35_days(self) -> None:
        """借出 35 天 → 逾期天数 5。"""
        book_id = self.create_book(isbn="TEST-OVD-02", copies=1)
        self.borrow(book_id)
        set_unreturned_borrow_date(book_id, 35)

        _, borrows = get(f"/api/borrows?status=overdue&book_id={book_id}")
        self.assertEqual(borrows["items"][0]["overdue_days"], 5)

        _, body = post(f"/api/books/{book_id}/return")
        self.assertEqual(body["overdue_days"], 5)
        self.assertEqual(body["status"], "逾期归还")

    def test_not_overdue_3_days(self) -> None:
        """借出 3 天 → 未逾期，归还标已归还且天数为 0。"""
        book_id = self.create_book(isbn="TEST-OVD-03", copies=1)
        self.borrow(book_id)
        set_unreturned_borrow_date(book_id, 3)

        self.assertEqual(self.get_book(book_id)["status"], "借出")
        _, body = post(f"/api/books/{book_id}/return")
        self.assertEqual(body["status"], "已归还")
        self.assertEqual(body["overdue_days"], 0)


# --------------------------------------------------------------------------
# 4. 检索筛选 / 看板（TC-SEARCH-01 ~ 07、TC-DASH-01 ~ 06）
# --------------------------------------------------------------------------
class TestSearchStats(ApiTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.book_a = self.create_book(
            title="西游记测试本",
            isbn="TEST-SEA-01",
            copies=3,
            author="吴承恩测试",
            category="文学",
        )
        self.book_b = self.create_book(
            title="三体测试本",
            isbn="TEST-SEA-02",
            copies=1,
            author="刘慈欣测试",
            category="科幻",
        )

    def test_search_by_title(self) -> None:
        """TC-SEARCH-01：书名片段命中。"""
        _, body = get(f"/api/books?keyword={q('西游')}")
        self.assertIn(self.book_a, [item["id"] for item in body["items"]])

    def test_search_by_author_and_isbn(self) -> None:
        """TC-SEARCH-02：作者 / ISBN 也能命中。"""
        _, by_author = get(f"/api/books?keyword={q('吴承恩测试')}")
        self.assertIn(self.book_a, [item["id"] for item in by_author["items"]])
        _, by_isbn = get("/api/books?keyword=TEST-SEA-02")
        self.assertIn(self.book_b, [item["id"] for item in by_isbn["items"]])

    def test_search_no_match(self) -> None:
        """TC-SEARCH-03：无结果 → total=0（前端显示空状态）。"""
        _, body = get(f"/api/books?keyword={q('不存在的书名xyz')}")
        self.assertEqual(body["total"], 0)
        self.assertEqual(body["items"], [])

    def test_search_empty_keyword(self) -> None:
        """TC-SEARCH-04：关键词为空 → 返回全部（含本次创建的两本）。"""
        _, body = get("/api/books")
        ids = [item["id"] for item in body["items"]]
        self.assertIn(self.book_a, ids)
        self.assertIn(self.book_b, ids)

    def test_filter_category_and_status(self) -> None:
        """TC-SEARCH-05：分类 + 状态组合筛选。"""
        _, body = get(f"/api/books?category={q('文学')}&status={q('在架')}")
        ids = [item["id"] for item in body["items"]]
        self.assertIn(self.book_a, ids)
        self.assertNotIn(self.book_b, ids)

    def test_filter_status_excludes_full(self) -> None:
        """TC-SEARCH-06：借满的图书不出现在"在架"结果中。"""
        self.borrow(self.book_b)
        _, body = get(f"/api/books?status={q('在架')}")
        self.assertNotIn(self.book_b, [item["id"] for item in body["items"]])

    def test_reset_filters(self) -> None:
        """TC-SEARCH-07：清空筛选恢复全部（前端清空后不传参数）。"""
        _, body = get("/api/books")
        ids = [item["id"] for item in body["items"]]
        self.assertIn(self.book_a, ids)
        self.assertIn(self.book_b, ids)

    def test_invalid_status(self) -> None:
        """非法状态筛选 → 400。"""
        status, _ = get("/api/books?status=abc")
        self.assertEqual(status, 400)

    def test_categories_endpoint(self) -> None:
        """TC-SEARCH-05 数据源：分类下拉去重返回。"""
        _, body = get("/api/books/categories")
        self.assertIn("文学", body["items"])
        self.assertIn("科幻", body["items"])


# --------------------------------------------------------------------------
# 4.5 看板：册级统计（TC-DASH-01 ~ 06）
# --------------------------------------------------------------------------
class TestDashboard(ApiTestCase):
    """看板为册级口径：总册数 / 在借册数 / 可借册数 / 逾期记录数。

    库里可能已有真实数据，统计一律用"基线 + 增量"断言。
    """

    def test_dash_01_ten_copies_three_borrowed(self) -> None:
        """TC-DASH-01：新增 10 册、借出 3 册 → 总 +10、在借 +3、可借 +7。"""
        baseline = stats_snapshot()
        book_ids = [
            self.create_book(isbn=f"TEST-DASH-1{index}", copies=copies)
            for index, copies in enumerate((3, 3, 2, 2))
        ]
        for book_id in book_ids[:3]:
            self.borrow(book_id, "演示读者")

        stats = stats_snapshot()
        self.assertEqual(stats["total_copies"], baseline["total_copies"] + 10)
        self.assertEqual(stats["borrowed_copies"], baseline["borrowed_copies"] + 3)
        self.assertEqual(stats["available_copies"], baseline["available_copies"] + 7)
        self.assertEqual(
            stats["available_copies"], stats["total_copies"] - stats["borrowed_copies"]
        )

    def test_dash_02_overdue_records(self) -> None:
        """TC-DASH-02：2 条借出超 30 天未归还 → 逾期记录数 +2。"""
        baseline = stats_snapshot()
        for index in range(2):
            book_id = self.create_book(isbn=f"TEST-DASH-2{index}", copies=1)
            self.borrow(book_id, f"逾期读者{index}")
            set_unreturned_borrow_date(book_id, 31 + index)

        stats = stats_snapshot()
        self.assertEqual(stats["overdue_records"], baseline["overdue_records"] + 2)
        # 逾期记录仍属于在借
        self.assertEqual(stats["borrowed_copies"], baseline["borrowed_copies"] + 2)

    def test_dash_03_borrow_updates_cards(self) -> None:
        """TC-DASH-03：新增 1 条借出 → 在借 +1、可借 -1、逾期不变。"""
        baseline = stats_snapshot()
        book_id = self.create_book(isbn="TEST-DASH-30", copies=3)
        self.borrow(book_id, "张三")

        stats = stats_snapshot()
        self.assertEqual(stats["total_copies"], baseline["total_copies"] + 3)
        self.assertEqual(stats["borrowed_copies"], baseline["borrowed_copies"] + 1)
        self.assertEqual(stats["available_copies"], baseline["available_copies"] + 2)
        self.assertEqual(stats["overdue_records"], baseline["overdue_records"])

    def test_dash_04_empty(self) -> None:
        """TC-DASH-04：全库无数据时四项为 0、热门为空（需空库）。"""
        baseline = stats_snapshot()
        if baseline["total_copies"] or baseline["borrowed_copies"]:
            self.skipTest("当前库已有真实数据，跳过「空数据」验收（需空库验证）")

        self.assertEqual(
            stats_snapshot(),
            {
                "total_copies": 0,
                "borrowed_copies": 0,
                "available_copies": 0,
                "overdue_records": 0,
            },
        )
        _, popular = get("/api/stats/popular")
        self.assertEqual(popular["items"], [])

    def test_total_copies_matches_list_sum(self) -> None:
        """跨口径校验：看板总册数 = 图书列表中各行 total_copies 之和。"""
        self.create_book(isbn="TEST-DASH-40", copies=4)
        stats = stats_snapshot()
        _, body = get("/api/books")
        self.assertEqual(
            stats["total_copies"], sum(item["total_copies"] for item in body["items"])
        )

    def test_popular_ordering(self) -> None:
        """TC-DASH-05：热门图书按借阅次数降序。"""
        book_a = self.create_book(isbn="TEST-DASH-51", copies=2)
        book_b = self.create_book(isbn="TEST-DASH-52", copies=2)
        for _ in range(2):
            self.borrow(book_a, "甲")
            post(f"/api/books/{book_a}/return")
        self.borrow(book_b, "乙")
        post(f"/api/books/{book_b}/return")

        _, body = get("/api/stats/popular?limit=50")
        counts = {item["book_id"]: item["borrow_count"] for item in body["items"]}
        self.assertEqual(counts.get(book_a), 2)
        self.assertEqual(counts.get(book_b), 1)

        ordered = [item["borrow_count"] for item in body["items"]]
        self.assertEqual(ordered, sorted(ordered, reverse=True))

    def test_status_filter_still_book_level(self) -> None:
        """确认 /api/books 的 status 筛选仍按图书行计数（不被改成册级）。"""
        book_id = self.create_book(isbn="TEST-DASH-60", copies=3)
        self.borrow(book_id)  # 借 1 册，未借满
        _, body = get(f"/api/books?status={q('在架')}")
        self.assertIn(book_id, [item["id"] for item in body["items"]])


# --------------------------------------------------------------------------
# 5. 持久化：重启服务后数据仍在（TC-BOOK-10、TC-BORROW-09、TC-RETURN-07、TC-COMMON-01）
# --------------------------------------------------------------------------
class TestPersistence(ApiTestCase):
    def test_restart_keeps_data(self) -> None:
        """新增图书 + 借出 + 归还 → 重启后端 → 数据仍可查询。"""
        book_id = self.create_book(title="持久化测试", isbn="TEST-PER-01", copies=2)
        self.borrow(book_id, "张三")
        return_status, _ = post(f"/api/books/{book_id}/return")
        self.assertEqual(return_status, 200)

        self.server.stop()
        self.server.start()

        _, body = get(f"/api/books?keyword={q('持久化测试')}")
        self.assertEqual(body["total"], 1)
        book = body["items"][0]
        self.assertEqual(book["id"], book_id)
        self.assertEqual(book["available_copies"], 2)

        _, borrows = get(f"/api/borrows?book_id={book_id}")
        self.assertEqual(borrows["total"], 1)
        self.assertEqual(borrows["items"][0]["status"], "已归还")
        self.assertIsNotNone(borrows["items"][0]["return_date"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
