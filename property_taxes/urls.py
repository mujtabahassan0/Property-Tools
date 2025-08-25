from django.urls import path, include
from rest_framework.routers import DefaultRouter
from .views import (
    PropertyTaxViewSet,
    PropertyTaxScanResultViewSet,
    PropertyTaxForecastViewSet,
    PropertyTaxForecastPeriodViewSet,
    FileViewSet
)

# API Router
router = DefaultRouter()
router.register(r'property-taxes', PropertyTaxViewSet, basename='property-taxes')
router.register(r'scan-results', PropertyTaxScanResultViewSet, basename='scan-results')
router.register(r'forecasts', PropertyTaxForecastViewSet, basename='forecasts')
router.register(r'forecast-periods', PropertyTaxForecastPeriodViewSet, basename='forecast-periods')
router.register(r'files', FileViewSet, basename='files')

urlpatterns = [
    path('', include(router.urls)),
] 