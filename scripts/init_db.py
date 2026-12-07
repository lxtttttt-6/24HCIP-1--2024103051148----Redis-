"""执行 sql/schema.sql，初始化 chatroom 库与三张表。"""
import sys
from pathlib import Path

import pymysql

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from src.config import settings  # noqa: E402


def main() -> int:
    sql = (ROOT / "sql" / "schema.sql").read_text(encoding="utf-8")
    conn = pymysql.connect(
        host=settings.MYSQL_HOST,
        port=settings.MYSQL_PORT,
        user=settings.MYSQL_USER,
        password=settings.MYSQL_PASSWORD,
        charset=settings.MYSQL_CHARSET,
        autocommit=True,
        client_flag=pymysql.constants.CLIENT.MULTI_STATEMENTS,
    )
    try:
        with conn.cursor() as cur:
            cur.execute(sql)
            while cur.nextset():
                pass
        with conn.cursor() as cur:
            cur.execute("USE chatroom")
            for table in ("accounts", "messages", "audit_logs"):
                cur.execute(f"SELECT COUNT(*) FROM {table}")
                print(f"{table}: {cur.fetchone()[0]} rows")
        print("schema initialized")
        return 0
    finally:
        conn.close()


if __name__ == "__main__":
    raise SystemExit(main())
