#!/usr/bin/env python3
"""
批量抓取专升本对口院校数据

数据来源：DeepSeek API 联网搜索
表: joint_associate_bachelor
字段: vocational_school_name, bachelor_school_name, program_type,
      major_name, annual_quota, years_total, data_source

策略:
- 从 vocational_school_stats 获取所有有数据的学校（90所）
- 每批5所学校调用 DeepSeek API（避免 rate limit）
- 解析结构化结果写入 joint_associate_bachelor 表
- 所有数据标注 data_source='🤖AI分析+联网搜索,仅供参考'
"""

import os
import sqlite3
import json
import re
import sys
import time
from typing import Optional

DB_PATH = os.environ.get("VOC_DB_PATH", "D:/vocational-bot-data/vocational.db")
DATA_SOURCE = "🤖AI分析+联网搜索,仅供参考"
BATCH_SIZE = 5
BATCH_DELAY = 2.0       # 批次间延迟（秒）
REQUEST_DELAY = 2.0     # 单个请求间延迟（秒），避免 rate limit
MAX_RETRIES = 3         # 最大重试次数
RETRY_BASE_DELAY = 5.0  # 重试基础延迟（秒），指数退避


def query_deepseek_for_upskill(school_name: str, max_retries: int = MAX_RETRIES) -> Optional[list]:
    """调用 DeepSeek API 搜索某校的专升本对口院校数据，返回结构化列表。
    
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

    prompt = f"""请搜索并整理以下专科院校的专升本对口院校数据，以JSON格式返回。

学校名称: {school_name}

请返回如下JSON格式（仅返回JSON数组，不要其他文字）：
[
  {{
    "bachelor_school_name": "本科院校全名",
    "program_type": "专升本对口 或 专本贯通",
    "major_name": "专业名称（如已知，否则填'未详'）",
    "annual_quota": 录取人数（数字，未知填null）,
    "score_line": "分数线（如已知，否则填'未详'）",
    "years_total": 学制总年数（3+2项目填5，其他默认5）,
    "source": "信息来源简述"
  }}
]

