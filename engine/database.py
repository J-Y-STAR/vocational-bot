"""SQLite 数据库管理模块 — 专科压线考生出路报告数据层

单例模式，零外部依赖（Python 内置 sqlite3）。
一个 vocational.db 文件包含所有数据，备份只需复制文件。

表结构（11 张）:
  provinces                  — 省份
  schools                    — 专科院校基础信息
  admission_records          — 录取记录（核心大表，~86K 行）
  batch_lines                — 批次线
  score_rank                 — 一分一段表
  vocational_school_stats    — 专科增强：就业率/升本率/订单班/典型雇主
  joint_associate_bachelor   — 专本贯通项目
  vocational_internship      — 校企实习基地
  major_work_condition       — 专业工作条件（倒班指数等）
  career_paths               — 逆袭路径
  employment_partnerships    — 就业育人校企合作
"""

import logging
import sqlite3
import threading
from pathlib import Path
from typing import Optional

from .config import DB_PATH

logger = logging.getLogger(__name__)

# ============================================================
# DDL — 11 张表
# ============================================================
SCHEMA_SQL = """
-- ============================================================
-- 1. 省份表
-- ============================================================
CREATE TABLE IF NOT EXISTS provinces (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL UNIQUE
);

-- ============================================================
-- 2. 院校表
-- ============================================================
CREATE TABLE IF NOT EXISTS schools (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL UNIQUE,
    city TEXT,
    nature TEXT NOT NULL,
    province_id INTEGER REFERENCES provinces(id)
);
CREATE INDEX IF NOT EXISTS idx_schools_nature ON schools(nature);
CREATE INDEX IF NOT EXISTS idx_schools_city ON schools(city);
CREATE INDEX IF NOT EXISTS idx_schools_province ON schools(province_id);
CREATE INDEX IF NOT EXISTS idx_schools_name ON schools(name);

-- ============================================================
-- 3. 录取记录表（核心大表）
-- ============================================================
CREATE TABLE IF NOT EXISTS admission_records (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    school_id INTEGER REFERENCES schools(id),
    province_id INTEGER REFERENCES provinces(id),
    year INTEGER NOT NULL,
    category TEXT NOT NULL,
    batch TEXT,
    major_group_name TEXT,
    majors TEXT,
    min_score INTEGER,
    min_rank INTEGER NOT NULL,
    quota INTEGER,
    tuition_range TEXT,
    nature_at_admission TEXT,
    data_source TEXT DEFAULT '省教育考试院',
    verified INTEGER DEFAULT 0,
    created_at TEXT DEFAULT (datetime('now','localtime')),
    UNIQUE(school_id, province_id, year, category, major_group_name)
);
CREATE INDEX IF NOT EXISTS idx_admission_school ON admission_records(school_id);
CREATE INDEX IF NOT EXISTS idx_admission_province_year ON admission_records(province_id, year, category);
CREATE INDEX IF NOT EXISTS idx_admission_rank ON admission_records(province_id, year, category, min_rank);
CREATE INDEX IF NOT EXISTS idx_admission_batch ON admission_records(batch);

-- ============================================================
-- 4. 批次线表
-- ============================================================
CREATE TABLE IF NOT EXISTS batch_lines (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    province_id INTEGER REFERENCES provinces(id),
    year INTEGER NOT NULL,
    category TEXT NOT NULL,
    batch_name TEXT NOT NULL,
    score INTEGER NOT NULL,
    UNIQUE(province_id, year, category, batch_name)
);
CREATE INDEX IF NOT EXISTS idx_batch_lines_lookup ON batch_lines(province_id, year, category);

-- ============================================================
-- 5. 一分一段表
-- ============================================================
CREATE TABLE IF NOT EXISTS score_rank (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    province TEXT NOT NULL,
    category TEXT NOT NULL,
    year INTEGER NOT NULL,
    score INTEGER NOT NULL,
    segment_count INTEGER NOT NULL,
    cumulative_rank INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_score_rank_lookup ON score_rank(province, year, category, score);

-- ============================================================
-- 6. 专科增强统计表
-- ============================================================
CREATE TABLE IF NOT EXISTS vocational_school_stats (
    school_id INTEGER PRIMARY KEY REFERENCES schools(id),
    zhuanshengben_rate REAL,
    soe_employment_rate REAL,
    order_class_info TEXT,
    top_employers TEXT,
    updated_at TEXT DEFAULT (datetime('now','localtime'))
);

-- ============================================================
-- 7. 专本贯通项目表
-- ============================================================
CREATE TABLE IF NOT EXISTS joint_associate_bachelor (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    vocational_school_name TEXT NOT NULL,
    bachelor_school_name TEXT NOT NULL,
    program_type TEXT DEFAULT '专本贯通',
    major_name TEXT,
    annual_quota INTEGER,
    years_total INTEGER DEFAULT 5,
    data_source TEXT DEFAULT '教育厅公示',
    verified INTEGER DEFAULT 0,
    created_at TEXT DEFAULT (datetime('now','localtime'))
);

-- ============================================================
-- 8. 校企实习表
-- ============================================================
CREATE TABLE IF NOT EXISTS vocational_internship (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    vocational_school_name TEXT NOT NULL,
    enterprise_name TEXT NOT NULL,
    cooperation_type TEXT DEFAULT '实习基地',
    target_majors TEXT,
    annual_interns INTEGER,
    hire_rate REAL,
    data_source TEXT DEFAULT '校企合作公示',
    verified INTEGER DEFAULT 0,
    created_at TEXT DEFAULT (datetime('now','localtime'))
);

-- ============================================================
-- 9. 专业工作条件表（倒班指数等）
-- ============================================================
CREATE TABLE IF NOT EXISTS major_work_condition (
    major_category TEXT PRIMARY KEY,
    shift_work_level TEXT,
    work_environment TEXT,
    physical_demand TEXT,
    health_risk TEXT,
    diploma_salary_range TEXT,
    bachelor_salary_range TEXT,
    master_salary_range TEXT,
    data_source TEXT
);

-- ============================================================
-- 10. 逆袭路径表
-- ============================================================
CREATE TABLE IF NOT EXISTS career_paths (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    path_name TEXT NOT NULL UNIQUE,
    path_category TEXT NOT NULL,
    min_score_tier TEXT,
    steps_json TEXT NOT NULL,
    expected_outcome TEXT,
    risk_level TEXT DEFAULT '中',
    sort_order INTEGER DEFAULT 0,
    is_active INTEGER DEFAULT 1,
    created_at TEXT DEFAULT (datetime('now','localtime'))
);

-- ============================================================
-- 11. 就业育人校企合作表
-- ============================================================
CREATE TABLE IF NOT EXISTS employment_partnerships (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    enterprise_name TEXT NOT NULL,
    school_name TEXT NOT NULL,
    project_type TEXT NOT NULL,
    project_year INTEGER DEFAULT 2025,
    is_strategic INTEGER DEFAULT 0,
    sort_order INTEGER DEFAULT 0,
    created_at TEXT DEFAULT (datetime('now','localtime'))
);
CREATE INDEX IF NOT EXISTS idx_ep_school ON employment_partnerships(school_name);
CREATE INDEX IF NOT EXISTS idx_ep_enterprise ON employment_partnerships(enterprise_name);
"""


