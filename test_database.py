"""database.py 验证测试"""
import sys
import sqlite3
from pathlib import Path

# 确保项目根在 sys.path
sys.path.insert(0, str(Path(__file__).parent))

from engine.database import Database, SCHEMA_SQL


class TestDatabase:
    """数据库模块测试"""

    def test_import(self):
        """测试模块导入成功"""
        assert Database is not None
        assert len(SCHEMA_SQL) > 1000

    def test_singleton(self):
        """测试单例模式"""
        db1 = Database.get_instance()
        db2 = Database.get_instance()
        assert db1 is db2

    def test_get_connection(self):
        """测试获取连接"""
        db = Database.get_instance()
        conn = db.get_connection()
        assert isinstance(conn, sqlite3.Connection)

    def test_all_tables_exist(self):
        """测试 11 张表全部存在"""
        conn = Database.get_instance().get_connection()
        tables = {
            row["name"]
            for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            ).fetchall()
        }
        expected = {
            "provinces",
            "schools",
            "admission_records",
            "batch_lines",
            "score_rank",
            "vocational_school_stats",
            "joint_associate_bachelor",
            "vocational_internship",
            "major_work_condition",
            "career_paths",
            "employment_partnerships",
        }
        missing = expected - tables
        assert not missing, f"缺少表: {missing}"

    def test_admission_records_schema(self):
        """测试录取记录表关键字段"""
        conn = Database.get_instance().get_connection()
        cols = {
            c["name"]
            for c in conn.execute("PRAGMA table_info(admission_records)").fetchall()
        }
        required = {"id", "school_id", "province_id", "year", "category",
                     "min_rank", "quota", "tuition_range", "nature_at_admission"}
        assert required <= cols

    def test_score_rank_schema(self):
        """测试一分一段表关键字段"""
        conn = Database.get_instance().get_connection()
        cols = {
            c["name"]
            for c in conn.execute("PRAGMA table_info(score_rank)").fetchall()
        }
        required = {"id", "province", "category", "year", "score",
                     "segment_count", "cumulative_rank"}
        assert required <= cols

    def test_major_work_condition_schema(self):
        """测试工作条件表关键字段"""
        conn = Database.get_instance().get_connection()
        cols = {
            c["name"]
            for c in conn.execute("PRAGMA table_info(major_work_condition)").fetchall()
        }
        required = {"major_category", "shift_work_level", "work_environment",
                     "diploma_salary_range", "bachelor_salary_range", "master_salary_range"}
        assert required <= cols

    def test_career_paths_schema(self):
        """测试逆袭路径表关键字段"""
        conn = Database.get_instance().get_connection()
        cols = {
            c["name"]
            for c in conn.execute("PRAGMA table_info(career_paths)").fetchall()
        }
        required = {"path_name", "path_category", "min_score_tier",
                     "steps_json", "expected_outcome", "risk_level"}
        assert required <= cols

    def test_employment_partnerships_schema(self):
        """测试就业合作表关键字段"""
        conn = Database.get_instance().get_connection()
        cols = {
            c["name"]
            for c in conn.execute("PRAGMA table_info(employment_partnerships)").fetchall()
        }
        required = {"enterprise_name", "school_name", "project_type"}
        assert required <= cols

    def test_db_file_exists(self):
        """测试数据库文件已创建到磁盘"""
        from engine.config import DB_PATH
        p = Path(DB_PATH)
        assert p.exists(), f"数据库文件不存在: {p}"
        assert p.stat().st_size > 0, "数据库文件为空"

    def test_parent_dir_auto_created(self):
        """测试父目录自动创建"""
        from engine.config import DB_PATH
        p = Path(DB_PATH)
        assert p.parent.exists()

    def test_count_is_11(self):
        """测试恰好 11 张用户表（不含 sqlite_sequence）"""
        conn = Database.get_instance().get_connection()
        count = conn.execute(
            "SELECT COUNT(*) as n FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
        ).fetchone()["n"]
        assert count == 11, f"期望 11 张表，实际 {count}"
