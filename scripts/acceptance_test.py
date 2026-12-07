"""项目一验收脚本：F1-F7、N1-N4 与并发/延迟/恢复测试。

前置条件：
  1. MySQL、Redis 已启动，sql/schema.sql 已执行
  2. Flask 服务已启动（默认 http://127.0.0.1:5000）

运行：
  .venv/Scripts/python scripts/acceptance_test.py
"""
import json
import os
import statistics
import subprocess
import sys
import threading
import time
import uuid
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from src.config import settings  # noqa: E402
from src.extensions import get_redis, mysql_cursor  # noqa: E402
from src.services import keys  # noqa: E402

BASE = os.getenv("CHAT_BASE_URL", "http://127.0.0.1:5000")
RUN_ID = uuid.uuid4().hex[:6]
RESULTS = []
METRICS = {}
MAIN_NICK = "小林"


def record(name, ok, detail, metrics=None):
    RESULTS.append({"name": name, "ok": bool(ok), "detail": detail})
    if metrics:
        METRICS.update(metrics)
    print(("[PASS] " if ok else "[FAIL] ") + name + " -> " + str(detail))


def p95(values):
    if not values:
        return None
    values = sorted(values)
    index = int(round(0.95 * (len(values) - 1)))
    return values[index]


def reset_state():
    r = get_redis()
    found = list(r.scan_iter("chat:*", count=500))
    if found:
        r.delete(*found)
    with mysql_cursor(commit=True) as cur:
        cur.execute("DELETE FROM messages")
        cur.execute("DELETE FROM accounts")
        cur.execute("DELETE FROM audit_logs")
    print(f"已重置 Redis chat:* ({len(found)} keys) 与 MySQL 三张表")


def login(nickname):
    session = requests.Session()
    response = session.post(BASE + "/api/login", json={"nickname": nickname}, timeout=10)
    return session, response


def send(session, content):
    return session.post(BASE + "/api/messages", json={"content": content}, timeout=10)


def history_page(session, before_id=None, limit=20):
    params = {"limit": limit}
    if before_id:
        params["before_id"] = before_id
    return session.get(BASE + "/api/history", params=params, timeout=10)


def mysql_message_count():
    with mysql_cursor() as cur:
        cur.execute("SELECT COUNT(*) AS c FROM messages")
        return int(cur.fetchone()["c"])


def wait_until_drained(timeout=40):
    r = get_redis()
    deadline = time.time() + timeout
    stable = 0
    last = None
    while time.time() < deadline:
        pending = int(r.llen(keys.PENDING))
        processing = int(r.llen(keys.PROCESSING))
        count = mysql_message_count()
        if pending == 0 and processing == 0 and count == last:
            stable += 1
            if stable >= 3:
                return count
        else:
            stable = 0
        last = count
        time.sleep(0.2)
    return mysql_message_count()


def test_login_rules():
    bad_results = []
    for bad in ("", "x" * (settings.MAX_NICKNAME + 1)):
        session = requests.Session()
        response = session.post(BASE + "/api/login", json={"nickname": bad}, timeout=10)
        bad_results.append(response.status_code)
    session, response = login(MAIN_NICK)
    page = session.get(BASE + "/chat", timeout=10)
    ok = (
        bad_results == [400, 400]
        and response.status_code == 200
        and page.status_code == 200
        and MAIN_NICK in page.text
    )
    record("F1 昵称登录与长度校验", ok, {"invalid_status": bad_results, "login": response.status_code})
    return session


