"""用 Playwright(Edge) 采集项目一关键操作截图，保存到 docs/screenshots。

用法：
  python scripts/capture_screenshots.py                # 正常流程截图
  python scripts/capture_screenshots.py --degraded     # MySQL 停机时的降级提示截图
  python scripts/capture_screenshots.py --assets       # 仅生成终端/数据核对截图
"""
import argparse
import html
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from src.config import settings  # noqa: E402
from src.extensions import get_redis  # noqa: E402
from src.services import keys  # noqa: E402

BASE = os.getenv("CHAT_BASE_URL", "http://127.0.0.1:5000")
OUT = ROOT / "docs" / "screenshots"
NICK = "小林"


def shot(page, name, full_page=False):
    OUT.mkdir(parents=True, exist_ok=True)
    path = OUT / name
    page.screenshot(path=str(path), full_page=full_page)
    print(f"screenshot: {path.relative_to(ROOT)}")


def release_session():
    r = get_redis()
    r.delete(keys.session_key(NICK))
    r.srem(keys.ONLINE, NICK)
    r.hdel(keys.ACTIVE, NICK)


def run_cmd(args, env=None):
    try:
        result = subprocess.run(args, capture_output=True, text=True, timeout=30, env=env)
        return (result.stdout or "") + (result.stderr or "")
    except Exception as exc:
        return f"[命令执行失败] {exc}"


def render_terminal(title, text, name):
    escaped = html.escape(text)
    page_html = f"""<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">
<style>
body {{ margin:0; background:#0b0f14; color:#d7e2ee; font-family:Consolas,'Cascadia Mono',monospace; }}
.wrap {{ padding:28px 34px; }}
h1 {{ font-size:16px; color:#9fc0ff; margin:0 0 16px; font-family:'Microsoft YaHei',sans-serif; }}
pre {{ margin:0; padding:20px 22px; background:#0f161e; border:1px solid #263241; border-radius:12px;
       font-size:13px; line-height:1.75; white-space:pre-wrap; word-break:break-all; color:#c9d6e3; }}
.tag {{ display:inline-block; margin-bottom:14px; padding:3px 10px; border-radius:999px;
        background:rgba(79,140,255,.14); border:1px solid rgba(79,140,255,.35); color:#9fc0ff; font-size:11px; }}
</style></head><body><div class="wrap">
<span class="tag">实际命令输出 · 文本同步保存于 docs/</span>
<h1>{html.escape(title)}</h1><pre>{escaped}</pre>
</div></body></html>"""
    return page_html


def capture_assets(browser):
    mysql_bin = shutil.which("mysql") or r"C:\Program Files\MySQL\MySQL Server 8.0\bin\mysql.exe"
    redis_cli = shutil.which("redis-cli") or str(Path.home() / ".cache" / "nosql-chatroom" / "redis" / "redis-cli.exe")
    env = dict(os.environ)
    env["MYSQL_PWD"] = settings.MYSQL_PASSWORD

    mysql_sql = (
        "SELECT COUNT(*) AS messages FROM chatroom.messages;"
        "SELECT COUNT(*) AS accounts FROM chatroom.accounts;"
        "SELECT nickname, LEFT(content, 28) AS content, sent_at FROM chatroom.messages ORDER BY id DESC LIMIT 3;"
        "SELECT nickname, action, ip, created_at FROM chatroom.audit_logs ORDER BY id DESC LIMIT 3;"
    )
    mysql_out = run_cmd(
        [
            mysql_bin,
            "-h", settings.MYSQL_HOST,
            "-P", str(settings.MYSQL_PORT),
            "-u", settings.MYSQL_USER,
            "--default-character-set=utf8mb4",
            "-e", mysql_sql,
        ],
        env=env,
    )
    redis_out = ""
    if Path(redis_cli).exists() or shutil.which("redis-cli"):
        commands = [
            ("LLEN chat:messages:hot", "热窗口长度"),
            ("SCARD chat:nicknames", "昵称集合基数"),
            ("SCARD chat:online", "在线集合基数"),
            ("HLEN chat:active", "活跃时间映射字段数"),
            ("LLEN chat:archive:pending", "待归档队列长度"),
            ("LLEN chat:archive:processing", "归档中队列长度"),
        ]
        for command, label in commands:
            value = run_cmd([redis_cli, "-p", str(settings.REDIS_PORT), "-n", str(settings.REDIS_DB)] + command.split(" ")).strip()
            redis_out += f"{command:<32} # {label}\n{value}\n\n"

    page = browser.new_page(viewport={"width": 1280, "height": 900})
    page.set_content(render_terminal("MySQL 数据核对（mysql CLI）", mysql_out, "mysql"))
    shot(page, "08-mysql-check.png", full_page=True)
    if redis_out:
        page.set_content(render_terminal("Redis 数据结构核对（redis-cli）", redis_out, "redis"))
        shot(page, "09-redis-check.png", full_page=True)
    page.close()

    test_output = ROOT / "docs" / "test-output.json"
    if test_output.exists():
        data = json.loads(test_output.read_text(encoding="utf-8"))
        lines = [f"通过 {data.get('passed')}/{data.get('total')}", ""]
        for item in data.get("results", []):
            lines.append(("[PASS] " if item.get("ok") else "[FAIL] ") + item.get("name", "") + " -> " + json.dumps(item.get("detail"), ensure_ascii=False))
        lines += ["", "metrics:", json.dumps(data.get("metrics", {}), ensure_ascii=False, indent=2)]
        page = browser.new_page(viewport={"width": 1280, "height": 900})
        page.set_content(render_terminal("验收脚本输出（原文 docs/test-output.json）", "\n".join(lines), "tests"))
        shot(page, "10-acceptance-output.png", full_page=True)
        page.close()


