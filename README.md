# 用 Redis 开发一个聊天室网站

> 计算机学院 2026–2027-1 本科《酒店卡口基于 NoSQL 数据库检索技术项目实践》项目一
> 24HCIP 卓越大数据工程师本科 1 班 · 2024103051148 · 林晓彤

一个 50 人以内的小型内部聊天室：**Flask 分层单体 + Redis 实时热区 + MySQL 8 权威持久层**。Redis 负责最近 200 条热消息、会话令牌、在线状态、120 秒重复内容限流与待归档队列；MySQL 负责账号唯一性、历史消息与登录登出审计。

GitHub 仓库：`https://github.com/lxtttttt-6/24HCIP-1--2024103051148----Redis-`

![聊天室](docs/screenshots/02-chat-room.png)

## 功能

- 昵称登录，1–32 字符；同一昵称并发登录只允许 1 个活跃会话。
- 会话令牌 30 分钟滑动过期，删除令牌后自动回到登录页。
- 首屏最近 20 条消息；在线人数与昵称实时刷新；10 分钟无活动自动下线。
- 单条消息 1–500 字；120 秒内相同内容拒绝发送，并提示剩余秒数。
- 历史消息按 MySQL 主键游标分页，每页 20 条，可一直翻到最早一页。
- Redis 只保留最近 200 条；更早消息从 MySQL 查询。
- 发送只写 Redis，异步 Worker 批量、幂等归档到 MySQL。
- MySQL 停机时发送不阻断，历史接口给出降级提示；恢复后自动补写。
- 支持从 MySQL 重建 Redis 并输出差异对账。

## 技术栈

| 组件 | 版本 / 说明 |
|---|---|
| Python | 3.12 |
| Flask | 3.x，分层单体，线程模式 |
| Redis | 5.0，AOF everysec，maxmemory 128MB，volatile-lru |
| MySQL | 8.0，InnoDB，utf8mb4 |
| 前端 | Jinja2 + 原生 JavaScript + CSS，无外部 CDN |
| 测试 | requests + Playwright（Edge） |
| 工具 | Trae、Navicat Premium Lite 18 |

## 目录结构

```text
.
├─ run.py                     # 启动入口
├─ requirements.txt
├─ .env.example               # 配置模板（.env 不提交）
├─ sql/
│  └─ schema.sql              # 建库建表与索引
├─ src/
│  ├─ app.py                  # Flask 应用工厂、会话中间件、错误处理
│  ├─ config.py               # 环境变量配置
│  ├─ extensions.py           # MySQL / Redis 连接
│  ├─ routes/
│  │  ├─ pages.py             # 登录页、聊天室、历史页
│  │  └─ api.py               # 登录、发送、历史、在线、心跳、状态
│  ├─ services/
│  │  ├─ auth_service.py      # 昵称、会话、在线
│  │  ├─ chat_service.py      # 发送、热消息、历史
│  │  ├─ archive_service.py   # 异步归档 Worker
│  │  ├─ keys.py              # Redis key 清单
│  │  └─ errors.py
│  ├─ templates/
│  └─ static/
├─ scripts/
│  ├─ init_db.py              # 初始化 MySQL
│  ├─ acceptance_test.py      # F1–F7 / N1–N4 验收
│  ├─ seed_demo.py            # 演示数据
│  ├─ rebuild_redis.py        # 从 MySQL 重建 Redis
│  ├─ reconcile.py            # 两库对账
│  ├─ degradation_demo.py     # MySQL 停机降级演示
│  └─ capture_screenshots.py  # 关键截图
└─ docs/
   ├─ architecture.md         # 架构与数据架构说明
   ├─ test-report.md          # 测试报告
   ├─ test-output.json        # 验收原始结果
   └─ screenshots/            # 01–14 关键截图
```

## 快速开始

### 1. 准备 MySQL

确保本机 MySQL 8.0 已启动，默认监听 `127.0.0.1:3306`。复制配置：

```bash
copy .env.example .env
```

编辑 `.env`：

```ini
MYSQL_HOST=127.0.0.1
MYSQL_PORT=3306
MYSQL_USER=root
MYSQL_PASSWORD=你的密码
MYSQL_DB=chatroom

REDIS_HOST=127.0.0.1
REDIS_PORT=6379
REDIS_DB=0
REDIS_PASSWORD=
```

初始化库表：

```bash
python -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt
.venv\Scripts\python.exe scripts\init_db.py
```

### 2. 准备 Redis 5

本机 Redis 需开启 AOF 并限制内存，仓库已提供示例 [redis-local.conf](redis-local.conf)：

```conf
port 6379
bind 127.0.0.1
appendonly yes
appendfsync everysec
maxmemory 128mb
maxmemory-policy volatile-lru
```

启动：

```bash
redis-server.exe redis-local.conf
redis-cli.exe ping
```

### 3. 启动应用

```bash
.venv\Scripts\python.exe run.py
```

打开 <http://127.0.0.1:5000>。归档 Worker 随 Flask 进程启动，无需单独运行。

### 4. 运行验收

```bash
.venv\Scripts\python.exe scripts\acceptance_test.py
```

