# 测试报告

## 1. 测试环境

| 项目 | 版本 / 配置 |
|---|---|
| 操作系统 | Windows 10/11 |
| Python | 3.12 |
| Web 框架 | Flask（线程模式，单进程） |
| MySQL | 8.0，`127.0.0.1:3306`，数据库 `chatroom` |
| Redis | 5.0.14.1，`127.0.0.1:6379`，AOF everysec，maxmemory 128MB |
| 浏览器 | Microsoft Edge（Playwright 驱动） |
| Navicat | Navicat Premium Lite 18 |
| 测试脚本 | `scripts/acceptance_test.py`、`scripts/degradation_demo.py` |

## 2. 测试方法

1. 执行 `python scripts/init_db.py` 初始化库表。
2. 启动 Redis 与 Flask：`python run.py`。
3. 执行 `python scripts/acceptance_test.py`，脚本自动重置 Redis `chat:*` 与 MySQL 三张表。
4. 归档 Worker 内嵌在 Flask 进程中，测试通过 `pending/processing` 长度与 MySQL 行数等待归档完成。
5. 降级测试使用独立的 MySQL 3307 实例与 Redis DB1，停库后验证发送放行、历史 503、恢复补写。

原始结果：[test-output.json](test-output.json)，终端输出：[test-run-3306.txt](test-run-3306.txt)。

## 3. 功能验收结果（F1–F7）

| 编号 | 验收点 | 结果 | 证据 |
|---|---|---|---|
| F1 | 昵称长度校验；并发 10 次登录同一昵称仅 1 次成功、账号表 1 行 | 通过 | 10 次请求：1×200、9×409；`account_rows=1` |
| F2 | 删除令牌后回到登录页 | 通过 | `/chat` 返回 302 → `/login?next=/chat` |
| F3 | 首屏展示最近 20 条；Redis 热区为空时可回源 | 通过 | 返回 20 条，`nickname/content/sent_at/ts` 字段齐全 |
| F4 | 501 字拒绝；120 秒内重复内容拒绝并返回剩余秒数 | 通过 | 501 字→400；第一次 201；第二次 429，`retry_after=120` |
| F5 | 在线人数、登出移除、10 分钟无活动自动下线 | 通过 | 登出后昵称消失；将活跃时间改为 605 秒前后昵称被清理 |
| F6 | 历史每页 20 条、向前翻页、不重不漏、最早页提示 | 通过 | 55 条分为 20/20/15，55 个 `db_id` 全部唯一；最早页 `has_more=false` |
| F7 | 热窗口不超过 200；历史仍可查 | 通过 | 发送 300 条后 `hot_len=200`，MySQL 355 条；清空热区后回填 200 条 |

## 4. 非功能验收结果（N1–N4）

| 编号 | 验收点 | 实测结果 | 结论 |
|---|---|---|---|
| N1 | 10 线程 × 10 轮并发登录；并发重复发送 | 10 轮每轮仅 1 次成功，共 10 次成功；并发发送 1×201、9×429 | 通过 |
| N2 | 发送接口 P95 ≤ 100 ms，累计 1000 条后复测 | 首 100 条 P95 = **32.96 ms**；累计 1000 条后 P95 = **34.56 ms** | 通过，未随历史量明显增长 |
| N3 | 归档时延 ≤ 3 s | 200 个样本：P50 = **43 ms**，P95 = **70 ms** | 通过 |
| N4 | 清空 Redis 后重建，与 MySQL 差异为 0 | 消息 **1356** 条、账号 **16** 个；昵称差异 0、热消息差异 0、计数差异 0 | 通过 |

### N2 说明

脚本先发送 100 条并统计 P95，再连续发送 900 条，对最后 100 条再次统计。两次请求都只写 Redis，MySQL 归档异步进行，因此 P95 保持在 30–35 ms，约为 100 ms 门槛的三分之一。

### N4 对账字段

```json
{
  "mysql_accounts": 16,
  "redis_accounts": 16,
  "nickname_diff": [],
  "mysql_hot": 200,
  "redis_hot": 200,
  "hot_diff": [],
  "mysql_messages": 1356,
  "archive_pending": 0,
  "archive_processing": 0,
  "redis_sent_counter": 1356,
  "count_diff": 0,
  "ok": true
}
```

## 5. MySQL 降级与恢复

| 阶段 | 操作 | 实测结果 |
|---|---|---|
| 停库 | 停止 MySQL 3307 演示实例 | `/api/status` 返回 `mysql=false`，页面显示降级 banner |
| 登录 | 已注册昵称登录 | 200，`login_degraded=true` |
| 发送 | 发送新消息 | 201，消息进入 Redis 热区与 `pending` |
| 历史 | 查询历史 | 503，提示“历史消息服务暂不可用（MySQL 降级中），实时聊天不受影响” |
| 恢复 | 重启 MySQL | Worker 自动补写，`archived=true`、`pending=0`，消息可按正文查到 |

原始输出：[degradation-state.json](degradation-state.json)、[degradation-up.json](degradation-up.json)。

## 6. Navicat 实际连库验证

使用 Navicat Premium Lite 18 连接 `127.0.0.1:3306` 的 `chatroom` 数据库：

- 连接成功，左侧显示 `accounts`、`audit_logs`、`messages` 三张表；
- 打开 `messages` 表，实际查出 56 条演示消息，字段包含 `idem_key`、`nickname`、`content`、`sent_at`、`archived_at`、`seq`；
- 表行数：`accounts=4`、`audit_logs=4`、`messages=56`。

截图：

- [13-navicat-chatroom-tables.png](screenshots/13-navicat-chatroom-tables.png)
- [14-navicat-messages-data.png](screenshots/14-navicat-messages-data.png)

## 7. 截图索引

| 文件 | 内容 |
|---|---|
| [01-login.png](screenshots/01-login.png) | 登录页 |
| [02-chat-room.png](screenshots/02-chat-room.png) | 聊天室首屏、在线用户、热消息 |
| [03-send-message.png](screenshots/03-send-message.png) | 发送成功 |
| [04-duplicate-limit.png](screenshots/04-duplicate-limit.png) | 120 秒重复内容提示 |
| [05-history-page1.png](screenshots/05-history-page1.png) | 历史第一页 |
| [06-history-earliest.png](screenshots/06-history-earliest.png) | 55 条全部加载、最早页提示 |
| [07-duplicate-nickname.png](screenshots/07-duplicate-nickname.png) | 同名昵称被占用 |
| [08-mysql-check.png](screenshots/08-mysql-check.png) | mysql CLI 数据核对 |
| [09-redis-check.png](screenshots/09-redis-check.png) | redis-cli key 与队列长度核对 |
| [10-acceptance-output.png](screenshots/10-acceptance-output.png) | 验收脚本 14/14 输出 |
| [11-degraded-banner.png](screenshots/11-degraded-banner.png) | MySQL 停机时聊天页降级提示 |
| [12-degraded-history.png](screenshots/12-degraded-history.png) | MySQL 停机时历史页 503 提示 |
| [13-navicat-chatroom-tables.png](screenshots/13-navicat-chatroom-tables.png) | Navicat 连接成功、三张表与行数 |
| [14-navicat-messages-data.png](screenshots/14-navicat-messages-data.png) | Navicat 打开 messages 表实际记录 |

## 8. 结论

全部 14 项自动化验收通过；并发正确性、发送 P95、归档 P95、Redis 重建对账均满足指导书判据；Navicat 实际连库可查询到账号、审计与消息记录；MySQL 停机时发送不被阻断，恢复后自动补写。系统满足 50 人以内聊天室的功能与非功能要求。
