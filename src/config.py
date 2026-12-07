import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent


def _load_dotenv() -> None:
    """读取项目根目录 .env，已存在的环境变量优先。"""
    path = BASE_DIR / ".env"
    if not path.exists():
        return
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


_load_dotenv()


def _int(name: str, default: int) -> int:
    try:
        return int(os.getenv(name, default))
    except (TypeError, ValueError):
        return default


class Settings:
    MYSQL_HOST = os.getenv("MYSQL_HOST", "127.0.0.1")
    MYSQL_PORT = _int("MYSQL_PORT", 3306)
    MYSQL_USER = os.getenv("MYSQL_USER", "root")
    MYSQL_PASSWORD = os.getenv("MYSQL_PASSWORD", "")
    MYSQL_DB = os.getenv("MYSQL_DB", "chatroom")
    MYSQL_CHARSET = "utf8mb4"

    REDIS_HOST = os.getenv("REDIS_HOST", "127.0.0.1")
    REDIS_PORT = _int("REDIS_PORT", 6379)
    REDIS_DB = _int("REDIS_DB", 0)
    REDIS_PASSWORD = os.getenv("REDIS_PASSWORD", "") or None

    SESSION_TTL = _int("SESSION_TTL_SECONDS", 1800)
    ONLINE_TIMEOUT = _int("ONLINE_TIMEOUT_SECONDS", 600)
    HOT_LIMIT = _int("HOT_LIMIT", 200)
    PAGE_SIZE = _int("PAGE_SIZE", 20)
    DUP_WINDOW = _int("DUP_WINDOW_SECONDS", 120)
    MAX_CONTENT = _int("MAX_CONTENT", 500)
    MAX_NICKNAME = _int("MAX_NICKNAME", 32)

    COOKIE_NAME = os.getenv("COOKIE_NAME", "chat_token")
    COOKIE_SECURE = os.getenv("COOKIE_SECURE", "0") == "1"
    START_ARCHIVE_WORKER = os.getenv("START_ARCHIVE_WORKER", "1") == "1"
    ARCHIVE_BATCH = _int("ARCHIVE_BATCH", 50)
    ARCHIVE_BLOCK_SECONDS = _int("ARCHIVE_BLOCK_SECONDS", 1)


settings = Settings()
