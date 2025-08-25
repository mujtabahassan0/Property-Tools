from django.urls import path, include
from rest_framework.routers import DefaultRouter
from rest_framework_simplejwt.views import TokenRefreshView
from .views import (
    UserSignUpAPIView,
    UserLoginAPIView,
    AccountViewSet,
    UserSettingsViewSet,
    UserDetailViewSet
)

router = DefaultRouter()
router.register(r'sign-up', UserSignUpAPIView, basename='sign-up')
router.register(r'login', UserLoginAPIView, basename='login')
router.register(r'accounts', AccountViewSet, basename='account')
router.register(r'settings', UserSettingsViewSet, basename='settings')
router.register(r'user', UserDetailViewSet, basename='user')

urlpatterns = [
    path('', include(router.urls)),
]