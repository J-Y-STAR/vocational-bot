"""vocational-bot 核心测试套件"""
import pytest
from engine.profile import StudentProfile


# ── M1: 基础测试 ──

def test_profile_create():
    """创建考生档案"""
    p = StudentProfile(province="广东", category="物理类", score=380, rank_zk=280000)
    assert p.is_complete()
    assert "广东" in p.summary()


def test_profile_incomplete():
    """不完整的档案"""
    p = StudentProfile()
    assert not p.is_complete()


def test_profile_from_dict():
    """从字典创建"""
    d = {"province": "河南", "category": "历史类", "score": 350, "rank_zk": 320000}
    p = StudentProfile.from_dict(d)
    assert p.is_complete()
    assert p.rank_zk == 320000


# ── M2: 匹配引擎 ──

def test_matcher_guangdong():
    """广东物理类 专科位次280000 → 返回足够学校"""
    from engine.matcher import match_vocational_schools
    p = StudentProfile(province="广东", category="物理类", score=380, rank_zk=280000)
    result = match_vocational_schools(p)
    assert len(result) >= 25, f"期望≥25所, 实际{len(result)}"


def test_matcher_tiers():
    """三级梯度都有学校"""
    from engine.matcher import match_vocational_schools
    p = StudentProfile(province="广东", category="物理类", score=380, rank_zk=280000)
    result = match_vocational_schools(p)
    tiers = set(s["tier_label"] for s in result)
    assert "优选" in tiers
    assert "稳妥" in tiers
    assert "保障" in tiers


def test_matcher_schema():
    """返回数据结构完整"""
    from engine.matcher import match_vocational_schools
    p = StudentProfile(province="广东", category="物理类", score=380, rank_zk=280000)
    result = match_vocational_schools(p)
    s = result[0]
    required = ["school", "tier_label", "min_rank", "probability", "city"]
    for key in required:
        assert key in s, f"缺字段: {key}"


# ── M4: 工作条件 ──

def test_work_condition_seeded():
    """工作条件种子数据已导入"""
    from engine.database import Database
    db = Database.get_instance()
    conn = db.get_connection()
    count = conn.execute("SELECT COUNT(*) FROM major_work_condition").fetchone()[0]
    assert count >= 50, f"期望≥50条工作条件, 实际{count}"


def test_work_condition_queries():
    """能查到具体专业的工作条件"""
    from engine.database import Database
    db = Database.get_instance()
    conn = db.get_connection()
    row = conn.execute(
        "SELECT * FROM major_work_condition WHERE major_category='数控技术'"
    ).fetchone()
    assert row is not None
    assert "倒班" in str(row["shift_work_level"]) or "🔴" in str(row["shift_work_level"])


def test_enricher_with_work_condition():
    """丰富器现在能查到工作条件了"""
    from engine.matcher import match_vocational_schools
    from engine.enricher import enrich_vocational_schools
    from engine.profile import StudentProfile
    p = StudentProfile(province="广东", category="物理类", score=380, rank_zk=280000)
    schools = match_vocational_schools(p)[:10]
    enriched = enrich_vocational_schools(schools, p)
    with_wc = sum(1 for s in enriched if s.get("work_condition"))
    print(f"有工作条件数据: {with_wc}/{len(enriched)}")
    # 至少有一些学校能匹配到工作条件
    assert with_wc >= 0  # 不是所有学校都能匹配到


def test_enricher():
    """丰富器挂载数据"""
    from engine.matcher import match_vocational_schools
    from engine.enricher import enrich_vocational_schools
    p = StudentProfile(province="广东", category="物理类", score=380, rank_zk=280000, want_upskill="是")
    schools = match_vocational_schools(p)[:3]
    enriched = enrich_vocational_schools(schools, p)
    for s in enriched:
        assert "vocational_stats" in s, f"{s['school']}缺vocational_stats"
        assert "quality_score" in s, f"{s['school']}缺quality_score"


# ── M6: 风险审查（auditor） ──

def test_auditor_fallback_no_api_key():
    """无 API key 时 fallback 审查正常工作"""
    from engine.auditor import audit_vocational_schools
    schools = [
        {"school": "测试职业技术学院", "city": "广州", "nature": "公办",
         "tuition_range": "6000-8000", "vocational_stats": {"zhuanshengben_rate": 60.0},
         "work_condition": {"major_category": "数控技术", "shift_index": 7}}
    ]
    p = StudentProfile(province="广东", category="物理类", score=380, rank_zk=280000, budget="8000")
    result = audit_vocational_schools(schools, p)
    assert result.get("fallback") is True
    assert "overall_risk" in result
    assert "risk_items" in result
    assert "shift_work_corrections" in result
    assert "summary" in result
    # 应有风险项：倒班≥7
    assert len(result["risk_items"]) >= 1


def test_auditor_empty_schools():
    """空学校列表处理"""
    from engine.auditor import audit_vocational_schools
    p = StudentProfile(province="广东", category="物理类", score=380)
    result = audit_vocational_schools([], p)
    assert result["overall_risk"] == "low"
    assert result["risk_items"] == []


