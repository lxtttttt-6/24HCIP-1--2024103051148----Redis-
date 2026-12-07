import re
import secrets
import time

import pymysql
import redis

from ..config import settings
from ..extensions import get_redis, mysql_cursor
from . import keys
from .errors import ServiceError

_CONTROL_CHARS = re.compile(r"[\x00-\x1f\x7f]")


def validate_nickname(raw: str) -> str:
    nick = (raw or "").strip()
    if not 1 <= len(nick) <= settings.MAX_NICKNAME:
        raise ServiceError("invalid_nickname", f"昵称长度必须为 1-{settings.MAX_NICKNAME} 个字符")
    if _CONTROL_CHARS.search(nick):
        raise ServiceError("invalid_nickname", "昵称不能包含换行或控制字符")
    return nick


def _write_audit(nickname: str, action: str, ip: str) -> None:
    try:
        with mysql_cursor(commit=True) as cur:
            cur.execute(
                "INSERT INTO audit_logs (nickname, action, ip, created_at) VALUES (%s, %s, %s, NOW(3))",
                (nickname, action, ip),
            )
    except pymysql.MySQLError:
        # 审计失败不影响主流程，MySQL 恢复后由业务数据本身继续对账
        pass


def _ensure_account(nickname: str) -> None:
    """单条 UPSERT 落账号，死锁/锁等待时短暂重试。"""
    last_error = None
    for attempt in range(3):
        try:
            with mysql_cursor(commit=True) as cur:
                cur.execute(
                    "INSERT INTO accounts (nickname, created_at, last_login_at, status) "
                    "VALUES (%s, NOW(3), NOW(3), 1) "
                    "ON DUPLICATE KEY UPDATE last_login_at = VALUES(last_login_at)",
                    (nickname,),
                )
            return
        except pymysql.err.OperationalError as exc:
            last_error = exc
            if exc.args and exc.args[0] in (1205, 1213) and attempt < 2:
                time.sleep(0.05 * (attempt + 1))
                continue
            raise
    if last_error:
        raise last_error


def login(raw_nickname: str, ip: str) -> dict:
    nickname = validate_nickname(raw_nickname)
    r = get_redis()

    try:
        is_new = r.sadd(keys.NICKNAMES, nickname) == 1
    except redis.RedisError as exc:
        raise ServiceError("redis_unavailable", "实时服务暂不可用，请稍后重试", 503) from exc

    degraded = False
    warning = None
    try:
        # 唯一性最终裁决在 MySQL；UPSERT 同时覆盖“Redis 已清空后的重建登录”
        _ensure_account(nickname)
    except pymysql.MySQLError:
        if is_new:
            r.srem(keys.NICKNAMES, nickname)
            raise ServiceError(
                "db_unavailable",
                "账号服务暂不可用，暂时无法注册新昵称；已注册用户仍可在降级模式下登录",
                503,
            )
        degraded = True
        warning = "MySQL 暂不可用：当前为降级登录，账号信息与审计日志暂不落库"

    token = secrets.token_urlsafe(32)
    lock_key = keys.session_key(nickname)
    try:
        acquired = r.set(lock_key, token, nx=True, ex=settings.SESSION_TTL)
        if not acquired:
            raise ServiceError("nickname_in_use", "该昵称已有活跃会话，请等待 30 分钟或先退出后重试", 409)
        r.set(keys.token_key(token), nickname, ex=settings.SESSION_TTL)
        r.sadd(keys.ONLINE, nickname)
        r.hset(keys.ACTIVE, nickname, int(time.time()))
    except redis.RedisError as exc:
        raise ServiceError("redis_unavailable", "实时服务暂不可用，请稍后重试", 503) from exc

    if not degraded:
        _write_audit(nickname, "login", ip)

    return {
        "nickname": nickname,
        "token": token,
        "degraded": degraded,
        "warning": warning,
        "expires_in": settings.SESSION_TTL,
    }


def resolve_session(token: str | None) -> str | None:
    """校验令牌并滑动续期；返回昵称，失败返回 None。"""
    if not token:
        return None
    r = get_redis()
    try:
        nickname = r.get(keys.token_key(token))
        if not nickname:
            return None
        # 会话锁与令牌必须成对存在，防止令牌被单独恢复后绕过单会话限制
        if r.get(keys.session_key(nickname)) != token:
            r.delete(keys.token_key(token))
            return None
        r.expire(keys.token_key(token), settings.SESSION_TTL)
        r.expire(keys.session_key(nickname), settings.SESSION_TTL)
        r.sadd(keys.ONLINE, nickname)
        r.hset(keys.ACTIVE, nickname, int(time.time()))
        return nickname
    except redis.RedisError:
        return None


def logout(token: str | None, ip: str) -> None:
    if not token:
        return
    r = get_redis()
    try:
        nickname = r.get(keys.token_key(token))
        if not nickname:
            return
        session_key = keys.session_key(nickname)
        # 仅删除属于当前令牌的会话锁，避免误删新会话
        if r.get(session_key) == token:
            r.delete(session_key)
        r.delete(keys.token_key(token))
        r.srem(keys.ONLINE, nickname)
        r.hdel(keys.ACTIVE, nickname)
    except redis.RedisError:
        return
    _write_audit(nickname, "logout", ip)


def cleanup_online() -> None:
    """把超过 10 分钟无活动的昵称从在线集合与活跃映射中清掉。"""
    r = get_redis()
    now = int(time.time())
    try:
        active = r.hgetall(keys.ACTIVE)
        stale = [nick for nick, ts in active.items() if now - int(ts) > settings.ONLINE_TIMEOUT]
        if stale:
            r.srem(keys.ONLINE, *stale)
            r.hdel(keys.ACTIVE, *stale)
        online = r.smembers(keys.ONLINE)
        missing = [nick for nick in online if nick not in active]
        if missing:
            r.srem(keys.ONLINE, *missing)
    except redis.RedisError:
        return


def online_users() -> dict:
    cleanup_online()
    r = get_redis()
    try:
        members = sorted(r.smembers(keys.ONLINE))
    except redis.RedisError:
        members = []
    return {
        "count": len(members),
        "nicknames": members,
        "timeout_seconds": settings.ONLINE_TIMEOUT,
    }


def heartbeat(nickname: str) -> dict:
    r = get_redis()
    try:
        r.sadd(keys.ONLINE, nickname)
        r.hset(keys.ACTIVE, nickname, int(time.time()))
    except redis.RedisError:
        pass
    return online_users()
