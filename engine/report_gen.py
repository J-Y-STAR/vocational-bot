"""
专科报告生成器 — Jinja2 渲染

PRD 第8章报告设计：
  - 报告页整体结构：考生信息 → 出路全景图 → 出路总览卡片 → 院校列表(三级梯度) → 逆袭路径详解 → 倒班逃逸分析 → 数据溯源
  - 学校卡片六区块：就业保障 / 专升本通道 / 实习与校企 / 出路推荐 / 录取参考
  - 移动端优先 375px
  - 配色：primary=#1A3A5C accent=#D97706 trust=#059669 warn=#CA8A04 risk=#DC2626
  - 倒班标签：🔴🟠🟡🟢
"""

from __future__ import annotations

import logging
from datetime import datetime
from pathlib import Path
from typing import Optional

import jinja2

from .config import REPORT_DIR
from .profile import StudentProfile

logger = logging.getLogger(__name__)

# ── 版本信息 ──
VERSION = "0.2.0"
DB_VERSION = "vocational.db v0.2 (11 tables)"

# ── Jinja2 模板加载 ──
_TEMPLATE_DIR = Path(__file__).parent.parent / "templates"
_env = jinja2.Environment(
    loader=jinja2.FileSystemLoader(str(_TEMPLATE_DIR)),
    autoescape=jinja2.select_autoescape(["html"]),
)

# ── 三级梯度顺序 ──
TIER_ORDER = ["优选", "稳妥", "保障"]


# ============================================================
# 核心函数
# ============================================================


def generate_vocational_report(
    profile: StudentProfile,
    schools: list[dict],
    enrichments: list[dict],
    audit_result: Optional[dict] = None,
) -> str:
    """生成专科志愿推荐报告（完整 HTML）。

    Args:
        profile: 考生画像
        schools: matcher 返回的学校列表（含 tier_label / probability / reasons 等）
        enrichments: enricher 返回的丰富数据（含 quality_score / vocational_stats / career_paths 等）
        audit_result: DeepSeek 审查结果（精准版，可为 None）

    Returns:
        完整 HTML 字符串
    """
    # ── 1. 合并 school 数据：enrichments 是 matcher 字段的超集 ──
    school_map: dict[str, dict] = {}
    for s in schools:
        school_map[s.get("school", "")] = dict(s)

    for e in enrichments:
        name = e.get("school", "")
        if name in school_map:
            for key in (
                "vocational_stats",
                "joint_programs",
                "internships",
                "career_paths",
                "employment_partnerships",
                "work_condition",
                "quality_score",
            ):
                if key in e:
                    school_map[name][key] = e[key]

    enriched_list = list(school_map.values())

    # ── 2. 按三级梯度分组为 dict ──
    tiers: dict[str, list[dict]] = {}
    for s in enriched_list:
        tier = s.get("tier_label", "保障")
        if tier not in tiers:
            tiers[tier] = []
        tiers[tier].append(s)

    # 组内按 quality_score 降序
    for tier_name, bucket in tiers.items():
        bucket.sort(
            key=lambda x: (
                -(x.get("quality_score", 0) or 0),
                -(x.get("probability", 0) or 0),
            )
        )

    # 确保三级梯度都有（空列表也保留）
    for t in TIER_ORDER:
        tiers.setdefault(t, [])

    # ── 3. 元数据 ──
    metadata = {
        "version": VERSION,
        "db_version": DB_VERSION,
        "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "data_year": "2024-2025",
    }

    # ── 4. 出路全景图 ──
    panorama = _build_panorama(enriched_list)

    # ── 5. 出路总览 TOP3 ──
    top_schools = _build_top_schools(enriched_list)

    # ── 6. 逆袭路径详解（去重） ──
    career_paths = _build_career_paths(enriched_list)

    # ── 7. 倒班逃逸分析 ──
    shift_risk = _build_shift_risk(enriched_list)

    # ── 8. 渲染 ──
    template = _env.get_template("report.html")
    html = template.render(
        profile=profile,
        metadata=metadata,
        panorama=panorama,
        top_schools=top_schools,
        tiers=tiers,
        career_paths=career_paths,
        shift_risk=shift_risk,
        audit_result=audit_result,
    )

    logger.info("报告生成完成，HTML 长度: %d 字符", len(html))
    return html


