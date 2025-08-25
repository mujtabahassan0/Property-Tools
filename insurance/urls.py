from django.urls import path, include
from rest_framework.routers import DefaultRouter
from .views import InsuranceViewSet

router = DefaultRouter()
router.register(r'insurance', InsuranceViewSet, basename='insurance')

urlpatterns = [
    path('', include(router.urls)),
    path('insurance/<int:pk>/delete_policy_doc/<int:file_id>/', InsuranceViewSet.as_view({'delete': 'delete_policy_doc'})),
    path('insurance/<int:pk>/check_forecast/', InsuranceViewSet.as_view({'get': 'check_forecast'})),
    path('insurance/<int:pk>/create_forecast/', InsuranceViewSet.as_view({'post': 'create_forecast'})),
    path('insurance/<int:pk>/list_forecasts/', InsuranceViewSet.as_view({'get': 'list_forecasts'})),
    path('insurance/<int:pk>/delete_forecast/<int:forecast_id>/', InsuranceViewSet.as_view({'delete': 'delete_forecast'})),
] 