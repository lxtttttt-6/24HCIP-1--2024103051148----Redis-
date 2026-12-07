PREFIX = "chat:"

# 可重建 / 易失状态 key 清单，docs/architecture.md 中同步登记
NICKNAMES = f"{PREFIX}nicknames"            # Set   昵称原子占位
HOT = f"{PREFIX}messages:hot"               # List  最近 200 条热消息
ONLINE = f"{PREFIX}online"                  # Set   在线昵称
ACTIVE = f"{PREFIX}active"                  # Hash  昵称 -> 最近活跃时间戳
SEQ = f"{PREFIX}message:seq"                # String 全局消息序号
SENT = f"{PREFIX}stats:sent"                # String 已接受消息计数
PENDING = f"{PREFIX}archive:pending"        # List  待归档队列
PROCESSING = f"{PREFIX}archive:processing"  # List  归档中的消息


def token_key(token: str) -> str:
    return f"{PREFIX}token:{token}"


def session_key(nickname: str) -> str:
    return f"{PREFIX}session:{nickname}"


def dup_key(nickname: str, content_hash: str) -> str:
    return f"{PREFIX}dup:{nickname}:{content_hash}"
