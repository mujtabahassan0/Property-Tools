from django.db import models
from django.core.validators import MinValueValidator
from django.utils import timezone
from decimal import Decimal
from datetime import timedelta
from auth_app.models import AllUser
from property.models import Property
from events.models import EventGeneratorMixin
import logging

logger = logging.getLogger(__name__)


class PaymentSchedule(EventGeneratorMixin, models.Model):
    """Universal payment schedule for all business objects"""
    
    OBJECT_TYPES = [
        ('insurance', 'Insurance'),
        ('lease', 'Lease'),
        ('loan', 'Loan'),
        ('property_tax', 'Property Tax'),
        ('service', 'Service'),
        ('association', 'Association Fee'),
    ]
    
    STATUS_CHOICES = [
        ('pending', 'Pending'),
        ('paid', 'Paid'),
        ('overdue', 'Overdue'),
        ('partial', 'Partially Paid'),
        ('cancelled', 'Cancelled'),
    ]
    
    FREQUENCY_CHOICES = [
        ('one_time', 'One Time'),
        ('monthly', 'Monthly'),
        ('quarterly', 'Quarterly'),
        ('semi_annually', 'Semi-Annually'),
        ('annually', 'Annually'),
        ('custom', 'Custom'),
    ]
    
    DIRECTION_CHOICES = [
        ('inbound', 'Inbound'),    # Money coming to you (rent)
        ('outbound', 'Outbound'),  # Money going from you (insurance, taxes, etc.)
    ]
    
    # Universal linking fields
    user = models.ForeignKey(AllUser, on_delete=models.CASCADE, related_name='payment_schedules')
    object_type = models.CharField(max_length=50, choices=OBJECT_TYPES, db_index=True)
    object_id = models.PositiveIntegerField(db_index=True)
    property_obj = models.ForeignKey(Property, on_delete=models.CASCADE, related_name='payment_schedules', null=True, blank=True)
    
    # Schedule details
    sequence_number = models.PositiveIntegerField(default=1, help_text="Payment number in sequence (1, 2, 3...)")
    due_date = models.DateField(db_index=True)
    expected_amount = models.DecimalField(max_digits=12, decimal_places=2, validators=[MinValueValidator(Decimal('0.01'))])
    description = models.CharField(max_length=255)
    frequency = models.CharField(max_length=20, choices=FREQUENCY_CHOICES, default='one_time')
    payment_direction = models.CharField(max_length=10, choices=DIRECTION_CHOICES, default='outbound')
    
    # Payment tracking
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='pending')
    paid_date = models.DateField(null=True, blank=True)
    paid_amount = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    
    # Linking to actual payment
    bank_transaction = models.ForeignKey(
        'finance.Transaction', 
        on_delete=models.SET_NULL, 
        null=True, 
        blank=True,
        related_name='payment_schedules'
    )
    gl_entry = models.ForeignKey(
        'finance.GeneralLedgerEntry',
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='payment_schedules'
    )
    
    # Metadata
    notes = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    created_by = models.ForeignKey(AllUser, on_delete=models.CASCADE, related_name='created_payment_schedules')
    
    class Meta:
        db_table = 'payment_schedule'
        ordering = ['due_date', 'sequence_number']
        indexes = [
            models.Index(fields=['object_type', 'object_id']),
            models.Index(fields=['due_date', 'status']),
            models.Index(fields=['user', 'status']),
            models.Index(fields=['property_obj', 'due_date']),
        ]
        unique_together = ['object_type', 'object_id', 'sequence_number']
    
    def __str__(self):
        return f"{self.get_object_type_display()} #{self.object_id} - Payment #{self.sequence_number} - ${self.expected_amount}"
    
    def get_business_object(self):
        """Get the related business object (Insurance, Lease, etc.)"""
        if self.object_type == 'insurance':
            from insurance.models import Insurance
            return Insurance.objects.filter(id=self.object_id).first()
        elif self.object_type == 'lease':
            from lease.models import Lease
            return Lease.objects.filter(id=self.object_id).first()
        elif self.object_type == 'loan':
            from loans.models import MultiPropertyLoan
            return MultiPropertyLoan.objects.filter(id=self.object_id).first()
        elif self.object_type == 'property_tax':
            from property_taxes.models import PropertyTax
            return PropertyTax.objects.filter(id=self.object_id).first()
        elif self.object_type == 'service':
            from services.models import Service
            return Service.objects.filter(id=self.object_id).first()
        elif self.object_type == 'association':
            from association.models import AssociationFee
            return AssociationFee.objects.filter(id=self.object_id).first()
        return None
    
    @property
    def is_overdue(self):
        """Check if payment is overdue"""
        if self.status == 'paid':
            return False
        return self.due_date < timezone.now().date()
    
    @property
    def days_until_due(self):
        """Days until payment is due (negative if overdue)"""
        return (self.due_date - timezone.now().date()).days
    
    @property
    def remaining_amount(self):
        """Amount still owed"""
        if self.status == 'paid':
            return Decimal('0.00')
        elif self.status == 'partial' and self.paid_amount:
            return self.expected_amount - self.paid_amount
        else:
            return self.expected_amount
    
    def mark_paid(self, amount=None, paid_date=None, bank_transaction=None, gl_entry=None):
        """Mark payment as paid"""
        self.paid_amount = amount or self.expected_amount
        self.paid_date = paid_date or timezone.now().date()
        self.bank_transaction = bank_transaction
        self.gl_entry = gl_entry
        
        if self.paid_amount >= self.expected_amount:
            self.status = 'paid'
        else:
            self.status = 'partial'
        
        self.save()
        
        # Sync events after status change
        self.sync_payment_events()
    
    def mark_unpaid(self):
        """Mark payment as unpaid (reverse payment)"""
        self.status = 'pending'
        self.paid_date = None
        self.paid_amount = None
        self.bank_transaction = None
        self.gl_entry = None
        self.save()
        
        # Sync events after status change
        self.sync_payment_events()
    
    def update_status(self):
        """Update status based on current state"""
        old_status = self.status
        
        if self.paid_amount and self.paid_amount >= self.expected_amount:
            self.status = 'paid'
        elif self.paid_amount and self.paid_amount > 0:
            self.status = 'partial'
        elif self.is_overdue:
            self.status = 'overdue'
        else:
            self.status = 'pending'
        
        self.save()
        
        # Sync events if status changed
        if old_status != self.status:
            self.sync_payment_events()
    
    @classmethod
    def get_unpaid_schedules_for_matching(cls, user, object_type=None, date_range_days=62):
        """Get unpaid payment schedules that could match bank transactions"""
        from django.utils import timezone
        from datetime import timedelta
        
        today = timezone.now().date()
        start_date = today - timedelta(days=date_range_days)
        end_date = today + timedelta(days=date_range_days)
        
        queryset = cls.objects.filter(
            user=user,
            status__in=['pending', 'overdue', 'partial'],
            due_date__range=[start_date, end_date]
        )
        
        if object_type:
            queryset = queryset.filter(object_type=object_type)
        
        return queryset.select_related('property_obj').order_by('due_date')
    
    @classmethod
    def create_schedule_for_object(cls, business_object, object_type, user, payment_dates_and_amounts, property=None):
        """Create payment schedule entries for a business object"""
        schedules = []
        
        for i, (due_date, amount, description) in enumerate(payment_dates_and_amounts, 1):
            schedule = cls.objects.create(
                user=user,
                object_type=object_type,
                object_id=business_object.id,
                property_obj=property or getattr(business_object, 'property', None),
                sequence_number=i,
                due_date=due_date,
                expected_amount=amount,
                description=description,
                created_by=user
            )
            schedules.append(schedule)
        
        return schedules
    
    def generate_events(self):
        """Generate payment reminder events for this payment schedule"""
        from events.models import Event
        
        # Only generate events for pending/overdue payments
        if self.status in ['paid', 'cancelled']:
            return
        
        try:
            today = timezone.now().date()
            
            # Map object types to specific payment event types
            event_type_mapping = {
                'association': ('payment_association_due', 'payment_association_overdue'),
                'insurance': ('payment_insurance_due', 'payment_insurance_overdue'),
                'lease': ('payment_lease_due', 'payment_lease_overdue'),
                'property_tax': ('payment_property_tax_due', 'payment_property_tax_overdue'),
                'service': ('payment_service_due', 'payment_service_overdue'),
            }
            
            # Determine event type and reminder date
            if self.is_overdue:
                event_type = event_type_mapping.get(self.object_type, ('payment_due', 'payment_overdue'))[1]
                event_date = self.due_date  # Event date is the original due date
            else:
                event_type = event_type_mapping.get(self.object_type, ('payment_due', 'payment_overdue'))[0]
                # Create reminder 7 days before due date, but not in the past
                reminder_date = self.due_date - timedelta(days=7)
                event_date = max(reminder_date, today)
            
            # Get the related business object for context
            business_object = self.get_business_object()
            business_name = ""
            if business_object:
                if hasattr(business_object, 'association'):
                    business_name = f" - {business_object.association}"
                elif hasattr(business_object, 'provider_name'):
                    business_name = f" - {business_object.provider_name}"
                elif hasattr(business_object, 'lender_name'):
                    business_name = f" - {business_object.lender_name}"
                elif hasattr(business_object, 'tenant_name'):
                    business_name = f" - {business_object.tenant_name}"
            
            # Create event title based on payment direction and type
            direction_text = "Payment Due" if self.payment_direction == 'outbound' else "Payment Expected"
            title = f"{self.get_object_type_display()} {direction_text}{business_name}"
            
            # Create description
            amount_text = f"${self.remaining_amount:,.2f}"
            if self.payment_direction == 'inbound':
                description = f"Expecting {amount_text} payment for {self.description}"
            else:
                description = f"Payment of {amount_text} due for {self.description}"
            
            if self.property_obj:
                description += f" at {self.property_obj.address1}"
            
            # Create the event
            Event.objects.create(
                title=title,
                description=description,
                event_date=event_date,
                event_type=event_type,
                related_property=self.property_obj,
                source_table=self._meta.db_table,
                source_id=str(self.id),
                created_by=self.user,
                is_completed=False
            )
            
            logger.info(f"Created payment event: {title} for {event_date}")
            
        except Exception as e:
            logger.error(f"Error creating payment event for PaymentSchedule {self.id}: {e}")
    
    def sync_payment_events(self):
        """Sync events when payment status changes"""
        try:
            # Remove existing events
            self.remove_events()
            
            # Generate new events based on current status
            self.generate_events()
            
        except Exception as e:
            logger.error(f"Error syncing payment events for PaymentSchedule {self.id}: {e}")


class PaymentScheduleTemplate(models.Model):
    """Templates for common payment schedules"""
    
    name = models.CharField(max_length=128)
    object_type = models.CharField(max_length=50, choices=PaymentSchedule.OBJECT_TYPES)
    frequency = models.CharField(max_length=20, choices=PaymentSchedule.FREQUENCY_CHOICES)
    number_of_payments = models.PositiveIntegerField()
    description_template = models.CharField(max_length=255, help_text="Use {sequence} and {date} placeholders")
    
    # Default settings
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    
    class Meta:
        db_table = 'payment_schedule_template'
    
    def __str__(self):
        return f"{self.name} - {self.get_object_type_display()}"
