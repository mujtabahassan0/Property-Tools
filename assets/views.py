from django.shortcuts import render
from rest_framework import viewsets, permissions, status, filters
from rest_framework.decorators import action
from rest_framework.response import Response
# from django_filters.rest_framework import DjangoFilterBackend
from django.utils import timezone
from django.db.models import Q, Count, Sum, Avg
from datetime import date, timedelta
from decimal import Decimal

from .models import (
    AssetCategory,
    Asset,
    Warranty,
    ServiceRecord,
    MaintenanceSchedule,
    Alert
)
from .serializers import (
    AssetCategorySerializer,
    AssetSerializer,
    AssetListSerializer,
    AssetCreateUpdateSerializer,
    WarrantySerializer,
    ServiceRecordSerializer,
    MaintenanceScheduleSerializer,
    AlertSerializer,
    AssetSummarySerializer,
    WarrantyExpiryReportSerializer,
    MaintenanceDueReportSerializer,
    ReplacementForecastSerializer
)


class IsOwnerOrReadOnly(permissions.BasePermission):
    """
    Custom permission to only allow owners of an asset to edit it.
    """
    def has_object_permission(self, request, view, obj):
        # Read permissions for any request
        if request.method in permissions.SAFE_METHODS:
            return True
        
        # Write permissions only to the owner
        if hasattr(obj, 'property_obj'):
            return obj.property_obj.user == request.user
        elif hasattr(obj, 'asset'):
            return obj.asset.property_obj.user == request.user
        elif hasattr(obj, 'user'):
            return obj.user == request.user
        
        return False


class AssetCategoryViewSet(viewsets.ModelViewSet):
    """
    ViewSet for asset categories with hierarchical support.
    """
    queryset = AssetCategory.objects.all()
    serializer_class = AssetCategorySerializer
    permission_classes = [permissions.IsAuthenticated]
    filter_backends = [filters.SearchFilter, filters.OrderingFilter]
    filterset_fields = ['parent_category', 'expected_lifespan_years']
    search_fields = ['name', 'description']
    ordering_fields = ['name', 'created_at']
    ordering = ['name']



    @action(detail=False, methods=['get'])
    def roots(self, request):
        """Get all root categories (no parent)."""
        root_categories = self.queryset.filter(parent_category__isnull=True)
        serializer = self.get_serializer(root_categories, many=True)
        return Response(serializer.data)

    @action(detail=True, methods=['get'])
    def subcategories(self, request, pk=None):
        """Get all subcategories of a category."""
        category = self.get_object()
        subcategories = category.subcategories.all()
        serializer = self.get_serializer(subcategories, many=True)
        return Response(serializer.data)


