from django.contrib import admin
from django.utils.html import format_html
from django.urls import reverse
from django.utils.safestring import mark_safe
from .models import (
    EntityType, Organization, PropertyOrganization,
    OrganizationDeadline, OrganizationAlert,
    OrganizationFileRelation, OrganizationScanResult
)

@admin.register(EntityType)
class EntityTypeAdmin(admin.ModelAdmin):
    list_display = ['name', 'code', 'category', 'is_active', 'created_at']
    list_filter = ['category', 'is_active', 'created_at']
    search_fields = ['name', 'code', 'description']
    ordering = ['category', 'name']
    readonly_fields = ['id', 'created_at']
    
    fieldsets = (
        (None, {
            'fields': ('name', 'code', 'category', 'description')
        }),
        ('Status', {
            'fields': ('is_active',)
        }),
        ('Metadata', {
            'fields': ('id', 'created_at'),
            'classes': ('collapse',)
        })
    )

class PropertyOrganizationInline(admin.TabularInline):
    model = PropertyOrganization
    extra = 0
    readonly_fields = ['id', 'created_at']
    fields = ['property', 'assigned_date', 'is_current', 'notes', 'created_at']

class OrganizationDeadlineInline(admin.TabularInline):
    model = OrganizationDeadline
    extra = 0
    readonly_fields = ['id', 'is_overdue', 'days_until_due', 'created_at']
    fields = ['deadline_name', 'deadline_type', 'due_date', 'is_completed', 'estimated_cost']
    
    def is_overdue(self, obj):
        if obj.is_overdue:
            return format_html('<span style="color: red;">Yes</span>')
        return 'No'
    is_overdue.short_description = 'Overdue'

class OrganizationFileRelationInline(admin.TabularInline):
    model = OrganizationFileRelation
    extra = 0
    readonly_fields = ['created_at']
    fields = ['file', 'document_type', 'relation_type', 'created_at']

@admin.register(Organization)
class OrganizationAdmin(admin.ModelAdmin):
    list_display = [
        'legal_name', 'entity_type', 'status', 'state_of_formation',
        'properties_count', 'upcoming_deadlines_count', 'overdue_deadlines_count',
        'created_at'
    ]
    list_filter = [
        'status', 'entity_type', 'state_of_formation', 'business_state',
        'is_active', 'created_at'
    ]
    search_fields = [
        'legal_name', 'dba_name', 'ein', 'state_id_number',
        'primary_contact_name', 'primary_contact_email'
    ]
    ordering = ['legal_name']
    readonly_fields = [
        'id', 'properties_count', 'upcoming_deadlines_count',
        'overdue_deadlines_count', 'created_at', 'updated_at'
    ]
    inlines = [PropertyOrganizationInline, OrganizationDeadlineInline, OrganizationFileRelationInline]
    
    fieldsets = (
        ('Basic Information', {
            'fields': (
                'user', 'entity_type', 'legal_name', 'dba_name',
                'state_of_formation', 'formation_date', 'ein',
                'state_id_number', 'status'
            )
        }),
        ('Business Address', {
            'fields': (
                'business_address_line1', 'business_address_line2',
                'business_city', 'business_state', 'business_zip'
            ),
            'classes': ('collapse',)
        }),
        ('Registered Agent', {
            'fields': (
                'registered_agent_name', 'registered_agent_address_line1',
                'registered_agent_address_line2', 'registered_agent_city',
                'registered_agent_state', 'registered_agent_zip'
            ),
            'classes': ('collapse',)
        }),
        ('Mailing Address', {
            'fields': (
                'mailing_address_line1', 'mailing_address_line2',
                'mailing_city', 'mailing_state', 'mailing_zip'
            ),
            'classes': ('collapse',)
        }),
        ('Contact Information', {
            'fields': (
                'primary_contact_name', 'primary_contact_email',
                'primary_contact_phone'
            )
        }),
        ('Additional Information', {
            'fields': ('notes', 'is_active')
        }),
        ('Statistics', {
            'fields': (
                'properties_count', 'upcoming_deadlines_count',
                'overdue_deadlines_count'
            ),
            'classes': ('collapse',)
        }),
        ('Metadata', {
            'fields': ('id', 'created_at', 'updated_at'),
            'classes': ('collapse',)
        })
    )
    
    def properties_count(self, obj):
        count = obj.properties_count
        if count > 0:
            url = reverse('admin:organizations_propertyorganization_changelist')
            return format_html(
                '<a href="{}?organization__id__exact={}">{}</a>',
                url, obj.id, count
            )
        return count
    properties_count.short_description = 'Properties'
    
    def upcoming_deadlines_count(self, obj):
        count = obj.upcoming_deadlines_count
        if count > 0:
            return format_html('<span style="color: orange;">{}</span>', count)
        return count
    upcoming_deadlines_count.short_description = 'Upcoming Deadlines'
    
    def overdue_deadlines_count(self, obj):
        count = obj.overdue_deadlines_count
        if count > 0:
            return format_html('<span style="color: red;">{}</span>', count)
        return count
    overdue_deadlines_count.short_description = 'Overdue Deadlines'

