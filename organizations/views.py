from rest_framework import viewsets, status, permissions
from rest_framework.decorators import action
from rest_framework.response import Response
from rest_framework.exceptions import PermissionDenied
from rest_framework.parsers import MultiPartParser, FormParser, JSONParser
from rest_framework.filters import SearchFilter, OrderingFilter
from django.db.models import Q, Count, Sum
from django.shortcuts import get_object_or_404
from django.utils import timezone
from datetime import date, timedelta
import logging

from .models import (
    EntityType, Organization, PropertyOrganization,
    OrganizationDeadline, OrganizationAlert,
    OrganizationFileRelation, OrganizationScanResult
)
from .serializers import (
    EntityTypeSerializer, OrganizationListSerializer,
    OrganizationDetailSerializer, OrganizationCreateSerializer,
    PropertyOrganizationSerializer, OrganizationDeadlineSerializer,
    OrganizationAlertSerializer, OrganizationFileRelationSerializer,
    OrganizationScanResultSerializer, OrganizationScanResultUpdateSerializer,
    OrganizationWithDeadlinesSerializer, OrganizationWithPropertiesSerializer,
    OrganizationWithFilesSerializer, OrganizationStatsSerializer,
    DeadlineStatsSerializer, BulkPropertyAssignmentSerializer,
    BulkDeadlineCreateSerializer
)
from filesystem.models import FileSystem
from property.models import Property

logger = logging.getLogger(__name__)

class EntityTypeViewSet(viewsets.ModelViewSet):
    """ViewSet for entity types with full CRUD operations"""
    queryset = EntityType.objects.filter(is_active=True)
    serializer_class = EntityTypeSerializer
    permission_classes = [permissions.IsAuthenticated]
    filter_backends = [SearchFilter, OrderingFilter]
    filterset_fields = ['category']
    search_fields = ['name', 'description']
    ordering_fields = ['name', 'category', 'created_at']
    ordering = ['category', 'name']

    def get_queryset(self):
        queryset = EntityType.objects.filter(is_active=True)
        
        # If no entity types exist, create default ones
        if not queryset.exists():
            default_types = [
                {
                    'name': 'Single-member LLC',
                    'code': 'SMLLC',
                    'category': 'llc',
                    'description': 'Limited Liability Company with one owner/member'
                },
                {
                    'name': 'Multi-member LLC',
                    'code': 'MMLLC',
                    'category': 'llc',
                    'description': 'Limited Liability Company with multiple owners/members'
                },
                {
                    'name': 'Professional LLC',
                    'code': 'PLLC',
                    'category': 'llc',
                    'description': 'Professional Limited Liability Company for licensed professionals'
                },
                {
                    'name': 'S-Corporation',
                    'code': 'SCORP',
                    'category': 'corporation',
                    'description': 'Small business corporation with pass-through taxation'
                },
                {
                    'name': 'C-Corporation',
                    'code': 'CCORP',
                    'category': 'corporation',
                    'description': 'Traditional corporation with double taxation'
                },
                {
                    'name': 'Professional Corporation',
                    'code': 'PC',
                    'category': 'corporation',
                    'description': 'Corporation for licensed professionals'
                },
                {
                    'name': 'General Partnership',
                    'code': 'GP',
                    'category': 'partnership',
                    'description': 'Partnership where all partners share liability'
                },
                {
                    'name': 'Limited Partnership',
                    'code': 'LP',
                    'category': 'partnership',
                    'description': 'Partnership with general and limited partners'
                },
                {
                    'name': 'Limited Liability Partnership',
                    'code': 'LLP',
                    'category': 'partnership',
                    'description': 'Partnership with limited liability for partners'
                },
                {
                    'name': 'Trust',
                    'code': 'TRUST',
                    'category': 'other',
                    'description': 'Legal arrangement for holding assets'
                },
                {
                    'name': 'Sole Proprietorship',
                    'code': 'SOLE',
                    'category': 'other',
                    'description': 'Unincorporated business owned by one person'
                }
            ]
            
            for type_data in default_types:
                EntityType.objects.create(**type_data)
            
            queryset = EntityType.objects.filter(is_active=True)
        
        return queryset

