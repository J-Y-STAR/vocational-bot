#!/usr/bin/env python3
"""从 gaokao.db 迁移专科相关数据到 vocational.db

使用 ATTACH DATABASE 方式连接两个数据库，按条件筛选并迁移 8 张表。
迁移前自动备份目标数据库，完成后写入 CHANGELOG。
"""

import os
import shutil
import sqlite3
import sys
from datetime import datetime
from pathlib import Path

# ── 路径配置 ──────────────────────────────────────────────
SOURCE_DB = "D:/gaokao-bot-data/gaokao.db"
TARGET_DB = "D:/vocational-bot-data/vocational.db"
BACKUP_DIR = Path("D:/vocational-bot-data/backups")
CHANGELOG_PATH = Path("D:/vocational-bot-data/CHANGELOG.txt")

# ── 迁移表定义: (表名, SELECT_SQL) ─────────────────────────
# 每条 SELECT 在主库 (source / gaokao.db) 上执行
MIGRATION_TABLES = [
    ("provinces",
     "SELECT * FROM provinces"),

    ("schools",
     "SELECT DISTINCT s.* FROM schools s "
     "WHERE s.id IN ("
     "  SELECT school_id FROM admission_records "
     "  WHERE batch LIKE '%专科%' OR batch LIKE '%高职%'"
     ")"),

    ("admission_records",
     "SELECT * FROM admission_records "
     "WHERE batch LIKE '%专科%' OR batch LIKE '%高职%'"),

    ("batch_lines",
     "SELECT * FROM batch_lines "
     "WHERE batch_name LIKE '%专科%' OR batch_name LIKE '%高职%'"),

    ("score_rank",
     "SELECT * FROM score_rank WHERE year >= 2024"),

    ("vocational_school_stats",
     "SELECT * FROM vocational_school_stats"),

    ("career_paths",
     "SELECT * FROM career_paths WHERE min_score_tier = '专科段'"),

    ("employment_partnerships",
     "SELECT * FROM employment_partnerships "
     "WHERE school_name IN ("
     "  SELECT name FROM schools "
     "  WHERE id IN ("
     "    SELECT school_id FROM admission_records "
     "    WHERE batch LIKE '%专科%' OR batch LIKE '%高职%'"
     "  )"
     ")"),
]


def backup_target() -> Path | None:
    """备份 vocational.db 到 backups/ 目录。

    Returns:
        备份文件路径；若目标库不存在则返回 None。
    """
    if not os.path.exists(TARGET_DB):
        print("[备份] 目标数据库不存在，跳过备份")
        return None

    BACKUP_DIR.mkdir(parents=True, exist_ok=True)
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    backup_path = BACKUP_DIR / f"vocational_{ts}.db"
    shutil.copy2(TARGET_DB, backup_path)
    print(f"[备份] {TARGET_DB} → {backup_path}")
    return backup_path


def create_target_tables(target_conn: sqlite3.Connection, source_conn: sqlite3.Connection,
                         table_names: list[str]) -> None:
    """在 target 中创建与 source 结构相同的表（含主键、默认值等约束）。"""
    for name in table_names:
        row = source_conn.execute(
            "SELECT sql FROM sqlite_master WHERE type='table' AND name=? AND sql IS NOT NULL",
            (name,),
        ).fetchone()
        if row is None:
            print(f"  ⚠ 源库中无表 {name}，跳过建表")
            continue

        create_sql = row[0]
        # 已经存在的表先删除（保证幂等）
        target_conn.execute(f"DROP TABLE IF EXISTS {name}")
        target_conn.execute(create_sql)
        print(f"  ✓ 创建表 {name}")


def migrate_table(target_conn: sqlite3.Connection, source_conn: sqlite3.Connection,
                  table_name: str, select_sql: str) -> int:
    """执行单表迁移，返回写入行数。"""
    # 先清空目标表已有数据
    target_conn.execute(f"DELETE FROM {table_name}")

    rows = source_conn.execute(select_sql).fetchall()
    if not rows:
        print(f"  → {table_name}: 0 行")
        return 0

    # 获取列名
    cols = [d[0] for d in source_conn.execute(f"PRAGMA table_info({table_name})")]
    placeholders = ", ".join(["?"] * len(cols))
    insert_sql = f"INSERT INTO {table_name} ({', '.join(cols)}) VALUES ({placeholders})"

    target_conn.executemany(insert_sql, rows)
    print(f"  → {table_name}: {len(rows)} 行")
    return len(rows)


