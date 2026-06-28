"""专科考生信息模型 — StudentProfile"""

from dataclasses import dataclass, field
from typing import Optional


@dataclass
class StudentProfile:
    """专科考生画像，对应表单字段（PRD 第3章）"""

    # ── 核心字段 ──
    province: str = ""               # 省份
    category: str = ""               # 科类：物理类 / 历史类
    score: int = 0                   # 高考分数
    rank_zk: int = 0                 # 专科位次（核心字段）

    # ── 选科 & 意向 ──
    subjects: list = field(default_factory=list)          # 选科，如 ["物理","化学","生物"]
    preferred_cities: list = field(default_factory=list)  # 意向城市
    preferred_majors: list = field(default_factory=list)  # 意向专业

    # ── 升学 / 参军倾向 ──
    want_upskill: str = ""           # 是否考虑专升本：是 / 否 / 都可以
    want_enlist: str = ""            # 是否考虑参军：是 / 否 / 视力问题

    # ── 可选字段 ──
    preferred_industry: str = ""     # 意向行业
    budget: str = ""                 # 预算

    # ── 方法 ──

    def is_complete(self) -> bool:
        """三个核心字段齐备：province + category + (score 或 rank_zk)"""
        return bool(self.province and self.category and (self.score > 0 or self.rank_zk > 0))

    def summary(self) -> str:
        """返回一行可读摘要，适用于日志/报告头部"""
        parts = []
        if self.province:
            parts.append(self.province)
        if self.category:
            parts.append(self.category)
        if self.score:
            parts.append(f"{self.score}分")
        if self.rank_zk:
            parts.append(f"位次{self.rank_zk}")
        if self.subjects:
            parts.append(f"选科{'/'.join(self.subjects)}")
        if self.preferred_majors:
            parts.append(f"意向{'/'.join(self.preferred_majors)}")
        if self.want_upskill:
            parts.append(f"专升本:{self.want_upskill}")
        return " | ".join(parts) if parts else "(空档案)"

    @classmethod
    def from_dict(cls, data: dict) -> "StudentProfile":
        """从字典构造 StudentProfile，兼容表单提交数据"""
        return cls(
            province=data.get("province", ""),
            category=data.get("category", ""),
            score=int(data.get("score", 0) or 0),
            rank_zk=int(data.get("rank_zk", 0) or 0),
            subjects=data.get("subjects", []),
            preferred_cities=data.get("preferred_cities", []),
            preferred_majors=data.get("preferred_majors", []),
            want_upskill=data.get("want_upskill", ""),
            want_enlist=data.get("want_enlist", ""),
            preferred_industry=data.get("preferred_industry", ""),
            budget=data.get("budget", ""),
        )