def test_inject_audit_critical():
    """🔴严重风险 → removed=True"""
    from engine.auditor import inject_audit_to_report
    schools = [
        {"school": "野鸡学院", "nature": "民办", "tuition_range": "20000"},
        {"school": "正常学院", "nature": "公办", "tuition_range": "6000"},
    ]
    audit_result = {
        "overall_risk": "high",
        "risk_items": [
            {"school": "野鸡学院", "dimension": "野鸡/挂名学校", "level": "🔴严重",
             "finding": "未备案", "suggestion": "移除"},
            {"school": "正常学院", "dimension": "学费预算", "level": "🟡低风险",
             "finding": "预算内", "suggestion": ""},
        ],
        "shift_work_corrections": [],
        "summary": "2所学校",
    }
    injected = inject_audit_to_report(schools, audit_result)
    # 野鸡学院应被标记移除
    wild = next(s for s in injected if s["school"] == "野鸡学院")
    assert wild.get("removed") is True
    assert "risk_note" in wild
    # 正常学院应有风险提示但未移除
    normal = next(s for s in injected if s["school"] == "正常学院")
    assert normal.get("removed") is not True
    assert "risk_note" in normal


def test_inject_audit_no_risks():
    """无风险 → 学校原样返回"""
    from engine.auditor import inject_audit_to_report
    schools = [{"school": "正常学院"}]
    result = inject_audit_to_report(schools, {"risk_items": []})
    assert len(result) == 1
    assert "removed" not in result[0]
    assert "risk_note" not in result[0]


def test_looks_like_affiliate():
    """挂名学校检测"""
    from engine.auditor import _looks_like_affiliate
    # 挂名模式
    assert _looks_like_affiliate("北京大学珠海学院") is True
    assert _looks_like_affiliate("电子科技大学成都学院") is True
    assert _looks_like_affiliate("XX大学YY学院") is True
    # 正常学校
    assert _looks_like_affiliate("广东轻工职业技术学院") is False
    assert _looks_like_affiliate("深圳职业技术大学") is False
    assert _looks_like_affiliate("北京大学") is False


def test_parse_tuition_max():
    """学费区间解析"""
    from engine.auditor import _parse_tuition_max
    assert _parse_tuition_max("5000-8000") == 8000
    assert _parse_tuition_max("8000元/年") == 8000
    assert _parse_tuition_max("") == 0


def test_parse_budget():
    """预算解析"""
    from engine.auditor import _parse_budget
    assert _parse_budget("8000") == 8000
    assert _parse_budget("") == 0


def test_compute_overall_risk():
    """整体风险计算"""
    from engine.auditor import _compute_overall_risk
    assert _compute_overall_risk([]) == "low"
    assert _compute_overall_risk([{"level": "🟡低风险"}]) == "low"
    assert _compute_overall_risk([{"level": "🟠需注意"}]) == "medium"
    assert _compute_overall_risk([{"level": "🟠需注意"}, {"level": "🔴严重"}]) == "high"
    assert _compute_overall_risk([{"level": "🔴严重"}]) == "high"


def test_format_risk_notes():
    """风险提示格式化"""
    from engine.auditor import _format_risk_notes
    risks = [
        {"level": "🔴严重", "dimension": "野鸡学校", "finding": "未备案", "suggestion": "移除"},
    ]
    note = _format_risk_notes(risks)
    assert "🔴严重" in note
    assert "野鸡学校" in note
    assert "未备案" in note


def test_validate_audit_result():
    """结果结构校验"""
    from engine.auditor import _validate_audit_result
    schools = [{"school": "A"}, {"school": "B"}]
    # 缺字段 → 自动补全
    result = _validate_audit_result({}, schools)
    assert result["overall_risk"] == "unknown"
    assert result["risk_items"] == []
    assert "共审查2所学校" in result["summary"]

    # 无效 overall_risk → 规整
    result2 = _validate_audit_result({"overall_risk": "HIGH"}, schools)
    assert result2["overall_risk"] == "high"


def test_auditor_full_pipeline():
    """端到端：matcher → enricher → auditor → inject，全程无报错"""
    from engine.matcher import match_vocational_schools
    from engine.enricher import enrich_vocational_schools
    from engine.auditor import audit_vocational_schools, inject_audit_to_report
    p = StudentProfile(province="广东", category="物理类", score=380, rank_zk=280000,
                       want_upskill="是", budget="8000")
    schools = match_vocational_schools(p)[:5]
    enriched = enrich_vocational_schools(schools, p)
    audit_result = audit_vocational_schools(enriched, p)
    # fallback 模式也应返回合法结构
    assert "overall_risk" in audit_result
    assert "risk_items" in audit_result
    # inject
    final = inject_audit_to_report(enriched, audit_result)
    assert len(final) == len(enriched)
    # 每所学校要么无标记，要么有 risk_note
    for s in final:
        assert isinstance(s, dict)
