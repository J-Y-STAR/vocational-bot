"""vocational-bot 交付流水线 — FastAPI 服务

PRD 第3章 & 第11章:
  - GET  /          → 返回填表页面 (delivery.html)
  - GET  /form      → 同上
  - POST /api/generate → 接收表单 → 调流水线 → 返回报告 URL
  - GET  /health    → 健康检查
"""

from __future__ import annotations

import logging
import sys
from pathlib import Path

# 确保项目根目录在 sys.path 中
PROJECT_DIR = Path(__file__).resolve().parent
if str(PROJECT_DIR) not in sys.path:
    sys.path.insert(0, str(PROJECT_DIR))

from fastapi import FastAPI, Form, Request
from fastapi.responses import HTMLResponse, JSONResponse, FileResponse
from fastapi.staticfiles import StaticFiles

from engine.config import PORT, REPORT_DIR
from engine.profile import StudentProfile
from engine.matcher import match_vocational_schools
from engine.enricher import enrich_vocational_schools
from engine.report_gen import generate_vocational_report, save_report

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(name)s] %(levelname)s: %(message)s")
logger = logging.getLogger("server")

app = FastAPI(title="vocational-bot 交付流水线", version="0.2")

# 静态文件挂载：报告目录
REPORT_DIR.mkdir(parents=True, exist_ok=True)
app.mount("/reports", StaticFiles(directory=str(REPORT_DIR)), name="reports")

# ── 填表页面 ────────────────────────────────────────────────

DELIVERY_HTML = PROJECT_DIR / "delivery.html"


@app.get("/", response_class=HTMLResponse)
@app.get("/form", response_class=HTMLResponse)
async def form_page():
    """返回专科专属填表页面"""
    if DELIVERY_HTML.exists():
        return DELIVERY_HTML.read_text(encoding="utf-8")
    return HTMLResponse("<h1>delivery.html 未找到</h1>", status_code=404)


# ── 健康检查 ────────────────────────────────────────────────

@app.get("/health")
async def health():
    return {"status": "ok"}


# ── 报告生成 API ────────────────────────────────────────────

@app.post("/api/generate")
async def api_generate(
    request: Request,
    province: str = Form(...),
    category: str = Form(...),
    score: str = Form("0"),
    rank_zk: str = Form("0"),
    subjects: str = Form(""),
    preferred_cities: str = Form(""),
    preferred_majors: str = Form(""),
    want_upskill: str = Form("都可以"),
    want_enlist: str = Form("否"),
    preferred_industry: str = Form(""),
    budget: str = Form(""),
):
    """接收表单数据，运行完整流水线，返回报告 URL。

    流水线: 表单 → StudentProfile → match_vocational_schools → enrich_vocational_schools → generate_vocational_report
    """
    try:
        # 解析多值字段（逗号/空格分隔）
        subjects_list = [s.strip() for s in subjects.replace("，", ",").replace(" ", ",").split(",") if s.strip()]
        cities_list = [c.strip() for c in preferred_cities.replace("，", ",").replace(" ", ",").split(",") if c.strip()]
        majors_list = [m.strip() for m in preferred_majors.replace("，", ",").replace(" ", ",").split(",") if m.strip()]

        # 构建 StudentProfile
        profile = StudentProfile(
            province=province.strip(),
            category=category.strip(),
            score=int(score) if score and score != "0" else 0,
            rank_zk=int(rank_zk) if rank_zk and rank_zk != "0" else 0,
            subjects=subjects_list,
            preferred_cities=cities_list,
            preferred_majors=majors_list,
            want_upskill=want_upskill.strip(),
            want_enlist=want_enlist.strip(),
            preferred_industry=preferred_industry.strip(),
            budget=budget.strip(),
        )

        logger.info("收到请求: %s", profile.summary())

        if not profile.is_complete():
            return JSONResponse(
                {"error": "信息不完整", "detail": "请至少填写：省份、科类、(分数 或 专科位次)"},
                status_code=400,
            )

        # 流水线 Step 1: 匹配
        logger.info("Step 1/3: 运行位次匹配引擎...")
        matches = match_vocational_schools(profile)
        if not matches:
            return JSONResponse(
                {"error": "无匹配结果", "detail": "未找到符合条件的专科院校，请检查输入参数"},
                status_code=404,
            )

        # 流水线 Step 2: 丰富
        logger.info("Step 2/3: 挂载五维出路数据 (共 %d 所)...", len(matches))
        try:
            enriched = enrich_vocational_schools(matches, profile)
        except Exception as e:
            logger.warning("丰富数据失败，使用原始匹配结果: %s", e)
            enriched = matches

        # 流水线 Step 3: 生成报告
        logger.info("Step 3/3: 生成 HTML 报告...")
        report_html = generate_vocational_report(profile, matches, enriched)
        report_path = save_report(report_html, profile)
        report_url = f"/reports/{report_path.name}"

        logger.info("报告已生成: %s", report_url)

        return JSONResponse({
            "success": True,
            "report_url": report_url,
            "report_path": str(report_path),
            "school_count": len(enriched),
            "profile_summary": profile.summary(),
        })

    except ValueError as e:
        logger.error("参数解析错误: %s", e)
        return JSONResponse({"error": "参数格式错误", "detail": str(e)}, status_code=400)
    except Exception as e:
        logger.exception("流水线异常")
        return JSONResponse({"error": "服务器内部错误", "detail": str(e)}, status_code=500)


# ── 入口 ────────────────────────────────────────────────────

if __name__ == "__main__":
    import uvicorn
    logger.info("启动 vocational-bot 交付流水线 (port %d)", PORT)
    uvicorn.run(app, host="0.0.0.0", port=PORT, log_level="info")
