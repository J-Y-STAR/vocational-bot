"""Edge headless 长截图工具

用法:
    python tools/screenshot.py                     # 截最新的报告
    python tools/screenshot.py <html_path>          # 截指定HTML
    python tools/screenshot.py --width 1200 --output report.png  # 自定义参数

依赖: 需要系统已安装 Microsoft Edge 浏览器
"""

from __future__ import annotations

import argparse
import logging
import os
import subprocess
import sys
import time
from pathlib import Path

# 将项目根目录加入 sys.path
PROJECT_DIR = Path(__file__).resolve().parent.parent
if str(PROJECT_DIR) not in sys.path:
    sys.path.insert(0, str(PROJECT_DIR))

from engine.config import REPORT_DIR

logger = logging.getLogger(__name__)

# ── Edge 可执行文件路径（Windows 常见位置） ──
EDGE_PATHS = [
    r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
    "msedge",  # PATH 中查找
    "msedge.exe",
]


def find_edge() -> str | None:
    """查找 Edge 可执行文件"""
    for p in EDGE_PATHS:
        if os.path.exists(p):
            return p
        # 尝试在 PATH 中查找
        try:
            result = subprocess.run(
                ["where", p] if not p.endswith(".exe") else ["where", p],
                capture_output=True, text=True, timeout=5,
            )
            if result.returncode == 0 and result.stdout.strip():
                return result.stdout.strip().splitlines()[0]
        except Exception:
            pass
    return None


def find_latest_report(report_dir: Path | None = None) -> Path | None:
    """在报告目录中找到最新的 HTML 报告文件。

    Args:
        report_dir: 报告目录，默认 config.REPORT_DIR
    Returns:
        最新报告的路径，无报告则返回 None
    """
    if report_dir is None:
        report_dir = REPORT_DIR
    report_dir = Path(report_dir)

    if not report_dir.exists():
        logger.warning("报告目录不存在: %s", report_dir)
        return None

    html_files = sorted(
        report_dir.glob("report_*.html"),
        key=lambda f: f.stat().st_mtime,
        reverse=True,
    )
    return html_files[0] if html_files else None


def screenshot(
    html_path: Path | str,
    output_path: Path | str | None = None,
    width: int = 1200,
    edge_path: str | None = None,
) -> Path:
    """使用 Edge 无头模式截取指定 HTML 的长截图。

    Args:
        html_path: HTML 文件路径
        output_path: 输出 PNG 路径，默认与 HTML 同名 .png
        width: 视口宽度（像素），默认 1200
        edge_path: Edge 可执行文件路径，不传则自动查找

    Returns:
        生成的 PNG 文件路径

    Raises:
        FileNotFoundError: 未找到 Edge 或其不支持 headless 模式
        subprocess.CalledProcessError: Edge 截图失败
    """
    html_path = Path(html_path).resolve()
    if not html_path.exists():
        raise FileNotFoundError(f"HTML 文件不存在: {html_path}")

    # 确保使用 file:// 协议
    file_url = html_path.as_uri()

    # 输出路径
    if output_path is None:
        output_path = html_path.with_suffix(".png")
    output_path = Path(output_path).resolve()
    output_path.parent.mkdir(parents=True, exist_ok=True)

    # 查找 Edge
    if edge_path is None:
        edge_path = find_edge()
    if edge_path is None:
        raise FileNotFoundError(
            "未找到 Microsoft Edge。请安装 Edge 或通过 --edge-path 指定路径。\n"
            "查找路径: " + ", ".join(EDGE_PATHS)
        )

    logger.info("Edge 路径: %s", edge_path)
    logger.info("输入: %s", file_url)
    logger.info("输出: %s", output_path)
    logger.info("宽度: %dpx (高度自适应)", width)

    # 构建 Edge 命令行
    # --headless=new 使用新版 headless 模式
    # --window-size 设置视口尺寸，高度给一个足够大的值让Edge渲染完整页面
    # --screenshot 触发截图
    cmd = [
        edge_path,
        "--headless=new",
        f"--window-size={width},10000",
        f"--screenshot={output_path}",
        "--hide-scrollbars",
        "--disable-gpu",           # Windows 上推荐
        "--no-sandbox",            # 权限不够时可能需要
        file_url,
    ]

    logger.debug("执行命令: %s", " ".join(cmd))

    try:
        result = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=60,
        )

        if result.returncode != 0:
            stderr = result.stderr.strip()
            logger.error("Edge 截图失败 (code=%d): %s", result.returncode, stderr)

            # 检查是否是旧版 --headless 语法问题
            if "headless" in stderr.lower() or "unrecognized" in stderr.lower():
                logger.info("尝试回退到旧版 --headless 语法...")
                cmd[1] = "--headless"  # 回退
                result = subprocess.run(
                    cmd,
                    capture_output=True,
                    text=True,
                    timeout=60,
                )

            if result.returncode != 0:
                raise subprocess.CalledProcessError(
                    result.returncode, cmd, output=result.stdout, stderr=result.stderr
                )

        # 等待文件系统同步
        time.sleep(0.5)

        if output_path.exists():
            file_size = output_path.stat().st_size
            logger.info("截图完成: %s (%.1f KB)", output_path.name, file_size / 1024)
            return output_path
        else:
            raise RuntimeError(
                f"Edge 未生成截图文件。stdout: {result.stdout[:200]}, stderr: {result.stderr[:200]}"
            )

    except subprocess.TimeoutExpired:
        raise RuntimeError("Edge 截图超时（60秒）")


def main():
    parser = argparse.ArgumentParser(
        description="Edge headless 长截图 — 将 HTML 报告渲染为 PNG",
    )
    parser.add_argument(
        "html_path", nargs="?",
        help="HTML 文件路径（不传则截最新报告）",
    )
    parser.add_argument(
        "--output", "-o",
        help="输出 PNG 路径（默认与 HTML 同名）",
    )
    parser.add_argument(
        "--width", "-w", type=int, default=1200,
        help="截图宽度（像素），默认 1200",
    )
    parser.add_argument(
        "--edge-path",
        help="Edge 可执行文件路径（不传则自动查找）",
    )
    parser.add_argument(
        "--list", action="store_true",
        help="列出报告目录中的 HTML 文件",
    )

    args = parser.parse_args()

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(name)s] %(levelname)s: %(message)s",
    )

    # --list 模式
    if args.list:
        report_dir = REPORT_DIR
        if report_dir.exists():
            files = sorted(report_dir.glob("report_*.html"), key=lambda f: f.stat().st_mtime, reverse=True)
            if files:
                print(f"报告目录: {report_dir}")
                for f in files:
                    size_kb = f.stat().st_size / 1024
                    mtime = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(f.stat().st_mtime))
                    print(f"  {mtime}  {size_kb:7.1f} KB  {f.name}")
            else:
                print("报告目录为空")
        else:
            print(f"报告目录不存在: {report_dir}")
        return

    # 确定 HTML 路径
    if args.html_path:
        html_path = Path(args.html_path)
    else:
        html_path = find_latest_report()
        if html_path is None:
            print("错误: 未找到报告文件。请指定 HTML 路径或先生成报告。", file=sys.stderr)
            sys.exit(1)
        logger.info("使用最新报告: %s", html_path.name)

    try:
        output = screenshot(
            html_path=html_path,
            output_path=args.output,
            width=args.width,
            edge_path=args.edge_path,
        )
        print(f"✅ 截图已保存: {output}")
        sys.exit(0)
    except Exception as e:
        print(f"❌ 截图失败: {e}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
