"""Rate limiting that keeps working when Redis does not."""

import hashlib
import logging
import time

from django.conf import settings
from django.core.cache import caches
from django.core.cache.backends.locmem import LocMemCache
from rest_framework.exceptions import Throttled

logger = logging.getLogger(__name__)


class ThrottleCache:
    """
    Stores request counts in Redis, or in this process while Redis is down.

    The default cache hides Redis errors, so counts were silently lost and
    nothing was ever limited. Counting per process is less exact, but it still
    stops password and PIN guessing.
    """
    RETRY_SECONDS = 60

    def __init__(self):
        self._local = LocMemCache('throttle-fallback', {'OPTIONS': {'MAX_ENTRIES': 20000}})
        self._retry_at = 0

    def _call(self, method, *args):
        if time.monotonic() >= self._retry_at:
            alias = 'throttle' if 'throttle' in settings.CACHES else 'default'
            try:
                return getattr(caches[alias], method)(*args)
            except Exception:
                logger.warning('Throttle cache unavailable; counting in memory.', exc_info=True)
                self._retry_at = time.monotonic() + self.RETRY_SECONDS
        return getattr(self._local, method)(*args)

    def get(self, key, default=None):
        return self._call('get', key, default)

    def set(self, key, value, timeout=None):
        return self._call('set', key, value, timeout)

    def delete(self, key):
        return self._call('delete', key)


throttle_cache = ThrottleCache()


class FailureLimiter:
    """
    Pause guessing against one target, such as a login email or a job number.

    Per-address limits alone can be avoided by changing address. Only failures
    count, so normal use is never slowed down.
    """

    def __init__(self, scope, limit, seconds):
        self.scope, self.limit, self.seconds = scope, limit, seconds

    def _key(self, target):
        digest = hashlib.sha256(str(target).strip().lower().encode()).hexdigest()
        return f'failures:{self.scope}:{digest}'

    def _recent(self, target):
        start = time.time() - self.seconds
        return [moment for moment in throttle_cache.get(self._key(target), []) if moment > start]

    def check(self, target):
        recent = self._recent(target)
        if len(recent) >= self.limit:
            raise Throttled(wait=recent[0] + self.seconds - time.time())

    def record_failure(self, target):
        throttle_cache.set(self._key(target), [*self._recent(target), time.time()], self.seconds)

    def reset(self, target):
        throttle_cache.delete(self._key(target))


login_failures = FailureLimiter('login', limit=10, seconds=15 * 60)
tracking_failures = FailureLimiter('tracking', limit=10, seconds=60 * 60)