class AssetViewSet(viewsets.ModelViewSet):
    """
    ViewSet for asset management with comprehensive filtering.
    """
    queryset = Asset.objects.all()
    permission_classes = [permissions.IsAuthenticated, IsOwnerOrReadOnly]
    filter_backends = [filters.SearchFilter, filters.OrderingFilter]
    filterset_fields = ['category', 'is_active', 'condition_rating', 'property_obj']
    search_fields = ['name', 'brand', 'model', 'serial_number', 'location_description']
    ordering_fields = ['name', 'install_date', 'expected_replacement_date', 'condition_rating']
    ordering = ['property_obj', 'category', 'name']

    def get_queryset(self):
        """Filter assets by user's properties."""
        return self.queryset.filter(property_obj__user=self.request.user).select_related(
            'property_obj', 'category'
        ).prefetch_related('warranties', 'service_records', 'maintenance_schedules')

    def get_serializer_class(self):
        """Return appropriate serializer based on action."""
        if self.action == 'list':
            return AssetListSerializer
        elif self.action in ['create', 'update', 'partial_update']:
            return AssetCreateUpdateSerializer
        else:
            return AssetSerializer

    @action(detail=False, methods=['get'])
    def summary(self, request):
        """Get asset summary statistics."""
        user_assets = self.get_queryset()
        
        # Basic statistics
        total_assets = user_assets.count()
        
        # Assets by condition
        assets_by_condition = {}
        for rating in range(1, 11):
            count = user_assets.filter(condition_rating=rating).count()
            if count > 0:
                assets_by_condition[rating] = count
        
        # Assets by category
        assets_by_category = {}
        category_counts = user_assets.values('category__name').annotate(
            count=Count('id')
        )
        for item in category_counts:
            assets_by_category[item['category__name']] = item['count']
        
        # Upcoming replacements (next 12 months)
        next_year = date.today() + timedelta(days=365)
        upcoming_replacements = user_assets.filter(
            expected_replacement_date__lte=next_year,
            expected_replacement_date__gte=date.today()
        ).count()
        
        # Expiring warranties (next 90 days)
        expiring_warranties = Warranty.objects.filter(
            asset__in=user_assets,
            end_date__lte=date.today() + timedelta(days=90),
            end_date__gte=date.today()
        ).count()
        
        # Overdue maintenance
        overdue_maintenance = MaintenanceSchedule.objects.filter(
            asset__in=user_assets,
            is_active=True,
            next_due_date__lt=date.today()
        ).count()
        
        # Total asset value
        total_value = user_assets.aggregate(
            total=Sum('current_value')
        )['total'] or Decimal('0.00')
        
        summary_data = {
            'total_assets': total_assets,
            'assets_by_condition': assets_by_condition,
            'assets_by_category': assets_by_category,
            'upcoming_replacements': upcoming_replacements,
            'expiring_warranties': expiring_warranties,
            'overdue_maintenance': overdue_maintenance,
            'total_asset_value': total_value
        }
        
        serializer = AssetSummarySerializer(summary_data)
        return Response(serializer.data)

    @action(detail=False, methods=['get'])
    def replacement_forecast(self, request):
        """Get replacement forecast for the next 24 months."""
        user_assets = self.get_queryset()
        today = date.today()
        
        # Next 12 months
        next_12_months = user_assets.filter(
            expected_replacement_date__lte=today + timedelta(days=365),
            expected_replacement_date__gte=today
        )
        
        # Next 24 months
        next_24_months = user_assets.filter(
            expected_replacement_date__lte=today + timedelta(days=730),
            expected_replacement_date__gte=today + timedelta(days=365)
        )
        
        # Estimated costs
        cost_12_months = next_12_months.aggregate(
            total=Sum('current_value')
        )['total'] or Decimal('0.00')
        
        cost_24_months = next_24_months.aggregate(
            total=Sum('current_value')
        )['total'] or Decimal('0.00')
        
        forecast_data = {
            'next_12_months': AssetListSerializer(next_12_months, many=True).data,
            'next_24_months': AssetListSerializer(next_24_months, many=True).data,
            'estimated_costs': {
                '12_months': cost_12_months,
                '24_months': cost_24_months,
                'total': cost_12_months + cost_24_months
            }
        }
        
        serializer = ReplacementForecastSerializer(forecast_data)
        return Response(serializer.data)

    @action(detail=True, methods=['post'])
    def update_condition(self, request, pk=None):
        """Update asset condition rating."""
        asset = self.get_object()
        new_rating = request.data.get('condition_rating')
        
        if new_rating and 1 <= int(new_rating) <= 10:
            asset.condition_rating = int(new_rating)
            asset.save()
            return Response({'status': 'condition updated'})
        else:
            return Response(
                {'error': 'Invalid condition rating. Must be between 1 and 10.'},
                status=status.HTTP_400_BAD_REQUEST
            )


