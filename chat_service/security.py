"""Extrait de Phnx : limite de débit (seule partie utilisée par le RAG)."""
import time
from collections import OrderedDict


class RateLimiter:
    """Seau à jetons par clé."""
    def __init__(self, rate, burst, max_keys=20000):
        self.rate, self.burst, self.max_keys, self._b = rate, burst, max_keys, OrderedDict()

    def _bucket(self, key):
        now = time.monotonic(); b = self._b.get(key)
        if b is None:
            b = self._b[key] = [self.burst, now]
            if len(self._b) > self.max_keys:
                self._b.popitem(last=False)
        else:
            self._b.move_to_end(key); b[0] = min(self.burst, b[0] + (now - b[1]) * self.rate); b[1] = now
        return b

    def allow(self, key, cost=1.0):
        b = self._bucket(key)
        if b[0] < cost:
            return False
        b[0] -= cost
        return True

    def retry_after(self, key, cost=1.0):
        return max(1, int((cost - self._bucket(key)[0]) / self.rate) + 1)
