# vocational-bot — 专科压线考生出路报告 实施计划

> **For Hermes:** 用户确认独立项目。派工 Claude Code 逐任务执行，Reasonix 审。
> **定位:** 专科压线考生专属，"不卖学校排名，卖毕业后出路"
> **合规红线:** 不开网站、不自助填表、不暴露公网、数据标注来源

**Goal:** 从零搭建独立专科志愿推荐系统，15 个文件以内，MVP 可接单。

**Architecture:** 独立项目 + 从 gaokao.db 移植专科数据到独立 DB。复制 gaokao-bot 成熟的交付流水线（form → screenshot → PDF），重写匹配引擎和报告模板。

**Tech Stack:** Python 3.11 + SQLite + FastAPI + Jinja2 + pytest（与 gaokao-bot 一致）

---

## 数据摸底（从 gaokao.db 移植）

| 数据 | 量级 | 移植 |
|---|---|---|
| 专科 admission_records | 86,377 条（29省/17种批次） | ✅ 全量移植 |
| 专科 schools | 2,516 所 | ✅ 移植 |
| 专科 batch_lines | 550 条 | ✅ 移植 |
| vocational_school_stats | **25 条** | ⚠️ 太少，需新建 |
| career_paths（专科段） | 3 条 | ✅ 移植 |
| employment_partnerships | 8 条（华为/比亚迪等） | ✅ 移植 |
| provinces / score_rank | 元数据 | ✅ 移植 |

---

## 数据来源策略

### 已有数据（确定性高）

| 数据类型 | 来源 | 状态 |
|---|---|---|
| 录取位次/名额 | gaokao.db → 移植 | ✅ 86K条，29省 |
| 省份/科类元数据 | gaokao.db → 移植 | ✅ |
| 逆袭路径 | gaokao.db → 移植 | ✅ 3条高质量路径 |
| 校企合作 | gaokao.db → 移植 | ⚠️ 仅8条 |

### 需新建数据（分散但有渠道）

| 数据类型 | 来源渠道 | 获取策略 |
|---|---|---|
| **就业率/国企就业率** | ①各校《就业质量报告》PDF → LLM提取 ②麦可思《中国高职高专就业报告》 | 先做Top50头部专科精耕 |
| **专升本率** | ①各省教育考试院专升本专栏 ②学校官网公示 | LLM联网搜索逐校估算，标注"据公开信息" |
| **专本连读/贯通项目** | ①各省教育厅"专本贯通"名单 ②教育部公示 | 结构化数据可批量导入 |
| **实习企业/订单班** | ①教育部就业育人项目公示 ②教育部"现代学徒制"试点名单 | 已有8条，LLM补充+官方名单导入 |
| **宿舍/生活** | colleges.chat（已有698所数据） | 可复用 |
| **工作条件/倒班** | ①脉脉/知乎从业者反馈 → LLM提取 ②招聘网站JD分析 ③麦可思就业满意度指标 | **新增维度（见下方）** |
| **参军逆袭路径** | ①全国征兵网(gfbzb.gov.cn) ②各省考试院退役士兵专升本专栏 ③各城市人社局落户政策 ④退役军人事务部 | **全公开政府数据，0成本** |

---

### 新增：专业数据源详解

#### 🔗 就业质量数据（按可信度排序）

| 优先级 | 渠道 | 说明 | 获取方式 |
|---|---|---|---|
| ⭐⭐⭐ | **麦可思《中国高职高专就业报告》** | 专业大类级：就业率、月收入、工作相关度、就业满意度、离职率 | 付费报告(¥9,800)，但**摘要公开**，可获取专业大类级数据 |
| ⭐⭐⭐ | **1400所高职高专《就业质量年度报告》** | 每校每年发布（教育部强制），含国企就业比、升学率、主要雇主、薪资分段 | 批量爬取各校官网+LLM提取关键指标 |
| ⭐⭐ | **各省教育考试院"专升本"专栏** | 招生院校+专业+名额+分数线，**多是Excel格式** | 结构化导入，可算出一个专科→哪些本科 |
| ⭐⭐ | **教育部"现代学徒制"试点名单** | 入学即入职，比订单班更深度，每批名单结构化公开 | 批量导入 |
| ⭐⭐ | **教育部"供需对接就业育人项目"公示** | 校企合作项目（已有8条），每年2批公示 | 定期爬取+导入 |
| ⭐ | 脉脉/知乎/看准网 | 真实从业者工作条件反馈（倒班、环境、薪资） | LLM搜索+提取，标注"据从业者反馈" |
| ⭐ | 招聘网站（BOSS直聘/智联） | JD里写"接受倒班/夜班"，可反推专业工作条件 | 可爬 |

