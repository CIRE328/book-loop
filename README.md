# BookLoop · 班级/社团图书角借阅管理系统

BookLoop 是一个面向**班级、社团图书角**的轻量级图书借阅管理系统，用于替代纸质登记本，解决"书借给谁了、什么时候该还、还剩几本"三个最基本的问题。

适用用户：

- **图书管理员**：班级/社团中负责图书角的 1～3 名同学，负责图书入库、借出登记、归还登记、查看逾期情况。
- **读者**：班级或社团成员，无系统账号，当面或口头提出借阅/归还，自行检索想借的书。

系统按单机、单管理员的场景设计：管理员在图书角的电脑上打开网页完成全部操作，无需登录、无需联网协作。

## 技术栈

| 层次 | 选型 |
|---|---|
| 后端 | Python 3.14 + FastAPI + SQLAlchemy 2.x + Pydantic |
| 数据库 | MySQL 8.0（InnoDB、utf8mb4），SQL 视图做状态实时计算 |
| 数据库驱动 | PyMySQL（附带 `cryptography` 以支持 MySQL 8 默认认证插件） |
| 前端 | Node.js 26 LTS + Vite + 原生 JavaScript（不使用 Vue/React） |
| 依赖管理 | 后端：conda（environment.yml）；前端：npm |

## 运行环境要求

| 组件 | 版本/要求 |
|---|---|
| Python | **3.14.6**，位于本项目专用的 conda 隔离环境 `bookloop` 中 |
| conda | 使用 Anaconda Prompt 执行所有 Python 相关命令 |
| Node.js | **26 LTS**（`node -v` 应输出 `v26.x`） |
| MySQL | **8.0**，字符集 utf8mb4 |

**环境约束（必须遵守）**

- 所有 Python 命令都在 **Anaconda Prompt** 中执行；
- **不使用电脑上的全局 Python**，也不在 `base` 环境里安装依赖或运行项目；
- **禁止使用 pip**，所有 Python 包一律通过 `environment.yml` 由 conda 安装（channel 为 conda-forge）；
- 前端 npm 依赖属于 Node 项目常规做法，不受上述限制。

### 创建与激活 conda 环境

```bat
:: 1. 新建专用环境（若 conda-forge 上没有 3.14.6 的构建，可改为 python=3.14）
conda create -n bookloop python=3.14.6 -c conda-forge -y

:: 2. 激活
conda activate bookloop

:: 3. 确认解释器来自 bookloop 环境
where python
python -V
echo %CONDA_DEFAULT_ENV%
```

合格标准：`where python` 第一行为 `...\envs\bookloop\python.exe`，`python -V` 输出 `Python 3.14.6`，`echo %CONDA_DEFAULT_ENV%` 输出 `bookloop`。

退出环境：`conda deactivate`。

## 从克隆到可用：整体顺序

```
① 克隆仓库并检查目录
  → ② conda 建环境并安装后端依赖
  → ③ 建数据库与专用账号
  → ④ 复制 .env.example 为 .env 并填密码
  → ⑤ 启动后端（自动建表建视图）
  → ⑥ npm install 并启动前端
  → ⑦ 按"功能自检清单"验证
```

### ① 克隆并检查目录

```bat
git clone git@gitee.com:keqi-meng/book-loop.git
cd book-loop
dir
```

应能看到 `backend/`、`frontend/`、`sql/`、`docs/`、`environment.yml`、`.env.example`、`.gitignore`、`README.md`。

> **仓库里没有 `.env`、`node_modules`、`__pycache__`**（均被 `.gitignore` 忽略），克隆后必须按第 ②～④ 步自行生成；没有 `.env.example` 说明克隆不完整，请重新克隆。

## 安装与启动

### 1. 安装后端依赖（conda）

```bat
conda activate bookloop
cd /d "<项目路径>"
conda env create -f environment.yml
:: 若环境已存在，用下面的命令同步依赖
:: conda env update -f environment.yml --prune
```

验证：

```bat
conda list -n bookloop
python -c "import fastapi, uvicorn, sqlalchemy, pymysql, pydantic, dotenv; print('deps ok')"
```

**请勿使用 pip**。若某个包在 conda 中找不到，优先：

```bat
conda search <包名> -c conda-forge
conda install -n bookloop -c conda-forge <包名>
```

### 2. 初始化数据库

先创建数据库与专用账号（以 root 登录 MySQL 执行，密码用占位符）：

```bat
mysql -u root -p
```

```sql
CREATE DATABASE IF NOT EXISTS bookloop
  DEFAULT CHARACTER SET utf8mb4
  DEFAULT COLLATE utf8mb4_general_ci;

CREATE USER IF NOT EXISTS 'bookloop'@'localhost' IDENTIFIED BY '<你的密码>';
ALTER USER 'bookloop'@'localhost' IDENTIFIED BY '<你的密码>';
GRANT ALL PRIVILEGES ON bookloop.* TO 'bookloop'@'localhost';
FLUSH PRIVILEGES;
```

再执行建表脚本（会创建 `books`、`borrow_records` 与视图 `v_book_status`）：

