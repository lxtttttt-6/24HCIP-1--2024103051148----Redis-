"""为演示与截图准备一套可读数据（会先清空聊天室数据）。"""
import sys
import time
import uuid
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from src.config import settings  # noqa: E402
from src.extensions import get_redis, mysql_cursor  # noqa: E402
from src.services import keys  # noqa: E402

BASE = "http://127.0.0.1:5000"
RUN = uuid.uuid4().hex[:4]

USERS = ["阿杰", "小雨", "老周"]
MESSAGES = [
    ("阿杰", "今晚八点线上例会，大家记得提前五分钟进会议室。"),
    ("小雨", "收到，我先把上周的巡检记录整理一下。"),
    ("老周", "机房空调今天下午检修，Redis 那台机器温度正常。"),
    ("阿杰", "这周的压测数据我放到共享盘了，P95 比上周低了不少。"),
    ("小雨", "我看了一下，发送接口在 1000 条历史数据之后还是很稳。"),
    ("老周", "MySQL 那边慢查询日志是空的，索引都命中了。"),
    ("阿杰", "好，等会儿把归档 Worker 的积压也一起看一下。"),
    ("小雨", "刚刚试了重复发送，120 秒内会被拦住，提示秒数也对。"),
    ("老周", "在线列表我开了两个窗口验证，登出后确实会消失。"),
    ("阿杰", "历史消息翻到最早一页会有提示，这个体验可以。"),
    ("小雨", "我准备再补几条消息，把热窗口推到 200 条上限。"),
    ("老周", "注意别把 Redis 内存打满，热窗口只保留最近 200 条。"),
    ("阿杰", "归档延迟目前看都在 1 秒以内，满足 3 秒要求。"),
    ("小雨", "如果 MySQL 挂了，页面会提示降级，消息先留在 Redis。"),
    ("老周", "恢复以后 Worker 会自动补写，幂等键保证不会重复。"),
    ("阿杰", "今天的进度：登录、限流、在线、历史都跑通了。"),
    ("小雨", "我把测试脚本和截图整理到 docs 目录了。"),
    ("老周", "仓库里记得补 README 和建表脚本，答辩要用。"),
    ("阿杰", "晚上我再跑一次并发登录，确认只成功一个。"),
    ("小雨", "并发登录 10 次只成功 1 次，账号表也只有一行。"),
    ("老周", "这个昵称占位用 Redis 集合做原子判断，思路是对的。"),
    ("阿杰", "会话令牌 30 分钟滑动过期，删掉令牌就回登录页。"),
    ("小雨", "记得把 Cookie 设置成 HttpOnly，别让脚本读到。"),
    ("老周", "视图层没有直接连 Redis 和 MySQL，分层还算清楚。"),
    ("阿杰", "缓存回源只回填最近 200 条，不会把全量历史灌进内存。"),
    ("小雨", "我测了清空热窗口后再进聊天室，首屏还能从 MySQL 回源。"),
    ("老周", "重建脚本跑完差异是 0，昵称和热消息都对得上。"),
    ("阿杰", "消息表用幂等键唯一索引，重复归档会被 INSERT IGNORE 丢掉。"),
    ("小雨", "审计表记录了登录和登出，IP 和时间都有。"),
    ("老周", "发送接口只写 Redis，归档异步落库，响应时间很稳定。"),
    ("阿杰", "如果进程在发送后立刻被杀，最多丢一个归档批次。"),
    ("小雨", "报告里要把允许丢失的时间窗量化，别写得太虚。"),
    ("老周", "Redis 开了 AOF everysec，重启后热数据也能恢复一部分。"),
    ("阿杰", "不过 Redis 仍然不是唯一数据源，MySQL 才是最终裁决。"),
    ("小雨", "昵称唯一、历史翻查、内存成本这三点都要写进对比结论。"),
    ("老周", "我把 Redis key 清单和 TTL 也整理到架构文档里了。"),
    ("阿杰", "好，等会儿一起过一遍六条数据流向。"),
    ("小雨", "登录路径里 Cookie 只存随机令牌，不存昵称和密码。"),
    ("老周", "发送路径先做重复内容判定，再写热窗口和待归档队列。"),
    ("阿杰", "读热消息走列表，读历史走 MySQL 主键游标分页。"),
    ("小雨", "在线状态靠集合和活跃时间哈希，超时由定时清理。"),
    ("老周", "故障分支要现场演示 MySQL 停掉后的降级提示。"),
    ("阿杰", "我先把演示账号都登录好，截图的时候在线人数好看一点。"),
    ("小雨", "别忘了截图要保存到项目里，写报告时直接引用。"),
    ("老周", "登录页、聊天页、限流提示、历史分页、降级提示都要截。"),
    ("阿杰", "终端输出和源码管理面板也补几张，过程证据别缺。"),
    ("小雨", "GitHub 仓库命名按班级-学号-姓名-chatroom 来。"),
    ("老周", "提交信息用 feat/fix/docs 前缀，至少六次有效提交。"),
    ("阿杰", "README 里放验收对照表，老师按判据逐条看。"),
    ("小雨", "架构图我画一个分层单体加旁路缓存的简图。"),
    ("老周", "热冷边界要标清楚，200 条以内 Redis，之外 MySQL。"),
    ("阿杰", "还有为什么不能只用 Redis，这个结论要单独写。"),
    ("小雨", "内存成本按 50 人、每条 500 字估算一下，给出数量级。"),
    ("老周", "好，今天先把功能演示跑完，文档明天补。"),
    ("阿杰", "可以，最后再跑一次对账，确认差异为 0。"),
]


def reset_state():
    r = get_redis()
    found = list(r.scan_iter("chat:*", count=500))
    if found:
        r.delete(*found)
    with mysql_cursor(commit=True) as cur:
        cur.execute("DELETE FROM messages")
        cur.execute("DELETE FROM accounts")
        cur.execute("DELETE FROM audit_logs")
    print(f"reset: {len(found)} redis keys, mysql tables cleared")


def main():
    reset_state()
    sessions = {}
    for user in USERS:
        session = requests.Session()
        response = session.post(BASE + "/api/login", json={"nickname": user}, timeout=10)
        response.raise_for_status()
        sessions[user] = session

    for index, (user, text) in enumerate(MESSAGES):
        response = sessions[user].post(
            BASE + "/api/messages",
            json={"content": f"{text}（{index + 1:02d}）"},
            timeout=10,
        )
        response.raise_for_status()
        time.sleep(0.02)

    deadline = time.time() + 30
    stable = 0
    last = -1
    while time.time() < deadline:
        r = get_redis()
        with mysql_cursor() as cur:
            cur.execute("SELECT COUNT(*) AS c FROM messages")
            count = int(cur.fetchone()["c"])
        if count == last and int(r.llen(keys.PENDING)) == 0 and int(r.llen(keys.PROCESSING)) == 0:
            stable += 1
            if stable >= 3:
                break
        else:
            stable = 0
        last = count
        time.sleep(0.2)
    print(f"seeded {len(MESSAGES)} messages, mysql count={last}, online={len(USERS)}")


if __name__ == "__main__":
    main()