#### 🏭 新增：工作条件/倒班数据维度

**为什么必须加**：专科技术类专业毕业生大量进入制造业一线，倒班是默认设置。但 99% 的家长和考生在填志愿时完全不知道。这是专科志愿**最大的信息差之一**。

**数据库设计**（新增表）：
```sql
CREATE TABLE IF NOT EXISTS major_work_condition (
    major_category TEXT PRIMARY KEY,      -- 专业大类: 机械制造/电气自动化/数控
    shift_work_level TEXT,                 -- 🔴大概率/🟠常见/🟡可能/🟢不倒班
    work_environment TEXT,                 -- 工厂/办公室/户外/医院/矿山
    physical_demand TEXT,                  -- 体力消耗: 低/中/高
    health_risk TEXT,                      -- 职业病风险: 无/粉尘/化学品/噪音/传染病
    diploma_salary_range TEXT,             -- 专科毕业典型薪资
    bachelor_salary_range TEXT,            -- 升本后典型薪资
    master_salary_range TEXT,              -- 考研后典型薪资
    data_source TEXT                       -- 数据来源
);
```

**倒班指数映射**（初始种子数据 ~50条专业大类）：

| 指数 | 专业大类 | 典型场景 |
|---|---|---|
| 🔴 大概率倒班 | 数控技术、模具设计、化工技术、采矿工程 | 工厂三班倒/化工厂/矿山 |
| 🟠 常见倒班 | 机电一体化、电气自动化（入厂）、汽车维修 | 产线维护/4S店/总装线 |
| 🟡 可能倒班 | 机械制造、焊接技术、冶金技术 | 视企业和岗位而定 |
| 🟢 不倒班 | 计算机应用、会计、学前教育、电子商务、药学 | 办公室/学校/药店 |

**在报告中呈现**：不是贩卖焦虑，而是"诚实标注 + 给出向上通道"。

```
🔧 数控技术 · 专科毕业出路
├─ ⚠️ 工作条件: 🔴 大概率倒班 · 工厂环境 · 体力消耗中
├─ 💰 专科薪资: ¥5,000-7,000/月
├─ 📈 向上通道:
│   ├─ 专升本→机械设计制造及自动化  🟡 偶加班   ¥8,000-12,000
│   └─ 考研→机械工程硕士         🟢 白班研发  ¥12,000-18,000
└─ 💡 建议: 该专业倒班是行业常态，强烈建议将专升本作为中期目标
```

#### 🎖️ 新增：参军逆袭路径数据渠道（全公开）

| 环节 | 数据来源 | 数据类型 | URL |
|---|---|---|---|
| 入伍条件/流程/体检标准 | **全国征兵网** | 结构化页面 | gfbzb.gov.cn |
| 保留学籍/学费补偿政策 | 教育部+征兵网 | 政策文本 | 同上 |
| 退役士兵免试专升本资格 | **省教育考试院**"退役士兵专升本"专栏 | 每年发布，Excel | 各省考试院官网 |
| 专升本可报院校+专业+名额 | 同上 | 结构化数据 | 同上 |
| 落户北京定向招聘（300+岗位/年） | **北京市人社局** | 岗位公示 | rsj.beijing.gov.cn |
| 落户上海/广州/深圳/省会 | 各市人社局/公安局 | 政策文本 | 各市官网 |
| 全国退役安置政策框架 | **退役军人事务部** | 政策文件 | mva.gov.cn |

**关键洞察**：这条路径每一步都有政府公开文件支撑，确定性极高。gaokao-bot 的 `career_paths` 表已有完整的 7 步时间线，可直接复用。

---

### 数据采集优先级（修正后）

```
第一优先（确定性高、结构好）:
  ① 各省专升本招生计划 Excel → 批量导入
  ② 双高计划 A/B/C 三档名单 → 标签化
  ③ 参军逆袭政策文本 → 结构化整理
  ④ 现代学徒制/就业育人名单 → 批量导入

第二优先（需LLM提取）:
  ⑤ 50 所头部专科就业质量报告 → LLM提取关键指标
  ⑥ 50 个专业大类工作条件 → LLM+真实反馈汇总

第三优先（持续积累）:
  ⑦ 麦可思摘要数据 → 专业大类级就业指标
  ⑧ 更多专科院校长尾数据 → 飞轮效应
```

