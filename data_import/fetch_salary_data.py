#!/usr/bin/env python3
"""
批量抓取专科院校毕业生起薪数据

数据来源：DeepSeek API 联网搜索
表: vocational_school_stats
字段: avg_starting_salary (月薪/元), salary_growth_3yr (3年增长率%)

策略:
- 从 vocational_school_stats 获取所有有数据的学校（90所）
- 每批5所学校调用 DeepSeek API（避免 rate limit）
- 只获取月薪数字，解析后写入 vocational_school_stats
- 所有数据标注 data_source='🤖AI分析+联网搜索,仅供参考'
- 超时/失败跳过该校，继续下一所
"""

import os
import sqlite3
import json
import re
import time
from typing import Optional

DB_PATH = os.environ.get("VOC_DB_PATH", "D:/vocational-bot-data/vocational.db")
DATA_SOURCE = "🤖AI分析+联网搜索,仅供参考"
BATCH_SIZE = 5
BATCH_DELAY = 2.0       # 批次间延迟（秒）
REQUEST_DELAY = 2.0     # 单个请求间延迟（秒），避免 rate limit
MAX_RETRIES = 3         # 最大重试次数
RETRY_BASE_DELAY = 5.0  # 重试基础延迟（秒），指数退避


def ensure_salary_columns(cursor: sqlite3.Cursor) -> None:
    """确保 vocational_school_stats 表有 avg_starting_salary 和 salary_growth_3yr 列。"""
    cursor.execute("PRAGMA table_info(vocational_school_stats)")
    existing_cols = {row[1] for row in cursor.fetchall()}

    if "avg_starting_salary" not in existing_cols:
        print("[DDL] 添加列: avg_starting_salary (INTEGER)")
        cursor.execute(
            "ALTER TABLE vocational_school_stats ADD COLUMN avg_starting_salary INTEGER"
        )
    else:
        print("[DDL] avg_starting_salary 列已存在，跳过")

    if "salary_growth_3yr" not in existing_cols:
        print("[DDL] 添加列: salary_growth_3yr (REAL)")
        cursor.execute(
            "ALTER TABLE vocational_school_stats ADD COLUMN salary_growth_3yr REAL"
        )
    else:
        print("[DDL] salary_growth_3yr 列已存在，跳过")

    if "salary_data_source" not in existing_cols:
        print("[DDL] 添加列: salary_data_source (TEXT)")
        cursor.execute(
            "ALTER TABLE vocational_school_stats ADD COLUMN salary_data_source TEXT"
        )
    else:
        print("[DDL] salary_data_source 列已存在，跳过")


def parse_salary_number(text: str) -> Optional[int]:
    """从 DeepSeek 返回的文本中提取月薪数字（元/月）。

    支持格式:
    - "5500"
    - "约5500元"
    - "5500-6500元" → 取中位数 6000
    - "5.5k" → 5500
    - "起薪5500元左右"

    注意：会自动过滤掉年份数字（如 2023、2024 等）。
    """
    if not text:
        return None

    text = text.strip()

    # 尝试提取范围 "5500-6500"
    range_match = re.search(r"(\d{3,5})\s*[-–—~到至]\s*(\d{3,5})", text)
    if range_match:
        low = int(range_match.group(1))
        high = int(range_match.group(2))
        if 1000 <= low <= 50000 and 1000 <= high <= 50000:
            # 确保不是年份范围（如 2023-2024）
            if not (2000 <= low <= 2030 and 2000 <= high <= 2030):
                return (low + high) // 2

    # 尝试提取 "5.5k" 格式
    k_match = re.search(r"(\d+\.?\d*)\s*[kK]", text)
    if k_match:
        val = float(k_match.group(1)) * 1000
        if 1000 <= val <= 50000:
            return int(val)

    # 尝试提取纯数字（取第一个合理的4-5位数）
    num_matches = re.findall(r"\d+", text)
    for num_str in num_matches:
        num = int(num_str)
        # 过滤掉年份（2020-2026）和明显不是月薪的数字
        if 2000 <= num <= 2026:
            continue
        # 过滤掉可能是年份的相邻数字（如 2023 出现在 2024 旁边）
        if 3000 <= num <= 50000:  # 合理月薪范围
            return num
        if 1500 <= num <= 2999:  # 低月薪范围，谨慎接受
            # 确认不是年份格式
            if not (2000 <= num <= 2026):
                return num

    return None