# ============================================================
# Database 单例
# ============================================================
class Database:
    """SQLite 数据库连接管理器（线程安全单例）"""

    _instance: Optional["Database"] = None
    _lock = threading.Lock()

    def __init__(self, db_path: Optional[Path] = None):
        self.db_path = Path(db_path or DB_PATH)
        # 自动创建父目录
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._conn: Optional[sqlite3.Connection] = None
        self._init_db()

    @classmethod
    def get_instance(cls, db_path: Optional[Path] = None) -> "Database":
        """获取单例实例（线程安全双重检查锁）"""
        if cls._instance is None:
            with cls._lock:
                if cls._instance is None:
                    cls._instance = cls(db_path)
        return cls._instance

    def _init_db(self) -> None:
        """建表（幂等 — 使用 IF NOT EXISTS）"""
        conn = self.get_connection()
        conn.executescript(SCHEMA_SQL)
        conn.commit()
        logger.info(f"数据库已初始化: {self.db_path}")

    def get_connection(self) -> sqlite3.Connection:
        """获取数据库连接，首次调用时建立连接"""
        if self._conn is None:
            self._conn = sqlite3.connect(
                str(self.db_path),
                check_same_thread=False,
            )
            self._conn.row_factory = sqlite3.Row
            self._conn.execute("PRAGMA journal_mode=WAL")
            self._conn.execute("PRAGMA foreign_keys=ON")
        return self._conn

    def close(self) -> None:
        """关闭数据库连接"""
        if self._conn:
            self._conn.close()
            self._conn = None
            logger.info("数据库连接已关闭")
