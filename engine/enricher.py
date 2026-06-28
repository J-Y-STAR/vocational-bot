"""出路数据丰富器 — 挂载就业/升本/倒班/参军/企业数据

PRD第5章：在 matcher 返回学校列表后，为每所学校挂载五维出路数据：
  1. vocational_stats    — 就业率/升本率/订单班/典型雇主
  2. joint_programs      — 专本贯通项目
  3. internships         — 校企实习基地
  4. career_paths        — 匹配的逆袭路径
  5. work_condition      — 专业工作条件（倒班指数等）
  6. quality_score       — 综合质量分，按组内降序排列
"""

import json
import logging
from typing import Optional

from .database import Database
from .profile import StudentProfile

logger = logging.getLogger(__name__)


# ── 公开 API ────────────────────────────────────────────────

def enrich_vocational_schools(
    schools: list[dict],
    profile: StudentProfile,
) -> list[dict]:
    """为 matcher 返回的学校列表挂载五维出路数据。

    每个 school dict 新增字段：
      - vocational_stats  : dict          {zhuanshengben_rate, soe_employment_rate,
                                            order_class_info, top_employers,
                                            military_enlist_annual} (缺数据时为空 dict)
      - joint_programs    : list[dict]    专本贯通项目
      - internships       : list[dict]    校企实习基地
      - career_paths      : list[dict]    匹配的逆袭路径
      - employment_partnerships : list[dict] 就业育人校企合作
      - work_condition    : dict | None   专业工作条件
      - quality_score     : float         综合质量分 (0.0 ~ 100.0)

    所有挂载字段均标注 data_source。
    """
    if not schools:
        return []

    db = Database.get_instance()
    conn = db.get_connection()

    # 收集所有学校名称，批量查询以减少 DB 往返
    school_names = [s.get("school", "") for s in schools if s.get("school")]

    # ── 批量查询各数据源 ──
    stats_map = _load_vocational_stats(conn, school_names)
    joint_map = _load_joint_programs(conn, school_names)
    internship_map = _load_internships(conn, school_names)
    partnership_map = _load_partnerships(conn, school_names)
    career_paths_all = _load_career_paths(conn)

    # ── 逐校挂载 ──
    enriched: list[dict] = []
    for s in schools:
        # 浅拷贝避免污染原数据
        enriched_school = dict(s)
        school_name = s.get("school", "")

        # 1. 专科增强统计（缺数据时用空 dict，确保下游 .get() 不报错）
        enriched_school["vocational_stats"] = stats_map.get(school_name) or {}

        # 2. 专本贯通项目
        enriched_school["joint_programs"] = joint_map.get(school_name, [])

        # 3. 校企实习
        enriched_school["internships"] = internship_map.get(school_name, [])

        # 4. 逆袭路径（全局匹配专科段）
        enriched_school["career_paths"] = _match_career_paths(
            career_paths_all, enriched_school, profile
        )

        # 5. 就业育人校企合作
        enriched_school["employment_partnerships"] = partnership_map.get(
            school_name, []
        )

        # 6. 专业工作条件（按学校主要专业匹配）
        enriched_school["work_condition"] = _match_work_condition(
            conn, enriched_school
        )

        # 7. 计算综合质量分
        enriched_school["quality_score"] = _calc_quality_score(enriched_school)

        enriched.append(enriched_school)

    # ── 按组内降序排列 ──
    enriched.sort(key=lambda x: x.get("quality_score", 0.0), reverse=True)

    return enriched


# ── 内部数据加载函数 ───────────────────────────────────────

def _load_vocational_stats(conn, school_names: list[str]) -> dict:
    """批量加载专科增强统计。

    Returns:
        {school_name: {zhuanshengben_rate, soe_employment_rate, ...}, ...}
    """
    if not school_names:
        return {}

    placeholders = ",".join(["?"] * len(school_names))
    sql = f"""
        SELECT s.name AS school_name,
               vss.zhuanshengben_rate,
               vss.soe_employment_rate,
               vss.order_class_info,
               vss.top_employers,
               vss.military_enlist_annual
        FROM schools s
        JOIN vocational_school_stats vss ON s.id = vss.school_id
        WHERE s.name IN ({placeholders})
    """
    rows = conn.execute(sql, school_names).fetchall()

    result: dict = {}
    for row in rows:
        d = dict(row)
        name = d.pop("school_name")
        d["data_source"] = "DB → vocational_school_stats"
        result[name] = d
    return result


def _load_joint_programs(conn, school_names: list[str]) -> dict:
    """批量加载专本贯通项目。

    Returns:
        {school_name: [dict, ...], ...}
    """
    if not school_names:
        return {}

    placeholders = ",".join(["?"] * len(school_names))
    sql = f"""
        SELECT vocational_school_name,
               bachelor_school_name,
               program_type,
               major_name,
               annual_quota,
               years_total,
               data_source
        FROM joint_associate_bachelor
        WHERE vocational_school_name IN ({placeholders})
    """
    rows = conn.execute(sql, school_names).fetchall()

    result: dict = {}
    for row in rows:
        d = dict(row)
        name = d.pop("vocational_school_name")
        d.setdefault("data_source", "DB → joint_associate_bachelor")
        result.setdefault(name, []).append(d)
    return result


