"""DeepSeek四维度风险审查 — PRD第7章

审核维度:
  1. 倒班风险二次确认 — AI再核实一遍专业工作条件
  2. 专升本率真实性校验 — >50%标异常，<5%标不通畅
  3. 野鸡/挂名学校标记 — XX大学XX学院 ≠ XX大学
  4. 学费vs预算比对 — 超20%🟠，超50%🔴

用法:
    from engine.auditor import audit_vocational_schools, inject_audit_to_report

    result = audit_vocational_schools(enriched_schools, profile)
    schools_with_risk = inject_audit_to_report(enriched_schools, result)
"""

from __future__ import annotations

import json
import logging
import re
from typing import Optional

from .config import DEEPSEEK_API_KEY, DEEPSEEK_BASE_URL
from .profile import StudentProfile

logger = logging.getLogger(__name__)

# ── 模型配置 ──
AUDIT_MODEL = "deepseek-chat"

# ── 系统提示词 ──
AUDIT_SYSTEM_PROMPT = """你是专科志愿风险审核专家。你的任务是对考生志愿方案中的每所学校进行四维度风险审查。

## 审查维度

### 1. 倒班风险二次确认
根据提供的专业工作条件数据（shift_index等），AI再核实一遍倒班风险：
- shift_index >= 7: 🔴 高风险（频繁倒班/夜班）
- shift_index 4-6: 🟠 需注意（偶尔倒班）
- shift_index <= 3: 🟢 低风险
- 无数据: ⚪ 无法判断
注意：结合考生是否有参军意愿/视力问题综合判断（视力问题者应避开高倒班专业）。

### 2. 专升本率真实性校验
根据提供的 zhuangshengben_rate 数据：
- >50%: 🟠 需注意（过高可能不实，需核实）
- <5%: 🟡 低风险但需提示（升本通道不通畅）
- 5%~50%: 🟢 正常范围
- 无数据: ⚪ 无法判断

### 3. 野鸡/挂名学校标记
识别以下风险模式：
- XX大学XX学院形式的独立学院/挂名学院，其教学质量和文凭含金量与母体大学差距大
- 非教育部公布的正规专科院校
- 注意：办学性质为"民办"且名称含挂靠名校的需特别关注
判断标准：
- 民办 + 校名含知名大学名 → 🟠 需注意（确认资质）  
- 查无此校/明显野鸡 → 🔴 严重风险

### 4. 学费 vs 预算比对
根据提供的 tuition_range 和考生 budget：
- 学费超出预算 20% 以内: 🟡 需留意
- 学费超出预算 20%~50%: 🟠 需注意
- 学费超出预算 50% 以上: 🔴 严重超预算
- 学费在预算内: 🟢 正常

## 输出格式
严格按以下JSON格式输出，不要添加额外的解释或markdown代码块标记：

{
  "overall_risk": "low",
  "risk_items": [
    {
      "school": "学校名称",
      "dimension": "倒班风险|专升本率真实性|野鸡/挂名学校|学费预算",
      "level": "🔴严重|🟠需注意|🟡低风险|🟢正常",
      "finding": "发现的具体问题",
      "suggestion": "建议措施"
    }
  ],
  "shift_work_corrections": [
    {
      "school": "学校名称",
      "original_shift_index": 7,
      "corrected_shift_index": 7,
      "note": "AI复核说明"
    }
  ],
  "summary": "共审查XX所学校，发现X项风险（🔴严重X项，🟠需注意X项，🟡低风险X项）"
}

## 注意事项
- 只报告确实存在风险的项，没有风险的维度不要编造
- 如果所有学校都没有风险，overall_risk 为 "low"，risk_items 为空数组
- shift_work_corrections 只在 AI 复核与原始数据有差异时才填写
- 学校名称必须与输入数据完全一致
"""


# ── 公开 API ────────────────────────────────────────────────