---

## 项目结构

```
C:\projects\vocational-bot/
├── engine/
│   ├── __init__.py
│   ├── config.py              # 配置（路径、端口）
│   ├── database.py            # DB 管理 + DDL
│   ├── profile.py             # 考生 Profile（简化版）
│   ├── matcher.py             # 专科位次匹配引擎
│   ├── enricher.py            # 就业/升本/企业数据挂载
│   └── report_gen.py          # 专科报告渲染
├── data_import/
│   ├── migrate_from_gaokao.py # 从 gaokao.db 移植数据
│   ├── seed_top50.py          # Top50 头部专科种子数据
│   └── seed_work_condition.py # 专业工作条件种子数据（倒班指数等）
├── templates/
│   └── report.html            # 专科报告模板
├── tools/
│   └── screenshot.py          # Edge 长截图（从 gaokao-bot 复制）
├── server.py                  # FastAPI（表单 + 生成）
├── delivery.html              # 填表页面
├── test_engine.py             # pytest（目标 8+ passed）
├── pyproject.toml             # ruff/mypy/pytest 配置
└── README.md

DB: D:\vocational-bot-data\vocational.db
报告输出: D:\vocational-reports\
端口: 8005（避免与 gaokao-bot 8003/8004 冲突）
```

---

## 阶段1（P0 — 基础设施 + 数据迁移）

### Task 1: 项目骨架搭建

**目标**: 新建项目目录、配置文件、pyproject.toml

**文件**:
- 新建: `C:\projects\vocational-bot\pyproject.toml`
- 新建: `C:\projects\vocational-bot\engine\__init__.py`
- 新建: `C:\projects\vocational-bot\engine\config.py`

**pyproject.toml** — 复用 gaokao-bot 配置：
```toml
[project]
name = "vocational-bot"
version = "0.1.0"
requires-python = ">=3.11"

[tool.pytest.ini_options]
testpaths = ["."]
python_files = ["test_*.py"]

[tool.ruff]
line-length = 100
target-version = "py311"

[tool.mypy]
python_version = "3.11"
ignore_missing_imports = true
```

**config.py**:
```python
import os
from pathlib import Path

PROJECT_DIR = Path(__file__).parent.parent
DB_PATH = os.environ.get("VOC_DB_PATH", "D:/vocational-bot-data/vocational.db")
REPORT_DIR = Path(os.environ.get("VOC_REPORT_DIR", "D:/vocational-reports"))
PORT = int(os.environ.get("VOC_PORT", "8005"))
```

**验证**: `python -c "from engine.config import DB_PATH; print(DB_PATH)"` → 输出 DB 路径。

---

### Task 2: 数据库模块

**目标**: 独立 DB 管理 + 全套 DDL

**文件**: 新建 `engine/database.py`（~200行）

包含：
1. 专科院校表 `schools`
2. 录取记录表 `admission_records`
3. 省份表 `provinces`
4. 批次线表 `batch_lines`
5. 一分一段表 `score_rank`
6. 专科增强表 `vocational_school_stats`（就业率/升本率/订单班）
7. 专本贯通表 `joint_associate_bachelor`（新建）
8. 校企实习表 `vocational_internship`（新建）
9. **专业工作条件表 `major_work_condition`**（新建 — 倒班指数/工作环境/薪资阶梯）
10. 逆袭路径表 `career_paths`
11. 校企合作表 `employment_partnerships`

**验证**: `pytest test_engine.py -k test_db` — DB 创建 + 查询。

---

### Task 3: 数据迁移脚本

**目标**: 从 gaokao.db 提取专科数据到 vocational.db

**文件**: 新建 `data_import/migrate_from_gaokao.py`

