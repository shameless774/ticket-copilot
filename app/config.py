"""集中配置模块：统一管理路径与环境变量。"""

import os
from pathlib import Path

from dotenv import load_dotenv

# 项目根目录：ticket_copilot/
PROJECT_DIR = Path(__file__).resolve().parent.parent

# 优先读取项目内的 .env；如果不存在，则兼容读取上级练习目录的 .env
_local_env = PROJECT_DIR / ".env"
_parent_env = PROJECT_DIR.parent / ".env"
if _local_env.exists():
    load_dotenv(_local_env)
elif _parent_env.exists():
    load_dotenv(_parent_env)

KB_DIR = PROJECT_DIR / "kb_docs"
DEFAULT_DB_PATH = PROJECT_DIR / "data" / "copilot.db"


def get_db_path() -> Path:
    """动态读取数据库路径，方便测试与 Docker 挂载通过环境变量覆盖。"""
    custom = os.getenv("DB_PATH")
    return Path(custom) if custom else DEFAULT_DB_PATH


def get_api_key() -> str:
    return (os.getenv("OPENAI_API_KEY") or "").strip()


def get_base_url() -> str | None:
    url = (os.getenv("OPENAI_BASE_URL") or "").strip()
    return url or None


def get_model_name() -> str:
    return (os.getenv("OPENAI_MODEL") or "").strip() or "gpt-4o-mini"