def audit_vocational_schools(
    schools: list[dict],
    profile: StudentProfile,
) -> dict:
    """调用 DeepSeek 对学校列表进行四维度风险审查。

    Args:
        schools: enricher 输出的学校列表（含 vocational_stats, work_condition 等）
        profile: 考生画像（含 budget 约束）

    Returns:
        dict: {
            "overall_risk": "low" | "medium" | "high" | "unknown",
            "risk_items": [{school, dimension, level, finding, suggestion}, ...],
            "shift_work_corrections": [...],
            "summary": "共审查XX所学校...",
            # 仅在 fallback 时:
            "error": "...",
            "fallback": True,
        }
    """
    if not schools:
        return {
            "overall_risk": "low",
            "risk_items": [],
            "shift_work_corrections": [],
            "summary": "无学校需审查",
        }

    # 构建用户提示（包含学校和考生信息）
    user_prompt = _build_audit_prompt(schools, profile)

    # 检查 API 密钥
    if not DEEPSEEK_API_KEY:
        logger.warning("DEEPSEEK_API_KEY 未配置，使用 fallback 审查")
        return _fallback_audit(schools, profile, "DEEPSEEK_API_KEY 未配置")

    # 调用 DeepSeek API
    try:
        from openai import OpenAI

        client = OpenAI(
            api_key=DEEPSEEK_API_KEY,
            base_url=DEEPSEEK_BASE_URL,
        )

        logger.info("调用 DeepSeek 风险审查 API (model=%s, schools=%d)", AUDIT_MODEL, len(schools))

        response = client.chat.completions.create(
            model=AUDIT_MODEL,
            messages=[
                {"role": "system", "content": AUDIT_SYSTEM_PROMPT},
                {"role": "user", "content": user_prompt},
            ],
            temperature=0.1,  # 低温度，确保输出稳定
            max_tokens=4096,
        )

        raw_text = response.choices[0].message.content or ""
        logger.debug("DeepSeek 原始响应: %s", raw_text[:500])

        # 解析 JSON（处理 markdown 包裹的情况）
        result = _parse_audit_json(raw_text)

        # 校验结果结构
        result = _validate_audit_result(result, schools)

        logger.info(
            "审查完成: overall_risk=%s, risk_items=%d",
            result.get("overall_risk"),
            len(result.get("risk_items", [])),
        )
        return result

    except ImportError:
        logger.warning("openai 库未安装，使用 fallback 审查")
        return _fallback_audit(schools, profile, "openai 库未安装")
    except Exception as e:
        logger.error("DeepSeek API 调用失败: %s", e)
        return _fallback_audit(schools, profile, str(e))


def inject_audit_to_report(
    schools: list[dict],
    audit_result: dict,
) -> list[dict]:
    """将审查结果注入学校数据。

    处理规则:
      - 🔴严重（野鸡/无资质）→ 标记 removed=True, risk_note=...
      - 🟠需注意 → 添加 risk_note 字段
      - 🟡低风险 → 添加 risk_note 字段（轻提示）
      - 🟢正常 → 保留原样

    Args:
        schools: 学校列表
        audit_result: audit_vocational_schools 的返回结果

    Returns:
        list[dict]: 注入风险标记后的学校列表
    """
    if not schools:
        return []

    # 构建学校名 → 风险项列表的映射
    risk_map: dict[str, list[dict]] = {}
    for item in audit_result.get("risk_items", []):
        school_name = item.get("school", "")
        if school_name:
            risk_map.setdefault(school_name, []).append(item)

    # 构建学校名 → 倒班修正的映射
    shift_correction_map: dict[str, dict] = {}
    for corr in audit_result.get("shift_work_corrections", []):
        school_name = corr.get("school", "")
        if school_name:
            shift_correction_map[school_name] = corr

    injected: list[dict] = []
    for school in schools:
        s = dict(school)  # 浅拷贝
        school_name = s.get("school", "")

        risks = risk_map.get(school_name, [])

        if not risks:
            # 无风险项，保留原样
            injected.append(s)
            continue

        # 检查是否有 🔴严重 风险（野鸡/无资质）
        has_critical = any(
            r.get("level", "").startswith("🔴") for r in risks
        )

        if has_critical:
            s["removed"] = True
            s["risk_note"] = _format_risk_notes(risks)
            s["removal_reason"] = next(
                (r.get("finding", "") for r in risks if r.get("level", "").startswith("🔴")),
                "存在严重风险",
            )
        else:
            # 🟠 或 🟡 风险，添加提示
            s["risk_note"] = _format_risk_notes(risks)

        # 注入倒班修正（如有）
        if school_name in shift_correction_map:
            corr = shift_correction_map[school_name]
            if s.get("work_condition") and isinstance(s["work_condition"], dict):
                orig = s["work_condition"].get("shift_index")
                corrected = corr.get("corrected_shift_index")
                if corrected is not None and orig != corrected:
                    s["work_condition"]["shift_index"] = corrected
                    s["work_condition"]["shift_ai_corrected"] = True
                    s["work_condition"]["shift_ai_note"] = corr.get("note", "")

        injected.append(s)

    return injected