def test_concurrent_login():
    nickname = f"并发登录-{RUN_ID}"
    statuses = []
    barrier = threading.Barrier(10)
    lock = threading.Lock()

    def worker():
        session = requests.Session()
        barrier.wait()
        response = session.post(BASE + "/api/login", json={"nickname": nickname}, timeout=10)
        with lock:
            statuses.append(response.status_code)

    threads = [threading.Thread(target=worker) for _ in range(10)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    with mysql_cursor() as cur:
        cur.execute("SELECT COUNT(*) AS c FROM accounts WHERE nickname = %s", (nickname,))
        rows = int(cur.fetchone()["c"])
    ok = statuses.count(200) == 1 and rows == 1
    metrics = {"concurrent_login_success": statuses.count(200), "account_rows": rows}
    record("F1 并发 10 次登录同一昵称", ok, {"statuses": statuses}, metrics)
    return ok


def test_session_expiry():
    nickname = f"会话测试-{RUN_ID}"
    session, response = login(nickname)
    token = session.cookies.get(settings.COOKIE_NAME)
    r = get_redis()
    r.delete(keys.token_key(token))
    page = session.get(BASE + "/chat", allow_redirects=False, timeout=10)
    location = page.headers.get("Location", "")
    r.delete(keys.session_key(nickname))
    ok = response.status_code == 200 and page.status_code == 302 and "/login" in location
    record("F2 删除令牌后回到登录页", ok, {"status": page.status_code, "location": location})


def test_recent_messages(session):
    for index in range(30):
        response = send(session, f"F3 首屏消息 {index} {RUN_ID}")
        if response.status_code != 201:
            record("F3 消息展示最近 20 条", False, {"failed_index": index, "status": response.status_code})
            return
    data = session.get(BASE + "/api/messages", timeout=10).json()
    messages = data.get("messages", [])
    fields_ok = all(
        message.get("nickname") and message.get("content") and message.get("sent_at") and message.get("ts")
        for message in messages
    )
    ok = len(messages) == 20 and fields_ok
    record("F3 消息展示最近 20 条", ok, {"count": len(messages), "fields_ok": fields_ok})


def test_duplicate_and_length(session):
    too_long = "长" * (settings.MAX_CONTENT + 1)
    long_response = send(session, too_long)
    content = f"重复内容检测 {RUN_ID}"
    first = send(session, content)
    second = send(session, content)
    retry_after = second.json().get("retry_after") if second.status_code == 429 else None
    ok = (
        long_response.status_code == 400
        and first.status_code == 201
        and second.status_code == 429
        and isinstance(retry_after, int)
        and 1 <= retry_after <= settings.DUP_WINDOW
    )
    record(
        "F4 长度限制与 120 秒重复内容拒绝",
        ok,
        {"long": long_response.status_code, "first": first.status_code, "second": second.status_code, "retry_after": retry_after},
    )


def test_online(session):
    nick_a = f"在线甲-{RUN_ID}"
    nick_b = f"在线乙-{RUN_ID}"
    nick_c = f"在线丙-{RUN_ID}"
    session_a, resp_a = login(nick_a)
    session_b, resp_b = login(nick_b)
    session_c, resp_c = login(nick_c)
    online_before = session_a.get(BASE + "/api/online", timeout=10).json()
    session_b.post(BASE + "/api/logout", timeout=10)
    online_after = session_a.get(BASE + "/api/online", timeout=10).json()
    r = get_redis()
    if resp_c.status_code == 200:
        r.hset(keys.ACTIVE, nick_c, int(time.time()) - settings.ONLINE_TIMEOUT - 5)
    online_stale = session_a.get(BASE + "/api/online", timeout=10).json()
    names_before = online_before.get("nicknames", [])
    names_after = online_after.get("nicknames", [])
    names_stale = online_stale.get("nicknames", [])
    ok = (
        resp_a.status_code == 200
        and resp_b.status_code == 200
        and nick_a in names_before
        and nick_b in names_before
        and nick_b not in names_after
        and nick_c not in names_stale
    )
    record(
        "F5 在线人数、登出清理与 10 分钟超时",
        ok,
        {"before": names_before, "after_logout": names_after, "after_timeout": names_stale},
    )


def test_history(session):
    current = mysql_message_count()
    target = 55
    if current < target:
        for index in range(target - current):
            response = send(session, f"F6 历史分页补数 {index} {RUN_ID}")
            if response.status_code != 201:
                record("F6 历史每页 20 条", False, {"failed_index": index, "status": response.status_code})
                return
    wait_until_drained()

    pages = []
    before_id = None
    ids = []
    while True:
        response = history_page(session, before_id, 20)
        if response.status_code != 200:
            record("F6 历史每页 20 条", False, {"status": response.status_code})
            return
        data = response.json()
        messages = data.get("messages", [])
        pages.append(len(messages))
        ids.extend(message["db_id"] for message in messages)
        if not data.get("has_more"):
            break
        before_id = data.get("next_before_id")
        if len(pages) > 20:
            break
    ok = (
        len(pages) >= 3
        and pages[0] == 20
        and pages[1] == 20
        and len(ids) == len(set(ids))
        and mysql_message_count() == len(ids)
    )
    record("F6 历史消息每页 20 条且不重不漏", ok, {"pages": pages, "total": len(ids), "unique": len(set(ids))})


def test_hot_window(session):
    for index in range(300):
        response = send(session, f"F7 容量控制 {index} {RUN_ID}")
        if response.status_code != 201:
            record("F7 热窗口不超过 200 条", False, {"failed_index": index, "status": response.status_code})
            return
    wait_until_drained()
    r = get_redis()
    length_before = int(r.llen(keys.HOT))
    count = mysql_message_count()
    # 清空热窗口，验证读穿透回源只回填 200 条
    r.delete(keys.HOT)
    response = session.get(BASE + "/api/messages", timeout=10)
    length_after = int(r.llen(keys.HOT))
    ok = length_before <= settings.HOT_LIMIT and length_after == settings.HOT_LIMIT and count >= 300 and response.status_code == 200
    record(
        "F7 热窗口不超过 200 条且清空后可回源",
        ok,
        {"hot_len": length_before, "hot_after_fallback": length_after, "mysql_messages": count},
    )


def test_concurrency_10x10():
    total_success = 0
    ok_rounds = 0
    for round_index in range(10):
        nickname = f"并发轮次-{round_index}-{RUN_ID}"
        statuses = []
        barrier = threading.Barrier(10)
        lock = threading.Lock()

        def worker():
            session = requests.Session()
            barrier.wait()
            response = session.post(BASE + "/api/login", json={"nickname": nickname}, timeout=10)
            with lock:
                statuses.append(response.status_code)

        threads = [threading.Thread(target=worker) for _ in range(10)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        success = statuses.count(200)
        total_success += success
        if success == 1:
            ok_rounds += 1
    ok = ok_rounds == 10 and total_success == 10
    record("N1 10 线程 × 10 轮并发登录", ok, {"ok_rounds": ok_rounds, "total_success": total_success})

    content = f"并发重复发送 {RUN_ID}"
    statuses = []
    barrier = threading.Barrier(10)

    def send_worker():
        barrier.wait()
        session = requests.Session()
        session.cookies.set(settings.COOKIE_NAME, session_token, domain="127.0.0.1")
        response = session.post(BASE + "/api/messages", json={"content": content}, timeout=10)
        with lock:
            statuses.append(response.status_code)

    session_token = MAIN_SESSION.cookies.get(settings.COOKIE_NAME)
    threads = [threading.Thread(target=send_worker) for _ in range(10)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    ok = statuses.count(201) == 1 and statuses.count(429) == 9
    record("N1 并发 10 次发送相同内容", ok, {"statuses": statuses})


def test_latency(session):
    early = []
    for index in range(100):
        started = time.perf_counter()
        response = send(session, f"N2-early-{index}-{RUN_ID}")
        early.append((time.perf_counter() - started) * 1000)
        if response.status_code != 201:
            record("N2 发送接口 P95", False, {"failed_index": index, "status": response.status_code})
            return

    late = []
    for index in range(900):
        started = time.perf_counter()
        response = send(session, f"N2-late-{index}-{RUN_ID}")
        elapsed = (time.perf_counter() - started) * 1000
        if index >= 800:
            late.append(elapsed)
        if response.status_code != 201:
            record("N2 发送接口 P95", False, {"failed_index": index + 100, "status": response.status_code})
            return
    wait_until_drained()
    early_p95, late_p95 = p95(early), p95(late)
    ok = early_p95 <= 100 and late_p95 <= 100
    record(
        "N2 发送接口 P95（累计 1000 条后对比）",
        ok,
        {"early_p95_ms": round(early_p95, 2), "late_p95_ms": round(late_p95, 2)},
        {"send_p95_early_ms": round(early_p95, 2), "send_p95_late_ms": round(late_p95, 2)},
    )


def test_archive_latency():
    with mysql_cursor() as cur:
        cur.execute(
            "SELECT TIMESTAMPDIFF(MICROSECOND, sent_at, archived_at) / 1000 AS ms "
            "FROM messages ORDER BY id DESC LIMIT 200"
        )
        values = [float(row["ms"]) for row in cur.fetchall()]
    latencies = sorted(values)
    p50 = latencies[int(0.5 * (len(latencies) - 1))] if latencies else None
    p95_value = p95(latencies)
    ok = bool(latencies) and p95_value <= 3000
    record(
        "N3 归档时延（sent_at -> MySQL archived_at）",
        ok,
        {"samples": len(latencies), "p50_ms": round(p50, 1) if p50 else None, "p95_ms": round(p95_value, 1) if p95_value else None},
        {"archive_p50_ms": round(p50, 1) if p50 else None, "archive_p95_ms": round(p95_value, 1) if p95_value else None},
    )


def test_rebuild():
    result = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "rebuild_redis.py"), "--flush", "--json"],
        cwd=str(ROOT),
        capture_output=True,
        text=True,
        timeout=120,
    )
    line = result.stdout.strip().splitlines()[-1] if result.stdout.strip() else "{}"
    try:
        data = json.loads(line)
    except ValueError:
        data = {"ok": False, "raw": result.stdout, "stderr": result.stderr}
    ok = result.returncode == 0 and data.get("ok")
    record("N4 清空 Redis 后重建并与 MySQL 对账", ok, data, {"rebuild_diff": data})

    reconcile = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "reconcile.py")],
        cwd=str(ROOT),
        capture_output=True,
        text=True,
        timeout=120,
    )
    try:
        reconcile_data = json.loads(reconcile.stdout)
    except ValueError:
        reconcile_data = {"ok": False, "raw": reconcile.stdout, "stderr": reconcile.stderr}
    record("N4 对账脚本差异为 0", reconcile.returncode == 0 and reconcile_data.get("ok"), reconcile_data)


