"""
专科位次匹配引擎 — 三级梯度（优选 / 稳妥 / 保障）

PRD 第5章算法流水线：
  - 三级梯度(专科特有): 优选 [eq-5000, eq] 12所 / 稳妥 [eq, eq+20000] 30所 / 保障 [eq+20000, eq+80000] 15所
  - 查询所有专科批次: batch LIKE '%专科%' OR batch LIKE '%高职%'
  - 等效位次: 多年加权 0.7/0.3 (最近年份权重大，2025=0.7, 2024=0.3)

用法:
    from engine.profile import StudentProfile
    from engine.matcher import match_vocational_schools

    p = StudentProfile(province='广东', category='物理类', score=380, rank_zk=280000)
    result = match_vocational_schools(p)
"""

from __future__ import annotations

import logging
from collections import defaultdict
from typing import Optional

from .database import Database
from .profile import StudentProfile

logger = logging.getLogger(__name__)

# ── 年份权重：2025 为主，2024 为辅 ──
YEAR_WEIGHTS = {2025: 0.7, 2024: 0.3}

# ── 三级梯度区间 ──
TIER_DEFS = [
    {
        "label": "优选",
        "rank_low": -5000,   # eq - 5000
        "rank_high": 0,      # eq
        "limit": 12,
        "prob_min": 20,
        "prob_max": 50,
    },
    {
        "label": "稳妥",
        "rank_low": 0,        # eq
        "rank_high": 20000,   # eq + 20000
        "limit": 30,
        "prob_min": 50,
        "prob_max": 90,
    },
    {
        "label": "保障",
        "rank_low": 20000,    # eq + 20000
        "rank_high": 80000,   # eq + 80000
        "limit": 15,
        "prob_min": 90,
        "prob_max": 99,
    },
]

# ── 专科批次匹配模式 ──
VOCATIONAL_BATCH_PATTERNS = ("%专科%", "%高职%")


# ============================================================
# 辅助函数
# ============================================================

def _get_equivalent_rank(profile: StudentProfile, db_conn) -> int:
    """获取考生等效位次。

    1. 如果 profile 已提供 rank_zk，直接使用。
    2. 否则从 score_rank 表查询，多年加权平均（2025=0.7, 2024=0.3）。
    3. 如果都查不到，返回 0。
    """
    if profile.rank_zk > 0:
        logger.debug("使用考生提供的位次: %d", profile.rank_zk)
        return profile.rank_zk

    if profile.score <= 0 or not profile.province or not profile.category:
        logger.warning("无法计算等效位次：缺少 score/province/category")
        return 0

    cur = db_conn.execute(
        """
        SELECT year, cumulative_rank
        FROM score_rank
        WHERE province = ?
          AND category = ?
          AND score = ?
        ORDER BY year DESC
        """,
        (profile.province, profile.category, profile.score),
    )
    rows = cur.fetchall()

    if not rows:
        logger.warning(
            "score_rank 中未找到 %s/%s/%d 的位次数据",
            profile.province, profile.category, profile.score,
        )
        return 0

    weighted_sum = 0.0
    total_weight = 0.0
    for row in rows:
        year = row["year"]
        rank = row["cumulative_rank"]
        w = YEAR_WEIGHTS.get(year, 0.0)
        if w > 0:
            weighted_sum += rank * w
            total_weight += w
            logger.debug("  year=%d rank=%d weight=%.1f", year, rank, w)

    if total_weight == 0:
        # fallback: use most recent year
        eq = rows[0]["cumulative_rank"]
        logger.debug("无有效权重，回退到最新年份位次: %d", eq)
        return eq

    eq = int(weighted_sum / total_weight)
    logger.info("等效位次: %d (加权平均)", eq)
    return eq


def _get_province_id(db_conn, province_name: str) -> Optional[int]:
    """根据省份名称查找 province_id。"""
    cur = db_conn.execute(
        "SELECT id FROM provinces WHERE name = ?", (province_name,)
    )
    row = cur.fetchone()
    return row["id"] if row else None