def query_deepseek_for_salary(school_name: str, max_retries: int = MAX_RETRIES) -> Optional[int]:
    """调用 DeepSeek API 搜索某校的应届生平均起薪，返回月薪数字（元/月）。

    支持自动重试（指数退避），应对 rate limit 和临时网络错误。
    """
    api_key = os.environ.get("DEEPSEEK_API_KEY", "")
    if not api_key:
        print("✗ 未设置 DEEPSEEK_API_KEY")
        return None

    try:
        from openai import OpenAI
    except ImportError:
        print("✗ openai 库未安装")
        return None

    client = OpenAI(
        api_key=api_key,
        base_url="https://api.deepseek.com",
    )

    prompt = (
        f"请查询{school_name}的应届毕业生平均起薪（元/月）。"
        f"优先引用该校就业质量报告或公开数据。"
        f"如果找不到精确数据，请根据该校所在地区、主要专业方向、行业背景给出合理估计。"
        f"只回复一个数字，如：5500"
    )

    last_error = None
    for attempt in range(max_retries + 1):
        try:
            response = client.chat.completions.create(
                model="deepseek-chat",
                messages=[
                    {
                        "role": "system",
                        "content": (
                            "你是一个中国高等教育就业数据分析助手。"
                            "请根据公开信息和联网搜索能力，查询专科院校毕业生起薪数据。"
                            "只回复一个数字（元/月），不要多余解释。"
                        ),
                    },
                    {"role": "user", "content": prompt},
                ],
                temperature=0.3,
                max_tokens=100,
            )
            content = response.choices[0].message.content.strip()
            salary = parse_salary_number(content)

            if salary is not None:
                return salary

            # 解析失败，打印原始返回以便调试
            last_error = f"无法解析数字: {content[:80]}"
            if attempt < max_retries:
                delay = RETRY_BASE_DELAY * (2 ** attempt)
                print(f"  ↻ 重试 {attempt+1}/{max_retries} ({last_error}, {delay:.0f}s后)...", end=" ")
                time.sleep(delay)
                continue
            print(f"  [{last_error}]")
            return None

        except json.JSONDecodeError as e:
            last_error = f"JSON解析失败: {e}"
            if attempt < max_retries:
                delay = RETRY_BASE_DELAY * (2 ** attempt)
                print(f"  ↻ 重试 {attempt+1}/{max_retries} (JSON解析失败, {delay:.0f}s后)...", end=" ")
                time.sleep(delay)
                continue
            print(f"  [{last_error}]")

        except Exception as e:
            error_str = str(e)
            # 判断是否为可重试的错误
            is_rate_limit = "rate" in error_str.lower() or "429" in error_str
            is_server_error = "500" in error_str or "502" in error_str or "503" in error_str
            is_timeout = "timeout" in error_str.lower() or "timed out" in error_str.lower()

            if (is_rate_limit or is_server_error or is_timeout) and attempt < max_retries:
                delay = RETRY_BASE_DELAY * (2 ** attempt)
                print(f"  ↻ 重试 {attempt+1}/{max_retries} ({type(e).__name__}, {delay:.0f}s后)...", end=" ")
                time.sleep(delay)
                continue

            last_error = f"{type(e).__name__}: {error_str[:100]}"
            if attempt < max_retries:
                delay = RETRY_BASE_DELAY * (2 ** attempt)
                print(f"  ↻ 重试 {attempt+1}/{max_retries} ({type(e).__name__}, {delay:.0f}s后)...", end=" ")
                time.sleep(delay)
                continue
            print(f"  [{last_error}]")

    return None