class WarrantyViewSet(viewsets.ModelViewSet):
    """
    ViewSet for warranty management.
    """
    queryset = Warranty.objects.all()
    serializer_class = WarrantySerializer
    permission_classes = [permissions.IsAuthenticated, IsOwnerOrReadOnly]
    filter_backends = [filters.SearchFilter, filters.OrderingFilter]
    filterset_fields = ['warranty_type', 'asset']
    search_fields = ['coverage_description', 'asset__name', 'vendor_name']
    ordering_fields = ['start_date', 'end_date', 'created_at']
    ordering = ['end_date']

    def get_queryset(self):
        """Filter warranties by user's assets."""
        return self.queryset.filter(
            asset__property_obj__user=self.request.user
        ).select_related('asset')

    @action(detail=False, methods=['get'])
    def expiry_report(self, request):
        """Get warranty expiry report."""
        user_warranties = self.get_queryset()
        today = date.today()
        
        # Expiring in 30 days
        expiring_30 = user_warranties.filter(
            end_date__lte=today + timedelta(days=30),
            end_date__gte=today
        )
        
        # Expiring in 90 days
        expiring_90 = user_warranties.filter(
            end_date__lte=today + timedelta(days=90),
            end_date__gte=today + timedelta(days=30)
        )
        
        # Already expired
        expired = user_warranties.filter(end_date__lt=today)
        
        report_data = {
            'expiring_in_30_days': WarrantySerializer(expiring_30, many=True).data,
            'expiring_in_90_days': WarrantySerializer(expiring_90, many=True).data,
            'expired': WarrantySerializer(expired, many=True).data
        }
        
        serializer = WarrantyExpiryReportSerializer(report_data)
        return Response(serializer.data)

    @action(detail=False, methods=['get'])
    def active(self, request):
        """Get only active warranties."""
        today = date.today()
        active_warranties = self.get_queryset().filter(
            start_date__lte=today,
            end_date__gte=today
        )
        serializer = self.get_serializer(active_warranties, many=True)
        return Response(serializer.data)


class ServiceRecordViewSet(viewsets.ModelViewSet):
    """
    ViewSet for service record management.
    """
    queryset = ServiceRecord.objects.all()
    serializer_class = ServiceRecordSerializer
    permission_classes = [permissions.IsAuthenticated, IsOwnerOrReadOnly]
    filter_backends = [filters.SearchFilter, filters.OrderingFilter]
    filterset_fields = ['service_type', 'asset', 'warranty_work']
    search_fields = ['description', 'work_performed', 'asset__name', 'vendor_name']
    ordering_fields = ['service_date', 'cost', 'created_at']
    ordering = ['-service_date']

    def get_queryset(self):
        """Filter service records by user's assets."""
        return self.queryset.filter(
            asset__property_obj__user=self.request.user
        ).select_related('asset')

    @action(detail=False, methods=['get'])
    def recent(self, request):
        """Get recent service records (last 30 days)."""
        recent_date = date.today() - timedelta(days=30)
        recent_records = self.get_queryset().filter(service_date__gte=recent_date)
        serializer = self.get_serializer(recent_records, many=True)
        return Response(serializer.data)

    @action(detail=False, methods=['get'])
    def costs_summary(self, request):
        """Get service costs summary."""
        user_records = self.get_queryset()
        
        # This year's costs
        year_start = date.today().replace(month=1, day=1)
        this_year_cost = user_records.filter(
            service_date__gte=year_start
        ).aggregate(total=Sum('cost'))['total'] or Decimal('0.00')
        
        # This month's costs
        month_start = date.today().replace(day=1)
        this_month_cost = user_records.filter(
            service_date__gte=month_start
        ).aggregate(total=Sum('cost'))['total'] or Decimal('0.00')
        
        # Warranty vs non-warranty costs
        warranty_cost = user_records.filter(
            warranty_work=True
        ).aggregate(total=Sum('cost'))['total'] or Decimal('0.00')
        
        non_warranty_cost = user_records.filter(
            warranty_work=False
        ).aggregate(total=Sum('cost'))['total'] or Decimal('0.00')
        
        return Response({
            'this_year_total': this_year_cost,
            'this_month_total': this_month_cost,
            'warranty_work_total': warranty_cost,
            'non_warranty_total': non_warranty_cost
        })


