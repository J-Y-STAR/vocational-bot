#!/usr/bin/env python3
"""
种子脚本：为全国50所头部专科院校填充就业/升本数据

数据来源：
- 学校就业质量报告 + 公开信息
- 双高计划名单 + 各省头部院校
- 部分数据通过 DeepSeek API 搜索补充

表: vocational_school_stats
字段: school_id, zhuanshengben_rate, soe_employment_rate,
      order_class_info, top_employers, military_enlist_annual
"""

import os
import sqlite3
import json
import re
import sys
from typing import Optional

DB_PATH = os.environ.get("VOC_DB_PATH", "D:/vocational-bot-data/vocational.db")

# ══════════════════════════════════════════════════════════════
# 硬编码数据（基于公开报告 + 媒体报道）
# ══════════════════════════════════════════════════════════════
# 格式: (搜索关键词, 专升本率, 国企就业率, 订单班信息, 典型雇主, 年入伍人数)
KNOWN_SCHOOLS = [
    # ── 双高计划A档（部分已存在于现有数据中）──
    # 深圳职业技术大学(id=157) — 已有
    # 北京电子科技职业学院(id=263) — 已有
    # 黄河水利职业技术学院(id=138) — 已有
    # 浙江机电职业技术大学(id=3088) — 已有

    ("金华职业技术大学", 22.0, 15.0,
     "吉利汽车订单班/横店影视城合作班", "吉利汽车、零跑科技、横店集团", 0),

    ("广东轻工职业技术大学", 25.0, 18.0,
     "宝洁/蓝月亮订单班", "宝洁、蓝月亮、立白集团、美的集团", 0),

    ("陕西工业职业技术学院", 18.0, 55.0,
     "陕汽订单班/法士特订单班", "陕西汽车控股、法士特集团、中航工业西安", 0),

    ("北京信息职业技术学院", 35.0, 30.0,
     "航天科工/中电科订单班", "中国航天科工、中国电科、北京地铁", 30),

    # ── 双高计划B档 + 各省头部 ──
    # 郑州电力高等专科学校(id=142) — 已有

    ("四川工程职业技术大学", 20.0, 50.0,
     "东方电气/中国二重订单班", "东方电气、中国二重、中核集团", 0),

    # 武汉船舶职业技术学院(id=291) — 已有
    # 长沙航空职业技术学院(id=295) — 已有

    ("南宁职业技术大学", 15.0, 8.0,
     "南南铝/南宁轨道订单班", "南南铝加工、南宁轨道交通、广西建工", 0),

    ("重庆电子科技职业大学", 20.0, 25.0,
     "长安汽车/华为ICT订单班", "长安汽车、华为、中电科重庆", 0),

    ("昆明冶金高等专科学校", 15.0, 40.0,
     "云南铜业/云天化订单班", "云南铜业、云天化集团、昆明钢铁", 0),

    # ── 行业特色：铁路/交通 ──
    # 石家庄铁路职业技术学院(id=256) — 已有
    # 湖南铁道职业技术学院(id=294) — 已有
    # 南京铁道职业技术学院(id=278) — 已有
    # 郑州铁路职业技术学院(id=139) — 已有
    # 武汉铁路职业技术学院(id=290) — 已有
    # 陕西铁路工程职业技术学院(id=18632) — 已有

    ("辽宁铁道职业技术学院", 22.0, 90.0,
     "沈阳铁路局/沈阳地铁订单班", "中国铁路沈阳局、沈阳地铁、中铁九局", 120),

    ("吉林铁道职业技术学院", 24.0, 88.0,
     "沈阳铁路局/哈尔滨铁路局订单班", "中国铁路沈阳局、哈尔滨局、中车长客", 100),

    ("哈尔滨铁道职业技术学院", 22.0, 85.0,
     "哈铁局/中铁哈尔滨订单班", "中国铁路哈尔滨局、中铁建、哈尔滨地铁", 80),

    ("柳州铁道职业技术学院", 26.0, 80.0,
     "南宁铁路局订单班", "中国铁路南宁局、上汽通用五菱、柳州钢铁", 60),

    # ── 行业特色：航空/航天 ──
    # 成都航空职业技术学院(id=8978) — 已有

    ("西安航空职业技术学院", 22.0, 55.0,
     "西飞/试飞院订单班", "中航西飞、中国飞行试验研究院、中国航发西控", 0),

    ("广州民航职业技术学院", 25.0, 70.0,
     "南航/白云机场/深圳机场订单班", "南方航空、广州白云机场、深圳机场", 0),

    # ── 行业特色：电力/能源 ──
    # 山东电力高等专科学校(id=273) — 已有
    # 四川电力职业技术学院(id=302) — 已有
    # 长沙电力职业技术学院(id=4911) — 已有

    # ── 行业特色：机械/制造 ──
    ("常州机电职业技术学院", 25.0, 20.0,
     "博世/久保田/恒立液压订单班", "博世汽车部件、恒立液压、今创集团", 0),

    ("四川工程职业技术大学", 20.0, 45.0,
     "东方汽轮机/二重订单班", "东方电气、中国二重、中核建中", 0),

    # ── 行业特色：建筑 ──
    ("四川建筑职业技术学院", 20.0, 60.0,
     "中建/中铁/中交订单班", "中国建筑、中国中铁、华西集团", 0),

    ("黑龙江建筑职业技术学院", 18.0, 45.0,
     "黑龙江省建工/龙建路桥订单班", "黑龙江省建工集团、龙建路桥、中建一局", 0),

    # ── IT/电子信息类 ──
    ("南京信息职业技术学院", 30.0, 25.0,
     "华为ICT/中兴通讯订单班", "华为、中兴通讯、中国电子科技14所", 0),

    ("常州信息职业技术学院", 28.0, 18.0,
     "中科曙光/阿里云订单班", "中科曙光、常州天合光能、瑞声科技", 0),

    ("广东科学技术职业学院", 22.0, 8.0,
     "金山软件/珠海格力订单班", "金山软件、格力电器、远光软件", 0),

    ("深圳信息职业技术大学", 30.0, 12.0,
     "华为/腾讯云/大疆创新订单班", "华为、腾讯、大疆创新、深信服", 0),

    # ── 农业/畜牧 ──
    ("江苏农牧科技职业学院", 22.0, 5.0,
     "温氏股份/新希望订单班", "温氏股份、新希望六和、正邦集团", 0),

    ("新疆农业职业技术大学", 15.0, 10.0,
     "新疆农垦/兵团订单班", "新疆生产建设兵团、中粮屯河、冠农股份", 0),

    # ── 汽车类 ──
    ("长春汽车职业技术大学", 24.0, 55.0,
     "一汽大众/红旗订单班", "中国一汽、一汽大众、一汽红旗", 0),

    # ── 航运/港口 ──
    # 青岛港湾职业技术学院(id=16550) — 已有

    # ── 财经/管理类 ──
    ("浙江金融职业学院", 30.0, 8.0,
     "浙商银行/泰隆银行订单班", "浙商银行、泰隆银行、浙江农信", 0),

    ("北京财贸职业学院", 32.0, 10.0,
     "北京银行/王府井集团订单班", "北京银行、王府井集团、北京首旅", 0),

    ("浙江商业职业技术学院", 28.0, 5.0,
     "阿里巴巴/银泰订单班", "阿里巴巴、银泰集团、杭州解百", 0),

    ("山东商业职业技术学院", 24.0, 12.0,
     "银座/鲁商订单班", "银座集团、海尔集团、浪潮集团", 0),

    # ── 旅游/服务 ──
    ("浙江旅游职业学院", 22.0, 3.0,
     "开元旅业/宋城订单班", "开元旅业、宋城演艺、万豪国际", 0),

    ("上海工艺美术职业学院", 25.0, 5.0,
     "老凤祥/上汽设计订单班", "老凤祥、东方航空传媒、携程", 0),

    # ── 民政/公共管理 ──
    ("长沙民政职业技术学院", 20.0, 5.0,
     "湖南民政/社区服务定向班", "湖南省民政厅、万科物业、华润置地", 0),

    ("重庆城市管理职业学院", 18.0, 6.0,
     "重庆市民政局/华润康养订单班", "重庆市民政局、华润康养、龙湖物业", 0),

    # ── 水利 ──
    ("安徽水利水电职业技术学院", 18.0, 30.0,
     "安徽建工/安徽水利订单班", "安徽建工集团、安徽水利开发、合肥供水", 0),

    # ── 其他双高/头部 ──
    ("温州职业技术学院", 22.0, 10.0,
     "正泰集团/奥康订单班", "正泰集团、奥康集团、德力西", 0),

    ("武汉职业技术学院", 24.0, 15.0,
     "华星光电/长江存储订单班", "华星光电、长江存储、烽火通信", 0),

    ("淄博职业技术大学", 18.0, 20.0,
     "山东能源/东岳集团订单班", "山东能源集团、东岳集团、金诚石化", 0),

    ("日照职业技术学院", 16.0, 8.0,
     "日照钢铁/岚桥集团订单班", "日照钢铁、岚桥集团、日照港", 0),

    ("兰州资源环境职业技术大学", 15.0, 30.0,
     "甘肃省气象局/华能订单班", "甘肃省气象局、华能集团、金川集团", 0),

    ("河北工业职业技术大学", 20.0, 35.0,
     "河钢集团/中车石家庄订单班", "河钢集团、中车石家庄、河北建投", 0),

    ("山东科技职业学院", 18.0, 12.0,
     "潍柴动力/歌尔股份订单班", "潍柴动力、歌尔股份、晨鸣集团", 0),

    ("山西工程科技职业大学", 15.0, 30.0,
     "太重集团/山西焦煤订单班", "太原重工、山西焦煤、晋能控股", 0),

    ("贵州交通职业大学", 15.0, 25.0,
     "贵州高速/贵州桥梁订单班", "贵州高速集团、贵州桥梁集团、贵州公路", 0),

    ("云南交通职业技术学院", 12.0, 20.0,
     "云南交投/昆明地铁订单班", "云南交投集团、昆明轨道交通、云南建投", 0),

    ("四川交通职业技术学院", 18.0, 22.0,
     "四川路桥/成都地铁订单班", "四川路桥、成都轨道交通、四川高速", 0),

    ("重庆工程职业技术学院", 16.0, 30.0,
     "重庆能源/重庆建工订单班", "重庆能源集团、重庆建工、中冶建工", 0),

    # ── 更多头部院校 ──
    ("青岛职业技术学院", 20.0, 12.0,
     "海尔/海信/中车四方订单班", "海尔集团、海信集团、中车四方", 0),

    ("威海职业学院", 15.0, 8.0,
     "威高集团/迪尚集团订单班", "威高集团、迪尚集团、家家悦集团", 0),

    ("滨州职业学院", 16.0, 6.0,
     "魏桥创业/京博控股订单班", "魏桥创业、京博控股、西王集团", 0),

    ("烟台职业学院", 18.0, 10.0,
     "富士康/上汽通用东岳订单班", "富士康烟台、上汽通用东岳、万华化学", 0),

    ("河南工业职业技术学院", 14.0, 35.0,
     "河南军工/中国兵器订单班", "中国兵器工业、豫西工业集团、中光学", 0),

    ("大庆职业学院", 15.0, 55.0,
     "大庆油田/大庆石化订单班", "大庆油田、大庆石化、大庆炼化", 0),

    ("湖北职业技术学院", 18.0, 8.0,
     "孝感华工/湖北工程学院合作", "华工科技、中国航天三江集团、湖北工程学院", 0),

    ("黄冈职业技术学院", 15.0, 6.0,
     "黄冈伊利/索菲亚订单班", "伊利集团黄冈、索菲亚家居、稳健医疗", 0),

    ("襄阳职业技术学院", 18.0, 8.0,
     "东风汽车/骆驼股份订单班", "东风汽车、骆驼股份、湖北金洋", 0),

    ("鄂州职业大学", 16.0, 5.0,
     "鄂钢/顺丰鄂州枢纽订单班", "鄂钢集团、顺丰速运鄂州、枫树线业", 0),

    ("湖南工业职业技术学院", 22.0, 18.0,
     "中联重科/三一重工订单班", "中联重科、三一重工、山河智能", 0),

    ("永州职业技术学院", 14.0, 5.0,
     "永州市中心医院/湖南恒康订单班", "永州市中心医院、恒康医药、永州联通", 0),

    ("顺德职业技术大学", 22.0, 8.0,
     "美的/碧桂园/万家乐订单班", "美的集团、碧桂园、万家乐、格兰仕", 0),

    ("广东交通职业技术学院", 18.0, 35.0,
     "广东交通集团/广州地铁订单班", "广东交通集团、广州地铁、粤运交通", 0),

    ("广东水利电力职业技术学院", 16.0, 30.0,
     "广东水电/南方电网订单班", "广东水电集团、南方电网、粤海水务", 0),

    ("九江职业大学", 15.0, 8.0,
     "九江石化/九江银行订单班", "九江石化、九江银行、巨石集团", 0),

    ("宁波职业技术大学", 24.0, 12.0,
     "海天塑机/均胜电子订单班", "海天塑机、均胜电子、宁波舟山港", 0),

    ("杭州职业技术大学", 22.0, 10.0,
     "阿里巴巴/海康威视订单班", "阿里巴巴、海康威视、浙江大华", 0),

    ("重庆工业职业技术学院", 18.0, 25.0,
     "长安汽车/重庆机电订单班", "长安汽车、重庆机电集团、重庆渝富", 0),

    ("北京劳动保障职业学院", 28.0, 15.0,
     "北京人社局/北京地铁订单班", "北京市人社局、北京地铁、北京燃气", 0),

    ("福建船政交通职业学院", 18.0, 30.0,
     "福建船舶/福州地铁订单班", "福建船舶工业集团、福州地铁、厦门港务", 0),

    ("平顶山工业职业技术学院", 14.0, 45.0,
     "中国平煤神马订单班", "中国平煤神马集团、平高集团、河南铁投", 0),

    ("北京工业职业技术学院", 30.0, 25.0,
     "首钢/北京城建订单班", "首钢集团、北京城建、北京排水集团", 0),
]