脚本会清空 `chatroom` 的账号、消息、审计与 Redis `chat:*`，请勿在正式数据上执行。结果写入 `docs/test-output.json`。

### 5. 重建与对账

```bash
.venv\Scripts\python.exe scripts\rebuild_redis.py --flush
.venv\Scripts\python.exe scripts\reconcile.py
```

`--flush` 会清空所有 `chat:*`，包括会话与在线状态，执行后用户需要重新登录。

## 验收对照表

| 编号 | 判据 | 结果 | 证据 |
|---|---|---|---|
| F1 | 昵称登录、并发同名仅 1 次成功 | 通过 | 1×200 + 9×409，账号表 1 行 |
| F2 | 30 分钟滑动会话，失效回登录页 | 通过 | 删除令牌后 302 → `/login?next=/chat` |
| F3 | 最近 20 条、热区空可回源 | 通过 | 20 条字段完整，回源只回填 200 条 |
| F4 | 500 字上限、120 秒重复拒绝 | 通过 | 501→400；第二次 429，`retry_after=120` |
| F5 | 在线人数、登出、10 分钟超时 | 通过 | 登出即消失；605 秒无活动被清理 |
| F6 | 每页 20 条、向前翻、最早页提示 | 通过 | 20/20/15，55 条不重不漏 |
| F7 | 热窗口 ≤200，历史可查 | 通过 | `hot_len=200`，MySQL 355 条 |
| N1 | 10 线程 × 10 轮并发登录；并发重复发送 | 通过 | 每轮 1 次成功；1×201 + 9×429 |
| N2 | 发送 P95 ≤100 ms，累计 1000 条复测 | 通过 | 32.96 ms → 34.56 ms |
| N3 | 归档时延 ≤3 s | 通过 | P50 43 ms，P95 70 ms |
| N4 | 清空 Redis 重建后与 MySQL 差异为 0 | 通过 | 1356 条消息、16 个账号，差异 0 |

完整数据见 [test-report.md](docs/test-report.md) 与 [test-output.json](docs/test-output.json)。

## 关键截图

| 截图 | 说明 |
|---|---|
| [01-login.png](docs/screenshots/01-login.png) | 登录页 |
| [02-chat-room.png](docs/screenshots/02-chat-room.png) | 聊天室与在线用户 |
| [04-duplicate-limit.png](docs/screenshots/04-duplicate-limit.png) | 120 秒重复内容提示 |
| [06-history-earliest.png](docs/screenshots/06-history-earliest.png) | 历史翻到最早一页 |
| [11-degraded-banner.png](docs/screenshots/11-degraded-banner.png) | MySQL 降级提示 |
| [12-degraded-history.png](docs/screenshots/12-degraded-history.png) | 降级时历史接口提示 |
| [13-navicat-chatroom-tables.png](docs/screenshots/13-navicat-chatroom-tables.png) | Navicat 连接成功与表行数 |
| [14-navicat-messages-data.png](docs/screenshots/14-navicat-messages-data.png) | Navicat 查询 messages 实际记录 |

## 架构与数据架构

详见 [architecture.md](docs/architecture.md)，包含：

- 分层单体与旁路缓存结构图；
- 登录、发送、热消息、历史、在线、归档六条数据流；
- Redis 11 类 key 的类型、TTL、是否可重建；
- MySQL 三张表的字段、索引与约束；
- 写后异步落库的丢失时间窗量化；
- 缓存回源的短暂不一致与规避方式；
- “为什么不能只用 Redis”的内存成本与持久性对比。

## 设计要点

1. **昵称唯一**：Redis `SADD` 做第一道原子占位，MySQL 唯一索引做最终裁决。
2. **单昵称单会话**：`SET chat:session:<昵称> <token> NX EX 1800`，解决并发登录。
3. **重复内容**：`SET chat:dup:<昵称>:<hash> 1 NX EX 120` 一条命令完成判定与写入。
4. **原子写热区**：Lua 一次执行 `RPUSH hot + LTRIM -200 + LPUSH pending + INCR sent`。
5. **幂等归档**：消息体携带 `idem_key`，MySQL 唯一索引 + `INSERT IGNORE`。
6. **可重建**：热窗口、昵称集合、序号、计数均从 MySQL 重建；会话与在线状态按设计不重建。

## 开发过程与 AI 协作

- 全程在 Trae 中完成编码、调试、测试与 Git 提交。
- AI 负责需求拆解、代码生成、并发问题定位（登录死锁改为单条 UPSERT）、测试脚本与文档初稿。
- 人工负责技术选型确认、数据库密码提供、Navicat 实际连库验证与最终验收。
- 本地 Git 提交按功能拆分，提交信息使用 `feat:`、`fix:`、`docs:`、`test:` 前缀。

## 已知限制

- 昵称即身份，不设密码；仅适用于 50 人以内内部聊天室。
- 单昵称只允许一个活跃会话，重复登录返回 409。
- 未实现 CSRF Token；依赖 SameSite=Lax 与 HttpOnly。
- Redis 全量丢失时，尚未归档的 `pending` 消息会丢失；详见架构文档 5.4。
- Flask 开发服务器仅用于课程演示，生产部署应换用 Waitress/Gunicorn 并启用 HTTPS。
