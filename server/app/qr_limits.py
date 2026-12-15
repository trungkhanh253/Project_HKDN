"""Independent shared counters survive rolled-back/rejected biometric requests."""
import hashlib
import os
from functools import lru_cache
from flask import current_app
import redis


@lru_cache(maxsize=2)
def _connection(url):
    return redis.from_url(url, socket_timeout=1, socket_connect_timeout=1)


def available():
    adapter = current_app.extensions.get("qr_rate_limiter")
    if adapter is not None:
        return adapter.available() is True
    url = os.environ.get("REDIS_URL")
    if not url:
        return False
    try:
        return _connection(url).ping() is True
    except redis.RedisError:
        return False


def allow(action, actor, scope, maximum):
    key = "qr_limit:"+hashlib.sha256((action+"\n"+actor+"\n"+scope).encode()).hexdigest()
    adapter = current_app.extensions.get("qr_rate_limiter")
    if adapter is not None:
        return adapter.allow(key, maximum, 60) is True
    url = os.environ.get("REDIS_URL")
    if not url:
        return False
    try:
        count = _connection(url).eval("local n=redis.call('INCR',KEYS[1]); if n==1 then redis.call('EXPIRE',KEYS[1],ARGV[1]) end; return n", 1, key, 60)
        return type(count) is int and count <= maximum
    except redis.RedisError:
        return False