**迁移清单**:
```python
TABLES_TO_MIGRATE = {
    "provinces": "SELECT * FROM provinces",  # 全量
    "score_rank": "SELECT * FROM score_rank WHERE year >= 2024",  # 近两年
    "batch_lines": "SELECT * FROM batch_lines WHERE batch_name LIKE '%专科%' OR batch_name LIKE '%高职%'",
    "schools": """
        SELECT DISTINCT s.* FROM schools s 
        JOIN admission_records ar ON s.id = ar.school_id
        WHERE ar.batch LIKE '%专科%' OR ar.batch LIKE '%高职%'
    """,
    "admission_records": "SELECT * FROM admission_records WHERE batch LIKE '%专科%' OR batch LIKE '%高职%'",
    "vocational_school_stats": "SELECT * FROM vocational_school_stats",
    "career_paths": "SELECT * FROM career_paths WHERE min_score_tier = '专科段'",
    "employment_partnerships": """
        SELECT ep.* FROM employment_partnerships ep
        JOIN schools s ON ep.school_name = s.name
        WHERE s.id IN (SELECT school_id FROM admission_records WHERE batch LIKE '%专科%')
    """,
}
```

**验证**: `python data_import/migrate_from_gaokao.py` → 打印各表迁移行数。

---

### Task 4: 考生 Profile

**目标**: 简化的专科考生信息模型

**文件**: 新建 `engine/profile.py`（~80行）

**专科 Profile 特有字段**:
```python
@dataclass
class StudentProfile:
    name: str = ""
    province: str = ""          # 省份
    category: str = ""          # 物理类/历史类
    score: int = 0              # 高考分数
    rank_zk: int = 0            # 专科位次（核心）
    subjects: list = field(default_factory=list)  # 选科
    preferred_cities: list = field(default_factory=list)
    preferred_majors: list = field(default_factory=list)
    # 专科特有
    want_upskill: bool = False  # 是否考虑专升本
    want_enlist: bool = False   # 是否考虑参军
    preferred_industry: str = "" # 意向行业
    budget: str = ""            # 预算
```

**验证**: `python -c "from engine.profile import StudentProfile; p=StudentProfile(province='广东',category='物理类',score=380,rank_zk=280000); print(p.is_complete())"`。

---

## 阶段2（P1 — 核心引擎）

### Task 5: 专科匹配引擎

**目标**: 位次 → 专科院校列表，三级梯度（优选/稳妥/保障）

**文件**: 新建 `engine/matcher.py`（~180行）

**核心算法**:
1. 计算等效位次（多年加权折算）
2. 查询所有专科批次匹配学校
3. 三级梯度分配：
   - **优选**（等效位次 -5000 ~ 0）：12 所上限
   - **稳妥**（等效位次 0 ~ +20000）：30 所上限
   - **保障**（等效位次 +20000 ~ +80000）：15 所上限
4. 去重、同省优先排序

**与 gaokao-bot 的关键区别**:
- 不做"冲"（专科冲上去是反效果，压线保底才是刚需）
- 梯度区间比本科宽得多（专科录取位次波动大）
- 每条结果附带 DB 中的录取概率字段

**验证**: `pytest test_engine.py -k test_matcher` — 广东物理类 rank_zk=280000 → 返回≥30所学校。

---

### Task 6: 数据丰富器

**目标**: 为匹配到的学校挂载就业/升本/实习数据

**文件**: 新建 `engine/enricher.py`（~150行）

**每校挂载**:
```python
{
    "school": "深圳职业技术大学",
    "employment": {
        "soe_employment_rate": 0.42,     # 国企就业率
        "top_employers": "华为、比亚迪、大疆",  # 典型雇主
        "order_class": "华为订单班",       # 订单班信息
    },
    "upskill": {
        "zhuanshengben_rate": 0.35,      # 专升本率
        "target_schools": "深圳大学、广东工业大学",  # 对接本科
        "joint_programs": [...],          # 专本贯通项目
    },
    "internship": {
        "enterprises": [...],             # 实习企业
        "hire_rate": 0.65,                # 实习转就业率
    },
    "career_paths": [...],                # 逆袭路径
    "dormitory": {...},                   # 宿舍（复用 colleges.chat）
}
```

**数据来源优先级**: DB 已有数据 > LLM生成（标注"据公开信息估计"） > 空白（不编造）

**验证**: `pytest test_engine.py -k test_enricher` — 挂载后每校含 employment/upskill 字段。

---

## 阶段3（P2 — 报告 + 交付）

### Task 7: 专科报告模板

**目标**: 专科专用报告，信息架构完全不同于本科

**文件**: 新建 `templates/report.html`（~400行）

**卡片设计（单校卡片结构）** — v0.2 增加工作条件+参军落户:

