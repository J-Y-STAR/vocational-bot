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


# ── M2: 数据丰富 ──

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
