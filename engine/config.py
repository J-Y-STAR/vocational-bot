"""vocational-bot 配置"""
import os
from pathlib import Path

PROJECT_DIR = Path(__file__).parent.parent
DB_PATH = os.environ.get("VOC_DB_PATH", "D:/vocational-bot-data/vocational.db")
REPORT_DIR = Path(os.environ.get("VOC_REPORT_DIR", "D:/vocational-reports"))
PORT = int(os.environ.get("VOC_PORT", "8005"))
BACKUP_DIR = Path("D:/vocational-bot-data/backups")

# DeepSeek API
DEEPSEEK_API_KEY = os.environ.get("DEEPSEEK_API_KEY", "")
DEEPSEEK_BASE_URL = os.environ.get("DEEPSEEK_BASE_URL", "https://api.deepseek.com")

# 确保目录存在
REPORT_DIR.mkdir(parents=True, exist_ok=True)
BACKUP_DIR.mkdir(parents=True, exist_ok=True)
