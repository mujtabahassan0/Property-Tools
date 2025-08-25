from django.shortcuts import render
from rest_framework import viewsets, status, permissions
from rest_framework.decorators import action
from rest_framework.response import Response
from django.db.models import Sum, Count, Q
from django.utils import timezone
from datetime import timedelta
from .models import PaymentSchedule, PaymentScheduleTemplate
from .serializers import (
    PaymentScheduleSerializer,
    PaymentScheduleCreateSerializer,
    PaymentScheduleUpdateSerializer,
    PaymentScheduleBulkCreateSerializer,
    PaymentScheduleTemplateSerializer,
    PaymentScheduleSummarySerializer,
    PaymentScheduleMatchingSerializer
)
import logging

logger = logging.getLogger(__name__)


class PaymentScheduleViewSet(viewsets.ModelViewSet):
    permission_classes = [permissions.IsAuthenticated]
    
    def get_serializer_class(self):
        if self.action == 'create':
            return PaymentScheduleCreateSerializer
        elif self.action in ['update', 'partial_update']:
            return PaymentScheduleUpdateSerializer
        return PaymentScheduleSerializer
    
    def get_queryset(self):
        queryset = PaymentSchedule.objects.filter(
            user=self.request.user
        ).select_related('property_obj').order_by('due_date', 'sequence_number')
        
        # Filter by object type
        object_type = self.request.query_params.get('object_type')
        if object_type:
            queryset = queryset.filter(object_type=object_type)
        
        # Filter by object ID
        object_id = self.request.query_params.get('object_id')
        if object_id:
            queryset = queryset.filter(object_id=object_id)
        
        # Filter by property
        property_id = self.request.query_params.get('property_id')
        if property_id:
            queryset = queryset.filter(property_obj_id=property_id)
        
        # Filter by status
        status_filter = self.request.query_params.get('status')
        if status_filter:
            queryset = queryset.filter(status=status_filter)
        
        # Filter by date range
        start_date = self.request.query_params.get('start_date')
        end_date = self.request.query_params.get('end_date')
        if start_date:
            queryset = queryset.filter(due_date__gte=start_date)
        if end_date:
            queryset = queryset.filter(due_date__lte=end_date)
        
        return queryset
    
    def perform_create(self, serializer):
        serializer.save(user=self.request.user, created_by=self.request.user)
    
    @action(detail=False, methods=['post'])
    def bulk_create(self, request):
        """Create multiple payment schedules at once"""
        try:
            serializer = PaymentScheduleBulkCreateSerializer(
                data=request.data,
                context={'request': request}
            )
            serializer.is_valid(raise_exception=True)
            
            data = serializer.validated_data
            schedules = []
            
            for i, schedule_data in enumerate(data['payment_schedules'], 1):
                schedule = PaymentSchedule.objects.create(
                    user=request.user,
                    object_type=data['object_type'],
                    object_id=data['object_id'],
                    property_obj=data.get('property_id'),
                    sequence_number=i,
                    due_date=schedule_data['due_date'],
                    expected_amount=schedule_data['expected_amount'],
                    description=schedule_data['description'],
                    frequency=schedule_data.get('frequency', 'one_time'),
                    notes=schedule_data.get('notes', ''),
                    created_by=request.user
                )
                schedules.append(schedule)
            
            return Response({
                "details": {
                    "message": f"Successfully created {len(schedules)} payment schedules",
                    "schedules": PaymentScheduleSerializer(schedules, many=True).data
                },
                "status": "True"
            }, status=status.HTTP_201_CREATED)
            
        except Exception as e:
            logger.error(f"Error creating bulk payment schedules: {str(e)}", exc_info=True)
            return Response({
                "details": str(e),
                "status": "False"
            }, status=status.HTTP_400_BAD_REQUEST)
    
    @action(detail=True, methods=['post'])
    def mark_paid(self, request, pk=None):
        """Mark a payment schedule as paid"""
        try:
            schedule = self.get_object()
            
            paid_amount = request.data.get('paid_amount', schedule.expected_amount)
            paid_date = request.data.get('paid_date')
            bank_transaction_id = request.data.get('bank_transaction_id')
            gl_entry_id = request.data.get('gl_entry_id')
            
            # Get related objects if provided
            bank_transaction = None
            gl_entry = None
            
            if bank_transaction_id:
                from finance.models import Transaction
                try:
                    bank_transaction = Transaction.objects.get(
                        id=bank_transaction_id,
                        user=request.user
                    )
                except Transaction.DoesNotExist:
                    return Response({
                        "details": "Bank transaction not found",
                        "status": "False"
                    }, status=status.HTTP_400_BAD_REQUEST)
            
            if gl_entry_id:
                from finance.models import GeneralLedgerEntry
                try:
                    gl_entry = GeneralLedgerEntry.objects.get(
                        id=gl_entry_id,
                        created_by=request.user
                    )
                except GeneralLedgerEntry.DoesNotExist:
                    return Response({
                        "details": "GL entry not found",
                        "status": "False"
                    }, status=status.HTTP_400_BAD_REQUEST)
            
            schedule.mark_paid(
                amount=paid_amount,
                paid_date=paid_date,
                bank_transaction=bank_transaction,
                gl_entry=gl_entry
            )
            
            return Response({
                "details": {
                    "message": "Payment schedule marked as paid",
                    "schedule": PaymentScheduleSerializer(schedule).data
                },
                "status": "True"
            })
            
        except Exception as e:
            logger.error(f"Error marking payment as paid: {str(e)}", exc_info=True)
            return Response({
                "details": str(e),
                "status": "False"
            }, status=status.HTTP_400_BAD_REQUEST)
    
    @action(detail=True, methods=['post'])
    def mark_unpaid(self, request, pk=None):
        """Mark a payment schedule as unpaid (reverse payment)"""
        try:
            schedule = self.get_object()
            schedule.mark_unpaid()
            
            return Response({
                "details": {
                    "message": "Payment schedule marked as unpaid",
                    "schedule": PaymentScheduleSerializer(schedule).data
                },
                "status": "True"
            })
            
        except Exception as e:
            logger.error(f"Error marking payment as unpaid: {str(e)}", exc_info=True)
            return Response({
                "details": str(e),
                "status": "False"
            }, status=status.HTTP_400_BAD_REQUEST)
    
    @action(detail=False, methods=['get'])
    def summary(self, request):
        """Get payment schedule summary by object"""
        try:
            object_type = request.query_params.get('object_type')
            object_id = request.query_params.get('object_id')
            
            if not object_type or not object_id:
                return Response({
                    "details": "object_type and object_id are required",
                    "status": "False"
                }, status=status.HTTP_400_BAD_REQUEST)
            
            schedules = PaymentSchedule.objects.filter(
                user=request.user,
                object_type=object_type,
                object_id=object_id
            )
            
            if not schedules.exists():
                return Response({
                    "details": {
                        "message": "No payment schedules found",
                        "summary": None
                    },
                    "status": "True"
                })
            
            # Calculate summary
            first_schedule = schedules.first()
            business_obj = first_schedule.get_business_object()
            
            summary_data = {
                'object_type': object_type,
                'object_id': int(object_id),
                'business_object_name': str(business_obj) if business_obj else f"{first_schedule.get_object_type_display()} #{object_id}",
                'property_name': str(first_schedule.property_obj) if first_schedule.property_obj else None,
                
                'total_schedules': schedules.count(),
                'total_expected_amount': schedules.aggregate(Sum('expected_amount'))['expected_amount__sum'] or 0,
                'total_paid_amount': schedules.aggregate(Sum('paid_amount'))['paid_amount__sum'] or 0,
                
                'pending_count': schedules.filter(status='pending').count(),
                'paid_count': schedules.filter(status='paid').count(),
                'overdue_count': schedules.filter(status='overdue').count(),
                'partial_count': schedules.filter(status='partial').count(),
            }
            
            # Calculate remaining amount
            summary_data['total_remaining_amount'] = summary_data['total_expected_amount'] - summary_data['total_paid_amount']
            
            # Get next due payment
            next_due = schedules.filter(
                status__in=['pending', 'overdue', 'partial'],
                due_date__gte=timezone.now().date()
            ).order_by('due_date').first()
            
            if next_due:
                summary_data['next_due_date'] = next_due.due_date
                summary_data['next_due_amount'] = next_due.remaining_amount
            else:
                summary_data['next_due_date'] = None
                summary_data['next_due_amount'] = 0
            
            serializer = PaymentScheduleSummarySerializer(summary_data)
            
            return Response({
                "details": {
                    "summary": serializer.data
                },
                "status": "True"
            })
            
        except Exception as e:
            logger.error(f"Error getting payment schedule summary: {str(e)}", exc_info=True)
            return Response({
                "details": str(e),
                "status": "False"
            }, status=status.HTTP_400_BAD_REQUEST)
    
    @action(detail=False, methods=['get'])
    def for_matching(self, request):
        """Get payment schedules available for transaction matching"""
        try:
            object_type = request.query_params.get('object_type')
            date_range_days = int(request.query_params.get('date_range_days', 62))
            
            schedules = PaymentSchedule.get_unpaid_schedules_for_matching(
                user=request.user,
                object_type=object_type,
                date_range_days=date_range_days
            )
            
            serializer = PaymentScheduleMatchingSerializer(schedules, many=True)
            
            return Response({
                "details": {
                    "schedules": serializer.data,
                    "count": schedules.count()
                },
                "status": "True"
            })
            
        except Exception as e:
            logger.error(f"Error getting schedules for matching: {str(e)}", exc_info=True)
            return Response({
                "details": str(e),
                "status": "False"
            }, status=status.HTTP_400_BAD_REQUEST)
    
    @action(detail=False, methods=['get'])
    def overdue(self, request):
        """Get overdue payment schedules"""
        try:
            today = timezone.now().date()
            
            overdue_schedules = PaymentSchedule.objects.filter(
                user=request.user,
                status__in=['pending', 'partial'],
                due_date__lt=today
            ).select_related('property_obj').order_by('due_date')
            
            # Update status to overdue
            overdue_schedules.update(status='overdue')
            
            serializer = PaymentScheduleSerializer(overdue_schedules, many=True)
            
            return Response({
                "details": {
                    "schedules": serializer.data,
                    "count": overdue_schedules.count()
                },
                "status": "True"
            })
            
        except Exception as e:
            logger.error(f"Error getting overdue schedules: {str(e)}", exc_info=True)
            return Response({
                "details": str(e),
                "status": "False"
            }, status=status.HTTP_400_BAD_REQUEST)
    
    @action(detail=False, methods=['get'])
    def upcoming(self, request):
        """Get upcoming payment schedules"""
        try:
            days = int(request.query_params.get('days', 30))
            today = timezone.now().date()
            end_date = today + timedelta(days=days)
            
            upcoming_schedules = PaymentSchedule.objects.filter(
                user=request.user,
                status__in=['pending', 'partial'],
                due_date__range=[today, end_date]
            ).select_related('property_obj').order_by('due_date')
            
            serializer = PaymentScheduleSerializer(upcoming_schedules, many=True)
            
            return Response({
                "details": {
                    "schedules": serializer.data,
                    "count": upcoming_schedules.count(),
                    "date_range": f"Next {days} days"
                },
                "status": "True"
            })
            
        except Exception as e:
            logger.error(f"Error getting upcoming schedules: {str(e)}", exc_info=True)
            return Response({
                "details": str(e),
                "status": "False"
            }, status=status.HTTP_400_BAD_REQUEST)
    
    @action(detail=False, methods=['get'])
    def all_for_testing(self, request):
        """Get ALL payment schedules for testing purposes - bypasses user filtering"""
        try:
            # Get all payment schedules in the system (for testing only)
            all_schedules = PaymentSchedule.objects.all().select_related(
                'property_obj', 'user', 'created_by'
            ).order_by('due_date', 'sequence_number')
            
            # Add query parameters for filtering during testing
            object_type = request.query_params.get('object_type')
            if object_type:
                all_schedules = all_schedules.filter(object_type=object_type)
            
            status_filter = request.query_params.get('status')
            if status_filter:
                all_schedules = all_schedules.filter(status=status_filter)
            
            # Limit results to prevent overwhelming response
            limit = int(request.query_params.get('limit', 100))
            all_schedules = all_schedules[:limit]
            
            serializer = PaymentScheduleSerializer(all_schedules, many=True)
            
            # Add summary statistics
            total_count = PaymentSchedule.objects.count()
            by_type = {}
            for obj_type in ['insurance', 'lease', 'association', 'property_tax', 'service']:
                count = PaymentSchedule.objects.filter(object_type=obj_type).count()
                by_type[obj_type] = count
            
            by_status = {}
            for status_val in ['pending', 'paid', 'overdue', 'partial', 'cancelled']:
                count = PaymentSchedule.objects.filter(status=status_val).count()
                by_status[status_val] = count
            
            return Response({
                "details": {
                    "schedules": serializer.data,
                    "count_returned": len(serializer.data),
                    "total_count": total_count,
                    "summary": {
                        "by_type": by_type,
                        "by_status": by_status
                    }
                },
                "status": "True"
            })
            
        except Exception as e:
            logger.error(f"Error getting all payment schedules for testing: {str(e)}", exc_info=True)
            return Response({
                "details": str(e),
                "status": "False"
            }, status=status.HTTP_400_BAD_REQUEST)


class PaymentScheduleTemplateViewSet(viewsets.ModelViewSet):
    serializer_class = PaymentScheduleTemplateSerializer
    permission_classes = [permissions.IsAuthenticated]
    
    def get_queryset(self):
        return PaymentScheduleTemplate.objects.filter(is_active=True)