```bat
cd /d "<项目路径>"
mysql -u root -p --default-character-set=utf8mb4 bookloop < "sql\init.sql"
```

> 脚本里含有中文默认值，**必须带 `--default-character-set=utf8mb4`**，否则 Windows 下可能报 `ERROR 1067 Invalid default value`。

### 3. 配置数据库连接

```bat
copy .env.example .env
notepad .env
```

填写 `DB_HOST`、`DB_PORT`、`DB_USER`、`DB_PASSWORD`、`DB_NAME`（详见下文"配置说明"）。

### 4. 启动后端

```bat
conda activate bookloop
cd /d "<项目路径>\backend"
python -m uvicorn app.main:app --reload --port 8000
```

- 启动时会自动按 `sql/init.sql` 建表 / 重建视图（幂等，不会清空数据）；
- 接口文档：<http://127.0.0.1:8000/docs>
- 健康检查：<http://127.0.0.1:8000/api/health>

### 5. 安装并启动前端

另开一个窗口：

```bat
cd /d "<项目路径>\frontend"
npm install
npm run dev
```

浏览器打开 <http://localhost:5173/>。前端通过 `vite.config.js` 把 `/api` 代理到 `http://127.0.0.1:8000`，因此代码里只写 `/api/xxx`，开发期不涉及跨域。

> 若 5173 端口被占用，Vite 会自动改用 5174 等端口，以终端输出的 `Local:` 地址为准。

### 6. 功能自检清单

启动完成后按顺序走一遍，全部符合即本地可用：

| # | 操作 | 预期结果 |
|---|---|---|
| 1 | 打开前端页面 | 看板四卡为"总册数 / 在借册数 / 可借册数 / 逾期记录"，初始均为 0；热门图书显示"暂无数据" |
| 2 | 点"添加图书"，填书名/作者/ISBN/分类/册数 → 保存 | 列表出现该行，"可借 / 总数"等于录入册数，状态"在架" |
| 3 | 点该行"借出"，填写借阅人 → 确认 | 可借数 -1，看板"在借册数"+1，记录区"在借"出现该条 |
| 4 | 在记录区点"归还" → 确认 | 可借数回补，记录出现在"已归还"标签，状态"已归还" |
| 5 | 搜索框输入书名片段 | 列表只剩匹配项 |
| 6 | 切换分类 / 状态筛选，再点"重置" | 结果随之变化，重置后恢复全部 |
| 7 | 关闭浏览器与前后端后重新启动 | 之前录入的数据仍在 |

### 7. 运行后端自动化测试（可选）

```bat
conda activate bookloop
cd /d "<项目路径>\backend"
set PYTHONPATH=.
python -m unittest discover -s tests -v
```

测试会在 8010 端口自行拉起一个后端进程，只清理 ISBN 以 `TEST-` 开头的测试数据，不影响真实数据。预期输出 `Ran 44 tests ... OK (skipped=1)`（空库用例在库中有数据时自动跳过）。

## 主要功能

| 功能 | 说明 |
|---|---|
| 图书入库 | 登记书名、作者、ISBN、分类、馆藏册数；ISBN 唯一，册数必须为正整数 |
| 借出登记 | 填写借阅人即可借出；借出日期为当天，应还日期自动为 30 天后；可借为 0 时拒绝 |
| 归还登记 | 按图书归还其未归还记录，可借数自动回补；重复归还会被拒绝 |
| 检索筛选 | 按书名/作者/ISBN 关键词搜索，可按分类、状态（在架/借出/逾期）筛选 |
| 数据看板 | 册级统计：总册数、在借册数、可借册数、逾期记录数；热门图书 Top5 |
| 借阅记录 | 在借 / 已归还 / 逾期三个标签，显示借阅人、借出日、应还日、逾期天数 |
| 逾期计算 | 未归还且借出超过 30 天即"逾期"；归还时标记"逾期归还"并给出逾期天数 |

状态说明：图书状态由数据库视图**实时计算**，不落库——`在架`（仍有可借册数）、`借出`（可借为 0）、`逾期`（存在超过 30 天未归还的记录）。

## 配置说明

数据库连接通过项目根目录的 `.env` 读取（由 `python-dotenv` 加载），模板为 `.env.example`：

```env
DB_HOST=127.0.0.1
DB_PORT=3306
DB_USER=bookloop
DB_PASSWORD=
DB_NAME=bookloop
```

- 复制 `.env.example` 为 `.env` 后填写真实密码；
- **不要把真实密码写进 `.env.example`，不要把 `.env` 提交到仓库**（已在 `.gitignore` 中忽略，仅保留 `.env.example`）；
- 密码含 `@ : /` 等特殊字符也不用手动转义，后端用 `URL.create` 拼接连接串；
- 连接串固定带 `charset=utf8mb4`，避免中文书名乱码。

## 项目结构

