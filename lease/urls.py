from django.urls import path, include
from rest_framework.routers import DefaultRouter
from .views import LeaseViewSet, DefaultLeaseViewSet

router = DefaultRouter()
router.register(r'lease', LeaseViewSet, basename='lease')
router.register(r'default-lease', DefaultLeaseViewSet, basename='default-lease')

urlpatterns = [
    path('', include(router.urls)),
    # Lease file URLs
    path('lease/lease/<int:pk>/delete_lease_file/<int:file_id>/', LeaseViewSet.as_view({'delete': 'delete_lease_file'})),
    path('lease/lease/<int:pk>/view_doc/<int:file_id>/', LeaseViewSet.as_view({'get': 'view_doc'})),
    # Lease forecast URLs
    path('lease/lease/<int:pk>/add_forecast/', LeaseViewSet.as_view({'post': 'add_forecast'})),
    path('lease/lease/<int:pk>/create_forecast/', LeaseViewSet.as_view({'post': 'create_forecast'})),
    path('lease/lease/<int:pk>/view_forecasts/', LeaseViewSet.as_view({'get': 'view_forecasts'})),
    path('lease/lease/<int:pk>/view_forecast/<int:forecast_id>/', LeaseViewSet.as_view({'get': 'view_forecast'})),
    path('lease/lease/<int:pk>/check_forecast/', LeaseViewSet.as_view({'get': 'check_forecast'})),
    path('lease/lease/<int:pk>/delete_forecast/<int:forecast_id>/', LeaseViewSet.as_view({'delete': 'delete_forecast'})),
] 