def _load_internships(conn, school_names: list[str]) -> dict:
    """批量加载校企实习基地。

    Returns:
        {school_name: [dict, ...], ...}
    """
    if not school_names:
        return {}

    placeholders = ",".join(["?"] * len(school_names))
    sql = f"""
        SELECT vocational_school_name,
               enterprise_name,
               cooperation_type,
               target_majors,
               annual_interns,
               hire_rate,
               data_source
        FROM vocational_internship
        WHERE vocational_school_name IN ({placeholders})
    """
    rows = conn.execute(sql, school_names).fetchall()

    result: dict = {}
    for row in rows:
        d = dict(row)
        name = d.pop("vocational_school_name")
        d.setdefault("data_source", "DB → vocational_internship")
        result.setdefault(name, []).append(d)
    return result


def _load_partnerships(conn, school_names: list[str]) -> dict:
    """批量加载就业育人校企合作。

    Returns:
        {school_name: [dict, ...], ...}
    """
    if not school_names:
        return {}

    placeholders = ",".join(["?"] * len(school_names))
    sql = f"""
        SELECT school_name,
               enterprise_name,
               enterprise_industry,
               project_type,
               project_year,
               is_strategic
        FROM employment_partnerships
        WHERE school_name IN ({placeholders})
    """
    rows = conn.execute(sql, school_names).fetchall()

    result: dict = {}
    for row in rows:
        d = dict(row)
        name = d.pop("school_name")
        d["data_source"] = "DB → employment_partnerships"
        result.setdefault(name, []).append(d)
    return result


def _load_career_paths(conn) -> list[dict]:
    """加载所有专科段逆袭路径。

    Returns:
        [{path_name, path_category, steps_json, ...}, ...]
    """
    sql = """
        SELECT id, path_name, path_category, min_score_tier,
               steps_json, expected_outcome, risk_level,
               success_rate_hint, applicable_provinces,
               applicable_gender, sort_order
        FROM career_paths
        WHERE min_score_tier = '专科段' AND is_active = 1
        ORDER BY sort_order
    """
    rows = conn.execute(sql).fetchall()
    paths: list[dict] = []
    for row in rows:
        d = dict(row)
        # 解析 steps_json 为列表
        steps_raw = d.get("steps_json", "[]")
        try:
            d["steps"] = json.loads(steps_raw)
        except (json.JSONDecodeError, TypeError):
            d["steps"] = []
        d["data_source"] = "DB → career_paths"
        paths.append(d)
    return paths


# ── 匹配逻辑 ────────────────────────────────────────────────

def _match_career_paths(
    all_paths: list[dict],
    school: dict,
    profile: StudentProfile,
) -> list[dict]:
    """根据考生 profile 过滤适用的逆袭路径。

    过滤规则：
      - 省份匹配：路径的 applicable_provinces 包含 profile.province 或 "全国"
      - 性别匹配：applicable_gender 为 "不限" 或匹配（暂不强制）
      - 参军路径：如果 profile.want_enlist == "否"，则排除 path_category='参军路径'
    """
    applicable: list[dict] = []
    for p in all_paths:
        # 省份过滤
        provinces = (p.get("applicable_provinces") or "").split(",")
        provinces = [x.strip() for x in provinces]
        if "全国" not in provinces and profile.province not in provinces:
            continue

        # 参军意愿过滤
        if (
            p.get("path_category") == "参军路径"
            and profile.want_enlist == "否"
        ):
            continue

        applicable.append(p)

    return applicable


def _match_work_condition(conn, school: dict) -> Optional[dict]:
    """按学校主要专业匹配工作条件。

    策略：从 school["majors"] / school["major_group_name"] 提取专业关键词，
    到 major_work_condition.major_category 做模糊匹配。
    """
    majors_text = _extract_major_keywords(school)
    if not majors_text:
        return None

    # 查询所有 major_work_condition 行
    rows = conn.execute("SELECT * FROM major_work_condition").fetchall()
    if not rows:
        return None

    for row in rows:
        d = dict(row)
        category = d.get("major_category", "")
        if not category:
            continue
        # 简单子串匹配：专业大类是否出现在学校专业中
        if category in majors_text or any(
            kw in category for kw in majors_text.replace("、", ",").split(",")
        ):
            d["data_source"] = "DB → major_work_condition"
            return d

    return None


def _extract_major_keywords(school: dict) -> str:
    """从 school dict 提取专业关键词。

    尝试字段：majors, major_group_name, preferred_majors
    """
    # majors 字段可能是 JSON 字符串如 '["电气自动化技术"]'
    majors = school.get("majors", "")
    if isinstance(majors, str) and majors.startswith("["):
        try:
            parsed = json.loads(majors)
            if isinstance(parsed, list):
                majors = "、".join(parsed)
        except (json.JSONDecodeError, TypeError):
            pass

    major_group = school.get("major_group_name", "")

    combined = f"{majors} {major_group}"
    return combined.strip()


# ── 质量分计算 ──────────────────────────────────────────────

def _calc_quality_score(school: dict) -> float:
    """计算综合质量分。

    公式:
      quality_score = 专升本率×0.3 + 国企就业率×0.3
                    + 有订单班×20 + 有专本贯通×20
    满分 100（两类率值各 0-100，两项二值各 0/20）。

    注意：zhuanshengben_rate 和 soe_employment_rate 已是百分数（如 30.0 表示 30%）。
    """
    stats = school.get("vocational_stats") or {}
    zsb_rate = stats.get("zhuanshengben_rate", 0.0) or 0.0
    soe_rate = stats.get("soe_employment_rate", 0.0) or 0.0

    has_order = 20.0 if stats.get("order_class_info") else 0.0
    has_joint = 20.0 if school.get("joint_programs") else 0.0

    score = zsb_rate * 0.3 + soe_rate * 0.3 + has_order + has_joint
    return round(score, 1)