```
┌──────────────────────────────────────────────────────────┐
│ 🏫 深圳职业技术大学          双高A档 · [稳妥]            │
│ 🏷 公办专科 · 深圳 · 学费 ¥6,000/年 · 双高计划A档        │
├──────────────────────────────────────────────────────────┤
│ 💼 就业保障                                               │
│   国企就业率 42% · 华为/比亚迪/大疆校招                   │
│   订单班: 华为ICT学院 · 比亚迪新能源                      │
│   ⚠️ 主要去向: 计算机/电子类专业 → 🟢 白班为主           │
├──────────────────────────────────────────────────────────┤
│ 🎓 专升本通道                                             │
│   专升本率 35% · 对接深大/广工                           │
│   专本贯通: 电子信息工程 3+2 · 名额80人                   │
├──────────────────────────────────────────────────────────┤
│ 🏭 实习与校企合作                                         │
│   🏢 华为(年招150人) · 比亚迪(年招200人)                 │
│   💰 实习转就业率: 65%                                    │
├──────────────────────────────────────────────────────────┤
│ 🚀 出路规划推荐                                           │
│   🎖️ 参军→免试专升本→落户北京（300+岗位/年）推荐         │
│      ⏱ 7年时间线: 大一入伍→退伍→免试升本→定向招聘→户口   │
│   ✅ 行业黄埔→国家电网/铁路局校招                          │
├──────────────────────────────────────────────────────────┤
│ 📊 录取参考                                               │
│   专科批 · 最低位次 185,000名 · 名额320人                 │
│   等效位次 280,000 · 录取概率 >90%                        │
└──────────────────────────────────────────────────────────┘
```

**报告页整体结构**（v0.2 更新）:
1. 头部：考生信息 + 专科位次 + 本科线对比
2. **出路全景图**（新增）：
   - 你的 3 条主要出路（专升本 / 行业就业 / 参军转编）
   - 每条出路的概率、时间线、投入产出比
3. 出路总览：专升本率最高3所 + 就业率最高3所（快速概览卡片）
4. 学校列表：三级梯度分组，每校卡片含**工作条件标签**（🟢/🟡/🟠/🔴）
5. 逆袭路径详解：
   - 3条路径完整步骤 + 时间轴可视化
   - **参军路径含落户政策详情**（北京300+岗位/年等）
6. **倒班逃逸分析**（新增）：识别推荐学校中倒班风险高的专业，自动给出专升本建议
7. 尾部：数据来源声明 + 免责

**验证**: `python engine/report_gen.py` + 浏览器打开生成的 HTML → 检查排版。

---

### Task 8: 报告生成器

**目标**: 组装数据 + 渲染模板 → HTML

**文件**: 新建 `engine/report_gen.py`（~180行）

```python
def generate_vocational_report(profile, schools, enrichments) -> str:
    """
    生成专科报告 HTML 字符串
    
    流程:
    1. 按三级梯度分组（优选/稳妥/保障）
    2. 每组内按「出路质量分」排序
       - 出路质量分 = 专升本率×0.3 + 国企就业率×0.3 + 有订单班×0.2 + 有专本贯通×0.2
    3. 渲染 Jinja2 模板
    4. 返回 HTML 字符串
    """
    pass

def save_report(html: str, profile) -> Path:
    """保存到 D:/vocational-reports/"""
    pass
```

**验证**: 跑完整流水线 → 保存 HTML → 浏览器打开确认排版不崩。

---

### Task 9: 交付流水线

**目标**: FastAPI 服务 + 表单 + 截图/PDF

**文件**:
- 新建: `server.py`（~100行，从 gaokao-bot 简化）
- 新建: `delivery.html`（~200行，专科专属表单）
- 复制: `tools/screenshot.py`（从 gaokao-bot 复制，改路径）

**表单字段（专科专属）**:
```
省份 | 科类 | 高考分数 | 专科位次 ← 核心
选科 | 意向城市 | 意向专业
是否考虑专升本？ 是/否/都可以
是否考虑参军？   是/否/没想过
意向行业（可选）
预算（可选）
```

**验证**: 启动 `python server.py` → 打开 `localhost:8005/form` → 填表 → 提交 → 30秒出报告。

---

## 阶段4（P3 — 数据 + 测试）

### Task 10: Top50 种子数据

**目标**: 为50所头部专科院校填充就业/升本指标

