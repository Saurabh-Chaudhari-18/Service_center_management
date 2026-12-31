"""Password and PIN guessing stays limited, even while Redis is down."""
import pytest
from rest_framework.throttling import ScopedRateThrottle, SimpleRateThrottle

from core.throttling import FailureLimiter, ThrottleCache, throttle_cache

pytestmark = pytest.mark.django_db


@pytest.fixture
def broken_redis(settings):
    settings.CACHES = {
        **settings.CACHES,
        'throttle': {
            'BACKEND': 'django_redis.cache.RedisCache',
            'LOCATION': 'redis://127.0.0.1:1/0',
            'OPTIONS': {'SOCKET_CONNECT_TIMEOUT': 1},
        },
    }


def test_all_throttles_use_the_resilient_cache():
    assert SimpleRateThrottle.cache is throttle_cache
    assert ScopedRateThrottle().cache is throttle_cache


def test_counts_survive_a_redis_failure(broken_redis):
    cache = ThrottleCache()
    cache.set('key', [1, 2], 60)
    assert cache.get('key', []) == [1, 2]


def test_password_guessing_is_paused_for_that_login_only(api_client, owner, technician, broken_redis, monkeypatch):
    monkeypatch.setattr('core.throttling.throttle_cache', ThrottleCache())

    def login(user, password, address='1.1.1.1'):
        return api_client.post(
            '/api/auth/token/', {'email': user.email, 'password': password},
            format='json', HTTP_X_FORWARDED_FOR=address,
        ).status_code

    # Changing address does not help.
    assert [login(owner, 'wrong', f'1.1.1.{n}') for n in range(10)] == [401] * 10
    assert login(owner, 'testpass123') == 429
    assert login(technician, 'testpass123') == 200


def test_a_correct_password_clears_earlier_mistakes(api_client, owner, monkeypatch):
    # Leaves only the per-login limit; the general one allows 10 logins a minute.
    monkeypatch.setattr(SimpleRateThrottle, 'allow_request', lambda *args: True)
    def login(password):
        return api_client.post(
            '/api/auth/token/', {'email': owner.email, 'password': password}, format='json',
        ).status_code
    for _ in range(2):
        for _ in range(9):
            assert login('wrong') == 401
        assert login('testpass123') == 200


def test_tracking_pin_guessing_is_paused(api_client, job, monkeypatch):
    monkeypatch.setattr(SimpleRateThrottle, 'allow_request', lambda *args: True)
    url = f'/api/jobs/public/track/{job.job_number}/'
    right = {'phone': job.customer.mobile, 'pin': job.tracking_pin}
    wrong = {**right, 'pin': '0000' if job.tracking_pin != '0000' else '0001'}
    assert [api_client.get(url, right).status_code for _ in range(12)] == [200] * 12
    assert [api_client.get(url, wrong).status_code for _ in range(10)] == [404] * 10
    assert api_client.get(url, right).status_code == 429


def test_failures_expire(monkeypatch):
    limiter = FailureLimiter('test', limit=1, seconds=60)
    limiter.record_failure('x')
    now = __import__('time').time()
    monkeypatch.setattr('core.throttling.time.time', lambda: now + 61)
    limiter.check('x')