@admin.register(PropertyOrganization)
class PropertyOrganizationAdmin(admin.ModelAdmin):
    list_display = [
        'property', 'organization', 'assigned_date', 'is_current', 'created_at'
    ]
    list_filter = ['is_current', 'assigned_date', 'created_at']
    search_fields = [
        'property__address1', 'property__city', 'organization__legal_name'
    ]
    ordering = ['-assigned_date']
    readonly_fields = ['id', 'created_at']
    
    fieldsets = (
        (None, {
            'fields': ('property', 'organization', 'assigned_date', 'is_current', 'notes')
        }),
        ('Metadata', {
            'fields': ('id', 'created_at'),
            'classes': ('collapse',)
        })
    )

@admin.register(OrganizationDeadline)
class OrganizationDeadlineAdmin(admin.ModelAdmin):
    list_display = [
        'deadline_name', 'organization', 'deadline_type', 'due_date',
        'is_completed', 'is_overdue_display', 'estimated_cost'
    ]
    list_filter = [
        'deadline_type', 'is_completed', 'is_active',
        'due_date', 'created_at'
    ]
    search_fields = ['deadline_name', 'description', 'organization__legal_name']
    ordering = ['due_date']
    readonly_fields = ['id', 'is_overdue', 'days_until_due', 'created_at', 'updated_at']
    
    fieldsets = (
        ('Deadline Information', {
            'fields': (
                'organization', 'deadline_name', 'deadline_type',
                'due_date', 'estimated_cost'
            )
        }),
        ('Description', {
            'fields': ('description',)
        }),
        ('Status', {
            'fields': ('is_completed', 'completed_date', 'is_active')
        }),
        ('Calculated Fields', {
            'fields': ('is_overdue', 'days_until_due'),
            'classes': ('collapse',)
        }),
        ('Metadata', {
            'fields': ('id', 'created_at', 'updated_at'),
            'classes': ('collapse',)
        })
    )
    
    def is_overdue_display(self, obj):
        if obj.is_overdue:
            return format_html('<span style="color: red;">Yes</span>')
        return 'No'
    is_overdue_display.short_description = 'Overdue'
    
    actions = ['mark_completed', 'mark_incomplete']
    
    def mark_completed(self, request, queryset):
        from datetime import date
        updated = queryset.update(is_completed=True, completed_date=date.today())
        self.message_user(request, f'{updated} deadlines marked as completed.')
    mark_completed.short_description = 'Mark selected deadlines as completed'
    
    def mark_incomplete(self, request, queryset):
        updated = queryset.update(is_completed=False, completed_date=None)
        self.message_user(request, f'{updated} deadlines marked as incomplete.')
    mark_incomplete.short_description = 'Mark selected deadlines as incomplete'

@admin.register(OrganizationAlert)
class OrganizationAlertAdmin(admin.ModelAdmin):
    list_display = [
        'title', 'organization', 'alert_type', 'alert_date',
        'is_read', 'is_dismissed', 'created_at'
    ]
    list_filter = [
        'alert_type', 'is_read', 'is_dismissed', 'alert_date', 'created_at'
    ]
    search_fields = ['title', 'message', 'organization__legal_name']
    ordering = ['-alert_date', '-created_at']
    readonly_fields = ['id', 'created_at']
    
    fieldsets = (
        ('Alert Information', {
            'fields': (
                'organization', 'deadline', 'alert_type',
                'title', 'message', 'alert_date'
            )
        }),
        ('Status', {
            'fields': ('is_read', 'is_dismissed')
        }),
        ('Metadata', {
            'fields': ('id', 'created_at'),
            'classes': ('collapse',)
        })
    )
    
    actions = ['mark_read', 'mark_unread', 'dismiss_alerts']
    
    def mark_read(self, request, queryset):
        updated = queryset.update(is_read=True)
        self.message_user(request, f'{updated} alerts marked as read.')
    mark_read.short_description = 'Mark selected alerts as read'
    
    def mark_unread(self, request, queryset):
        updated = queryset.update(is_read=False)
        self.message_user(request, f'{updated} alerts marked as unread.')
    mark_unread.short_description = 'Mark selected alerts as unread'
    
    def dismiss_alerts(self, request, queryset):
        updated = queryset.update(is_dismissed=True)
        self.message_user(request, f'{updated} alerts dismissed.')
    dismiss_alerts.short_description = 'Dismiss selected alerts'

