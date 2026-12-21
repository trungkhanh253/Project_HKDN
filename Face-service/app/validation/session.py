"""Short-lived, single-use challenges. No frames or templates stored."""
import secrets
import time
from threading import Lock

import numpy as np

from ..matching import cosine_similarity


class Challenges:
    def __init__(self, ttl: int, limit: int):
        self.ttl = ttl
        self.limit = limit
        self.pending: dict[str, tuple[float, int]] = {}
        self.lock = Lock()

    def begin(self) -> tuple[str, int]:
        with self.lock:
            now = time.monotonic()
            self.pending = {k: v for k, v in self.pending.items() if v[0] > now}
            if len(self.pending) >= self.limit:
                raise OverflowError
            token = secrets.token_urlsafe(32)
            direction = secrets.choice((-1, 1))
            self.pending[token] = (now + self.ttl, direction)
            return token, direction

    def consume(self, token: str) -> int | None:
        with self.lock:
            item = self.pending.pop(token, None)
        return item[1] if item and time.monotonic() < item[0] else None


def continuous(vectors: list[np.ndarray], offsets: list[float], direction: int,
               minimum: float, turn: float) -> bool:
    """Neutral, requested horizontal movement, neutral. Offsets in eye distances."""
    return (len(vectors) == len(offsets) == 3
            and abs(offsets[0]) <= turn / 2 and abs(offsets[2]) <= turn / 2
            and direction * offsets[1] >= turn
            and all(cosine_similarity(vectors[0], v) >= minimum for v in vectors[1:]))
