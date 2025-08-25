from django.urls import path, include
from rest_framework.routers import DefaultRouter
from .views import (
    AssociationFeeViewSet,
    AssociationPaymentViewSet,
    AssociationScanResultViewSet
)

router = DefaultRouter()
router.register(r'fees', AssociationFeeViewSet, basename='association-fee')
router.register(r'payments', AssociationPaymentViewSet, basename='association-payment')
router.register(r'scan-results', AssociationScanResultViewSet, basename='association-scan-result')

urlpatterns = [
    path('', include(router.urls)),
]
