"""对账：比较 Redis 可重建状态与 MySQL 权威数据。"""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from src.config import settings  # noqa: E402
from src.extensions import get_redis, mysql_cursor  # noqa: E402
from src.services import keys  # noqa: E402


def main() -> int:
    r = get_redis()
    with mysql_cursor() as cur:
        cur.execute("SELECT nickname FROM accounts ORDER BY nickname")
        mysql_nicks = {row["nickname"] for row in cur.fetchall()}
        cur.execute(
            "SELECT idem_key FROM messages ORDER BY id DESC LIMIT %s",
            (settings.HOT_LIMIT,),
        )
        mysql_hot = [row["idem_key"] for row in reversed(cur.fetchall())]
        cur.execute("SELECT COUNT(*) AS count FROM messages")
        mysql_count = int(cur.fetchone()["count"])

    redis_nicks = set(r.smembers(keys.NICKNAMES))
    redis_hot = [json.loads(item).get("idem_key") for item in r.lrange(keys.HOT, 0, -1)]
    pending = int(r.llen(keys.PENDING))
    processing = int(r.llen(keys.PROCESSING))
    sent = int(r.get(keys.SENT) or 0)

    result = {
        "mysql_accounts": len(mysql_nicks),
        "redis_accounts": len(redis_nicks),
        "nickname_diff": sorted(mysql_nicks ^ redis_nicks),
        "mysql_hot": len(mysql_hot),
        "redis_hot": len(redis_hot),
        "hot_diff": [key for key in mysql_hot if key not in redis_hot]
        + [key for key in redis_hot if key not in mysql_hot],
        "mysql_messages": mysql_count,
        "archive_pending": pending,
        "archive_processing": processing,
        "redis_sent_counter": sent,
        "count_diff": sent - (mysql_count + pending + processing),
    }
    result["ok"] = (
        not result["nickname_diff"]
        and not result["hot_diff"]
        and result["count_diff"] == 0
    )
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