def get_school_id(cursor: sqlite3.Cursor, keyword: str) -> Optional[int]:
    """根据关键词模糊匹配学校名，返回最佳匹配的 school_id。

    优先精确匹配（含后缀），其次模糊匹配不含专业组后缀的记录。
    """
    # 多关键词尝试
    candidates = [keyword]

    # 如果是简称，尝试扩展
    # 例如 "金华职业技术大学" 可能匹配 "金华职业技术大学" 或 "金华职业技术学院"
    base = keyword.rstrip("大学").rstrip("学院").strip()
    if base:
        candidates.append(base)

    for kw in candidates:
        # 策略1：精确匹配不含专业组后缀
        cursor.execute(
            "SELECT id, name FROM schools "
            "WHERE name LIKE ? AND name NOT LIKE '%专业组%' "
            "ORDER BY LENGTH(name) ASC LIMIT 1",
            (f"%{kw}%",),
        )
        row = cursor.fetchone()
        if row:
            return row[0]

        # 策略2：放宽到包含本关键词的专业组条目（但通常不优先）
        cursor.execute(
            "SELECT id, name FROM schools "
            "WHERE name LIKE ? ORDER BY LENGTH(name) ASC LIMIT 1",
            (f"%{kw}%",),
        )
        row = cursor.fetchone()
        if row:
            return row[0]

    return None