def write_changelog(backup_path: Path | None, counts: dict[str, int]) -> None:
    """追加迁移记录到 CHANGELOG。"""
    ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    total = sum(counts.values())

    lines = [
        f"\n{'='*60}",
        f"迁移时间: {ts}",
        f"源库: {SOURCE_DB}",
        f"目标库: {TARGET_DB}",
    ]
    if backup_path:
        lines.append(f"备份: {backup_path}")
    else:
        lines.append("备份: 无（目标库此前不存在）")

    lines.append(f"总迁移行数: {total}")
    lines.append("各表迁移行数:")
    for name, cnt in counts.items():
        lines.append(f"  {name}: {cnt}")
    lines.append("=" * 60)

    with open(CHANGELOG_PATH, "a", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")

    print(f"\n[CHANGELOG] 已写入 {CHANGELOG_PATH}")


def main() -> int:
    """主流程。"""
    if not os.path.exists(SOURCE_DB):
        print(f"[错误] 源数据库不存在: {SOURCE_DB}", file=sys.stderr)
        return 1

    # 1. 备份
    backup_path = backup_target()

    # 2. 打开目标库 (不存在则自动创建)
    os.makedirs(os.path.dirname(TARGET_DB), exist_ok=True)
    target_conn = sqlite3.connect(TARGET_DB)

    # 3. ATTACH 源库
    target_conn.execute(f"ATTACH DATABASE ? AS source", (SOURCE_DB,))
    source_conn = target_conn  # 同一个连接，通过 source.table 引用源表

    # 但是我们需要用 source_conn 来查源库的 schema。直接用 target_conn 查 source.* 也行。
    # 这里我们改用 execute on the same conn with source prefix for data, but for
    # schema inspection we query directly.
    # 实际上 PRAGMA 和 sqlite_master 也能加 schema 前缀。
    # 为了代码清晰，我们直接用一个辅助连接来读源库 schema。

    try:
        # 用独立连接读源库 schema（避免 ATTACH 后的歧义）
        src_schema_conn = sqlite3.connect(SOURCE_DB)

        # 4. 建表
        table_names = [t[0] for t in MIGRATION_TABLES]
        print("\n[建表] 在目标库创建表结构...")
        create_target_tables(target_conn, src_schema_conn, table_names)

        # 5. 逐表迁移数据（从 source schema 读取）
        counts: dict[str, int] = {}
        print("\n[迁移] 开始数据迁移...")
        for table_name, select_sql in MIGRATION_TABLES:
            # 把 SELECT 中的表名加上 source. 前缀
            # 简单做法：用 source.<table> 表示源表
            # 但 select_sql 里有子查询嵌套，简单替换不合适
            # 更好的方式：直接在 source 连接上执行 SELECT，然后插入 target
            rows = src_schema_conn.execute(select_sql).fetchall()

            if not rows:
                print(f"  → {table_name}: 0 行")
                counts[table_name] = 0
                continue

            cols = [d[1] for d in src_schema_conn.execute(f"PRAGMA table_info({table_name})")]
            placeholders = ", ".join(["?"] * len(cols))
            insert_sql = f"INSERT OR REPLACE INTO {table_name} ({', '.join(cols)}) VALUES ({placeholders})"

            target_conn.executemany(insert_sql, rows)
            target_conn.commit()
            print(f"  → {table_name}: {len(rows)} 行")
            counts[table_name] = len(rows)

        src_schema_conn.close()

        # 6. 写入 CHANGELOG
        write_changelog(backup_path, counts)

        # 7. 验证
        ar_count = target_conn.execute("SELECT COUNT(*) FROM admission_records").fetchone()[0]
        print(f"\n[验证] admission_records 行数: {ar_count}")
        if ar_count >= 80000:
            print("[验证] ✓ 行数达标 (≥80000)")
        else:
            print(f"[验证] ⚠ 行数不足 (期望 ≥80000，实际 {ar_count})")

    finally:
        target_conn.close()

    print("\n✅ 迁移完成！")
    return 0


if __name__ == "__main__":
    sys.exit(main())
