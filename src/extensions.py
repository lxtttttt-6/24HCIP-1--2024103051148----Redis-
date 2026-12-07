import pymysql
import redis
from contextlib import contextmanager
from pymysql.cursors import DictCursor

from .config import settings

_redis_client = redis.Redis(
    host=settings.REDIS_HOST,
    port=settings.REDIS_PORT,
    db=settings.REDIS_DB,
    password=settings.REDIS_PASSWORD,
    decode_responses=True,
    protocol=2,
    socket_connect_timeout=2,
    socket_timeout=3,
    health_check_interval=30,
)


def get_redis() -> redis.Redis:
    return _redis_client


def _connect(database=None):
    return pymysql.connect(
        host=settings.MYSQL_HOST,
        port=settings.MYSQL_PORT,
        user=settings.MYSQL_USER,
        password=settings.MYSQL_PASSWORD,
        database=database if database is not None else settings.MYSQL_DB,
        charset=settings.MYSQL_CHARSET,
        cursorclass=DictCursor,
        autocommit=False,
        connect_timeout=2,
        read_timeout=5,
        write_timeout=5,
    )


@contextmanager
def mysql_cursor(commit: bool = False, database=None):
    """每次操作独立连接，避免开发服务器多线程共享连接。"""
    conn = _connect(database)
    try:
        with conn.cursor() as cur:
            yield cur
        if commit:
            conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def ping_mysql() -> bool:
    try:
        conn = _connect()
        try:
            with conn.cursor() as cur:
                cur.execute("SELECT 1")
                cur.fetchone()
        finally:
            conn.close()
        return True
    except pymysql.MySQLError:
        return False


def ping_redis() -> bool:
    try:
        return bool(_redis_client.ping())
    except redis.RedisError:
        return False