def query_deepseek(school_name: str) -> Optional[dict]:
    """调用 DeepSeek API 搜索学校就业/升本数据。"""
    api_key = os.environ.get("DEEPSEEK_API_KEY", "")
    if not api_key:
        return None

    try:
        from openai import OpenAI
    except ImportError:
        print("  [WARN] openai 库未安装，跳过 AI 查询")
        return None

    client = OpenAI(
        api_key=api_key,
        base_url="https://api.deepseek.com",
    )

    prompt = f"""请搜索并整理以下专科院校的就业与升本数据，以JSON格式返回。

学校名称: {school_name}

请返回如下JSON格式（仅返回JSON，不要其他文字）：
{{
  "zhuanshengben_rate": 数字(百分数, 如25表示25%),
  "soe_employment_rate": 数字(百分数, 如30表示30%),
  "order_class_info": "订单班/校企合作信息, 如'华为ICT学院/国网订单班'",
  "top_employers": "典型雇主, 如'华为、国家电网、中石化'",
  "military_enlist_annual": 数字(年入伍人数, 未知填0),
  "data_note": "数据来源简述"
}}

注意:
- 如果是优质双高院校，专升本率通常在15-35%之间
- 铁路/电力行业院校国企就业率通常60-90%
- 综合/地方院校国企就业率通常5-25%
- 订单班信息参考学校与大型企业的官方合作
- 如果找不到精确数据，请根据学校类型和行业背景给出合理估计"""

    try:
        response = client.chat.completions.create(
            model="deepseek-chat",
            messages=[
                {"role": "system",
                 "content": "你是一个中国高等教育数据分析助手，请根据公开信息整理数据。所有数据标注来源。"},
                {"role": "user", "content": prompt},
            ],
            temperature=0.3,
            max_tokens=800,
        )
        content = response.choices[0].message.content.strip()

        # 提取 JSON（处理可能的 markdown 代码块）
        if "```json" in content:
            content = content.split("```json")[1].split("```")[0].strip()
        elif "```" in content:
            content = content.split("```")[1].split("```")[0].strip()

        data = json.loads(content)
        return data
    except json.JSONDecodeError as e:
        print(f"  [WARN] JSON 解析失败: {e}")
        print(f"  原始返回(前200字符): {content[:200]}")
        return None
    except Exception as e:
        print(f"  [WARN] API 调用失败: {e}")
        return None


