from __future__ import annotations

import hashlib
import logging
import os

from redis import Redis
from redis.exceptions import RedisError


logger = logging.getLogger("uvicorn.error")


class RedisAskCache:
    def __init__(self) -> None:
        redis_url = os.environ.get("REDIS_URL", "").strip()
        self.ttl_seconds = int(os.environ.get("ASK_CACHE_TTL_SECONDS", "3600"))
        self.version = os.environ.get("ASK_CACHE_VERSION", "v1")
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
        return self.client is not None and self.ttl_seconds > 0

    def make_key(self, namespace: str, question: str, top_k: int) -> str:
        normalized_question = " ".join(question.split()).casefold()
        raw_key = f"{self.version}\n{namespace}\n{top_k}\n{normalized_question}"
        digest = hashlib.sha256(raw_key.encode("utf-8")).hexdigest()
        return f"vbpl:ask:{digest}"

    def get(self, key: str) -> str | None:
        if not self.enabled:
            return None
        try:
            return self.client.get(key)
        except RedisError as exc:
            logger.warning("event=ask_cache_get_error error=%s", exc)
            return None

    def set(self, key: str, value: str) -> None:
        if not self.enabled:
            return
        try:
            self.client.setex(key, self.ttl_seconds, value)
        except RedisError as exc:
            logger.warning("event=ask_cache_set_error error=%s", exc)