def main():
    print("=" * 78)
    print("项目一验收测试  BASE=" + BASE)
    print("=" * 78)
    try:
        requests.get(BASE + "/health", timeout=5).raise_for_status()
    except Exception as exc:
        print(f"服务不可用：{exc}")
        return 2

    reset_state()
    global MAIN_SESSION
    MAIN_SESSION = test_login_rules()
    test_concurrent_login()
    test_session_expiry()
    test_recent_messages(MAIN_SESSION)
    test_duplicate_and_length(MAIN_SESSION)
    test_online(MAIN_SESSION)
    test_history(MAIN_SESSION)
    test_hot_window(MAIN_SESSION)
    test_concurrency_10x10()
    test_latency(MAIN_SESSION)
    test_archive_latency()
    test_rebuild()

    passed = sum(1 for item in RESULTS if item["ok"])
    summary = {
        "base": BASE,
        "passed": passed,
        "total": len(RESULTS),
        "results": RESULTS,
        "metrics": METRICS,
    }
    output_dir = ROOT / "docs"
    output_dir.mkdir(exist_ok=True)
    (output_dir / "test-output.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    print("=" * 78)
    print(f"通过 {passed}/{len(RESULTS)}，结果已写入 docs/test-output.json")
    for item in RESULTS:
        if not item["ok"]:
            print("失败：" + item["name"] + " -> " + str(item["detail"]))
    print("=" * 78)
    return 0 if passed == len(RESULTS) else 1


if __name__ == "__main__":
    raise SystemExit(main())