**文件**: 新建 `data_import/seed_top50.py`

**数据来源**: LLM + 联网搜索
- Prompt 模板: "查询 {学校名} 的以下信息：1. 毕业生国企就业率 2. 专升本率 3. 主要订单班企业 4. 专本贯通对接院校。所有数据标注'据学校就业质量报告/官网公开信息估计'"

**50 所院校清单**（双高计划 A/B/C 档 + 各省头部）:
```
深圳职业技术大学、北京电子科技职业学院、天津职业大学、
黄河水利职业技术学院、陕西工业职业技术学院、郑州电力高等专科学校、
四川工程职业技术学院、武汉船舶职业技术学院、长沙航空职业技术学院、
南京工业职业技术大学、无锡职业技术学院、金华职业技术学院、
浙江机电职业技术学院、广东轻工职业技术学院、广州番禺职业技术学院、
...（共50所）
```

**验证**: 导入后 `SELECT COUNT(*) FROM vocational_school_stats` → ≥ 50。

---

### Task 11: 测试套件

**目标**: 8+ pytest 测试，覆盖全流程

**文件**: 新建 `test_engine.py`（~150行）

**测试用例**:
1. `test_db_create` — DB 创建 + 表存在
2. `test_profile_parse` — 表单数据 → StudentProfile
3. `test_matcher_guangdong` — 广东物理类 rank_zk=280000 → ≥30所
4. `test_matcher_tiers` — 三级梯度不重叠
5. `test_enricher` — 每校有 employment/upskill 字段
6. `test_report_render` — 报告模板不崩
7. `test_sort_by_quality` — 出路质量分排序正确
8. `test_pipeline_e2e` — profile → match → enrich → report

**验证**: `pytest test_engine.py -v` → 8 passed。

---

## 执行顺序

```
Task 1 骨架 → Task 2 DB → Task 3 迁移 → Task 4 Profile
                                              ↓
                    Task 5 匹配 → Task 6 丰富 → Task 7 模板 → Task 8 生成 → Task 9 交付
                                                                                    ↓
                                                                        Task 10 种子数据 → Task 11 测试
```

**MVP 交付标准**: Task 1-9 完成 + 1 个真实考生跑通 = **可接单**。Task 10-11 迭代完善。

---

## 与 gaokao-bot 的关系

| 维度 | gaokao-bot（本科） | vocational-bot（专科） |
|---|---|---|
| 定位 | 选学校选专业 | **找出路** |
| DB | `D:\gaokao-bot-data\gaokao.db` | `D:\vocational-bot-data\vocational.db` |
| 端口 | 8003/8004 | 8005 |
| 报告目录 | `D:\gaokao-reports\` | `D:\vocational-reports\` |
| 报告核心 | 学科评估+录取概率 | 就业率+升本率+实习企业 |
| 数据增量 | 一分一段表/投档线 | 就业质量报告/专升本公示 |
| 共用 | 无代码共用 | 移植数据+复制交付流水线 |

---

## 文件清单

| 文件 | 操作 | 预计行数 | 来源 |
|---|---|---|---|
| `pyproject.toml` | 新建 | 20 | 复制 gaokao-bot |
| `engine/config.py` | 新建 | 20 | 新写 |
| `engine/database.py` | 新建 | 220 | 新写（含 major_work_condition DDL） |
| `engine/profile.py` | 新建 | 80 | 新写 |
| `engine/matcher.py` | 新建 | 180 | 新写 |
| `engine/enricher.py` | 新建 | 180 | 新写（含工作条件/倒班判断） |
| `engine/report_gen.py` | 新建 | 200 | 新写（含出路全景图渲染） |
| `templates/report.html` | 新建 | 500 | 新写（含工作条件标签+参军落户详情） |
| `server.py` | 新建 | 100 | 参考 gaokao-bot |
| `delivery.html` | 新建 | 200 | 新写 |
| `tools/screenshot.py` | 新建 | 30 | 复制 gaokao-bot |
| `data_import/migrate_from_gaokao.py` | 新建 | 100 | 新写 |
| `data_import/seed_top50.py` | 新建 | 100 | 新写 |
| `data_import/seed_work_condition.py` | 新建 | 80 | 新写（50条专业大类工作条件） |
| `test_engine.py` | 新建 | 180 | 新写（含工作条件/倒班测试） |

**总计: 15 个文件，~2,200 行代码。**