# ── 内部辅助函数 ────────────────────────────────────────────


def _build_audit_prompt(schools: list[dict], profile: StudentProfile) -> str:
    """构建发送给 DeepSeek 的用户提示。"""
    lines = ["## 考生信息"]
    lines.append(f"- 省份: {profile.province}")
    lines.append(f"- 科类: {profile.category}")
    lines.append(f"- 分数: {profile.score}")
    lines.append(f"- 位次: {profile.rank_zk}")
    lines.append(f"- 专升本意愿: {profile.want_upskill or '未填写'}")
    lines.append(f"- 参军意愿: {profile.want_enlist or '未填写'}")
    lines.append(f"- 预算: {profile.budget or '未填写'} 元/年")
    if profile.preferred_majors:
        lines.append(f"- 意向专业: {'/'.join(profile.preferred_majors)}")
    if profile.subjects:
        lines.append(f"- 选科: {'/'.join(profile.subjects)}")

    lines.append("")
    lines.append("## 待审查学校列表")
    lines.append(f"共 {len(schools)} 所学校:\n")

    for i, school in enumerate(schools, 1):
        lines.append(f"### 学校 {i}: {school.get('school', '未知')}")
        lines.append(f"- 城市: {school.get('city', '未知')}")
        lines.append(f"- 办学性质: {school.get('nature', '未知')}")
        lines.append(f"- 批次: {school.get('batch', '未知')}")
        lines.append(f"- 梯度: {school.get('tier_label', '未知')}")
        lines.append(f"- 录取概率: {school.get('probability', '?')}%")
        lines.append(f"- 学费: {school.get('tuition_range', '未知')}")

        # 专科统计数据
        stats = school.get("vocational_stats") or {}
        if stats:
            zsb_rate = stats.get("zhuanshengben_rate")
            lines.append(f"- 专升本率: {zsb_rate}%" if zsb_rate is not None else "- 专升本率: 无数据")
            soe_rate = stats.get("soe_employment_rate")
            lines.append(f"- 国企就业率: {soe_rate}%" if soe_rate is not None else "- 国企就业率: 无数据")
            if stats.get("order_class_info"):
                lines.append(f"- 订单班: {stats['order_class_info']}")
            if stats.get("top_employers"):
                lines.append(f"- 典型雇主: {stats['top_employers']}")

        # 工作条件
        wc = school.get("work_condition")
        if wc and isinstance(wc, dict):
            lines.append(f"- 专业大类: {wc.get('major_category', '未知')}")
            lines.append(f"- 倒班指数: {wc.get('shift_index', '无数据')}")
            lines.append(f"- 工作环境: {wc.get('environment', '无数据')}")
            if wc.get("typical_shifts"):
                lines.append(f"- 典型倒班模式: {wc['typical_shifts']}")
        else:
            lines.append("- 工作条件数据: 无")

        # 专本贯通
        joint = school.get("joint_programs", [])
        if joint:
            lines.append(f"- 专本贯通项目: {len(joint)} 个")
        else:
            lines.append("- 专本贯通项目: 无")

        lines.append("")

    return "\n".join(lines)


def _parse_audit_json(raw_text: str) -> dict:
    """解析 DeepSeek 返回的 JSON，处理 markdown 包裹的情况。

    DeepSeek 有时会在 JSON 外包裹 ```json ... ``` 标记。
    """
    text = raw_text.strip()

    # 尝试提取 markdown 代码块中的 JSON
    md_match = re.search(r"```(?:json)?\s*\n?(.*?)\n?```", text, re.DOTALL)
    if md_match:
        text = md_match.group(1).strip()

    # 尝试找到第一个 { 和最后一个 }
    first_brace = text.find("{")
    last_brace = text.rfind("}")
    if first_brace != -1 and last_brace != -1 and last_brace > first_brace:
        text = text[first_brace : last_brace + 1]

    try:
        return json.loads(text)
    except json.JSONDecodeError as e:
        logger.warning("JSON 解析失败: %s, 原始文本: %s", e, text[:300])
        # 尝试修复常见的 JSON 问题
        return _attempt_json_repair(text)