def _compute_probability(rank: int, eq_rank: int, tier_def: dict) -> int:
    """根据位次在梯度区间内的位置，线性插值计算录取概率（百分比整数）。

    优选: prob ∈ [20, 50]，rank 越接近 eq_rank 概率越高
    稳妥: prob ∈ [50, 90]
    保障: prob ∈ [90, 99]
    """
    low = eq_rank + tier_def["rank_low"]
    high = eq_rank + tier_def["rank_high"]
    span = high - low

    if span <= 0:
        return tier_def["prob_min"]

    # rank 在区间内的比例 (0~1)
    ratio = (rank - low) / span
    # 限制在 [0, 1]
    ratio = max(0.0, min(1.0, ratio))

    prob = tier_def["prob_min"] + ratio * (tier_def["prob_max"] - tier_def["prob_min"])
    return int(round(prob))


def _generate_reasons(tier_label: str, rank_diff: int, prob: int, is_same_province: bool, school_row: dict) -> list[str]:
    """生成录取理由列表。"""
    reasons = []

    if tier_label == "优选":
        reasons.append(f"冲刺院校，位次差距 {abs(rank_diff)} 名，有冲刺空间")
    elif tier_label == "稳妥":
        reasons.append(f"稳妥院校，位次超出 {rank_diff} 名，录取概率较高")
    else:
        reasons.append(f"保障院校，位次超出 {rank_diff} 名，录取极为稳妥")

    if is_same_province:
        reasons.append("同省院校，招生名额相对充足")

    if prob >= 90:
        reasons.append(f"录取概率 {prob}%，可作为保底志愿")
    elif prob >= 70:
        reasons.append(f"录取概率 {prob}%，适合作为稳妥志愿")
    else:
        reasons.append(f"录取概率 {prob}%，需结合其他志愿综合考量")

    nature = school_row.get("nature", "")
    if nature == "公办":
        reasons.append("公办院校，学费较低")
    elif nature == "民办":
        reasons.append("民办院校，注意学费预算")

    return reasons


# ============================================================
# 核心匹配函数
# ============================================================

