from __future__ import annotations

import json
import logging
import os
from dataclasses import asdict, dataclass

from redis import Redis
from redis.exceptions import RedisError


logger = logging.getLogger("uvicorn.error")


@dataclass(frozen=True)
class ConversationTurn:
    question: str
    answer: str


class RedisConversationMemory:
    def __init__(self) -> None:
        redis_url = os.environ.get("REDIS_URL", "").strip()
        self.ttl_seconds = int(os.environ.get("CONVERSATION_MEMORY_TTL_SECONDS", "86400"))
        self.max_turns = int(os.environ.get("CONVERSATION_MEMORY_MAX_TURNS", "8"))
        self.version = os.environ.get("CONVERSATION_MEMORY_VERSION", "v1")
        timeout_seconds = float(os.environ.get("REDIS_SOCKET_TIMEOUT_SECONDS", "1.5"))
        self.client = (
            Redis.from_url(
                redis_url,
                decode_responses=True,
                socket_connect_timeout=timeout_seconds,
                socket_timeout=timeout_seconds,
            )
            if redis_url
            else None
        )

    @property
    def enabled(self) -> bool:
        return self.client is not None and self.ttl_seconds > 0 and self.max_turns > 0

    def get(self, session_id: str) -> list[ConversationTurn]:
        if not self.enabled:
            return []
        try:
            rows = self.client.lrange(self._key(session_id), 0, -1)
            return [ConversationTurn(**json.loads(row)) for row in rows]
        except (RedisError, TypeError, ValueError) as exc:
            logger.warning("event=conversation_memory_get_error error=%s", exc)
            return []

    def append(self, session_id: str, turn: ConversationTurn) -> None:
        if not self.enabled:
            return
        key = self._key(session_id)
        try:
            pipeline = self.client.pipeline()
            pipeline.rpush(key, json.dumps(asdict(turn), ensure_ascii=False))
            pipeline.ltrim(key, -self.max_turns, -1)
            pipeline.expire(key, self.ttl_seconds)
            pipeline.execute()
        except RedisError as exc:
            logger.warning("event=conversation_memory_append_error error=%s", exc)

    def clear(self, session_id: str) -> bool:
        if not self.enabled:
            return False
        try:
            return bool(self.client.delete(self._key(session_id)))
        except RedisError as exc:
            logger.warning("event=conversation_memory_clear_error error=%s", exc)
            return False

    def _key(self, session_id: str) -> str:
        return f"vbpl:conversation:{self.version}:{session_id}"