注意事项：
- 如果该校有"3+2专本连读"或"专本贯通"或"高本贯通"项目，请将 program_type 设为"专本贯通"
- 普通专升本对口院校请将 program_type 设为"专升本对口"
- 每所本科院校单独作为一个数组元素
- 如果找不到任何专升本对口数据，返回空数组 []
- 数据尽量来自学校官网、教育厅公示、招生简章等可靠来源
- 所有信息标注来源"""

    last_error = None
    for attempt in range(max_retries + 1):
        try:
            response = client.chat.completions.create(
                model="deepseek-chat",
                messages=[
                    {
                        "role": "system",
                        "content": "你是一个中国高等教育数据分析助手。请根据公开信息和联网搜索能力，整理专科院校的专升本对口院校数据。所有数据标注来源。如果数据不确定，宁可返回空数组也不要编造。",
                    },
                    {"role": "user", "content": prompt},
                ],
                temperature=0.3,
                max_tokens=2000,
            )
            content = response.choices[0].message.content.strip()

            # 提取 JSON（处理可能的 markdown 代码块）
            if "```json" in content:
                content = content.split("```json")[1].split("```")[0].strip()
            elif "```" in content:
                content = content.split("```")[1].split("```")[0].strip()

            data = json.loads(content)
            if isinstance(data, list):
                return data
            elif isinstance(data, dict) and "data" in data:
                return data["data"]
            elif isinstance(data, dict):
                # 尝试其他常见包裹格式
                for key in ("results", "items", "schools", "records"):
                    if key in data and isinstance(data[key], list):
                        return data[key]
                # 如果是单个对象，包裹成列表
                if "bachelor_school_name" in data:
                    return [data]
                print(f"  [WARN] 返回数据格式异常(对象无bachelor_school_name): {list(data.keys())[:5]}")
                return None
            else:
                print(f"  [WARN] 返回数据格式异常: {type(data)}")
                return None

        except json.JSONDecodeError as e:
            last_error = f"JSON解析失败: {e}"
            if attempt < max_retries:
                delay = RETRY_BASE_DELAY * (2 ** attempt)
                print(f"  ↻ 重试 {attempt+1}/{max_retries} (JSON解析失败, {delay:.0f}s后)...", end=" ")
                time.sleep(delay)
                continue
            print(f"  [{last_error}] 原始(前200): {content[:200] if 'content' in dir() else 'N/A'}")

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


def fetch_upskill_data() -> dict:
    """批量获取专升本对口院校数据，写入 joint_associate_bachelor 表。"""

    db = sqlite3.connect(DB_PATH)
    cursor = db.cursor()

    # ── 1. 获取有 vocational_school_stats 数据的学校列表 ──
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
    print(f"[策略] 每批 {BATCH_SIZE} 所，调用 DeepSeek API 搜索专升本对口数据")
    print(f"{'='*60}\n")

    # ── 2. 检查 joint_associate_bachelor 现有数据 ──
    cursor.execute("SELECT COUNT(*) FROM joint_associate_bachelor")
    existing_count = cursor.fetchone()[0]
    print(f"[INFO] joint_associate_bachelor 现有 {existing_count} 条数据\n")

    # 获取已查询过的学校名（避免重复）
    cursor.execute("SELECT DISTINCT vocational_school_name FROM joint_associate_bachelor")
    already_done = {row[0] for row in cursor.fetchall()}
    if already_done:
        print(f"[INFO] 已查询 {len(already_done)} 所学校，将跳过\n")

    # ── 统计 ──
    stats = {
        "total_schools": total_schools,
        "queried": 0,
        "skipped_exists": 0,
        "api_failed": 0,
        "no_data_found": 0,
        "records_inserted": 0,
    }

    # ── 3. 分批处理 ──
    for batch_start in range(0, total_schools, BATCH_SIZE):
        batch = schools[batch_start : batch_start + BATCH_SIZE]
        batch_num = batch_start // BATCH_SIZE + 1
        total_batches = (total_schools + BATCH_SIZE - 1) // BATCH_SIZE

        print(f"── 批次 {batch_num}/{total_batches} ──")

        for school_id, school_name in batch:
            stats["queried"] += 1
            print(f"  [{stats['queried']}/{total_schools}] {school_name} ...", end=" ")

            # 跳过已查询的
            if school_name in already_done:
                print("⏭ 已存在")
                stats["skipped_exists"] += 1
                continue

            # 调用 API
            results = query_deepseek_for_upskill(school_name)

            if results is None:
                print("✗ API 失败")
                stats["api_failed"] += 1
            elif len(results) == 0:
                print("○ 无对口数据")
                stats["no_data_found"] += 1
            else:
                # ── 写入数据库 ──
                inserted = 0
                for item in results:
                    bachelor_name = (item.get("bachelor_school_name") or "").strip()
                    if not bachelor_name:
                        continue

                    program_type = item.get("program_type", "专升本对口") or "专升本对口"
                    major_name = item.get("major_name") or None
                    annual_quota = item.get("annual_quota")
                    if annual_quota is not None:
                        try:
                            annual_quota = int(annual_quota)
                        except (ValueError, TypeError):
                            annual_quota = None
                    years_total = item.get("years_total", 5) or 5
                    try:
                        years_total = int(years_total)
                    except (ValueError, TypeError):
                        years_total = 5

                    # 构建数据来源
                    item_source = item.get("source", "")
                    full_source = f"{DATA_SOURCE} | {item_source}" if item_source else DATA_SOURCE

                    try:
                        cursor.execute(
                            """INSERT INTO joint_associate_bachelor
                               (vocational_school_name, bachelor_school_name, program_type,
                                major_name, annual_quota, years_total, data_source)
                               VALUES (?, ?, ?, ?, ?, ?, ?)""",
                            (
                                school_name,
                                bachelor_name,
                                program_type,
                                major_name,
                                annual_quota,
                                years_total,
                                full_source,
                            ),
                        )
                        inserted += 1
                    except Exception as e:
                        print(f"\n    [WARN] 插入失败 ({bachelor_name}): {e}")

                stats["records_inserted"] += inserted
                print(f"✓ {inserted} 条")

            # 请求间延迟（避免 rate limit）
            time.sleep(REQUEST_DELAY)

        db.commit()

        # 批次间延迟
        if batch_start + BATCH_SIZE < total_schools:
            time.sleep(BATCH_DELAY)

    # ── 4. 验证 ──
    cursor.execute("SELECT COUNT(*) FROM joint_associate_bachelor")
    final_count = cursor.fetchone()[0]

    print(f"\n{'='*60}")
    print(f"[完成] 专升本对口数据导入")
    print(f"{'='*60}")
    print(f"  总学校数:     {stats['total_schools']}")
    print(f"  已查询:       {stats['queried']}")
    print(f"  跳过(已有):   {stats['skipped_exists']}")
    print(f"  API 失败:     {stats['api_failed']}")
    print(f"  无对口数据:   {stats['no_data_found']}")
    print(f"  新增记录:     {stats['records_inserted']}")
    print(f"  最终总计:     {final_count}")
    print(f"  达标 (COUNT>0): {'✓' if final_count > 0 else '✗ 未达标'}")
    print(f"{'='*60}")

    db.close()
    return stats


if __name__ == "__main__":
    fetch_upskill_data()