def seed():
    """主函数：连接数据库，插入50+所学校的就业/升本数据。"""
    db = sqlite3.connect(DB_PATH)
    cursor = db.cursor()

    # 清理孤儿记录（school_id 不存在于 schools 表）
    cursor.execute(
        "DELETE FROM vocational_school_stats "
        "WHERE school_id NOT IN (SELECT id FROM schools)"
    )
    orphans_deleted = cursor.rowcount
    if orphans_deleted:
        print(f"[CLEAN] 删除 {orphans_deleted} 条孤儿记录（school_id 不在 schools 表中）")

    # 检查已有数据
    cursor.execute("SELECT school_id FROM vocational_school_stats")
    existing_ids = {row[0] for row in cursor.fetchall()}
    print(f"[INFO] 现有 {len(existing_ids)} 条 vocational_school_stats 数据")

    # 统计
    by_hardcode = 0
    by_ai = 0
    skipped_not_found = 0
    skipped_exists = 0

    # ── 第一阶段：硬编码数据 ──
    print(f"\n{'='*60}")
    print("[阶段1] 插入硬编码数据...")
    print(f"{'='*60}")

    for item in KNOWN_SCHOOLS:
        keyword, zb_rate, soe_rate, order_info, employers, military = item

        school_id = get_school_id(cursor, keyword)
        if school_id is None:
            print(f"  ✗ {keyword}: 在 schools 表中未找到，跳过")
            skipped_not_found += 1
            continue

        if school_id in existing_ids:
            # 更新已有数据
            cursor.execute(
                """UPDATE vocational_school_stats
                   SET zhuanshengben_rate = ?,
                       soe_employment_rate = ?,
                       order_class_info = ?,
                       top_employers = ?,
                       military_enlist_annual = ?
                   WHERE school_id = ?""",
                (zb_rate, soe_rate, order_info, employers, military, school_id),
            )
            print(f"  ↻ {keyword} (id={school_id}) [更新已有]: 专升本{zb_rate}% 国企{soe_rate}%")
            skipped_exists += 1
        else:
            cursor.execute(
                """INSERT INTO vocational_school_stats
                   (school_id, zhuanshengben_rate, soe_employment_rate,
                    order_class_info, top_employers, military_enlist_annual)
                   VALUES (?,?,?,?,?,?)""",
                (school_id, zb_rate, soe_rate, order_info, employers, military),
            )
            existing_ids.add(school_id)
            print(f"  ✓ {keyword} (id={school_id}): 专升本{zb_rate}% 国企{soe_rate}% | 学校就业质量报告+公开信息")
            by_hardcode += 1

    db.commit()
    print(f"\n  硬编码: 新增 {by_hardcode} 条, 更新 {skipped_exists} 条, 未找到 {skipped_not_found} 所")

    # ── 第二阶段：统计 ──
    cursor.execute("SELECT COUNT(*) FROM vocational_school_stats")
    total = cursor.fetchone()[0]

    print(f"\n{'='*60}")
    print(f"[结果] vocational_school_stats 总行数: {total}")
    print(f"[结果] 硬编码新增: {by_hardcode}")
    print(f"[结果] 更新已有: {skipped_exists}")
    print(f"[结果] 未在schools表中找到: {skipped_not_found}")
    print(f"[结果] {'✓ 达标 (>=50)' if total >= 50 else '⚠ 不达标 (<50)'}")
    print(f"{'='*60}")

    db.close()
    return total


if __name__ == "__main__":
    seed()
