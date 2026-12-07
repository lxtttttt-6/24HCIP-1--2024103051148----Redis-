# 架构与数据架构说明

> 项目：用 Redis 开发一个聊天室网站（项目一）
> 最终技术选型：**Flask + Redis 5.0 + MySQL 8.0**
> Redis 负责实时热区与易失状态，MySQL 负责权威账号、历史消息与审计。

## 1. 总体架构

系统采用分层单体（Layered Monolith），不引入消息队列与微服务，符合 50 人以内规模的要求。视图层只调用 HTTP API，不出现任何 Redis / MySQL 客户端。

```mermaid
flowchart LR
    Browser[浏览器<br/>登录页 / 聊天室 / 历史页]
    View[视图层<br/>Jinja2 模板 + 原生 JS]
    API[接口层<br/>Flask Blueprint /api/*]
    Auth[业务层<br/>登录 / 会话 / 在线]
    Chat[业务层<br/>发送 / 热消息 / 历史]
    Archive[归档 Worker<br/>批量 + 幂等 + 重试]
    Redis[(Redis 5<br/>热区 / 会话 / 限流 / 在线 / 队列)]
    MySQL[(MySQL 8<br/>账号 / 消息 / 审计)]

    Browser --> View
    View --> API
    API --> Auth
    API --> Chat
    Auth --> Redis
    Auth --> MySQL
    Chat --> Redis
    Chat --> MySQL
    Redis --> Archive
    Archive --> MySQL
```

### 分层职责

| 层 | 目录 / 文件 | 职责 | 禁止事项 |
|---|---|---|---|
| 视图层 | `src/templates/`、`src/static/` | 页面结构、样式、轮询、输入校验提示 | 不直接连 Redis / MySQL |
| 接口层 | `src/routes/api.py`、`src/routes/pages.py` | 参数解析、Cookie、HTTP 状态码、错误映射 | 不写业务判定 |
| 业务层 | `src/services/*.py` | 登录、会话、限流、热窗口、历史、归档 | 不渲染页面 |
| 存储层 | `src/extensions.py`、`sql/schema.sql` | 连接管理、索引与约束 | 不含业务规则 |
| 异步层 | `src/services/archive_service.py` | Redis → MySQL 批量归档、失败重试 | 不阻塞请求 |

## 2. 六条核心数据流

### 2.1 登录

1. 浏览器提交昵称到 `POST /api/login`。
2. 业务层校验长度 1–32、禁止控制字符。
3. `SADD chat:nicknames <昵称>` 原子占位；返回 0 表示 Redis 认为已存在。
4. MySQL 执行单条 `INSERT ... ON DUPLICATE KEY UPDATE`，昵称唯一索引是最终裁决。
5. 取得昵称会话锁 `SET chat:session:<昵称> <token> NX EX 1800`，保证同一昵称仅一个活跃会话。
6. `SET chat:token:<token> <昵称> EX 1800`，`SADD chat:online`，`HSET chat:active`。
7. Cookie 只写随机令牌（HttpOnly、SameSite=Lax），不写昵称、密码或用户资料。
8. MySQL 更新最近登录时间并写 `audit_logs`；审计失败不影响登录。

### 2.2 发送消息

1. 会话中间件从 Cookie 取令牌，`GET chat:token:<token>` 得到昵称，并滑动续期 1800 秒。
2. 校验内容长度 1–500。
3. `SET chat:dup:<昵称>:<sha1> 1 NX EX 120` 一次命令完成“判定 + 写入”，失败时用 `TTL` 返回剩余秒数。
4. 生成 `idem_key`（UUID）与全局序号 `seq`。
5. Lua 脚本原子执行：
   - `RPUSH chat:messages:hot` 并 `LTRIM -200 -1`；
   - `LPUSH chat:archive:pending`；
   - `INCR chat:stats:sent`。
6. 立即返回 201。MySQL 不在同步链路中，因此 MySQL 停机不影响发送。

### 2.3 首屏热消息（缓存旁路）

1. `LRANGE chat:messages:hot -20 -1` 直接返回最近 20 条。
2. 仅当热列表为空时回源 MySQL：查最近 200 条。
3. 用临时 List + `RENAME` 原子回填，避免并发读到半成品。
4. 回填上限固定 200 条，不把全量历史灌回内存。

### 2.4 历史消息

1. `GET /api/history?before_id=<MySQL 主键>&limit=20`。
2. 业务层执行 `WHERE id < before_id ORDER BY id DESC LIMIT 21`。
3. 多取 1 条判断 `has_more`，返回 20 条和下一页游标。
4. 按主键游标分页，避免深分页 `OFFSET` 随历史增长而变慢。
5. 到最早一页时 `has_more=false`，前端显示“已到最早一页”。

### 2.5 在线状态与心跳