class OrganizationViewSet(viewsets.ModelViewSet):
    """ViewSet for organizations with full CRUD operations"""
    permission_classes = [permissions.IsAuthenticated]
    filter_backends = [SearchFilter, OrderingFilter]
    filterset_fields = ['status', 'entity_type', 'state_of_formation']
    search_fields = ['legal_name', 'dba_name', 'ein', 'primary_contact_name']
    ordering_fields = ['legal_name', 'formation_date', 'created_at', 'status']
    ordering = ['legal_name']
    parser_classes = [JSONParser, MultiPartParser, FormParser]
    
    def get_queryset(self):

        """Filter organizations by current user"""
        try:
            # First try without the related fields to check basic query
            base_query = Organization.objects.filter(
                user=self.request.user,
                is_active=True
            )
            
            # Log the count of base organizations
            logger.info(f"Found {base_query.count()} base organizations for user {self.request.user.id}")
            
            # Now add the related fields
            full_query = base_query.select_related('entity_type').prefetch_related(
                'property_assignments',
                'deadlines'
            )
            
            return full_query
            
        except Exception as e:
            logger.error(f"Error in OrganizationViewSet.get_queryset: {str(e)}")
            # Return a basic queryset without related fields as fallback
            return Organization.objects.filter(
                user=self.request.user,
                is_active=True
            )
    
    
    def get_serializer_class(self):
        """Return appropriate serializer based on action"""
        if self.action == 'list':
            return OrganizationListSerializer
        elif self.action == 'create':
            return OrganizationCreateSerializer
        elif self.action in ['with_deadlines', 'with_properties', 'with_files']:
            if self.action == 'with_deadlines':
                return OrganizationWithDeadlinesSerializer
            elif self.action == 'with_properties':
                return OrganizationWithPropertiesSerializer
            elif self.action == 'with_files':
                return OrganizationWithFilesSerializer
        return OrganizationDetailSerializer
    
    @action(detail=True, methods=['get'])
    def with_deadlines(self, request, pk=None):
        """Get organization with nested deadlines"""
        organization = self.get_object()
        serializer = self.get_serializer(organization)
        return Response(serializer.data)
    
    @action(detail=True, methods=['get'])
    def with_properties(self, request, pk=None):
        """Get organization with nested property assignments"""
        organization = self.get_object()
        serializer = self.get_serializer(organization)
        return Response(serializer.data)
    
    @action(detail=True, methods=['get'])
    def with_files(self, request, pk=None):
        """Get organization with nested files"""
        organization = self.get_object()
        serializer = self.get_serializer(organization)
        return Response(serializer.data)
    
    @action(detail=False, methods=['get'])
    def stats(self, request):
        """Get organization statistics for dashboard"""
        user = request.user
        
        # Basic counts
        total_orgs = Organization.objects.filter(user=user, is_active=True).count()
        active_orgs = Organization.objects.filter(
            user=user, 
            is_active=True, 
            status='active'
        ).count()
        
        # Property assignments
        total_properties = PropertyOrganization.objects.filter(
            organization__user=user,
            is_current=True
        ).count()
        
        # Deadline counts
        upcoming_deadlines = OrganizationDeadline.objects.filter(
            organization__user=user,
            is_completed=False,
            is_active=True,
            due_date__gte=date.today()
        ).count()
        
        overdue_deadlines = OrganizationDeadline.objects.filter(
            organization__user=user,
            is_completed=False,
            is_active=True,
            due_date__lt=date.today()
        ).count()
        
        # Recent organizations
        recent_orgs = Organization.objects.filter(
            user=user,
            is_active=True
        ).order_by('-created_at')[:5]
        
        stats_data = {
            'total_organizations': total_orgs,
            'active_organizations': active_orgs,
            'total_properties_assigned': total_properties,
            'upcoming_deadlines': upcoming_deadlines,
            'overdue_deadlines': overdue_deadlines,
            'recent_organizations': OrganizationListSerializer(recent_orgs, many=True).data
        }
        
        serializer = OrganizationStatsSerializer(stats_data)
        return Response(serializer.data)
    
    @action(detail=False, methods=['post'])
    def bulk_property_assignment(self, request):
        """Bulk assign properties to an organization"""
        serializer = BulkPropertyAssignmentSerializer(
            data=request.data,
            context={'request': request}
        )
        
        if serializer.is_valid():
            data = serializer.validated_data
            organization = get_object_or_404(
                Organization,
                id=data['organization_id'],
                user=request.user
            )
            
            assignments = []
            for property_id in data['property_ids']:
                property_obj = Property.objects.get(id=property_id, user=request.user)
                
                # Create or update assignment
                assignment, created = PropertyOrganization.objects.get_or_create(
                    property=property_obj,
                    organization=organization,
                    defaults={
                        'assigned_date': data.get('assigned_date', date.today()),
                        'notes': data.get('notes', ''),
                        'is_current': True
                    }
                )
                
                if not created:
                    assignment.is_current = True
                    assignment.assigned_date = data.get('assigned_date', assignment.assigned_date)
                    assignment.notes = data.get('notes', assignment.notes)
                    assignment.save()
                
                assignments.append(assignment)
            
            serializer = PropertyOrganizationSerializer(assignments, many=True)
            return Response(serializer.data, status=status.HTTP_201_CREATED)
        
        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)

    @action(detail=True, methods=['post'], parser_classes=[MultiPartParser, FormParser])
    def documents(self, request, pk=None):
        """Upload documents for an organization"""
        # Add debug logging
        logger.info(f"Document upload request data: {request.data}")
        logger.info(f"Document upload files: {request.FILES}")
        
        organization = self.get_object()
        
        if not request.FILES:
            logger.error("No files provided in request")
            return Response({
                'error': 'No files provided'
            }, status=status.HTTP_400_BAD_REQUEST)
            
        document_subtype = request.data.get('document_subtype')
        logger.info(f"Document subtype received: {document_subtype}")
        
        if not document_subtype:
            logger.error("Document subtype not provided")
            return Response({
                'error': 'Document subtype is required'
            }, status=status.HTTP_400_BAD_REQUEST)
            
        uploaded_files = []
        for file in request.FILES.getlist('files'):
            try:
                logger.info(f"Processing file: {file.name}, size: {file.size}")
                logger.info(f"User: {request.user.id}, Document subtype: {document_subtype}")
                
                # Create file record
                file_record = FileSystem()
                file_record.user = request.user
                file_record.file_path = file
                file_record.object_type = 'organization'
                file_record.document_subtype = document_subtype
                
                logger.info("About to save FileSystem record")
                file_record.save()
                logger.info(f"Created file record: {file_record.id}")
                
                # Create organization file relation
                relation = OrganizationFileRelation.objects.create(
                    organization=organization,
                    file=file_record,
                    document_type=document_subtype
                )
                
                logger.info(f"Created organization file relation: {relation.id}")
                
                uploaded_files.append({
                    'id': file_record.id,
                    'file_name': file_record.file_name,
                    'file_type': file_record.file_type,
                    'file_size': file_record.file_size,
                    'document_type': 'organization',
                    'document_subtype': document_subtype,
                    'created_at': file_record.created_at
                })
                
            except Exception as e:
                logger.error(f"Error uploading file {file.name}: {str(e)}")
                import traceback
                logger.error(f"Full traceback: {traceback.format_exc()}")
                continue
                
        if not uploaded_files:
            logger.error("No files were successfully uploaded")
            return Response({
                'error': 'No files were successfully uploaded'
            }, status=status.HTTP_400_BAD_REQUEST)
            
        logger.info(f"Successfully uploaded {len(uploaded_files)} files")
        return Response({
            'message': 'Files uploaded successfully',
            'files': uploaded_files
        }, status=status.HTTP_201_CREATED)