@admin.register(OrganizationFileRelation)
class OrganizationFileRelationAdmin(admin.ModelAdmin):
    list_display = [
        'organization', 'file_name', 'document_type', 'file_size', 'created_at'
    ]
    list_filter = ['document_type', 'relation_type', 'created_at']
    search_fields = [
        'organization__legal_name', 'file__file_name', 'file__description'
    ]
    ordering = ['-created_at']
    readonly_fields = ['created_at']
    
    def file_name(self, obj):
        return obj.file.file_name
    file_name.short_description = 'File Name'
    
    def file_size(self, obj):
        size = obj.file.file_size
        if size:
            # Convert bytes to human readable format
            for unit in ['B', 'KB', 'MB', 'GB']:
                if size < 1024.0:
                    return f"{size:.1f} {unit}"
                size /= 1024.0
            return f"{size:.1f} TB"
        return 'Unknown'
    file_size.short_description = 'File Size'

@admin.register(OrganizationScanResult)
class OrganizationScanResultAdmin(admin.ModelAdmin):
    list_display = [
        'legal_name', 'entity_type', 'file_name', 'confidence_score',
        'is_processed', 'is_approved', 'created_at'
    ]
    list_filter = [
        'is_processed', 'is_approved', 'entity_type',
        'state_of_formation', 'created_at'
    ]
    search_fields = [
        'legal_name', 'dba_name', 'ein', 'file__file_name'
    ]
    ordering = ['-created_at']
    readonly_fields = ['id', 'created_at', 'updated_at']
    
    fieldsets = (
        ('File Information', {
            'fields': ('user', 'file')
        }),
        ('Extracted Organization Data', {
            'fields': (
                'legal_name', 'dba_name', 'entity_type',
                'state_of_formation', 'formation_date', 'ein',
                'state_id_number'
            )
        }),
        ('Address Information', {
            'fields': (
                'business_address_line1', 'business_city',
                'business_state', 'business_zip'
            ),
            'classes': ('collapse',)
        }),
        ('Contact Information', {
            'fields': (
                'primary_contact_name', 'primary_contact_email',
                'primary_contact_phone'
            ),
            'classes': ('collapse',)
        }),
        ('Processing Status', {
            'fields': (
                'is_processed', 'is_approved', 'confidence_score'
            )
        }),
        ('Raw Data', {
            'fields': ('raw_data',),
            'classes': ('collapse',)
        }),
        ('Metadata', {
            'fields': ('id', 'created_at', 'updated_at'),
            'classes': ('collapse',)
        })
    )
    
    def file_name(self, obj):
        return obj.file.file_name if obj.file else 'No file'
    file_name.short_description = 'File Name'
    
    actions = ['approve_scan_results', 'reject_scan_results']
    
    def approve_scan_results(self, request, queryset):
        approved_count = 0
        for scan_result in queryset:
            if not scan_result.is_approved:
                try:
                    organization = scan_result.approve_and_create_organization()
                    if organization:
                        approved_count += 1
                except Exception as e:
                    self.message_user(
                        request,
                        f'Error approving {scan_result.legal_name}: {str(e)}',
                        level='ERROR'
                    )
        
        self.message_user(
            request,
            f'{approved_count} scan results approved and organizations created.'
        )
    approve_scan_results.short_description = 'Approve selected scan results'
    
    def reject_scan_results(self, request, queryset):
        updated = queryset.update(is_processed=True)
        self.message_user(request, f'{updated} scan results rejected.')
    reject_scan_results.short_description = 'Reject selected scan results'

# Customize admin site header and title
admin.site.site_header = 'Organizations Management Admin'
admin.site.site_title = 'Organizations Admin'
admin.site.index_title = 'Organizations Management System' 