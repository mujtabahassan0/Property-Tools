from django.urls import path, include
from rest_framework.routers import DefaultRouter
from .views import (
    MultiPropertyLoanViewSet,
    MultiPropertyLoanAllocationViewSet,
    AmortizationEntryViewSet
)

router = DefaultRouter()
router.register(r'loans', MultiPropertyLoanViewSet, basename='loan')
router.register(r'allocations', MultiPropertyLoanAllocationViewSet, basename='allocation')
router.register(r'amortization', AmortizationEntryViewSet, basename='amortization')

urlpatterns = [
    path('', include(router.urls)),
] 