1. 登录、任意已鉴权请求、每 30 秒心跳都会 `SADD chat:online` 并 `HSET chat:active <昵称> <时间戳>`。
2. `/api/online` 先清理 `active` 中超过 600 秒的昵称，再返回集合。
3. 登出使用 Lua 比较令牌后删除会话锁，并 `SREM` / `HDEL`。
4. 在线状态完全来自 Redis，不写 MySQL，避免高频写放大。

### 2.6 异步归档与恢复

1. Worker 用 `BRPOPLPUSH pending processing` 取最早消息，避免取出后丢失。
2. 一次最多取 50 条，`executemany` 批量执行 `INSERT IGNORE`。
3. `idem_key` 唯一索引保证重复归档被丢弃；成功后才从 `processing` 删除。
4. MySQL 失败时把整批消息放回 `pending`，等待 2 秒后重试；进程启动时先把 `processing` 全量回灌 `pending`。
5. 恢复脚本从 MySQL 重建昵称集合、最近 200 条热消息、序号与计数，并输出差异。

## 3. Redis Key 清单

| Key | 类型 | TTL | 作用 | 是否可从 MySQL 重建 |
|---|---|---|---|---|
| `chat:nicknames` | Set | 无 | 昵称原子占位 | 是（accounts） |
| `chat:token:<token>` | String | 1800s 滑动 | 令牌 → 昵称 | 否（会话态） |
| `chat:session:<昵称>` | String | 1800s 滑动 | 单昵称会话锁 | 否（会话态） |
| `chat:messages:hot` | List | 无 | 最近 200 条热消息 | 是（messages 最近 200） |
| `chat:online` | Set | 无 | 在线昵称 | 否（在线态） |
| `chat:active` | Hash | 无 | 昵称 → 最近活跃秒 | 否（在线态） |
| `chat:dup:<昵称>:<hash>` | String | 120s | 重复内容限流 | 否（短期态） |
| `chat:message:seq` | String | 无 | 全局递增序号 | 是（MAX(seq)） |
| `chat:stats:sent` | String | 无 | 已接受消息计数 | 是（COUNT(*)） |
| `chat:archive:pending` | List | 无 | 待归档队列 | 否（仅在 Redis） |
| `chat:archive:processing` | List | 无 | 归档中队列 | 否（仅在 Redis） |

> `chat:session:<昵称>` 是在指导书六类 key 之外增加的第七类，用于保证“同一昵称并发登录只成功一次”。

Redis 配置：`maxmemory 128mb`、`maxmemory-policy volatile-lru`、`appendonly yes`、`appendfsync everysec`。只淘汰带 TTL 的会话/限流 key，不主动淘汰消息热区与归档队列。

## 4. MySQL 表结构

### accounts

| 字段 | 类型 | 说明 |
|---|---|---|
| id | BIGINT UNSIGNED PK | 自增 |
| nickname | VARCHAR(32) | **唯一索引** `uk_accounts_nickname` |
| created_at | DATETIME(3) | 创建时间 |
| last_login_at | DATETIME(3) | 最近登录 |
| status | TINYINT | 1 正常 |

### messages

| 字段 | 类型 | 说明 |
|---|---|---|
| id | BIGINT UNSIGNED PK | 历史分页游标 |
| idem_key | CHAR(36) | **唯一索引**，与 Redis 消息体共用 |
| nickname | VARCHAR(32) | 发送者 |
| content | VARCHAR(500) | 消息正文 |
| sent_at | DATETIME(3) | 服务端接受时间，索引 |
| archived_at | DATETIME(3) | 归档落库时间，用于统计归档时延 |
| seq | BIGINT UNSIGNED | 全局序号，与 nickname 组成复合索引 |

索引：`uk_messages_idem_key`、`idx_messages_sent_at`、`idx_messages_nickname_seq`。

### audit_logs

| 字段 | 类型 | 说明 |
|---|---|---|
| id | BIGINT UNSIGNED PK | 自增 |
| nickname | VARCHAR(32) | 昵称 |
| action | ENUM('login','logout') | 动作 |
| ip | VARCHAR(45) | IPv4 / IPv6 |
| created_at | DATETIME(3) | 时间 |

索引：`idx_audit_nickname_time (nickname, created_at)`。

两库之间不做外键，靠 `nickname` 逻辑关联；MySQL 是唯一权威源，Redis 均可重建（会话态与在线态除外）。

## 5. 一致性与故障分析

### 5.1 昵称唯一

- Redis `SADD` 负责第一道原子占位，避免并发穿透。
- MySQL 唯一索引负责最终裁决；Redis 被清空后，已注册用户仍可登录，不会产生第二行账号。
- 并发 10 次登录同一昵称的实测结果：1 次 200，9 次 409，账号表 1 行。

### 5.2 重复内容

