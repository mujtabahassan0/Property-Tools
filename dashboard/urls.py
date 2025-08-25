from django.urls import path, include
from rest_framework.routers import DefaultRouter
from .views import DashboardViewSet, DashboardMetricViewSet, DashboardWidgetViewSet, DashboardFilterViewSet

router = DefaultRouter()
router.register(r'', DashboardViewSet, basename='dashboard')
router.register(r'metrics', DashboardMetricViewSet, basename='dashboard-metrics')
router.register(r'widgets', DashboardWidgetViewSet, basename='dashboard-widgets')
router.register(r'filters', DashboardFilterViewSet, basename='dashboard-filters')

urlpatterns = [
    path('', include(router.urls)),
]