```
.
├── backend/
│   ├── app/
│   │   ├── main.py            # FastAPI 入口、CORS、启动建表、统一错误处理
│   │   ├── database.py        # 读取 .env、引擎/会话、初始化 SQL
│   │   ├── models.py          # Book / BorrowRecord ORM 模型
│   │   ├── schemas.py         # Pydantic 入参校验与出参序列化
│   │   └── routers/           # books.py / borrows.py / stats.py
│   └── tests/test_api.py      # 接口自动化测试（标准库 unittest）
├── frontend/
│   ├── index.html             # 页面骨架（看板/筛选/列表/记录区/弹窗）
│   ├── vite.config.js         # /api 代理
│   └── src/                   # main.js（状态与渲染）、api.js（请求封装）、style.css
├── sql/init.sql               # 建库建表建视图（含设计注释）
├── docs/                      # 需求分析、测试用例、接口设计、验收报告等
├── environment.yml            # conda 环境定义（无 pip 字段）
├── .env.example
└── .gitignore
```

## 常见问题排查

| 现象 | 原因 | 处理 |
|---|---|---|
| `ERROR 1067 Invalid default value for 'category'` | 执行 `init.sql` 时客户端按 GBK 解析了 UTF-8 文件 | 重跑并加上 `--default-character-set=utf8mb4`；脚本内已有 `SET NAMES utf8mb4` |
| 后端启动报 `Access denied for user 'bookloop'@'localhost'` | 账号未创建、密码不符或未授权 | 按"初始化数据库"重建账号并 `GRANT`；核对 `.env` 的 `DB_PASSWORD` |
| `ERROR 1045 Access denied for user 'root'` | root 密码错误 | 用本机实际的 root 密码登录，或改用已有管理员账号 |
| `python` 指向系统解释器 | 未激活 conda 环境 | `conda activate bookloop`，`where python` 确认路径含 `envs\bookloop` |
| `conda` 不是可用命令 | 用了普通 PowerShell / CMD | 改用开始菜单里的 **Anaconda Prompt** |
| `conda env create` 报找不到 `python=3.14.6` | conda-forge 无该精确构建 | 改为 `conda create -n bookloop python=3.14 -c conda-forge -y`，再 `conda env update -f environment.yml --prune` |
| 端口 8000 被占用 | 已有后端实例在跑 | 关掉旧进程，或换端口启动并把 `vite.config.js` 的代理目标同步改掉 |
| 前端终端显示就绪但 5173 打不开 | 5173 被旧 Vite 进程占用，新实例改用 5174 | 以终端输出的 `Local:` 地址为准；或先关闭旧窗口 |
| 页面数据全 0 且提示"请求失败（HTTP 502）" | 后端未启动或不在 8000 端口 | 先启动后端，访问 `/api/health` 确认返回 `db: ok` |
| `npm install` 很慢或超时 | 默认源网络不稳 | `npm config set registry https://registry.npmmirror.com` 后重试 |
| 中文书名出现乱码 | 连接未使用 utf8mb4 | 后端连接串已固定 `charset=utf8mb4`；手工执行 SQL 时带 `--default-character-set=utf8mb4` |

## 已知问题与后续改进

**已知问题**

1. 借阅记录区只能按"在借/已归还/逾期"标签浏览，**没有按借阅人搜索的输入框**（后端接口 `GET /api/borrows?q=` 已支持，前端未接入）。
2. 重复归还的提示文案为"该图书当前处于在架状态，无需归还"，与需求文档中的"该记录已归还"不一致；且已归还行的归还按钮是禁用状态。
3. 册数校验提示为"馆藏总数必须为大于 0 的整数"，与需求文档中的"册数…"措辞不同（语义一致）。
4. 界面上没有"仅看可借"复选框，需用状态下拉选择"在架"来实现同等筛选。
5. 后端未启动时，提示文案为"请求失败（HTTP 502）"而不是"无法连接服务"——开发期 Vite 代理在后端拒绝连接时返回 502，前端拿不到网络异常。
6. `GET /api/books?status=`（空值）会返回 400；前端不会发送空参数，界面不受影响。
7. ISBN 只做唯一性校验，未校验 10/13 位格式。
8. 图书列表未做分页，数据量增大后需补充。
9. 按设计不做用户登录、权限、多端适配、逾期通知等（详见 `docs/需求分析.md` 的范围说明）。

**后续改进方向**

1. 借阅记录区增加关键词搜索，接入 `q` 参数；
2. 统一断连与代理错误的提示文案，映射 502/503/504 为"无法连接服务"；
3. 增加 ISBN 格式校验与分页参数；
4. 前端构建产物交由 FastAPI 静态托管（`npm run build` + `StaticFiles`），实现单进程部署；
5. 补齐"仅看可借"控件与错误文案对齐，完善空库场景的回归测试。

## 相关文档

- [需求分析](docs/需求分析.md)：场景、功能清单、验收标准
- [测试用例](docs/测试用例.md)：47 条可执行用例
- [接口与前端设计](docs/接口与前端设计.md)：API 清单、页面结构、请求链路
- [技术选型说明](docs/技术选型说明.md)
- [验收报告](docs/验收报告.md)：v1.0 / v1.1 / v1.2 验收记录
- [需求变更记录](docs/需求变更记录.md)：CR-001 ～ CR-004
- [问题 P-01 处理记录](docs/问题P-01处理记录.md)
