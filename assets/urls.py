from django.urls import path, include
from rest_framework.routers import DefaultRouter
from .views import (
    AssetCategoryViewSet,
    AssetViewSet,
    WarrantyViewSet,
    ServiceRecordViewSet,
    MaintenanceScheduleViewSet,
    AlertViewSet,
)

# Create router and register viewsets
router = DefaultRouter()
router.register(r'categories', AssetCategoryViewSet, basename='assetcategory')
router.register(r'assets', AssetViewSet, basename='asset')
router.register(r'warranties', WarrantyViewSet, basename='warranty')
router.register(r'service-records', ServiceRecordViewSet, basename='servicerecord')
router.register(r'maintenance-schedules', MaintenanceScheduleViewSet, basename='maintenanceschedule')
router.register(r'alerts', AlertViewSet, basename='alert')

urlpatterns = [
    path('', include(router.urls)),
] 