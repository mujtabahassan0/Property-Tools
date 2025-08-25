from django.urls import path, include
from rest_framework.routers import DefaultRouter
from .views import (
    AccountViewSet,
    BankAccountViewSet,
    TransactionViewSet,
    FinancialForecastViewSet,
    GeneralLedgerEntryViewSet,
    BatchViewSet
)
from .admin_views import generate_payment_schedules, generate_payment_events

router = DefaultRouter()
router.register(r'accounts', AccountViewSet, basename='account')
router.register(r'bank-accounts', BankAccountViewSet, basename='bank-account')
router.register(r'transactions', TransactionViewSet, basename='transaction')
router.register(r'forecasts', FinancialForecastViewSet, basename='forecast')
router.register(r'general-ledger', GeneralLedgerEntryViewSet, basename='general-ledger')
router.register(r'batches', BatchViewSet, basename='batch')

urlpatterns = router.urls

urlpatterns = [
    path('', include(router.urls)),
    # Admin endpoints for migration
    path('admin/generate-payment-schedules/', generate_payment_schedules, name='generate-payment-schedules'),
    path('admin/generate-all-events/', generate_payment_events, name='generate-all-events'),
] 