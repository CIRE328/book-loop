"""FastAPI 应用入口。

职责：
1. 应用启动时调用 init_db()，按 sql/init.sql 建表与视图（幂等）
2. 配置 CORS，允许前端（Vite 5173）跨域访问
3. 把 Pydantic 校验错误统一转成 400 + 中文提示
4. 挂载业务路由，提供 /api/health 健康检查
"""

from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy import text

from .database import engine, init_db
from .routers import books, borrows, stats
from .schemas import FIELD_LABELS


@asynccontextmanager
async def lifespan(app: FastAPI):
    """应用生命周期：启动时初始化数据库结构，关闭时无需额外处理。"""
    init_db()
    yield


app = FastAPI(
    title="BookLoop API",
    description="班级/社团图书角借阅管理系统后端接口",
    version="0.1.0",
    lifespan=lifespan,
)

# 开发期允许 Vite 的两个本地地址跨域；生产期前端由后端静态托管，不涉及跨域。
# 若要支持局域网访问（如 --host 暴露给同学），把本机 IP 下的 5173 也加进来。
app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:5173",
        "http://127.0.0.1:5173",
    ],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.exception_handler(RequestValidationError)
async def validation_exception_handler(
    request: Request, exc: RequestValidationError
) -> JSONResponse:
    """把 Pydantic 的英文校验报错翻译成 400 + 中文提示。

    FastAPI 默认返回 422 和嵌套错误数组，前端不好直接用；
    这里统一改为 400，detail 只给一条最相关的可读信息。
    """
    first = exc.errors()[0]
    location = [part for part in first["loc"] if part != "body"]
    field = str(location[-1]) if location else ""
    label = FIELD_LABELS.get(field, field or "请求参数")
    error_type = first.get("type", "")
    message = str(first.get("msg", ""))

    if error_type == "missing":
        detail = f"{label}不能为空"
    elif error_type in ("greater_than_equal", "greater_than"):
        detail = f"{label}必须为大于 0 的整数"
    elif error_type in ("int_parsing", "int_type", "int_from_float"):
        detail = f"{label}必须是整数"
    elif error_type in ("string_too_long", "string_too_short"):
        detail = f"{label}长度不符合要求"
    elif error_type in ("date_parsing", "date_from_datetime_parsing"):
        detail = f"{label}格式应为 YYYY-MM-DD"
    else:
        # 自定义校验抛出的 ValueError 会被包成 "Value error, xxx"
        detail = message.removeprefix("Value error, ")

    return JSONResponse(status_code=400, content={"detail": detail})


app.include_router(books.router)
app.include_router(borrows.router)
app.include_router(borrows.records_router)
app.include_router(stats.router)


@app.get("/api/health", tags=["系统"])
def health_check() -> dict:
    """健康检查：数据库能连通时 db 为 ok，否则为 error。"""
    try:
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
        db_status = "ok"
    except Exception:
        db_status = "error"
    return {"status": "ok", "db": db_status}
