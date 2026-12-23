"""
Core URL configuration.
"""

from django.urls import path, include
from rest_framework.routers import DefaultRouter
from tenancy.views import OrganizationViewSet, BranchViewSet
from identity.views import UserViewSet, RoleListView
from platform_health.views import HealthCheckView
from core.feature_views import FeatureSwitchView

app_name = 'core'

router = DefaultRouter()
router.register(r'organizations', OrganizationViewSet, basename='organization')
router.register(r'branches', BranchViewSet, basename='branch')
router.register(r'users', UserViewSet, basename='user')

urlpatterns = [
    path('', include(router.urls)),
    path('feature-switches/', FeatureSwitchView.as_view(), name='feature-switches'),
    path('roles/', RoleListView.as_view(), name='role-list'),
    path('healthz/', HealthCheckView.as_view(), name='healthz'),
]
