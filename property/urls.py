from django.urls import path, include
from rest_framework.routers import DefaultRouter
from . import views

app_name = 'property'

# Create a router and register our viewsets with it
router = DefaultRouter()
router.register(r'properties', views.PropertyViewSet, basename='property')
router.register(r'scans', views.PropertyScanViewSet, basename='scan')
router.register(r'images', views.PropertyImageViewSet, basename='image')

# API endpoints
urlpatterns = [
    path('', include(router.urls)),
] 