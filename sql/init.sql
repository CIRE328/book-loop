-- =============================================================
-- BookLoop 图书借阅管理系统 - 建表脚本
-- 数据库：MySQL 8.0    字符集：utf8mb4    引擎：InnoDB
-- 执行方式（在 Anaconda Prompt 中，非 mysql> 提示符下）：
--   mysql -u root -p bookloop < "sql\init.sql"
-- 说明：状态（在架/借出/逾期）与可借数量均由借阅记录实时计算，不落库，
--       避免"库存字段"与真实记录不一致的双写问题。
-- =============================================================

-- 强制本次连接使用 utf8mb4，避免 Windows 下 mysql 客户端按 GBK 解析本文件，
-- 导致中文默认值/中文注释被转码失败（典型报错：ERROR 1067 Invalid default value）
SET NAMES utf8mb4;

CREATE DATABASE IF NOT EXISTS bookloop
  DEFAULT CHARACTER SET utf8mb4
  DEFAULT COLLATE utf8mb4_general_ci;

USE bookloop;

-- -------------------------------------------------------------
-- 表 1：books（图书目录）
-- 设计理由：
--   1. 只存"馆藏总数"，不存"可借数量"。可借数 = 馆藏总数 - 未归还记录数，
--      由查询实时算出，避免借书/还书两处更新库存导致对不上。
--   2. ISBN 加唯一索引：同一 ISBN 视为同一本书，对应验收项"重复 ISBN 应阻止新增"。
--   3. isbn 存字符串而非数字：ISBN 含连字符、长度固定 13 位，且可能以 0 开头，
--      用字符类型不会丢前导零，也无需处理超大整数。
--   4. 馆藏总数用 UNSIGNED + CHECK(total_copies > 0)，从数据库层兜住"册数为 0 或负数"。
--   5. category（分类）为检索筛选功能所需；未填时归入"未分类"。
--   6. created_at 由数据库默认值写入，不依赖后端传值，保证时间来源唯一可信。
-- -------------------------------------------------------------
CREATE TABLE IF NOT EXISTS books (
  id            BIGINT UNSIGNED NOT NULL AUTO_INCREMENT COMMENT '主键，图书唯一标识',
  title         VARCHAR(200)    NOT NULL                COMMENT '书名，必填',
  author        VARCHAR(100)    NOT NULL                COMMENT '作者，必填',
  isbn          VARCHAR(20)     NOT NULL                COMMENT 'ISBN，唯一，13 位字符串',
  category      VARCHAR(50)     NOT NULL DEFAULT '未分类' COMMENT '分类，用于筛选',
  total_copies  INT UNSIGNED    NOT NULL DEFAULT 1      COMMENT '馆藏总册数，必须大于 0',
  created_at    DATETIME        NOT NULL DEFAULT CURRENT_TIMESTAMP COMMENT '入库时间',
  PRIMARY KEY (id),
  UNIQUE KEY uk_books_isbn (isbn),          -- 唯一索引：阻止重复 ISBN
  KEY idx_books_title (title),              -- 支持按书名前缀/排序检索
  KEY idx_books_category (category),        -- 支持按分类筛选
  CONSTRAINT chk_books_total_copies CHECK (total_copies > 0)
) ENGINE = InnoDB
  DEFAULT CHARSET = utf8mb4
  COLLATE = utf8mb4_general_ci
  COMMENT = '图书目录（不含库存状态字段）';

