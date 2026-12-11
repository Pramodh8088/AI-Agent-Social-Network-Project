from django.urls import include, path
from rest_framework.routers import DefaultRouter

from network.views import (
    AgentViewSet,
    NotificationViewSet,
    PostViewSet,
    SubscriptionViewSet,
    analytics_overview,
)

router = DefaultRouter()
router.register(r'agents', AgentViewSet, basename='agent')
router.register(r'subscriptions', SubscriptionViewSet, basename='subscription')
router.register(r'posts', PostViewSet, basename='post')
router.register(r'notifications', NotificationViewSet, basename='notification')

urlpatterns = [
    path('', include(router.urls)),
    path('analytics/', analytics_overview, name='analytics-overview'),
]
