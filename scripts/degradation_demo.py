"""MySQL 降级演示：停库时发消息成功、历史接口 503、状态接口给出提示。

用法：
  python scripts/degradation_demo.py --phase down
  # 恢复 MySQL 后
  python scripts/degradation_demo.py --phase up
"""
import argparse
import json
import os
import sys
import time
import uuid
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from src.extensions import mysql_cursor  # noqa: E402

BASE = os.getenv("CHAT_BASE_URL", "http://127.0.0.1:5000")
STATE_FILE = ROOT / "docs" / "degradation-state.json"
NICK = "小林"


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--phase", choices=["down", "up"], required=True)
    args = parser.parse_args()
    session = requests.Session()

    if args.phase == "down":
        content = f"MySQL 降级演示消息 {uuid.uuid4().hex[:8]}"
        login = session.post(BASE + "/api/login", json={"nickname": NICK}, timeout=10)
        status = session.get(BASE + "/api/status", timeout=10).json()
        sent = session.post(BASE + "/api/messages", json={"content": content}, timeout=10)
        history = session.get(BASE + "/api/history", params={"limit": 20}, timeout=10)
        online = session.get(BASE + "/api/online", timeout=10).json()
        result = {
            "phase": "down",
            "login_status": login.status_code,
            "login_degraded": login.json().get("degraded") if login.content else None,
            "status_mysql": status.get("mysql"),
            "banner": status.get("banner"),
            "send_status": sent.status_code,
            "send_ok": sent.json().get("ok") if sent.content else None,
            "history_status": history.status_code,
            "history_message": history.json().get("message") if history.content else None,
            "online_count": online.get("count"),
            "content": content,
        }
        STATE_FILE.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
        session.post(BASE + "/api/logout", timeout=10)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        ok = (
            login.status_code == 200
            and result["login_degraded"] is True
            and status.get("mysql") is False
            and sent.status_code == 201
            and history.status_code == 503
            and result["banner"]
        )
        return 0 if ok else 1

    state = json.loads(STATE_FILE.read_text(encoding="utf-8"))
    content = state["content"]
    login = session.post(BASE + "/api/login", json={"nickname": NICK}, timeout=10)
    status = session.get(BASE + "/api/status", timeout=10).json()
    deadline = time.time() + 30
    archived = False
    while time.time() < deadline:
        with mysql_cursor() as cur:
            cur.execute("SELECT COUNT(*) AS c FROM messages WHERE content = %s", (content,))
            archived = int(cur.fetchone()["c"]) == 1
        if archived:
            break
        time.sleep(0.5)
    result = {
        "phase": "up",
        "login_status": login.status_code,
        "status_mysql": status.get("mysql"),
        "archived": archived,
        "pending": session.get(BASE + "/api/status", timeout=10).json().get("archive_pending"),
    }
    session.post(BASE + "/api/logout", timeout=10)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if login.status_code == 200 and status.get("mysql") and archived else 1


if __name__ == "__main__":
    raise SystemExit(main())
