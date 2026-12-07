import json
import re
import threading
import time
from datetime import datetime

import pymysql
import redis

from ..config import settings
from ..extensions import get_redis, mysql_cursor
from . import keys

_ISO_RE = re.compile(r"^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}\.\d{3}$")


def _parse_sent_at(value: str) -> datetime:
    if value and _ISO_RE.match(value):
        return datetime.strptime(value, "%Y-%m-%d %H:%M:%S.%f")
    return datetime.now()


class ArchiveWorker(threading.Thread):
    """Redis -> MySQL 批量幂等归档，失败自动重试。"""

    def __init__(self):
        super().__init__(daemon=True, name="archive-worker")
        self.stop_event = threading.Event()
        self.archived = 0
        self.failed = 0
        self.last_error: str | None = None
        self.last_batch_at: str | None = None
        self.last_latency_ms: int | None = None

    def stop(self) -> None:
        self.stop_event.set()

    def snapshot(self) -> dict:
        return {
            "running": self.is_alive() and not self.stop_event.is_set(),
            "archived": self.archived,
            "failed": self.failed,
            "last_error": self.last_error,
            "last_batch_at": self.last_batch_at,
            "last_latency_ms": self.last_latency_ms,
        }

    def _requeue_processing(self) -> None:
        r = get_redis()
        while True:
            try:
                item = r.rpoplpush(keys.PROCESSING, keys.PENDING)
            except redis.RedisError:
                return
            if not item:
                return

    def _insert_batch(self, messages: list[dict]) -> None:
        values = [
            (
                item["idem_key"],
                item["nickname"],
                item["content"],
                _parse_sent_at(item.get("sent_at", "")),
                int(item.get("seq") or 0),
            )
            for item in messages
        ]
        with mysql_cursor(commit=True) as cur:
            cur.executemany(
                "INSERT IGNORE INTO messages (idem_key, nickname, content, sent_at, seq) "
                "VALUES (%s, %s, %s, %s, %s)",
                values,
            )

    def _remove_batch(self, raw_items: list[str]) -> None:
        r = get_redis()
        for raw in raw_items:
            try:
                r.lrem(keys.PROCESSING, 1, raw)
            except redis.RedisError:
                return

    def _requeue_batch(self, raw_items: list[str]) -> None:
        r = get_redis()
        for raw in raw_items:
            try:
                r.lrem(keys.PROCESSING, 1, raw)
                r.lpush(keys.PENDING, raw)
            except redis.RedisError:
                return

    def run(self) -> None:
        r = get_redis()
        self._requeue_processing()
        while not self.stop_event.is_set():
            try:
                first = r.brpoplpush(
                    keys.PENDING,
                    keys.PROCESSING,
                    timeout=settings.ARCHIVE_BLOCK_SECONDS,
                )
            except redis.RedisError as exc:
                self.last_error = f"redis: {exc}"
                self.stop_event.wait(1)
                continue
            if not first:
                continue

            batch = [first]
            try:
                while len(batch) < settings.ARCHIVE_BATCH:
                    item = r.rpoplpush(keys.PENDING, keys.PROCESSING)
                    if item is None:
                        break
                    batch.append(item)
            except redis.RedisError:
                pass

            messages = []
            bad_items = []
            for raw in batch:
                try:
                    messages.append(json.loads(raw))
                except (TypeError, ValueError):
                    bad_items.append(raw)
            if bad_items:
                self.failed += len(bad_items)
                self.last_error = "丢弃无法解析的归档消息"
                self._remove_batch(bad_items)

            if not messages:
                continue

            try:
                self._insert_batch(messages)
            except pymysql.MySQLError as exc:
                self.failed += len(messages)
                self.last_error = f"mysql: {exc}"
                self._requeue_batch([raw for raw in batch if raw not in bad_items])
                self.stop_event.wait(2)
                continue
            except (KeyError, TypeError, ValueError) as exc:
                self.failed += len(messages)
                self.last_error = f"bad message: {exc}"
                self._remove_batch([raw for raw in batch if raw not in bad_items])
                continue

            self._remove_batch([raw for raw in batch if raw not in bad_items])
            self.archived += len(messages)
            self.last_batch_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            newest = max(messages, key=lambda item: item.get("seq") or 0)
            try:
                sent_at = _parse_sent_at(newest.get("sent_at", ""))
                self.last_latency_ms = int((datetime.now() - sent_at).total_seconds() * 1000)
            except ValueError:
                self.last_latency_ms = None
