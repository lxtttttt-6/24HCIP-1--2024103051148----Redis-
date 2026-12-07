"""从 MySQL 重建 Redis 可重建部分，并输出差异。

用法：
  python scripts/rebuild_redis.py             # 直接重建
  python scripts/rebuild_redis.py --flush     # 先清空 chat:* 再重建（模拟 Redis 被清空）
  python scripts/rebuild_redis.py --json      # 只输出 JSON 结果
"""
import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from src.config import settings  # noqa: E402
from src.extensions import get_redis, mysql_cursor  # noqa: E402
from src.services import keys  # noqa: E402
from src.services.chat_service import row_to_message  # noqa: E402


def fetch_mysql_state() -> dict:
    with mysql_cursor() as cur:
        cur.execute("SELECT nickname FROM accounts ORDER BY nickname")
        nicknames = [row["nickname"] for row in cur.fetchall()]
        cur.execute(
            "SELECT id, idem_key, nickname, content, sent_at, seq FROM messages "
            "ORDER BY id DESC LIMIT %s",
            (settings.HOT_LIMIT,),
        )
        rows = list(reversed(cur.fetchall()))
        cur.execute("SELECT COUNT(*) AS count, COALESCE(MAX(seq), 0) AS max_seq FROM messages")
        stats = cur.fetchone()
    return {
        "nicknames": nicknames,
        "rows": rows,
        "messages": [row_to_message(row) for row in rows],
        "count": int(stats["count"]),
        "max_seq": int(stats["max_seq"]),
    }


def flush_chat_keys() -> int:
    r = get_redis()
    deleted = 0
    for key in r.scan_iter("chat:*", count=500):
        r.delete(key)
        deleted += 1
    return deleted


def rebuild(state: dict) -> None:
    r = get_redis()
    temp_nick = f"{keys.NICKNAMES}:rebuild"
    temp_hot = f"{keys.HOT}:rebuild"
    pipe = r.pipeline(transaction=True)
    pipe.delete(temp_nick, temp_hot)
    if state["nicknames"]:
        pipe.sadd(temp_nick, *state["nicknames"])
    if state["messages"]:
        pipe.rpush(temp_hot, "__EMPTY__")
        for message in state["messages"]:
            pipe.rpush(temp_hot, json.dumps(message, ensure_ascii=False))
        pipe.ltrim(temp_hot, -settings.HOT_LIMIT, -1)
        pipe.lrem(temp_hot, 1, "__EMPTY__")
        pipe.rename(temp_hot, keys.HOT)
    else:
        pipe.delete(keys.HOT)
    if state["nicknames"]:
        pipe.rename(temp_nick, keys.NICKNAMES)
    else:
        pipe.delete(keys.NICKNAMES)
    pipe.set(keys.SEQ, state["max_seq"])
    pipe.set(keys.SENT, state["count"])
    pipe.execute()


def compare(state: dict) -> dict:
    r = get_redis()
    redis_nicks = set(r.smembers(keys.NICKNAMES))
    mysql_nicks = set(state["nicknames"])
    redis_hot = [json.loads(item) for item in r.lrange(keys.HOT, 0, -1)]
    redis_ids = [item.get("idem_key") for item in redis_hot]
    mysql_ids = [item["idem_key"] for item in state["messages"]]
    sent = int(r.get(keys.SENT) or 0)
    return {
        "mysql_accounts": len(mysql_nicks),
        "redis_accounts": len(redis_nicks),
        "nickname_diff": sorted(mysql_nicks ^ redis_nicks),
        "mysql_hot": len(mysql_ids),
        "redis_hot": len(redis_ids),
        "hot_diff": [key for key in mysql_ids if key not in redis_ids]
        + [key for key in redis_ids if key not in mysql_ids],
        "mysql_messages": state["count"],
        "redis_sent_counter": sent,
        "count_diff": state["count"] - sent,
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--flush", action="store_true", help="先删除所有 chat:* key，模拟 Redis 被清空")
    parser.add_argument("--json", action="store_true", help="只输出 JSON")
    args = parser.parse_args()

    if args.flush:
        deleted = flush_chat_keys()
        if not args.json:
            print(f"已删除 {deleted} 个 chat:* key")

    state = fetch_mysql_state()
    rebuild(state)
    result = compare(state)
    ok = not result["nickname_diff"] and not result["hot_diff"] and result["count_diff"] == 0
    result["ok"] = ok
    if args.json:
        print(json.dumps(result, ensure_ascii=False))
    else:
        print("重建完成：")
        print(f"  昵称：MySQL {result['mysql_accounts']} / Redis {result['redis_accounts']}")
        print(f"  热窗口：MySQL {result['mysql_hot']} / Redis {result['redis_hot']}")
        print(f"  消息计数差异：{result['count_diff']}")
        print(f"  昵称差异：{result['nickname_diff']}")
        print(f"  热消息差异：{result['hot_diff']}")
        print(f"  结论：{'差异为 0' if ok else '存在差异'}")
        print(json.dumps(result, ensure_ascii=False))
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
