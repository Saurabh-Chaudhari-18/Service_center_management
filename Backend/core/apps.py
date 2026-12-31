from django.apps import AppConfig


class CoreConfig(AppConfig):
    default_auto_field = 'django.db.models.BigAutoField'
    name = 'core'

    def ready(self):
        from rest_framework.throttling import SimpleRateThrottle
        from core.throttling import throttle_cache
        # Set on the base class so that every throttle, now and later, is covered.
        SimpleRateThrottle.cache = throttle_cache
