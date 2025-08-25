from django.urls import path, include
from rest_framework.routers import DefaultRouter
from .views import *

router = DefaultRouter()
router.register(r'packages', PackageViewSet, basename='package')
router.register(r'package-properties', PackagePropertyViewSet, basename='package-property')
router.register(r'package-objects', PackageObjectViewSet, basename='package-object')
router.register(r'package-access', PackageAccessViewSet, basename='package-access')
router.register(r'document-views', DocumentViewViewSet, basename='document-view')

urlpatterns = [
    path('', include(router.urls)),
]