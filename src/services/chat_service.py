import hashlib
import json
import uuid
from datetime import datetime

import pymysql
import redis

from ..config import settings
from ..extensions import get_redis, mysql_cursor
from . import keys
from .errors import ServiceError

_LUA_SEND = """
local n = redis.call('RPUSH', KEYS[1], ARGV[1])
redis.call('LTRIM', KEYS[1], -tonumber(ARGV[2]), -1)
redis.call('LPUSH', KEYS[2], ARGV[1])
redis.call('INCR', KEYS[3])
return n
"""


def _iso(dt: datetime) -> str:
    return dt.strftime("%Y-%m-%d %H:%M:%S.%f")[:-3]


def _ts(dt: datetime) -> int:
    return int(dt.timestamp() * 1000)


def row_to_message(row: dict) -> dict:
    return {
        "key": row["idem_key"],
        "db_id": row["id"],
        "idem_key": row["idem_key"],
        "seq": row["seq"],
        "nickname": row["nickname"],
        "content": row["content"],
        "sent_at": _iso(row["sent_at"]),
        "ts": _ts(row["sent_at"]),
    }


def _recent_rows(limit: int) -> list[dict]:
    with mysql_cursor() as cur:
        cur.execute(
            "SELECT id, idem_key, nickname, content, sent_at, seq "
            "FROM messages ORDER BY id DESC LIMIT %s",
            (limit,),
        )
        rows = cur.fetchall()
    rows.reverse()
    return rows


def _replace_hot_window(rows: list[dict]) -> None:
    """用 MySQL 最近消息原子替换热窗口，避免并发读到半成品。"""
    r = get_redis()
    temp_key = f"{keys.HOT}:rebuild:{uuid.uuid4().hex}"
    try:
        pipe = r.pipeline(transaction=True)
        pipe.rpush(temp_key, "__EMPTY__")
        for row in rows:
            pipe.rpush(temp_key, json.dumps(row_to_message(row), ensure_ascii=False))
        pipe.ltrim(temp_key, -settings.HOT_LIMIT, -1)
        pipe.lrem(temp_key, 1, "__EMPTY__")
        pipe.rename(temp_key, keys.HOT)
        pipe.execute()
    except redis.RedisError:
        try:
            r.delete(temp_key)
        except redis.RedisError:
            pass


def send_message(nickname: str, raw_content: str) -> dict:
    content = (raw_content or "").strip()
    if not 1 <= len(content) <= settings.MAX_CONTENT:
        raise ServiceError("invalid_content", f"消息长度必须为 1-{settings.MAX_CONTENT} 个字符")

    r = get_redis()
    digest = hashlib.sha1(content.encode("utf-8")).hexdigest()[:20]
    dup_key = keys.dup_key(nickname, digest)
    try:
        # SET NX EX 同时完成“判定 + 写入”，避免先读后写的竞态
        allowed = r.set(dup_key, "1", nx=True, ex=settings.DUP_WINDOW)
    except redis.RedisError as exc:
        raise ServiceError("redis_unavailable", "实时服务暂不可用，消息未发送", 503) from exc
    if not allowed:
        ttl = r.ttl(dup_key)
        retry_after = max(1, int(ttl))
        raise ServiceError(
            "duplicate_content",
            f"{settings.DUP_WINDOW} 秒内不能重复发送相同内容，请 {retry_after} 秒后再试",
            429,
            {"retry_after": retry_after},
        )

    idem_key = str(uuid.uuid4())
    now = datetime.now()
    try:
        seq = int(r.incr(keys.SEQ))
        payload = {
            "key": idem_key,
            "db_id": None,
            "idem_key": idem_key,
            "seq": seq,
            "nickname": nickname,
            "content": content,
            "sent_at": _iso(now),
            "ts": _ts(now),
        }
        raw = json.dumps(payload, ensure_ascii=False)
        r.eval(_LUA_SEND, 3, keys.HOT, keys.PENDING, keys.SENT, raw, settings.HOT_LIMIT)
    except redis.RedisError as exc:
        try:
            r.delete(dup_key)
        except redis.RedisError:
            pass
        raise ServiceError("redis_unavailable", "实时服务暂不可用，消息未发送", 503) from exc
    return payload


def recent_messages(limit: int = 20) -> list[dict]:
    r = get_redis()
    try:
        raw = r.lrange(keys.HOT, -limit, -1)
        if raw:
            return [json.loads(item) for item in raw]
    except redis.RedisError as exc:
        raise ServiceError("redis_unavailable", "实时消息暂不可用", 503) from exc

    # 旁路缓存回源：只回填最近 HOT_LIMIT 条，不把全量历史灌回内存
    try:
        rows = _recent_rows(settings.HOT_LIMIT)
    except pymysql.MySQLError:
        return []
    if rows:
        _replace_hot_window(rows)
        return [row_to_message(row) for row in rows[-limit:]]
    return []


def history(before_id: int | None = None, limit: int = 20) -> dict:
    limit = max(1, min(int(limit or settings.PAGE_SIZE), 50))
    params: list = []
    where = ""
    if before_id:
        where = "WHERE id < %s"
        params.append(int(before_id))
    params.append(limit + 1)
    try:
        with mysql_cursor() as cur:
            cur.execute(
                "SELECT id, idem_key, nickname, content, sent_at, seq FROM messages "
                f"{where} ORDER BY id DESC LIMIT %s",
                params,
            )
            rows = cur.fetchall()
    except pymysql.MySQLError as exc:
        raise ServiceError(
            "history_unavailable",
            "历史消息服务暂不可用（MySQL 降级中），实时聊天不受影响",
            503,
        ) from exc

    has_more = len(rows) > limit
    rows = rows[:limit]
    next_before_id = rows[-1]["id"] if rows else None
    return {
        "messages": [row_to_message(row) for row in rows],
        "has_more": has_more,
        "next_before_id": next_before_id,
        "page_size": limit,
    }