def fetch_salary_data():
    """批量获取专科院校毕业生起薪数据"""

    db = sqlite3.connect(DB_PATH)
    cursor = db.cursor()

    # ── 1. 确保表有 avg_starting_salary, salary_growth_3yr 两列 ──
    print(f"\n{'='*60}")
    print("[DDL] 检查表结构...")
    print(f"{'='*60}\n")
    ensure_salary_columns(cursor)
    db.commit()

    # ── 2. 从 vocational_school_stats 获取学校列表 ──
    cursor.execute("""
        SELECT s.id, s.name
        FROM vocational_school_stats v
        JOIN schools s ON v.school_id = s.id
        ORDER BY s.name
    """)
    schools = cursor.fetchall()
    total_schools = len(schools)

    print(f"\n{'='*60}")
    print(f"[任务] 从 vocational_school_stats 获取到 {total_schools} 所学校")
    print(f"[策略] 每批 {BATCH_SIZE} 所，调用 DeepSeek API 搜索毕业生起薪")
    print(f"{'='*60}\n")

    # 检查已填充薪资的学校（避免重复）
    cursor.execute(
        "SELECT COUNT(*) FROM vocational_school_stats WHERE avg_starting_salary IS NOT NULL"
    )
    existing_salary_count = cursor.fetchone()[0]
    if existing_salary_count > 0:
        cursor.execute(
            "SELECT v.school_id, s.name FROM vocational_school_stats v "
            "JOIN schools s ON v.school_id = s.id WHERE avg_starting_salary IS NOT NULL"
        )
        already_done = {row[1] for row in cursor.fetchall()}
        print(f"[INFO] 已有 {existing_salary_count} 所学校有薪资数据，将跳过\n")
    else:
        already_done = set()

    # ── 3. 统计 ──
    stats = {
        "total_schools": total_schools,
        "queried": 0,
        "skipped_exists": 0,
        "api_failed": 0,
        "salary_written": 0,
    }

    # ── 4. 分批处理 ──
    for batch_start in range(0, total_schools, BATCH_SIZE):
        batch = schools[batch_start : batch_start + BATCH_SIZE]
        batch_num = batch_start // BATCH_SIZE + 1
        total_batches = (total_schools + BATCH_SIZE - 1) // BATCH_SIZE

        print(f"── 批次 {batch_num}/{total_batches} ──")

        for school_id, school_name in batch:
            stats["queried"] += 1
            print(f"  [{stats['queried']}/{total_schools}] {school_name} ...", end=" ")

            # 跳过已有薪资数据的
            if school_name in already_done:
                print("⏭ 已有数据")
                stats["skipped_exists"] += 1
                continue

            # 调用 API
            salary = query_deepseek_for_salary(school_name)

            if salary is None:
                print("✗ 获取失败")
                stats["api_failed"] += 1
            else:
                # ── 写入数据库 ──
                try:
                    cursor.execute(
                        """UPDATE vocational_school_stats
                           SET avg_starting_salary = ?,
                               salary_data_source = ?,
                               updated_at = datetime('now','localtime')
                           WHERE school_id = ?""",
                        (salary, DATA_SOURCE, school_id),
                    )
                    stats["salary_written"] += 1
                    print(f"✓ {salary}元/月")
                except Exception as e:
                    print(f"✗ 写入失败: {e}")
                    stats["api_failed"] += 1

            # 请求间延迟（避免 rate limit）
            time.sleep(REQUEST_DELAY)

        db.commit()

        # 批次间延迟
        if batch_start + BATCH_SIZE < total_schools:
            time.sleep(BATCH_DELAY)

    # ── 5. 验证 ──
    cursor.execute(
        "SELECT COUNT(*) FROM vocational_school_stats WHERE avg_starting_salary IS NOT NULL"
    )
    final_count = cursor.fetchone()[0]

    # 统计薪资范围
    cursor.execute(
        "SELECT AVG(avg_starting_salary), MIN(avg_starting_salary), MAX(avg_starting_salary) "
        "FROM vocational_school_stats WHERE avg_starting_salary IS NOT NULL"
    )
    avg_salary, min_salary, max_salary = cursor.fetchone()

    print(f"\n{'='*60}")
    print(f"[完成] 毕业生起薪数据导入")
    print(f"{'='*60}")
    print(f"  总学校数:         {stats['total_schools']}")
    print(f"  已查询:           {stats['queried']}")
    print(f"  跳过(已有数据):   {stats['skipped_exists']}")
    print(f"  API 失败:         {stats['api_failed']}")
    print(f"  写入薪资:         {stats['salary_written']}")
    print(f"  有薪资数据总计:   {final_count}")
    print(f"  平均起薪:         {avg_salary:.0f}元/月" if avg_salary else "  平均起薪:         N/A")
    print(f"  最低起薪:         {min_salary}元/月" if min_salary else "  最低起薪:         N/A")
    print(f"  最高起薪:         {max_salary}元/月" if max_salary else "  最高起薪:         N/A")
    print(f"  达标 (COUNT>0):   {'✓' if final_count > 0 else '✗ 未达标'}")
    print(f"{'='*60}")

    db.close()
    return stats


if __name__ == "__main__":
    fetch_salary_data()