class PropertyOrganizationViewSet(viewsets.ModelViewSet):
    """ViewSet for property-organization assignments"""
    serializer_class = PropertyOrganizationSerializer
    permission_classes = [permissions.IsAuthenticated]
    filter_backends = [SearchFilter, OrderingFilter]
    filterset_fields = ['is_current', 'organization']
    ordering_fields = ['assigned_date', 'created_at']
    ordering = ['-assigned_date']
    
    def get_queryset(self):
        """Filter assignments by current user's properties and organizations"""
        return PropertyOrganization.objects.filter(
            Q(property__user=self.request.user) |
            Q(organization__user=self.request.user)
        ).select_related('property', 'organization')
    
    def perform_create(self, serializer):
        """Ensure user owns the property and organization"""
        property_obj = serializer.validated_data['property']
        organization = serializer.validated_data['organization']
        
        if property_obj.user != self.request.user:
            raise PermissionError("You can only assign properties you own")
        
        if organization.user != self.request.user:
            raise PermissionError("You can only assign to organizations you own")
        
        serializer.save()

class OrganizationDeadlineViewSet(viewsets.ModelViewSet):
    """ViewSet for organization deadlines"""
    serializer_class = OrganizationDeadlineSerializer
    permission_classes = [permissions.IsAuthenticated]
    filterset_fields = ['deadline_type', 'is_completed', 'is_active']
    search_fields = ['deadline_name', 'description', 'organization__legal_name']
    ordering_fields = ['due_date', 'created_at']
    ordering = ['due_date']
    
    def get_queryset(self):
        return OrganizationDeadline.objects.filter(
            organization__user=self.request.user
        ).select_related('organization')
    
    def perform_create(self, serializer):
        # Get the organization from the serializer's validated data
        organization = serializer.validated_data.get('organization')
        
        # Ensure the user owns the organization
        if organization and organization.user != self.request.user:
            raise PermissionDenied("You can only create deadlines for organizations you own")
        
        serializer.save()
    
    @action(detail=False, methods=['get'])
    def stats(self, request):
        deadlines = self.get_queryset()
        total_deadlines = deadlines.count()
        completed_deadlines = deadlines.filter(is_completed=True).count()
        upcoming_deadlines = deadlines.filter(
            is_completed=False,
            due_date__gt=timezone.now().date()
        ).count()
        overdue_deadlines = deadlines.filter(
            is_completed=False,
            due_date__lt=timezone.now().date()
        ).count()
        estimated_total_cost = deadlines.aggregate(
            total=Sum('estimated_cost')
        )['total'] or 0
        
        return Response({
            'total_deadlines': total_deadlines,
            'completed_deadlines': completed_deadlines,
            'upcoming_deadlines': upcoming_deadlines,
            'overdue_deadlines': overdue_deadlines,
            'estimated_total_cost': estimated_total_cost
        })

    @action(detail=True, methods=['post'])
    def mark_completed(self, request, pk=None):
        """Mark a deadline as completed"""
        deadline = self.get_object()
        deadline.is_completed = True
        deadline.completed_date = timezone.now().date()
        deadline.save()
        
        serializer = self.get_serializer(deadline)
        return Response(serializer.data)

