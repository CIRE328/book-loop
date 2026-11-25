"""数据库连接层：读取 .env、创建引擎与会话、启动时建表。

职责划分：
1. 从项目根目录的 .env 读取 MySQL 连接配置（密码不写进代码）
2. 创建 SQLAlchemy 引擎与会话工厂
3. 提供 FastAPI 依赖 get_db()，每个请求一个会话、用完必关
4. 启动时执行 sql/init.sql，保证表与视图存在（幂等）

注意：本文件不做任何 pip / conda 操作，依赖全部来自 conda 环境 bookloop。
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Generator

from dotenv import load_dotenv
from sqlalchemy import create_engine, text
from sqlalchemy.engine import URL
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

# 项目根目录：backend/app/database.py -> app -> backend -> 根目录
PROJECT_ROOT = Path(__file__).resolve().parents[2]
load_dotenv(PROJECT_ROOT / ".env")

DB_HOST = os.getenv("DB_HOST", "127.0.0.1")
DB_PORT = int(os.getenv("DB_PORT", "3306"))
DB_USER = os.getenv("DB_USER", "bookloop")
DB_PASSWORD = os.getenv("DB_PASSWORD", "")
DB_NAME = os.getenv("DB_NAME", "bookloop")

# 用 URL.create 拼接连接串：密码里含 @ : / 等特殊字符时也能正确转义，
# query 里显式指定 utf8mb4，避免中文书名出现乱码。
DATABASE_URL = URL.create(
    "mysql+pymysql",
    username=DB_USER,
    password=DB_PASSWORD,
    host=DB_HOST,
    port=DB_PORT,
    database=DB_NAME,
    query={"charset": "utf8mb4"},
)

# pool_pre_ping: 连接空闲被 MySQL 断开前先探活，避免 "MySQL server has gone away"
# pool_recycle: 每小时回收连接，绕过 MySQL 默认 8 小时 wait_timeout
engine = create_engine(
    DATABASE_URL,
    pool_pre_ping=True,
    pool_recycle=3600,
    echo=False,
)

# 会话工厂：请求内共享一个 Session，请求结束由 get_db 关闭
SessionLocal = sessionmaker(
    bind=engine,
    autocommit=False,
    autoflush=False,
    expire_on_commit=False,
)


class Base(DeclarativeBase):
    """所有 ORM 模型的基类。"""


def get_db() -> Generator[Session, None, None]:
    """FastAPI 依赖：为每个请求提供一个数据库会话，结束时自动关闭。"""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def _iter_statements(sql_text: str) -> Generator[str, None, None]:
    """把 init.sql 拆成单条语句。

    只做本项目需要的简单处理：去掉空行与整行 `--` 注释、按分号切分；
    并跳过 CREATE DATABASE / USE —— 应用是以 bookloop 用户连库的，
    没有建库权限，库由管理员事先创建好。
    """
    lines = [
        line
        for line in sql_text.splitlines()
        if line.strip() and not line.strip().startswith("--")
    ]
    for chunk in "\n".join(lines).split(";"):
        statement = chunk.strip()
        if not statement:
            continue
        upper = statement.upper()
        if upper.startswith("CREATE DATABASE") or upper.startswith("USE "):
            continue
        yield statement


def init_db() -> None:
    """按 sql/init.sql 初始化表结构与视图。

    脚本里的语句都是 IF NOT EXISTS / CREATE OR REPLACE VIEW，
    因此每次启动执行都是安全的，不会清空既有数据。
    """
    sql_path = PROJECT_ROOT / "sql" / "init.sql"
    sql_text = sql_path.read_text(encoding="utf-8")
    with engine.begin() as conn:
        for statement in _iter_statements(sql_text):
            conn.execute(text(statement))