def match_vocational_schools(
    profile: StudentProfile,
    db_conn=None,
) -> list[dict]:
    """专科位次匹配引擎主函数。

    Args:
        profile: 考生画像（至少需 province + category + (score 或 rank_zk)）
        db_conn: 可选的数据库连接；不传则自动获取单例连接

    Returns:
        list[dict]: 匹配结果列表，每项包含:
            - school: 学校名称
            - moe_code: 教育部代码
            - city: 所在城市
            - nature: 办学性质
            - batch: 批次
            - min_rank: 最低录取位次（加权平均）
            - quota: 招生计划数
            - tuition_range: 学费区间
            - tier_label: 梯度标签（优选/稳妥/保障）
            - probability: 录取概率（%）
            - eq_rank: 考生等效位次
            - reasons: 录取理由列表
    """
    if db_conn is None:
        db_conn = Database.get_instance().get_connection()

    # 1. 获取考生等效位次
    eq_rank = _get_equivalent_rank(profile, db_conn)
    if eq_rank <= 0:
        logger.error("无法获取等效位次，匹配终止")
        return []

    # 2. 查找省份 ID
    province_id = _get_province_id(db_conn, profile.province)
    if province_id is None:
        logger.error("未知省份: %s", profile.province)
        return []

    logger.info(
        "开始匹配: province=%s (id=%d), category=%s, eq_rank=%d",
        profile.province, province_id, profile.category, eq_rank,
    )

    # 3. 查询所有专科批次录取记录
    cur = db_conn.execute(
        """
        SELECT
            a.school_id,
            s.name        AS school,
            s.moe_code    AS moe_code,
            s.city        AS city,
            s.nature      AS nature,
            s.province_id AS school_province_id,
            a.year,
            a.batch,
            a.min_rank,
            a.quota,
            a.tuition_range
        FROM admission_records a
        JOIN schools s ON a.school_id = s.id
        WHERE a.province_id = ?
          AND a.category = ?
          AND (a.batch LIKE ? OR a.batch LIKE ?)
          AND a.min_rank IS NOT NULL
          AND a.min_rank > 0
        ORDER BY a.school_id, a.year
        """,
        (
            province_id,
            profile.category,
            VOCATIONAL_BATCH_PATTERNS[0],
            VOCATIONAL_BATCH_PATTERNS[1],
        ),
    )
    rows = cur.fetchall()
    logger.info("查询到 %d 条录取记录", len(rows))

    if not rows:
        logger.warning("无匹配的录取记录")
        return []

    # 4. 按学校聚合，计算加权平均位次
    #    对于同一学校同一年份，取最低 min_rank（最容易进的专业组）
    school_data: dict[int, dict] = {}  # school_id -> aggregated

    for row in rows:
        sid = row["school_id"]
        year = row["year"]
        rank = row["min_rank"]

        if sid not in school_data:
            school_data[sid] = {
                "school": row["school"],
                "moe_code": row["moe_code"],
                "city": row["city"],
                "nature": row["nature"],
                "school_province_id": row["school_province_id"],
                "batch": row["batch"],
                "tuition_range": row["tuition_range"],
                "quota": 0,
                "years": {},         # year -> min_rank (best rank for that year)
                "all_batches": set(),
            }

        sd = school_data[sid]
        sd["all_batches"].add(row["batch"])

        # 同一年份取最低位次（最容易进）
        if year not in sd["years"] or rank < sd["years"][year]:
            sd["years"][year] = rank

        # 累加招生计划（所有专业组）
        if row["quota"]:
            sd["quota"] += row["quota"]

        # 保留学费信息（优先非空的）
        if row["tuition_range"] and not sd["tuition_range"]:
            sd["tuition_range"] = row["tuition_range"]

    # 5. 计算每所学校加权平均位次
    school_ranks: list[dict] = []
    for sid, sd in school_data.items():
        weighted_sum = 0.0
        total_weight = 0.0
        for year, rank in sd["years"].items():
            w = YEAR_WEIGHTS.get(year, 0.0)
            if w > 0:
                weighted_sum += rank * w
                total_weight += w

        if total_weight == 0:
            # 只有一年或无权重 → 取最新年份
            latest_year = max(sd["years"].keys())
            avg_rank = sd["years"][latest_year]
        else:
            avg_rank = int(weighted_sum / total_weight)

        sd["min_rank"] = avg_rank
        sd["batch"] = " / ".join(sorted(sd["all_batches"]))
        del sd["years"]
        del sd["all_batches"]
        school_ranks.append(sd)

    logger.info("聚合后共 %d 所院校", len(school_ranks))

    # 6. 按三级梯度分类
    tier_buckets: dict[str, list[dict]] = defaultdict(list)
    student_province_id = province_id

    for sd in school_ranks:
        rank = sd["min_rank"]

        for tier_def in TIER_DEFS:
            low = eq_rank + tier_def["rank_low"]
            high = eq_rank + tier_def["rank_high"]
            if low <= rank <= high:
                sd["tier_label"] = tier_def["label"]
                sd["probability"] = _compute_probability(rank, eq_rank, tier_def)
                sd["eq_rank"] = eq_rank
                sd["rank_diff"] = rank - eq_rank
                sd["is_same_province"] = (
                    sd["school_province_id"] == student_province_id
                )
                sd["reasons"] = _generate_reasons(
                    tier_def["label"],
                    sd["rank_diff"],
                    sd["probability"],
                    sd["is_same_province"],
                    sd,
                )
                tier_buckets[tier_def["label"]].append(sd)
                break  # 每个学校只归入第一个匹配的梯度

    # 7. 去重：同名学校只保留最优梯度（优先级: 优选 > 稳妥 > 保障）
    seen_schools: set[str] = set()
    final_results: list[dict] = []

    tier_priority = ["优选", "稳妥", "保障"]
    for tier_name in tier_priority:
        bucket = tier_buckets.get(tier_name, [])
        limit = next(t["limit"] for t in TIER_DEFS if t["label"] == tier_name)

        # 过滤同名学校（更优梯度已保留的）
        filtered = [s for s in bucket if s["school"] not in seen_schools]

        # 同省学校优先排序，其次按位次差异排序（越小越好）
        filtered.sort(
            key=lambda s: (
                not s["is_same_province"],   # 同省排前面
                abs(s["rank_diff"]),          # 位次差距小优先
            )
        )

        for s in filtered[:limit]:
            s["school"] = s["school"]  # keep as-is
            seen_schools.add(s["school"])
            final_results.append(s)

    logger.info(
        "最终匹配 %d 所学校 (优选=%d, 稳妥=%d, 保障=%d)",
        len(final_results),
        sum(1 for s in final_results if s["tier_label"] == "优选"),
        sum(1 for s in final_results if s["tier_label"] == "稳妥"),
        sum(1 for s in final_results if s["tier_label"] == "保障"),
    )

    # 8. 清理内部字段后返回
    for s in final_results:
        s.pop("school_province_id", None)
        s.pop("rank_diff", None)
        s.pop("is_same_province", None)

    return final_results