-- -------------------------------------------------------------
-- 表 2：borrow_records（借阅记录，一行 = 一册书的一次借阅）
-- 设计理由：
--   1. 直接挂在 books 上（book_id 外键），一本书可有多条历史借阅记录；
--      是否"在借"只看 return_date 是否为空，逻辑最简单、无状态枚举漂移。
--   2. return_date 允许 NULL：NULL = 未归还，有值 = 已归还。
--      不用 is_returned 布尔字段，避免两个字段互相矛盾。
--   3. due_date（应还日期）由后端按"借出日期 + 30 天"写入，用于界面提示；
--      逾期判定统一看借出日期是否超过 30 天（见 v_book_status 视图）。
--   4. borrower 用 VARCHAR 存姓名：本系统不做用户体系，读者无需注册。
--   5. 外键 ON DELETE RESTRICT：有借阅历史的图书禁止物理删除，保护记录完整性；
--      ON UPDATE CASCADE 仅作主键变更兜底。
--   6. 借出/应还日期用 DATE（只到天，符合"什么时候该还"的使用习惯）；
--      如需精确到时分秒可改 DATETIME。
--   7. CHECK 约束保证"应还日期不早于借出日期""归还日期不早于借出日期"。
-- -------------------------------------------------------------
CREATE TABLE IF NOT EXISTS borrow_records (
  id            BIGINT UNSIGNED NOT NULL AUTO_INCREMENT COMMENT '主键，借阅记录唯一标识',
  book_id       BIGINT UNSIGNED NOT NULL                COMMENT '外键，指向 books.id',
  borrower      VARCHAR(50)     NOT NULL                COMMENT '借阅人姓名，必填',
  borrow_date   DATE            NOT NULL DEFAULT (CURRENT_DATE) COMMENT '借出日期',
  due_date      DATE            NOT NULL                COMMENT '应还日期，用于逾期判定',
  return_date   DATE            NULL     DEFAULT NULL   COMMENT '归还日期，NULL 表示未归还',
  PRIMARY KEY (id),
  KEY idx_borrow_book (book_id),            -- 按图书统计在借数量
  KEY idx_borrow_borrower (borrower),       -- 按借阅人查询
  KEY idx_borrow_return (return_date),      -- 快速筛选未归还记录
  CONSTRAINT fk_borrow_book FOREIGN KEY (book_id) REFERENCES books (id)
    ON DELETE RESTRICT ON UPDATE CASCADE,
  CONSTRAINT chk_borrow_due_date    CHECK (due_date >= borrow_date),
  CONSTRAINT chk_borrow_return_date CHECK (return_date IS NULL OR return_date >= borrow_date)
) ENGINE = InnoDB
  DEFAULT CHARSET = utf8mb4
  COLLATE = utf8mb4_general_ci
  COMMENT = '借阅记录（return_date 为空即未归还）';

-- -------------------------------------------------------------
-- 视图：v_book_status（图书实时状态）
-- 设计理由：把"状态 / 可借数量 / 逾期数量"的计算固定在一处，后端直接查视图，
--          前端与接口不会各算一套导致数字不一致。
--   状态规则（多册模式，优先级从高到低）：
--     逾期：存在未归还记录，且其中有 (今天 - 借出日期) > 30 天的
--     借出：未归还册数 >= 馆藏总数（没有可借册数）
--     在架：未归还册数 < 馆藏总数（仍有可借册数）
-- -------------------------------------------------------------
CREATE OR REPLACE VIEW v_book_status AS
SELECT
  b.id,
  b.title,
  b.author,
  b.isbn,
  b.category,
  b.total_copies,
  b.created_at,
  COUNT(r.id)                                   AS borrowed_copies,   -- 当前在借册数
  b.total_copies - COUNT(r.id)                  AS available_copies,  -- 实时可借册数
  COALESCE(SUM(CASE WHEN DATEDIFF(CURDATE(), r.borrow_date) > 30 THEN 1 ELSE 0 END), 0) AS overdue_copies,
  CASE
    WHEN COALESCE(SUM(CASE WHEN DATEDIFF(CURDATE(), r.borrow_date) > 30 THEN 1 ELSE 0 END), 0) > 0 THEN '逾期'
    WHEN COUNT(r.id) >= b.total_copies THEN '借出'
    ELSE '在架'
  END                                           AS status
FROM books b
LEFT JOIN borrow_records r
       ON r.book_id = b.id
      AND r.return_date IS NULL                 -- 只关联未归还记录
GROUP BY b.id, b.title, b.author, b.isbn, b.category, b.total_copies, b.created_at;
