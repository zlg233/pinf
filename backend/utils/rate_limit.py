"""轻量级线程安全内存滑动窗口限流器（零外部依赖）。"""

from __future__ import annotations

from collections import deque
import math
import threading
import time
from flask import current_app, request

_LOCK = threading.Lock()
_BUCKETS: dict[tuple[str, str], deque[float]] = {}
_LAST_SWEEP = 0.0
_SWEEP_INTERVAL_SECONDS = 300.0


def clear_rate_limits() -> None:
    """清空所有限流计数（供测试使用）。"""
    global _LAST_SWEEP
    with _LOCK:
        _BUCKETS.clear()
        _LAST_SWEEP = 0.0


def get_client_ip() -> str:
    """提取客户端 IP（优先读取反代传递的 X-Forwarded-For 首跳）。"""
    xff = (request.headers.get("X-Forwarded-For") or "").strip()
    if xff:
        first = xff.split(",")[0].strip()
        if first:
            return first
    return (request.remote_addr or "unknown").strip()


def _is_enabled() -> bool:
    cfg = current_app.config
    if "RATE_LIMIT_ENABLED" in cfg:
        return bool(cfg["RATE_LIMIT_ENABLED"])
    # 默认生产开启；单测环境按需显式开启，避免影响无关功能测试
    return not bool(cfg.get("TESTING", False))


def check_rate_limit(scope: str, key: str, max_attempts: int, window_seconds: int) -> tuple[bool, int]:
    """检查并记录一次访问，返回 (是否放行, 需等待秒数)。"""
    if not _is_enabled() or max_attempts <= 0 or window_seconds <= 0:
        return True, 0

    now = time.monotonic()
    cutoff = now - window_seconds
    bucket_key = (scope, str(key))

    with _LOCK:
        global _LAST_SWEEP
        if now - _LAST_SWEEP > _SWEEP_INTERVAL_SECONDS:
            stale_keys = [k for k, q in _BUCKETS.items() if not q or q[-1] < now - 3600]
            for k in stale_keys:
                _BUCKETS.pop(k, None)
            _LAST_SWEEP = now

        bucket = _BUCKETS.get(bucket_key)
        if bucket is None:
            bucket = deque()
            _BUCKETS[bucket_key] = bucket

        while bucket and bucket[0] <= cutoff:
            bucket.popleft()

        if len(bucket) >= max_attempts:
            retry_after = max(1, int(math.ceil(bucket[0] + window_seconds - now)))
            return False, retry_after

        bucket.append(now)
        return True, 0
