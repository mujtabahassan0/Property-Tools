from django.contrib import admin
from django.utils.html import format_html
from django.utils import timezone
from .models import (
    AssetCategory,
    Asset,
    Warranty,
    ServiceRecord,
    MaintenanceSchedule,
    Alert
)


@admin.register(AssetCategory)
class AssetCategoryAdmin(admin.ModelAdmin):
    list_display = ['name', 'parent_category', 'expected_lifespan_years', 'maintenance_frequency_months', 'asset_count']
    list_filter = ['parent_category', 'expected_lifespan_years']
    search_fields = ['name', 'description']
    ordering = ['name']
    
    def asset_count(self, obj):
        return obj.assets.count()
    asset_count.short_description = 'Assets'


class WarrantyInline(admin.TabularInline):
    model = Warranty
    extra = 0
    fields = ['warranty_type', 'start_date', 'end_date', 'vendor_name', 'coverage_description']


class ServiceRecordInline(admin.TabularInline):
    model = ServiceRecord
    extra = 0
    fields = ['service_date', 'service_type', 'vendor_name', 'cost', 'condition_after']


class MaintenanceScheduleInline(admin.TabularInline):
    model = MaintenanceSchedule
    extra = 0
    fields = ['schedule_name', 'frequency_months', 'next_due_date', 'preferred_vendor_name', 'is_active']


@admin.register(Asset)
class AssetAdmin(admin.ModelAdmin):
    list_display = ['name', 'property_obj', 'category', 'brand', 'condition_rating', 'replacement_status_display', 'is_active']
    list_filter = ['category', 'condition_rating', 'is_active', 'property_obj']
    search_fields = ['name', 'brand', 'model', 'serial_number', 'location_description']
    readonly_fields = ['created_at', 'updated_at', 'age_years', 'replacement_status', 'condition_status']
    
    fieldsets = (
        ('Basic Information', {
            'fields': ('property_obj', 'category', 'name', 'brand', 'model', 'serial_number')
        }),
        ('Location & Installation', {
            'fields': ('location_description', 'install_date', 'expected_replacement_date')
        }),
        ('Valuation & Condition', {
            'fields': ('purchase_price', 'current_value', 'condition_rating')
        }),
        ('Status & Notes', {
            'fields': ('notes', 'is_active')
        }),
        ('System Information', {
            'fields': ('age_years', 'replacement_status', 'condition_status', 'created_at', 'updated_at'),
            'classes': ('collapse',)
        }),
    )
    
    inlines = [WarrantyInline, ServiceRecordInline, MaintenanceScheduleInline]
    
    def replacement_status_display(self, obj):
        status = obj.replacement_status
        colors = {
            'Overdue': 'red',
            'Due Soon': 'orange', 
            'Due This Year': 'yellow',
            'Future': 'green',
            'Unknown': 'gray'
        }
        color = colors.get(status, 'black')
        return format_html('<span style="color: {};">{}</span>', color, status)
    replacement_status_display.short_description = 'Replacement Status'


@admin.register(Warranty)
class WarrantyAdmin(admin.ModelAdmin):
    list_display = ['asset', 'warranty_type', 'start_date', 'end_date', 'expiry_status_display', 'vendor_name']
    list_filter = ['warranty_type', 'end_date']
    search_fields = ['asset__name', 'vendor_name', 'coverage_description']
    date_hierarchy = 'end_date'
    
    def expiry_status_display(self, obj):
        status = obj.expiry_status
        colors = {
            'Expired': 'red',
            'Expiring Soon': 'orange',
            'Expiring This Quarter': 'yellow',
            'Active': 'green'
        }
        color = colors.get(status, 'black')
        return format_html('<span style="color: {};">{}</span>', color, status)
    expiry_status_display.short_description = 'Status'


@admin.register(ServiceRecord)
class ServiceRecordAdmin(admin.ModelAdmin):
    list_display = ['asset', 'service_date', 'service_type', 'vendor_name', 'cost', 'warranty_work', 'condition_improvement_display']
    list_filter = ['service_type', 'warranty_work', 'service_date']
    search_fields = ['asset__name', 'vendor_name', 'description', 'work_performed']
    date_hierarchy = 'service_date'
    
    fieldsets = (
        ('Service Information', {
            'fields': ('asset', 'service_date', 'service_type', 'vendor_name')
        }),
        ('Work Details', {
            'fields': ('description', 'work_performed', 'parts_replaced', 'cost', 'warranty_work')
        }),
        ('Condition Assessment', {
            'fields': ('condition_before', 'condition_after', 'next_service_due')
        }),
        ('Additional Notes', {
            'fields': ('recommendations',),
            'classes': ('collapse',)
        }),
    )
    
    def condition_improvement_display(self, obj):
        improvement = obj.condition_improvement
        if improvement is None:
            return '-'
        elif improvement > 0:
            return format_html('<span style="color: green;">+{}</span>', improvement)
        elif improvement < 0:
            return format_html('<span style="color: red;">{}</span>', improvement)
        else:
            return '0'
    condition_improvement_display.short_description = 'Condition Δ'


@admin.register(MaintenanceSchedule)
class MaintenanceScheduleAdmin(admin.ModelAdmin):
    list_display = ['asset', 'schedule_name', 'frequency_months', 'next_due_date', 'is_overdue_display', 'preferred_vendor_name', 'is_active']
    list_filter = ['is_active', 'frequency_months']
    search_fields = ['asset__name', 'schedule_name', 'description', 'preferred_vendor_name']
    date_hierarchy = 'next_due_date'
    
    def is_overdue_display(self, obj):
        if obj.is_overdue:
            return format_html('<span style="color: red;">Overdue</span>')
        else:
            days = obj.days_until_due
            if days <= 7:
                return format_html('<span style="color: orange;">Due in {} days</span>', days)
            else:
                return format_html('<span style="color: green;">Due in {} days</span>', days)
    is_overdue_display.short_description = 'Status'


@admin.register(Alert)
class AlertAdmin(admin.ModelAdmin):
    list_display = ['title', 'alert_type', 'user', 'asset', 'alert_date', 'is_urgent_display', 'is_read', 'is_dismissed']
    list_filter = ['alert_type', 'is_read', 'is_dismissed', 'alert_date']
    search_fields = ['title', 'message', 'user__email', 'asset__name']
    date_hierarchy = 'alert_date'
    
    def is_urgent_display(self, obj):
        if obj.is_urgent:
            return format_html('<span style="color: red;">Urgent</span>')
        else:
            return format_html('<span style="color: green;">Normal</span>')
    is_urgent_display.short_description = 'Priority'


# Customize admin site header
admin.site.site_header = "Property Tools Asset Management"
admin.site.site_title = "Asset Management"
admin.site.index_title = "Asset Management Administration"