class MaintenanceScheduleViewSet(viewsets.ModelViewSet):
    """
    ViewSet for maintenance schedule management.
    """
    queryset = MaintenanceSchedule.objects.all()
    serializer_class = MaintenanceScheduleSerializer
    permission_classes = [permissions.IsAuthenticated, IsOwnerOrReadOnly]
    filter_backends = [filters.SearchFilter, filters.OrderingFilter]
    filterset_fields = ['is_active', 'asset']
    search_fields = ['schedule_name', 'description', 'asset__name', 'preferred_vendor_name']
    ordering_fields = ['next_due_date', 'frequency_months', 'created_at']
    ordering = ['next_due_date']

    def get_queryset(self):
        """Filter maintenance schedules by user's assets."""
        return self.queryset.filter(
            asset__property_obj__user=self.request.user
        ).select_related('asset')

    @action(detail=False, methods=['get'])
    def due_report(self, request):
        """Get maintenance due report."""
        user_schedules = self.get_queryset().filter(is_active=True)
        today = date.today()
        
        # Overdue
        overdue = user_schedules.filter(next_due_date__lt=today)
        
        # Due this week
        week_end = today + timedelta(days=7)
        due_this_week = user_schedules.filter(
            next_due_date__gte=today,
            next_due_date__lte=week_end
        )
        
        # Due this month
        month_end = today + timedelta(days=30)
        due_this_month = user_schedules.filter(
            next_due_date__gt=week_end,
            next_due_date__lte=month_end
        )
        
        report_data = {
            'overdue': MaintenanceScheduleSerializer(overdue, many=True).data,
            'due_this_week': MaintenanceScheduleSerializer(due_this_week, many=True).data,
            'due_this_month': MaintenanceScheduleSerializer(due_this_month, many=True).data
        }
        
        serializer = MaintenanceDueReportSerializer(report_data)
        return Response(serializer.data)

    @action(detail=True, methods=['post'])
    def mark_completed(self, request, pk=None):
        """Mark maintenance as completed and update next due date."""
        schedule = self.get_object()
        completion_date = request.data.get('completion_date', date.today())
        
        if isinstance(completion_date, str):
            completion_date = date.fromisoformat(completion_date)
        
        schedule.last_performed_date = completion_date
        schedule.update_next_due_date()
        
        return Response({'status': 'maintenance marked as completed'})


class AlertViewSet(viewsets.ModelViewSet):
    """
    ViewSet for alert management.
    """
    queryset = Alert.objects.all()
    serializer_class = AlertSerializer
    permission_classes = [permissions.IsAuthenticated, IsOwnerOrReadOnly]
    filter_backends = [filters.SearchFilter, filters.OrderingFilter]
    filterset_fields = ['alert_type', 'is_read', 'is_dismissed']
    search_fields = ['title', 'message']
    ordering_fields = ['alert_date', 'created_at']
    ordering = ['-alert_date', '-created_at']

    def get_queryset(self):
        """Filter alerts by user."""
        return self.queryset.filter(user=self.request.user)

    @action(detail=False, methods=['get'])
    def unread(self, request):
        """Get unread alerts."""
        unread_alerts = self.get_queryset().filter(is_read=False, is_dismissed=False)
        serializer = self.get_serializer(unread_alerts, many=True)
        return Response(serializer.data)

    @action(detail=False, methods=['get'])
    def urgent(self, request):
        """Get urgent alerts (due within 7 days)."""
        urgent_date = date.today() + timedelta(days=7)
        urgent_alerts = self.get_queryset().filter(
            alert_date__lte=urgent_date,
            is_dismissed=False
        )
        serializer = self.get_serializer(urgent_alerts, many=True)
        return Response(serializer.data)

    @action(detail=True, methods=['post'])
    def mark_read(self, request, pk=None):
        """Mark alert as read."""
        alert = self.get_object()
        alert.is_read = True
        alert.save()
        return Response({'status': 'alert marked as read'})

    @action(detail=True, methods=['post'])
    def dismiss(self, request, pk=None):
        """Dismiss alert."""
        alert = self.get_object()
        alert.is_dismissed = True
        alert.save()
        return Response({'status': 'alert dismissed'})

    @action(detail=False, methods=['post'])
    def mark_all_read(self, request):
        """Mark all alerts as read."""
        updated = self.get_queryset().filter(is_read=False).update(is_read=True)
        return Response({'status': f'{updated} alerts marked as read'})