class OrganizationAlertViewSet(viewsets.ModelViewSet):
    """ViewSet for organization alerts"""
    serializer_class = OrganizationAlertSerializer
    permission_classes = [permissions.IsAuthenticated]
    filter_backends = [SearchFilter, OrderingFilter]
    filterset_fields = ['alert_type', 'is_read', 'is_dismissed']
    ordering_fields = ['alert_date', 'created_at']
    ordering = ['-alert_date', '-created_at']
    
    def get_queryset(self):
        """Filter alerts by current user's organizations"""
        return OrganizationAlert.objects.filter(
            organization__user=self.request.user
        ).select_related('organization', 'deadline')
    
    @action(detail=True, methods=['post'])
    def mark_read(self, request, pk=None):
        """Mark an alert as read"""
        alert = self.get_object()
        alert.is_read = True
        alert.save()
        
        serializer = self.get_serializer(alert)
        return Response(serializer.data)
    
    @action(detail=True, methods=['post'])
    def dismiss(self, request, pk=None):
        """Dismiss an alert"""
        alert = self.get_object()
        alert.is_dismissed = True
        alert.save()
        
        serializer = self.get_serializer(alert)
        return Response(serializer.data)

class OrganizationFileRelationViewSet(viewsets.ModelViewSet):
    """ViewSet for organization file relationships"""
    serializer_class = OrganizationFileRelationSerializer
    permission_classes = [permissions.IsAuthenticated]
    parser_classes = [MultiPartParser, FormParser]
    filter_backends = [SearchFilter, OrderingFilter]
    filterset_fields = ['document_type', 'organization']
    ordering_fields = ['created_at']
    ordering = ['-created_at']
    
    def get_queryset(self):
        """Filter file relations by current user's organizations"""
        return OrganizationFileRelation.objects.filter(
            organization__user=self.request.user
        ).select_related('organization', 'file')
    
    def perform_create(self, serializer):
        """Ensure user owns the organization"""
        organization = serializer.validated_data['organization']
        if organization.user != self.request.user:
            raise PermissionError("You can only add files to organizations you own")
        serializer.save()

