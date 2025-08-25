from django.contrib import admin
from .models import PaymentSchedule, PaymentScheduleTemplate


@admin.register(PaymentSchedule)
class PaymentScheduleAdmin(admin.ModelAdmin):
    list_display = [
        'id', 'object_type', 'object_id', 'sequence_number',
        'due_date', 'expected_amount', 'payment_direction', 'status', 
        'property_obj', 'user', 'is_overdue'
    ]
    list_filter = [
        'object_type', 'payment_direction', 'status', 'frequency', 
        'due_date', 'created_at'
    ]
    search_fields = [
        'description', 'notes', 'user__email',
        'property_obj__property_name'
    ]
    readonly_fields = [
        'created_at', 'updated_at', 'is_overdue',
        'days_until_due', 'remaining_amount'
    ]
    date_hierarchy = 'due_date'
    ordering = ['-due_date', 'sequence_number']
    
    fieldsets = (
        ('Object Linking', {
            'fields': ('object_type', 'object_id', 'property_obj')
        }),
        ('Schedule Details', {
            'fields': (
                'sequence_number', 'due_date', 'expected_amount',
                'description', 'frequency', 'payment_direction'
            )
        }),
        ('Payment Tracking', {
            'fields': (
                'status', 'paid_date', 'paid_amount',
                'bank_transaction', 'gl_entry'
            )
        }),
        ('Metadata', {
            'fields': ('notes', 'user', 'created_by')
        }),
        ('Read-only Info', {
            'fields': (
                'is_overdue', 'days_until_due', 'remaining_amount',
                'created_at', 'updated_at'
            ),
            'classes': ('collapse',)
        })
    )
    
    def get_queryset(self, request):
        return super().get_queryset(request).select_related(
            'user', 'property_obj', 'created_by', 'bank_transaction', 'gl_entry'
        )


@admin.register(PaymentScheduleTemplate)
class PaymentScheduleTemplateAdmin(admin.ModelAdmin):
    list_display = [
        'name', 'object_type', 'frequency', 'number_of_payments',
        'is_active', 'created_at'
    ]
    list_filter = ['object_type', 'frequency', 'is_active', 'created_at']
    search_fields = ['name', 'description_template']
    ordering = ['object_type', 'name']