- 限流 key 使用 `SET NX EX 120`，判定与写入是一条命令，不存在“先 GET 再 SET”的竞态。
- 并发 10 次发送相同内容实测：1 次 201，9 次 429。
- 重复内容限制与归档幂等键是两件事：前者限制 120 秒内相同正文，后者保证同一条消息不会被归档两次。

### 5.3 归档幂等

- Redis 消息体携带 `idem_key`，MySQL 唯一索引 + `INSERT IGNORE` 实现天然幂等。
- Worker 失败重试、进程重启回灌、人工重复投递都不会产生重复行。

### 5.4 允许丢失的时间窗

发送成功只代表消息已进入 Redis。若整个 Redis 在此之前丢失，消息会丢失；这是写后异步落库的固有代价。量化如下：

- Redis AOF `everysec`：操作系统崩溃最多丢约 1 秒写入。
- 正常运行时 `pending` 基本为 0，Worker 批量最多 50 条；实测归档 P95 为 70 ms。
- 50 人、每人 1 条/秒的极端写入下，1 秒 ≈ 50 条；加上正在处理的一批 ≤ 50 条，最坏约 100 条。
- 若只是 MySQL 停机：消息留在 `pending`，不丢失；实测恢复后 `pending=0` 且消息可查。
- 若只是 Flask 进程重启：Redis 中热区与 `pending` 保留，Worker 启动后继续归档。

### 5.5 旁路缓存的短暂不一致

- 热窗口在发送时同步写入，因此正常路径下最近 200 条不会读到旧数据。
- 若热窗口被清空且此时 `pending` 尚未归档，回源 MySQL 可能暂时缺少这部分消息，直到 Worker 落库。
- 规避：重建脚本在 `pending=0` 时执行；运维操作避免在积压时清空热区。N4 测试即在该前提下得到差异 0。

### 5.6 MySQL 降级

- 发送：不依赖 MySQL，继续 201。
- 最近消息：Redis 热区可读；热区为空且 MySQL 不可用时返回空列表并显示提示。
- 历史：返回 503 和友好提示，不影响实时聊天。
- 登录：已注册昵称在 Redis 中可降级登录；新昵称因无法落库被拒绝，避免产生不可恢复账号。
- 状态接口 `/api/status` 返回 `mysql=false` 与 banner，前端轮询展示。
- 恢复后 Worker 自动补写，无需人工干预。

## 6. 为什么不能只用 Redis

| 维度 | 只用 Redis | Redis + MySQL（本项目） |
|---|---|---|
| 昵称唯一 | Set 可判重，但无持久唯一约束；清空/淘汰后可能重复 | MySQL 唯一索引最终裁决 |
| 历史消息 | 全量常驻内存，成本随历史线性增长 | 磁盘存储，按主键游标分页 |
| 内存成本 | 50 人 × 每天 1 万条 × 约 1 KB ≈ 10 MB/天、300 MB/月、3.6 GB/年 | Redis 仅保留 200 条，约 200 KB |
| 重启恢复 | 依赖 RDB/AOF，仍有丢失窗口 | 权威数据在 MySQL，可重建 |
| 审计 | 无合适的关系查询与长期留存 | audit_logs 可检索 |
| 淘汰风险 | 内存上限触发淘汰可能丢历史 | 热区可重建，历史不受影响 |

结论：Redis 适合“最近、易失、高频”的热区与会话状态；MySQL 适合“权威、长期、可查询”的账号与历史。两者职责不能互换。

## 7. 重建与对账

```bash
# 从 MySQL 重建 Redis（会话会被清空，用户需重新登录）
python scripts/rebuild_redis.py --flush

# 只对账，不重建
python scripts/reconcile.py
```

对账内容：

1. `accounts` 与 `chat:nicknames` 集合差异；
2. MySQL 最近 200 条与 `chat:messages:hot` 的 `idem_key` 差异；
3. `chat:stats:sent` 与 `COUNT(messages) + pending + processing` 的计数差异。

实测 1356 条消息、16 个账号：昵称差异 0、热消息差异 0、计数差异 0。

## 8. 运行参数

| 参数 | 默认值 | 说明 |
|---|---|---|
| `SESSION_TTL_SECONDS` | 1800 | 30 分钟滑动过期 |
| `ONLINE_TIMEOUT_SECONDS` | 600 | 10 分钟无活动下线 |
| `HOT_LIMIT` | 200 | 热窗口上限 |
| `PAGE_SIZE` | 20 | 历史每页条数 |
| `DUP_WINDOW_SECONDS` | 120 | 重复内容窗口 |
| `MAX_CONTENT` | 500 | 单条消息上限 |
| `MAX_NICKNAME` | 32 | 昵称上限 |
| `ARCHIVE_BATCH` | 50 | 单批归档条数 |