def save_report(html: str, profile: StudentProfile) -> Path:
    """保存报告到 REPORT_DIR/report_YYYYMMDD_HHMMSS.html。

    Args:
        html: 完整 HTML 字符串
        profile: 考生画像（用于日志）

    Returns:
        Path: 保存的文件路径
    """
    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    filename = f"report_{timestamp}.html"
    filepath = REPORT_DIR / filename

    filepath.write_text(html, encoding="utf-8")
    logger.info("报告已保存: %s", filepath)
    return filepath


# ============================================================
# 内部辅助函数
# ============================================================


def _build_panorama(schools: list[dict]) -> dict:
    """构建出路全景图数据。

    Returns:
        {
            upskill_pct: 平均专升本率（整数）,
            employment_pct: 平均就业率（整数）,
            enlist_path: dict or str,
            timeline: list[dict] or None,
        }
    """
    total_zsb = 0.0
    total_soe = 0.0
    zsb_count = 0
    soe_count = 0
    has_enlist = False

    for s in schools:
        vs = s.get("vocational_stats") or {}
        zsb = vs.get("zhuanshengben_rate")
        soe = vs.get("soe_employment_rate")

        if zsb is not None:
            total_zsb += zsb
            zsb_count += 1
        if soe is not None:
            total_soe += soe
            soe_count += 1
        if vs.get("military_enlist_annual"):
            has_enlist = True

    upskill_pct = int(round(total_zsb / zsb_count)) if zsb_count else None
    employment_pct = int(round(total_soe / soe_count)) if soe_count else None

    enlist_path = (
        {"success_rate": "视当年政策", "description": "退役可免试专升本或转业安置"}
        if has_enlist
        else None
    )

    # 时间线：关键节点
    timeline = [
        {"year": "大一", "event": "确认专业方向，了解专升本政策"},
        {"year": "大二", "event": "备考专升本 / 参加技能竞赛 / 应征入伍"},
        {"year": "大三", "event": "参加专升本考试 / 顶岗实习 / 就业签约"},
        {"year": "毕业后", "event": "入职 / 升本入学 / 参军转业"},
    ]

    return {
        "upskill_pct": upskill_pct,
        "employment_pct": employment_pct,
        "enlist_path": enlist_path,
        "timeline": timeline,
    }


def _build_top_schools(schools: list[dict]) -> dict:
    """构建出路总览 TOP3 数据。

    Returns:
        {
            upskill_top3: list[dict],
            employment_top3: list[dict],
        }
    """
    # 专升本率 TOP3
    zsb_schools = []
    for s in schools:
        vs = s.get("vocational_stats") or {}
        rate = vs.get("zhuanshengben_rate")
        if rate is not None:
            zsb_schools.append({"school": s.get("school", ""), "zhuanshengben_rate": rate})
    zsb_schools.sort(key=lambda x: -x["zhuanshengben_rate"])
    upskill_top3 = zsb_schools[:3]

    # 就业率 TOP3
    emp_schools = []
    for s in schools:
        vs = s.get("vocational_stats") or {}
        rate = vs.get("soe_employment_rate")
        if rate is not None:
            emp_schools.append({"school": s.get("school", ""), "soe_employment_rate": rate})
    emp_schools.sort(key=lambda x: -x["soe_employment_rate"])
    employment_top3 = emp_schools[:3]

    return {
        "upskill_top3": upskill_top3,
        "employment_top3": employment_top3,
    }


def _build_career_paths(schools: list[dict]) -> list[dict]:
    """提取逆袭路径详解（按 path_name 去重，按 sort_order 排序）。"""
    seen: set[str] = set()
    paths: list[dict] = []
    for s in schools:
        for cp in s.get("career_paths") or []:
            name = cp.get("path_name", "")
            if name and name not in seen:
                seen.add(name)
                paths.append(dict(cp))
    paths.sort(key=lambda x: x.get("sort_order", 0))
    return paths


def _build_shift_risk(schools: list[dict]) -> list[dict]:
    """构建倒班逃逸分析数据。

    从各校 work_condition 提取倒班信息。
    """
    results: list[dict] = []
    for s in schools:
        wc = s.get("work_condition")
        if not wc:
            continue
        results.append({
            "major_category": wc.get("major_category", ""),
            "shift_work_level": wc.get("shift_work_level", ""),
            "work_environment": wc.get("work_environment", ""),
            "physical_demand": wc.get("physical_demand", ""),
            "health_risk": wc.get("health_risk", ""),
            "diploma_salary_range": wc.get("diploma_salary_range", ""),
            "bachelor_salary_range": wc.get("bachelor_salary_range", ""),
            "master_salary_range": wc.get("master_salary_range", ""),
        })
    return results
