from django.shortcuts import render
from rest_framework import viewsets, status
from rest_framework.decorators import action
from rest_framework.response import Response
from rest_framework.permissions import IsAuthenticated
from django.utils import timezone
from datetime import timedelta, datetime
from .models import Event
from .serializers import EventSerializer, CustomEventSerializer, EventUpdateSerializer
import logging

logger = logging.getLogger(__name__)


class EventViewSet(viewsets.ModelViewSet):
    """
    ViewSet for managing property events and calendar functionality.
    
    Provides endpoints for:
    - Standard CRUD operations on events
    - Calendar view with filtering
    - Upcoming events dashboard
    - Mark events as completed
    - Create custom reminders
    """
    serializer_class = EventSerializer
    permission_classes = [IsAuthenticated]
    
    def get_queryset(self):
        """
        Get events for properties and organizations owned by the current user.
        Supports filtering by date range, completion status, event types, and entity type.
        """
        user = self.request.user
        
        # Get events for properties owned by user
        property_events = Event.objects.filter(related_property__user=user)
        
        # Get events for organizations owned by user
        org_events = Event.objects.filter(related_organization__user=user)
        
        # Get payment events (these are linked through PaymentSchedule)
        payment_events = Event.objects.filter(
            event_type__startswith='payment_',
            created_by=user
        )
        
        # Combine all querysets
        queryset = (property_events | org_events | payment_events).distinct()
        
        # Apply filters
        start_date = self.request.query_params.get('start_date')
        end_date = self.request.query_params.get('end_date')
        include_completed = self.request.query_params.get('include_completed', 'true').lower() == 'true'
        event_types = self.request.query_params.get('event_types')
        entity_type = self.request.query_params.get('entity_type')  # 'property', 'organization', or 'payments'
        
        if start_date:
            try:
                start_date = datetime.strptime(start_date, '%Y-%m-%d').date()
                queryset = queryset.filter(event_date__gte=start_date)
            except ValueError:
                pass
        
        if end_date:
            try:
                end_date = datetime.strptime(end_date, '%Y-%m-%d').date()
                queryset = queryset.filter(event_date__lte=end_date)
            except ValueError:
                pass
        
        if not include_completed:
            queryset = queryset.filter(is_completed=False)
        
        if event_types:
            event_type_list = event_types.split(',')
            queryset = queryset.filter(event_type__in=event_type_list)
        
        # Filter by entity type
        if entity_type == 'property':
            queryset = queryset.filter(related_property__isnull=False)
        elif entity_type == 'organization':
            queryset = queryset.filter(related_organization__isnull=False)
        elif entity_type == 'payments':
            queryset = queryset.filter(event_type__startswith='payment_')
        
        return queryset.order_by('event_date', 'created_at')
    
    def get_serializer_class(self):
        """Use appropriate serializer based on action"""
        if self.action == 'create':
            return CustomEventSerializer
        elif self.action in ['update', 'partial_update']:
            return EventUpdateSerializer
        return EventSerializer
    
    def create(self, request, *args, **kwargs):
        """Create a custom event (only custom events can be created via API)"""
        try:
            serializer = self.get_serializer(data=request.data)
            serializer.is_valid(raise_exception=True)
            event = serializer.save()
            
            logger.info(f"Created custom event: {event.title} for user {request.user.id}")
            
            # Return the event using the read serializer
            response_serializer = EventSerializer(event)
            return Response(response_serializer.data, status=status.HTTP_201_CREATED)
            
        except Exception as e:
            logger.error(f"Error creating custom event: {e}")
            return Response(
                {'error': 'Failed to create event', 'details': str(e)},
                status=status.HTTP_400_BAD_REQUEST
            )
    
    def update(self, request, *args, **kwargs):
        """Update an event (typically for marking completion or editing custom events)"""
        try:
            instance = self.get_object()
            
            # Only allow updating custom events or completion status
            if not instance.is_custom and 'is_completed' not in request.data:
                return Response(
                    {'error': 'Only custom events can be fully edited. Auto-generated events can only be marked as completed.'},
                    status=status.HTTP_400_BAD_REQUEST
                )
            
            serializer = self.get_serializer(instance, data=request.data, partial=True)
            serializer.is_valid(raise_exception=True)
            event = serializer.save()
            
            logger.info(f"Updated event: {event.title} by user {request.user.id}")
            
            # Return updated event using read serializer
            response_serializer = EventSerializer(event)
            return Response(response_serializer.data)
            
        except Exception as e:
            logger.error(f"Error updating event: {e}")
            return Response(
                {'error': 'Failed to update event', 'details': str(e)},
                status=status.HTTP_400_BAD_REQUEST
            )
    
    def destroy(self, request, *args, **kwargs):
        """Delete an event (only custom events can be deleted)"""
        try:
            instance = self.get_object()
            
            if not instance.is_custom:
                return Response(
                    {'error': 'Auto-generated events cannot be deleted. They are automatically managed by the system.'},
                    status=status.HTTP_400_BAD_REQUEST
                )
            
            logger.info(f"Deleting custom event: {instance.title} by user {request.user.id}")
            return super().destroy(request, *args, **kwargs)
            
        except Exception as e:
            logger.error(f"Error deleting event: {e}")
            return Response(
                {'error': 'Failed to delete event', 'details': str(e)},
                status=status.HTTP_400_BAD_REQUEST
            )
    
    @action(detail=False, methods=['get'])
    def calendar(self, request):
        """
        Get events for calendar display with filtering.
        
        Query Parameters:
        - start_date: Filter events from this date (YYYY-MM-DD)
        - end_date: Filter events until this date (YYYY-MM-DD)  
        - event_types: Filter by event type (comma-separated)
        - entity_type: Filter by 'property', 'organization', or 'payments'
        - properties: Filter by specific property IDs (comma-separated) 
        - include_completed: Include completed events (default: true)
        """
        try:
            # Debug logging to track the issue
            logger.info(f"Calendar API called with params: {dict(request.query_params)}")
            
            queryset = self.get_queryset()
            logger.info(f"Initial queryset count: {queryset.count()}")
            
            # Apply additional property-specific filter if requested
            properties = request.query_params.get('properties')
            if properties:
                property_ids = properties.split(',')
                logger.info(f"Filtering by properties: {property_ids}")
                entity_type = request.query_params.get('entity_type')
                
                if entity_type == 'organization':
                    # If specifically requesting organization events, don't apply property filter
                    logger.info("Skipping property filter for organization-only request")
                elif entity_type == 'payments':
                    # For payment events, filter by property (payment events are linked to properties)
                    queryset = queryset.filter(related_property_id__in=property_ids)
                    logger.info(f"After payment property filter: {queryset.count()}")
                else:
                    # For mixed, property-only, or unspecified views, include property events, payment events, and org events
                    property_queryset = queryset.filter(related_property_id__in=property_ids)
                    org_queryset = queryset.filter(related_organization__isnull=False)
                    queryset = (property_queryset | org_queryset).distinct()
                    logger.info(f"After property+org filter: {queryset.count()}")
            
            logger.info(f"Final queryset count: {queryset.count()}")
            
            serializer = self.get_serializer(queryset, many=True)
            return Response({
                'events': serializer.data,
                'count': queryset.count()
            })
            
        except Exception as e:
            logger.error(f"Error fetching calendar events: {e}")
            return Response(
                {'error': 'Failed to fetch calendar events', 'details': str(e)},
                status=status.HTTP_500_INTERNAL_SERVER_ERROR
            )
    
    @action(detail=False, methods=['get'])
    def upcoming(self, request):
        """
        Get upcoming events for dashboard display.
        Shows next 30 days of incomplete events.
        
        Query Parameters:
        - days: Number of days to look ahead (default: 30)
        - limit: Maximum number of events to return (default: 10)
        """
        try:
            days_ahead = int(request.query_params.get('days', 30))
            limit = int(request.query_params.get('limit', 10))
            
            today = timezone.now().date()
            future_date = today + timedelta(days=days_ahead)
            
            queryset = self.get_queryset().filter(
                event_date__range=[today, future_date],
                is_completed=False
            ).order_by('event_date')[:limit]
            
            serializer = self.get_serializer(queryset, many=True)
            return Response({
                'upcoming_events': serializer.data,
                'count': queryset.count(),
                'date_range': {
                    'start': today,
                    'end': future_date
                }
            })
            
        except Exception as e:
            logger.error(f"Error fetching upcoming events: {e}")
            return Response(
                {'error': 'Failed to fetch upcoming events', 'details': str(e)},
                status=status.HTTP_500_INTERNAL_SERVER_ERROR
            )
    
    @action(detail=True, methods=['post'])
    def mark_completed(self, request, pk=None):
        """
        Mark an event as completed.
        Used when user handles a deadline (pays fee, renews insurance, etc.)
        """
        try:
            event = self.get_object()
            completion_date = request.data.get('completed_date')
            
            if completion_date:
                # Parse the provided date
                from datetime import datetime
                completion_date = datetime.strptime(completion_date, '%Y-%m-%d').date()
            else:
                completion_date = timezone.now().date()
            
            event.mark_completed(completion_date)
            
            logger.info(f"Marked event {event.id} as completed by user {request.user.id}")
            
            serializer = self.get_serializer(event)
            return Response({
                'message': 'Event marked as completed',
                'event': serializer.data
            })
            
        except Exception as e:
            logger.error(f"Error marking event as completed: {e}")
            return Response(
                {'error': 'Failed to mark event as completed', 'details': str(e)},
                status=status.HTTP_400_BAD_REQUEST
            )
    
    @action(detail=True, methods=['post'])
    def mark_incomplete(self, request, pk=None):
        """Mark an event as incomplete (undo completion)"""
        try:
            event = self.get_object()
            event.mark_incomplete()
            
            logger.info(f"Marked event {event.id} as incomplete by user {request.user.id}")
            
            serializer = self.get_serializer(event)
            return Response({
                'message': 'Event marked as incomplete',
                'event': serializer.data
            })
            
        except Exception as e:
            logger.error(f"Error marking event as incomplete: {e}")
            return Response(
                {'error': 'Failed to mark event as incomplete', 'details': str(e)},
                status=status.HTTP_400_BAD_REQUEST
            )
    
    @action(detail=False, methods=['get'])
    def overdue(self, request):
        """
        Get overdue events (past event_date and not completed).
        Useful for highlighting urgent items.
        """
        try:
            today = timezone.now().date()
            
            queryset = self.get_queryset().filter(
                event_date__lt=today,
                is_completed=False
            ).order_by('event_date')
            
            serializer = self.get_serializer(queryset, many=True)
            return Response({
                'overdue_events': serializer.data,
                'count': queryset.count()
            })
            
        except Exception as e:
            logger.error(f"Error fetching overdue events: {e}")
            return Response(
                {'error': 'Failed to fetch overdue events', 'details': str(e)},
                status=status.HTTP_500_INTERNAL_SERVER_ERROR
            )
    
    @action(detail=False, methods=['get'])
    def summary(self, request):
        """
        Get a summary of events for dashboard widgets.
        Returns counts by category and upcoming items.
        """
        try:
            queryset = self.get_queryset()
            today = timezone.now().date()
            
            # Count by status
            total_events = queryset.count()
            completed_events = queryset.filter(is_completed=True).count()
            pending_events = queryset.filter(is_completed=False).count()
            overdue_events = queryset.filter(event_date__lt=today, is_completed=False).count()
            upcoming_7_days = queryset.filter(
                event_date__range=[today, today + timedelta(days=7)],
                is_completed=False
            ).count()
            
            # Count by event type
            event_type_counts = {}
            for event_type, _ in Event.EVENT_TYPES:
                count = queryset.filter(event_type=event_type).count()
                if count > 0:
                    event_type_counts[event_type] = count
            
            return Response({
                'summary': {
                    'total_events': total_events,
                    'completed_events': completed_events,
                    'pending_events': pending_events,
                    'overdue_events': overdue_events,
                    'upcoming_7_days': upcoming_7_days,
                },
                'event_types': event_type_counts,
                'as_of_date': today
            })
            
        except Exception as e:
            logger.error(f"Error generating events summary: {e}")
            return Response(
                {'error': 'Failed to generate events summary', 'details': str(e)},
                status=status.HTTP_500_INTERNAL_SERVER_ERROR
            )

    @action(detail=False, methods=['get'])
    def event_types(self, request):
        """
        Get all available event types categorized by entity type.
        Returns event types organized by property, organization, payments, and general categories.
        """
        try:
            # Categorize event types by their target entity
            property_types = []
            organization_types = []
            payment_types = []
            general_types = []
            
            for code, display_name in Event.EVENT_TYPES:
                event_type_info = {
                    'code': code,
                    'display_name': display_name
                }
                
                if code.startswith('org_'):
                    organization_types.append(event_type_info)
                elif code.startswith('payment_'):
                    payment_types.append(event_type_info)
                elif code == 'custom':
                    general_types.append(event_type_info)
                else:
                    # Property-related event types
                    property_types.append(event_type_info)
            
            return Response({
                'event_types': {
                    'property': {
                        'types': property_types,
                        'count': len(property_types),
                        'description': 'Events related to specific properties'
                    },
                    'organization': {
                        'types': organization_types,
                        'count': len(organization_types),
                        'description': 'Events related to business entities/organizations'
                    },
                    'payments': {
                        'types': payment_types,
                        'count': len(payment_types),
                        'description': 'Payment reminders and overdue notices'
                    },
                    'general': {
                        'types': general_types,
                        'count': len(general_types),
                        'description': 'Custom reminders that can apply to any entity'
                    }
                },
                'total_count': len(Event.EVENT_TYPES),
                'categories': ['property', 'organization', 'payments', 'general']
            })
            
        except Exception as e:
            logger.error(f"Error fetching event types: {e}")
            return Response(
                {'error': 'Failed to fetch event types', 'details': str(e)},
                status=status.HTTP_500_INTERNAL_SERVER_ERROR
            )
