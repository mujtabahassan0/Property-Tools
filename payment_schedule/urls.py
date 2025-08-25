from django.urls import path, include
from rest_framework.routers import DefaultRouter
from .views import PaymentScheduleViewSet, PaymentScheduleTemplateViewSet

router = DefaultRouter()
router.register(r'schedules', PaymentScheduleViewSet, basename='paymentschedule')
router.register(r'templates', PaymentScheduleTemplateViewSet, basename='paymentscheduletemplate')

urlpatterns = [
    path('', include(router.urls)),
] 