def _attempt_json_repair(text: str) -> dict:
    """尝试修复常见的 JSON 格式问题。"""
    # 移除尾部逗号
    text = re.sub(r",\s*([}\]])", r"\1", text)
    # 移除注释（// 和 /* */ 风格）
    text = re.sub(r"//[^\n]*", "", text)
    text = re.sub(r"/\*.*?\*/", "", text, flags=re.DOTALL)
    # 处理单引号
    # 修复未闭合的字符串（简单处理）
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        pass

    return {"error": "JSON 解析失败", "raw_text_preview": text[:200]}


def _validate_audit_result(result: dict, schools: list[dict]) -> dict:
    """校验并补全审查结果结构。"""
    validated: dict = {
        "overall_risk": result.get("overall_risk", "unknown"),
        "risk_items": result.get("risk_items", []),
        "shift_work_corrections": result.get("shift_work_corrections", []),
        "summary": result.get("summary", ""),
    }

    # 确保 risk_items 是列表
    if not isinstance(validated["risk_items"], list):
        validated["risk_items"] = []

    # 确保 shift_work_corrections 是列表
    if not isinstance(validated["shift_work_corrections"], list):
        validated["shift_work_corrections"] = []

    # 校验 overall_risk
    valid_risks = {"low", "medium", "high", "unknown"}
    if validated["overall_risk"] not in valid_risks:
        # 尝试规范化
        risk_lower = validated["overall_risk"].lower().strip()
        if risk_lower in valid_risks:
            validated["overall_risk"] = risk_lower
        else:
            validated["overall_risk"] = "unknown"

    # 如果没有 summary，生成一个
    if not validated["summary"]:
        n = len(schools)
        items = validated["risk_items"]
        critical = sum(1 for r in items if r.get("level", "").startswith("🔴"))
        warning = sum(1 for r in items if r.get("level", "").startswith("🟠"))
        minor = sum(1 for r in items if r.get("level", "").startswith("🟡"))
        validated["summary"] = (
            f"共审查{n}所学校，发现{len(items)}项风险"
            f"（🔴严重{critical}项，🟠需注意{warning}项，🟡低风险{minor}项）"
        )

    return validated


def _fallback_audit(
    schools: list[dict],
    profile: StudentProfile,
    error_msg: str,
) -> dict:
    """API 不可用时的本地 fallback 审查。

    执行基础的规则化审查，不依赖 AI。
    """
    risk_items: list[dict] = []
    shift_corrections: list[dict] = []

    # 解析预算
    budget_value = _parse_budget(profile.budget)

    for school in schools:
        school_name = school.get("school", "")

        # 维度 2: 专升本率真实性校验（本地规则）
        stats = school.get("vocational_stats") or {}
        zsb_rate = stats.get("zhuanshengben_rate")
        if zsb_rate is not None:
            if zsb_rate > 50:
                risk_items.append({
                    "school": school_name,
                    "dimension": "专升本率真实性",
                    "level": "🟠需注意",
                    "finding": f"专升本率 {zsb_rate}% 偏高（>50%），请核实数据真实性",
                    "suggestion": "建议查阅学校官方就业质量报告核实",
                })
            elif zsb_rate < 5:
                risk_items.append({
                    "school": school_name,
                    "dimension": "专升本率真实性",
                    "level": "🟡低风险",
                    "finding": f"专升本率仅 {zsb_rate}%（<5%），升本通道不通畅",
                    "suggestion": "如考生有强烈升本意愿，建议优先选择有专本贯通项目的学校",
                })

        # 维度 3: 野鸡/挂名学校标记（本地规则）
        nature = school.get("nature", "")
        if nature == "民办" and _looks_like_affiliate(school_name):
            risk_items.append({
                "school": school_name,
                "dimension": "野鸡/挂名学校",
                "level": "🟠需注意",
                "finding": f"校名疑似独立学院/挂名办学，请核实是否为教育部备案的正规院校",
                "suggestion": "建议在教育部官网查询学校资质，确认文凭含金量",
            })

        # 维度 4: 学费vs预算比对（本地规则）
        if budget_value > 0:
            tuition_max = _parse_tuition_max(school.get("tuition_range", ""))
            if tuition_max > 0:
                ratio = (tuition_max - budget_value) / budget_value
                if ratio > 0.5:
                    risk_items.append({
                        "school": school_name,
                        "dimension": "学费预算",
                        "level": "🔴严重",
                        "finding": f"学费 {tuition_max}元/年 超出预算 {budget_value}元/年 超过50%",
                        "suggestion": f"建议考虑学费在 {int(budget_value * 1.2)}元/年以内的学校",
                    })
                elif ratio > 0.2:
                    risk_items.append({
                        "school": school_name,
                        "dimension": "学费预算",
                        "level": "🟠需注意",
                        "finding": f"学费 {tuition_max}元/年 超出预算 {budget_value}元/年 超过20%",
                        "suggestion": "请确认家庭经济能否承受该学费水平",
                    })

        # 维度 1: 倒班风险（本地规则）
        wc = school.get("work_condition")
        if wc and isinstance(wc, dict):
            shift_idx = wc.get("shift_index")
            if shift_idx is not None:
                if shift_idx >= 7:
                    risk_items.append({
                        "school": school_name,
                        "dimension": "倒班风险",
                        "level": "🔴严重",
                        "finding": f"专业 {wc.get('major_category', '')} 倒班指数 {shift_idx}（高），工作强度大",
                        "suggestion": "如考生视力有问题或不愿倒班，建议慎重选择",
                    })
                elif shift_idx >= 4:
                    risk_items.append({
                        "school": school_name,
                        "dimension": "倒班风险",
                        "level": "🟠需注意",
                        "finding": f"专业 {wc.get('major_category', '')} 倒班指数 {shift_idx}（中），存在一定倒班",
                        "suggestion": "建议了解该专业毕业后的实际工作安排",
                    })

    # 计算整体风险
    overall = _compute_overall_risk(risk_items)

    # 生成 summary
    n = len(schools)
    critical = sum(1 for r in risk_items if r.get("level", "").startswith("🔴"))
    warning = sum(1 for r in risk_items if r.get("level", "").startswith("🟠"))
    minor = sum(1 for r in risk_items if r.get("level", "").startswith("🟡"))

    summary = (
        f"共审查{n}所学校，发现{len(risk_items)}项风险"
        f"（🔴严重{critical}项，🟠需注意{warning}项，🟡低风险{minor}项）"
    )

    return {
        "overall_risk": overall,
        "risk_items": risk_items,
        "shift_work_corrections": shift_corrections,
        "summary": summary,
        "error": error_msg,
        "fallback": True,
    }