class OrganizationScanResultViewSet(viewsets.ModelViewSet):
    """ViewSet for organization scan results"""
    permission_classes = [permissions.IsAuthenticated]
    parser_classes = [MultiPartParser, FormParser]
    filter_backends = [SearchFilter, OrderingFilter]
    filterset_fields = ['is_processed', 'is_approved']
    ordering_fields = ['created_at', 'confidence_score']
    ordering = ['-created_at']
    
    def get_queryset(self):
        """Filter scan results by current user"""
        return OrganizationScanResult.objects.filter(
            user=self.request.user
        ).select_related('file')
    
    def get_serializer_class(self):
        """Return appropriate serializer based on action"""
        if self.action in ['update', 'partial_update']:
            return OrganizationScanResultUpdateSerializer
        return OrganizationScanResultSerializer
    
    def perform_create(self, serializer):
        """Set user when creating scan result"""
        serializer.save(user=self.request.user)
    
    @action(detail=False, methods=['post'])
    def upload_and_scan(self, request):
        """Upload file and create scan result"""
        if 'file' not in request.FILES:
            return Response(
                {'error': 'No file provided'},
                status=status.HTTP_400_BAD_REQUEST
            )
        
        uploaded_file = request.FILES['file']
        
        try:
            # Create file system entry
            file_obj = FileSystem.objects.create(
                user=request.user,
                file_name=uploaded_file.name,
                file_path=uploaded_file,
                file_type=uploaded_file.name.split('.')[-1].lower(),
                file_size=uploaded_file.size,
                object_type='organization',
                description=request.data.get('description', '')
            )
            
            # Create scan result
            scan_result = OrganizationScanResult.objects.create(
                user=request.user,
                file=file_obj
            )
            
            # TODO: Integrate with AI scanning service
            # For now, return the scan result for manual processing
            
            serializer = OrganizationScanResultSerializer(scan_result)
            return Response(serializer.data, status=status.HTTP_201_CREATED)
            
        except Exception as e:
            logger.error(f"Error uploading and scanning file: {str(e)}")
            return Response(
                {'error': 'Failed to process file'},
                status=status.HTTP_500_INTERNAL_SERVER_ERROR
            )
    
    @action(detail=True, methods=['post'])
    def approve(self, request, pk=None):
        """Approve scan result and create organization"""
        scan_result = self.get_object()
        
        try:
            organization = scan_result.approve_and_create_organization()
            if organization:
                return Response({
                    'message': 'Organization created successfully',
                    'organization_id': organization.id
                }, status=status.HTTP_201_CREATED)
            else:
                return Response({
                    'message': 'Scan result already approved'
                }, status=status.HTTP_400_BAD_REQUEST)
                
        except Exception as e:
            logger.error(f"Error approving scan result: {str(e)}")
            return Response(
                {'error': 'Failed to create organization'},
                status=status.HTTP_500_INTERNAL_SERVER_ERROR
            )
    
    @action(detail=True, methods=['post'])
    def reject(self, request, pk=None):
        """Reject scan result"""
        scan_result = self.get_object()
        scan_result.is_processed = True
        scan_result.save()
        
        return Response({
            'message': 'Scan result rejected'
        }, status=status.HTTP_200_OK)

# Additional utility views
class OrganizationDashboardView(viewsets.ViewSet):
    """Dashboard view for organization overview"""
    permission_classes = [permissions.IsAuthenticated]
    
    def list(self, request):
        """Get dashboard data"""
        user = request.user
        
        # Recent organizations
        recent_orgs = Organization.objects.filter(
            user=user,
            is_active=True
        ).order_by('-created_at')[:5]
        
        # Upcoming deadlines
        upcoming_deadlines = OrganizationDeadline.objects.filter(
            organization__user=user,
            is_completed=False,
            is_active=True,
            due_date__gte=date.today()
        ).order_by('due_date')[:10]
        
        # Overdue deadlines
        overdue_deadlines = OrganizationDeadline.objects.filter(
            organization__user=user,
            is_completed=False,
            is_active=True,
            due_date__lt=date.today()
        ).order_by('due_date')[:10]
        
        # Recent alerts
        recent_alerts = OrganizationAlert.objects.filter(
            organization__user=user,
            is_dismissed=False
        ).order_by('-created_at')[:5]
        
        return Response({
            'recent_organizations': OrganizationListSerializer(recent_orgs, many=True).data,
            'upcoming_deadlines': OrganizationDeadlineSerializer(upcoming_deadlines, many=True).data,
            'overdue_deadlines': OrganizationDeadlineSerializer(overdue_deadlines, many=True).data,
            'recent_alerts': OrganizationAlertSerializer(recent_alerts, many=True).data
        }) 