def capture_normal(browser):
    context = browser.new_context(viewport={"width": 1440, "height": 900}, locale="zh-CN")
    page = context.new_page()
    page.goto(BASE + "/login", wait_until="load")
    page.wait_for_timeout(600)
    shot(page, "01-login.png")

    page.fill("#nickname", NICK)
    page.click("#login-btn")
    page.wait_for_url("**/chat", timeout=15000)
    page.wait_for_selector("#message-list .message", timeout=15000)
    page.wait_for_timeout(1200)
    shot(page, "02-chat-room.png")

    message = "大家好，我是小林。最近 200 条在 Redis 热窗口，历史消息从 MySQL 翻查，欢迎一起测。"
    page.fill("#content", message)
    page.click("#send-btn")
    page.wait_for_timeout(900)
    shot(page, "03-send-message.png")

    page.fill("#content", message)
    page.click("#send-btn")
    page.wait_for_function(
        "() => document.querySelector('#send-hint').textContent.includes('不能重复')",
        timeout=6000,
    )
    page.wait_for_timeout(200)
    shot(page, "04-duplicate-limit.png")

    page.click("text=历史消息")
    page.wait_for_url("**/history", timeout=15000)
    page.wait_for_selector(".history-row", timeout=15000)
    page.wait_for_timeout(500)
    shot(page, "05-history-page1.png", full_page=True)

    for _ in range(3):
        locator = page.locator("#load-more")
        if locator.is_visible():
            locator.click()
            page.wait_for_timeout(600)
    page.wait_for_selector("#earliest-tip:not([hidden])", timeout=10000)
    shot(page, "06-history-earliest.png", full_page=True)

    context.close()

    context2 = browser.new_context(viewport={"width": 1440, "height": 900}, locale="zh-CN")
    page2 = context2.new_page()
    page2.goto(BASE + "/login", wait_until="load")
    page2.fill("#nickname", "阿杰")
    page2.click("#login-btn")
    page2.wait_for_function(
        "() => document.querySelector('#login-error').textContent.trim().length > 0",
        timeout=8000,
    )
    page2.wait_for_timeout(300)
    shot(page2, "07-duplicate-nickname.png")
    context2.close()
    release_session()


def capture_degraded(browser):
    release_session()
    context = browser.new_context(viewport={"width": 1440, "height": 900}, locale="zh-CN")
    page = context.new_page()
    page.goto(BASE + "/login", wait_until="load")
    page.fill("#nickname", NICK)
    page.click("#login-btn")
    page.wait_for_url("**/chat", timeout=15000)
    page.wait_for_selector("#banner:not([hidden])", timeout=15000)
    page.wait_for_timeout(800)
    shot(page, "11-degraded-banner.png")
    page.goto(BASE + "/history", wait_until="load")
    page.wait_for_function(
        "() => document.querySelector('#history-status').textContent.includes('暂不可用')",
        timeout=15000,
    )
    page.wait_for_timeout(400)
    shot(page, "12-degraded-history.png")
    context.close()


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--degraded", action="store_true")
    parser.add_argument("--assets", action="store_true")
    args = parser.parse_args()

    from playwright.sync_api import sync_playwright

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(channel="msedge", headless=True)
        try:
            if args.assets:
                capture_assets(browser)
            elif args.degraded:
                capture_degraded(browser)
            else:
                capture_normal(browser)
                capture_assets(browser)
        finally:
            browser.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