def _parse_budget(budget_str: str) -> int:
    """解析预算字符串为数值。"""
    if not budget_str:
        return 0
    # 提取数字
    match = re.search(r"(\d+)", str(budget_str))
    if match:
        return int(match.group(1))
    return 0


def _parse_tuition_max(tuition_range: str) -> int:
    """从学费区间提取最高学费。

    支持格式: "5000-8000", "8000", "8000元/年" 等。
    """
    if not tuition_range:
        return 0
    text = str(tuition_range)
    # 提取所有数字
    numbers = re.findall(r"(\d+)", text)
    if not numbers:
        return 0
    # 取最大值
    values = [int(n) for n in numbers]
    return max(values)


def _looks_like_affiliate(school_name: str) -> bool:
    """判断校名是否疑似挂名学院（XX大学XX学院模式）。"""
    # 更精确的匹配：XX大学XX学院 ≠ XX大学
    # 例如: "北京大学珠海学院", "复旦大学视觉艺术学院"
    # 注意：真正的独立学院如"电子科技大学成都学院"也算是这类

    # 匹配 "XX大学XX学院" 模式（中间可以有"的"等字，但通常没有）
    # 排除: 本身就是大学/学院且不带挂靠名的
    pattern = r"(.{2,10}(?:大学|学院)).{1,10}(?:学院)$"
    return bool(re.match(pattern, school_name))


def _compute_overall_risk(risk_items: list[dict]) -> str:
    """根据风险项计算整体风险等级。"""
    has_critical = any(r.get("level", "").startswith("🔴") for r in risk_items)
    has_warning = any(r.get("level", "").startswith("🟠") for r in risk_items)

    if has_critical:
        return "high"
    elif has_warning:
        return "medium"
    elif risk_items:
        return "low"
    else:
        return "low"


def _format_risk_notes(risks: list[dict]) -> str:
    """将风险项列表格式化为可读的提示文本。"""
    if not risks:
        return ""

    lines = []
    for r in risks:
        level = r.get("level", "")
        dimension = r.get("dimension", "")
        finding = r.get("finding", "")
        suggestion = r.get("suggestion", "")
        lines.append(f"{level} [{dimension}] {finding}")
        if suggestion:
            lines.append(f"  → {suggestion}")

    return "\n".join(lines)
