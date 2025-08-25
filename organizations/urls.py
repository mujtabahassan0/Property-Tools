from django.urls import path, include
from rest_framework.routers import DefaultRouter
from .views import (
    EntityTypeViewSet,
    OrganizationViewSet,
    PropertyOrganizationViewSet,
    OrganizationDeadlineViewSet,
    OrganizationAlertViewSet,
    OrganizationFileRelationViewSet,
    OrganizationScanResultViewSet,
    OrganizationDashboardView
)

# Create router and register viewsets
router = DefaultRouter()
router.register(r'entity-types', EntityTypeViewSet, basename='entitytype')
router.register(r'organizations', OrganizationViewSet, basename='organization')
router.register(r'property-assignments', PropertyOrganizationViewSet, basename='propertyorganization')
router.register(r'deadlines', OrganizationDeadlineViewSet, basename='organizationdeadline')
router.register(r'alerts', OrganizationAlertViewSet, basename='organizationalert')
router.register(r'files', OrganizationFileRelationViewSet, basename='organizationfilerelation')
router.register(r'scan-results', OrganizationScanResultViewSet, basename='organizationscanresult')
router.register(r'dashboard', OrganizationDashboardView, basename='organizationdashboard')

app_name = 'organizations'

urlpatterns = [
    # API endpoints
    path('api/', include(router.urls)),
    
    # Additional custom endpoints
    path('api/organizations/<uuid:pk>/with-deadlines/', 
         OrganizationViewSet.as_view({'get': 'with_deadlines'}), 
         name='organization-with-deadlines'),
    
    path('api/organizations/<uuid:pk>/with-properties/', 
         OrganizationViewSet.as_view({'get': 'with_properties'}), 
         name='organization-with-properties'),
    
    path('api/organizations/<uuid:pk>/with-files/', 
         OrganizationViewSet.as_view({'get': 'with_files'}), 
         name='organization-with-files'),
    
    path('api/organizations/stats/', 
         OrganizationViewSet.as_view({'get': 'stats'}), 
         name='organization-stats'),
    
    path('api/bulk-property-assignment/', 
         OrganizationViewSet.as_view({'post': 'bulk_property_assignment'}), 
         name='organization-bulk-property-assignment'),
    
    path('api/deadlines/stats/', 
         OrganizationDeadlineViewSet.as_view({'get': 'stats'}), 
         name='deadline-stats'),
    
    path('api/deadlines/bulk-create/', 
         OrganizationDeadlineViewSet.as_view({'post': 'bulk_create'}), 
         name='deadline-bulk-create'),
    
    path('api/deadlines/<uuid:pk>/mark-completed/', 
         OrganizationDeadlineViewSet.as_view({'post': 'mark_completed'}), 
         name='deadline-mark-completed'),
    
    path('api/alerts/<uuid:pk>/mark-read/', 
         OrganizationAlertViewSet.as_view({'post': 'mark_read'}), 
         name='alert-mark-read'),
    
    path('api/alerts/<uuid:pk>/dismiss/', 
         OrganizationAlertViewSet.as_view({'post': 'dismiss'}), 
         name='alert-dismiss'),
    
    path('api/scan-results/upload-and-scan/', 
         OrganizationScanResultViewSet.as_view({'post': 'upload_and_scan'}), 
         name='scan-result-upload-and-scan'),
    
    path('api/scan-results/<uuid:pk>/approve/', 
         OrganizationScanResultViewSet.as_view({'post': 'approve'}), 
         name='scan-result-approve'),
    
    path('api/scan-results/<uuid:pk>/reject/', 
         OrganizationScanResultViewSet.as_view({'post': 'reject'}), 
         name='scan-result-reject'),
] 