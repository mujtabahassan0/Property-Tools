from django.urls import path, include
from rest_framework.routers import DefaultRouter
from .views import (
    ForecastTemplateViewSet,
    LeaseForecastViewSet,
    InsuranceForecastViewSet,
    PropertyTaxForecastViewSet,
    AssociationFeeForecastViewSet,
    ServiceForecastViewSet,
    DefaultForecastViewSet
)

router = DefaultRouter()
router.register(r'templates', ForecastTemplateViewSet, basename='forecast-template')
router.register(r'lease-forecasts', LeaseForecastViewSet, basename='lease-forecast')
router.register(r'insurance-forecasts', InsuranceForecastViewSet, basename='insurance-forecast')
router.register(r'property-tax-forecasts', PropertyTaxForecastViewSet, basename='property-tax-forecast')
router.register(r'association-fee-forecasts', AssociationFeeForecastViewSet, basename='association-fee-forecast')
router.register(r'service-forecasts', ServiceForecastViewSet, basename='service-forecast')


urlpatterns = [
    path('', include(router.urls)),
    path('default-forecast/', DefaultForecastViewSet.as_view({'get': 'list', 'put': 'set_default', 'patch': 'set_default'})),
    path('templates/<int:pk>/detailed/', ForecastTemplateViewSet.as_view({'get': 'detailed'}), name='forecast-template-detailed'),
]
