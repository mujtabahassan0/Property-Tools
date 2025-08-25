from django.db import models
from django.core.validators import MinValueValidator
from django.utils import timezone
from dateutil.relativedelta import relativedelta
from auth_app.models import AllUser
from property.models import Property
from finance.models import Account
from events.models import EventGeneratorMixin, Event
from django.db.models.signals import pre_delete
from django.dispatch import receiver
from datetime import timedelta
import logging
import time

logger = logging.getLogger(__name__)

class MultiPropertyLoan(EventGeneratorMixin, models.Model):
    LOAN_TYPES = [
        ('fixed', 'Fixed Rate'),
        ('arm', 'Adjustable Rate'),
        ('balloon', 'Balloon'),
        ('interest_only', 'Interest Only')
    ]

    PAYMENT_FREQUENCIES = [
        ('monthly', 'Monthly'),
        ('bi_weekly', 'Bi-Weekly'),
        ('quarterly', 'Quarterly'),
        ('annually', 'Annually')
    ]

    user = models.ForeignKey(AllUser, on_delete=models.CASCADE, related_name='loans')
    loan_type = models.CharField(max_length=20, choices=LOAN_TYPES,blank=True,null=True)
    lender_name = models.CharField(max_length=128)
    loan_amount = models.FloatField(validators=[MinValueValidator(0.01)])
    interest_rate = models.FloatField(validators=[MinValueValidator(0)])
    start_date = models.DateField()
    term_years = models.IntegerField(validators=[MinValueValidator(1)])
    payment_frequency = models.CharField(max_length=20, choices=PAYMENT_FREQUENCIES, default='monthly')

    loan_number = models.CharField(max_length=50, blank=True)
    description = models.TextField(blank=True)
    escrow_amount = models.FloatField(default=0.0)
    is_active = models.BooleanField(default=True)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    document_files = models.ManyToManyField(
        'filesystem.FileSystem',
        related_name='loans',
        limit_choices_to={'object_type': 'loan'},
        blank=True
    )

    @property
    def monthly_payment(self):
        monthly_rate = (self.interest_rate / 100) / 12
        num_payments = self.term_years * 12

        if monthly_rate == 0:
            return self.loan_amount / num_payments

        return (self.loan_amount * monthly_rate * (1 + monthly_rate)**num_payments) / ((1 + monthly_rate)**num_payments - 1)

    def get_total_monthly_payment(self):
        base_payment = self.monthly_payment
        total_escrow = sum(
            alloc.tax_escrow_amount + alloc.insurance_escrow_amount
            for alloc in self.allocations.all()
            if alloc.has_escrow
        )
        return base_payment + total_escrow

    def get_master_amortization_schedule(self):
        monthly_rate = (self.interest_rate / 100) / 12
        num_payments = self.term_years * 12
        payment = self.monthly_payment
        balance = self.loan_amount
        schedule = []

        total_tax_escrow = sum(
            alloc.tax_escrow_amount
            for alloc in self.allocations.all()
            if alloc.has_escrow
        )
        total_insurance_escrow = sum(
            alloc.insurance_escrow_amount
            for alloc in self.allocations.all()
            if alloc.has_escrow
        )

        for payment_number in range(1, num_payments + 1):
            interest_paid = balance * monthly_rate
            principal_paid = payment - interest_paid
            balance -= principal_paid

            payment_date = self.start_date + relativedelta(months=payment_number-1)

            schedule.append({
                'payment_number': payment_number,
                'payment_date': payment_date,
                'payment_amount': payment,
                'principal_paid': principal_paid,
                'interest_paid': interest_paid,
                'remaining_balance': max(0, balance),
                'tax_escrow': total_tax_escrow,
                'insurance_escrow': total_insurance_escrow,
                'total_payment': payment + total_tax_escrow + total_insurance_escrow
            })

        return schedule

    def get_property_amortization_schedule(self, property_id):
        allocation = self.allocations.filter(property_id=property_id).first()

        if not allocation:
            raise ValueError(f"No allocation found for property {property_id}")

        master_schedule = self.get_master_amortization_schedule()
        allocation_factor = allocation.allocation_percentage / 100

        return [{
            'payment_number': payment['payment_number'],
            'payment_date': payment['payment_date'],
            'payment_amount': payment['payment_amount'] * allocation_factor,
            'principal_paid': payment['principal_paid'] * allocation_factor,
            'interest_paid': payment['interest_paid'] * allocation_factor,
            'remaining_balance': payment['remaining_balance'] * allocation_factor,
            'allocation_percentage': allocation.allocation_percentage,
            'tax_escrow': allocation.tax_escrow_amount if allocation.has_escrow else 0.0,
            'insurance_escrow': allocation.insurance_escrow_amount if allocation.has_escrow else 0.0,
            'total_payment': (
                (payment['payment_amount'] * allocation_factor) +
                (allocation.tax_escrow_amount if allocation.has_escrow else 0.0) +
                (allocation.insurance_escrow_amount if allocation.has_escrow else 0.0)
            )
        } for payment in master_schedule]

    def generate_amortization_schedule(self):
        import time
        start = time.time()
        AmortizationEntry.objects.filter(
            loan_type='loan',
            loan_id=self.id
        ).delete()

        monthly_payment = self.monthly_payment
        remaining_balance = self.loan_amount
        payment_date = self.start_date
        payment_number = 1

        entries = []
        while remaining_balance > 0:
            interest_paid = remaining_balance * (self.interest_rate / 1200)
            principal_paid = min(monthly_payment - interest_paid, remaining_balance)

            if principal_paid < 0:
                break

            remaining_balance -= principal_paid

            entries.append(AmortizationEntry(
                loan_type='loan',
                loan_id=self.id,
                payment_number=payment_number,
                payment_date=payment_date,
                payment_amount=monthly_payment,
                principal_paid=principal_paid,
                interest_paid=interest_paid,
                remaining_balance=remaining_balance,
                tax_escrow_amount=self.escrow_amount / 12 if self.escrow_amount else 0,
                total_payment=monthly_payment + (self.escrow_amount / 12 if self.escrow_amount else 0)
            ))

            payment_date = payment_date.replace(day=1)
            payment_date = payment_date + timezone.timedelta(days=32)
            payment_date = payment_date.replace(day=1)
            payment_number += 1

        AmortizationEntry.objects.bulk_create(entries)
        logger.info(f"generate_amortization_schedule for loan {self.id} took {time.time() - start:.2f} seconds")

    def get_allocation_summary(self):
        return [{
            'property_id': alloc.property.id,
            'property_address': f"{alloc.property.address1}, {alloc.property.city}",
            'allocation_percentage': alloc.allocation_percentage,
            'allocation_amount': alloc.allocation_amount,
            'monthly_payment': self.monthly_payment * (alloc.allocation_percentage / 100)
        } for alloc in self.allocations.all()]

    def generate_events(self):
        """Generate events for loan deadlines"""
        # For multi-property loans, we'll create events based on the first property
        # since the loan itself doesn't have a specific property
        first_allocation = self.allocations.first()
        if not first_allocation:
            logger.warning(f"Loan {self.id} has no property allocations, cannot generate events")
            return

        # Calculate loan maturity date
        maturity_date = self.start_date + relativedelta(years=self.term_years)
        
        # Create single loan maturity event
        try:
            Event.objects.create(
                title=f'Loan Maturity - {self.lender_name}',
                description=f'Final loan payment due for {first_allocation.property.address1}',
                event_date=maturity_date,
                event_type='loan_maturity',
                related_property=first_allocation.property,
                source_table=self._meta.db_table,
                source_id=self.id,
                created_by=first_allocation.property.user,
            )
            logger.info(f"Created event: Loan Maturity for {maturity_date}")
        except Exception as e:
            logger.error(f"Error creating event for Loan {self.id}: {e}")

    def delete(self):
        try:
            AmortizationEntry.objects.filter(
                loan_type='loan',
                loan_id=self.id
            ).delete()

            for allocation in self.allocations.all():
                AmortizationEntry.objects.filter(
                    loan_type='allocation',
                    loan_id=allocation.id
                ).delete()

            super().delete()
        except Exception as e:
            logger.error(f"Error deleting loan: {str(e)}", exc_info=True)
            raise

class MultiPropertyLoanAllocation(models.Model):
    loan = models.ForeignKey(MultiPropertyLoan, on_delete=models.CASCADE, related_name='allocations')
    property = models.ForeignKey(Property, on_delete=models.CASCADE, related_name='loan_allocations')
    allocation_percentage = models.FloatField(
        validators=[MinValueValidator(0)],
        help_text="Percentage of loan allocated to this property"
    )
    allocation_amount = models.FloatField(null=True, blank=True)
    start_date = models.DateField(null=True, blank=True)
    end_date = models.DateField(null=True, blank=True)
    is_active = models.BooleanField(default=True)

    tax_escrow_amount = models.FloatField(default=0.0)
    insurance_escrow_amount = models.FloatField(default=0.0)
    has_escrow = models.BooleanField(default=False)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        unique_together = ('loan', 'property')

    def save(self, *args, **kwargs):
        if not self.allocation_amount and self.loan and self.allocation_percentage:
            self.allocation_amount = (self.allocation_percentage / 100) * self.loan.loan_amount
        super().save(*args, **kwargs)

    def get_monthly_payment(self):
        return self.loan.monthly_payment * (self.allocation_percentage / 100)

    def get_monthly_payment_with_escrow(self):
        base_payment = self.get_monthly_payment()
        if self.has_escrow:
            return base_payment + self.tax_escrow_amount + self.insurance_escrow_amount
        return base_payment

    def generate_amortization_entries(self, property_id):
        start = time.time()
        AmortizationEntry.objects.filter(
            loan_type='allocation',
            loan_id=self.id,
            property_id=property_id
        ).delete()

        master_schedule = self.loan.get_master_amortization_schedule()
        allocation_factor = self.allocation_percentage / 100

        entries = []
        for payment in master_schedule:
            entries.append(AmortizationEntry(
                loan_type='allocation',
                loan_id=self.id,
                payment_number=payment['payment_number'],
                payment_date=payment['payment_date'],
                payment_amount=payment['payment_amount'] * allocation_factor,
                principal_paid=payment['principal_paid'] * allocation_factor,
                interest_paid=payment['interest_paid'] * allocation_factor,
                remaining_balance=payment['remaining_balance'] * allocation_factor,
                allocation_percentage=self.allocation_percentage,
                tax_escrow_amount=self.tax_escrow_amount if self.has_escrow else 0,
                insurance_escrow_amount=self.insurance_escrow_amount if self.has_escrow else 0,
                total_payment=(payment['payment_amount'] * allocation_factor) +
                              (self.tax_escrow_amount + self.insurance_escrow_amount if self.has_escrow else 0),
                property_id=property_id
            ))
        AmortizationEntry.objects.bulk_create(entries)
        logger.info(f"generate_amortization_entries for allocation {self.id} took {time.time() - start:.2f} seconds")

    def get_property_amortization_schedule(self):
        logger.info("Starting get_property_amortization_schedule")

        master_schedule = self.loan.get_master_amortization_schedule()
        allocation_factor = self.allocation_percentage / 100

        logger.info(f"Generating schedule for property allocation. has_escrow: {self.has_escrow}")
        logger.info(f"Escrow amounts - tax: {self.tax_escrow_amount}, insurance: {self.insurance_escrow_amount}")

        schedule = []
        for payment in master_schedule:
            entry = {
                'payment_number': payment['payment_number'],
                'payment_date': payment['payment_date'],
                'payment_amount': payment['payment_amount'] * allocation_factor,
                'principal_paid': payment['principal_paid'] * allocation_factor,
                'interest_paid': payment['interest_paid'] * allocation_factor,
                'remaining_balance': payment['remaining_balance'] * allocation_factor,
                'allocation_percentage': self.allocation_percentage,
                'tax_escrow': self.tax_escrow_amount if self.has_escrow else 0.0,
                'insurance_escrow': self.insurance_escrow_amount if self.has_escrow else 0.0,
                'total_payment': (
                    (payment['payment_amount'] * allocation_factor) +
                    (self.tax_escrow_amount if self.has_escrow else 0.0) +
                    (self.insurance_escrow_amount if self.has_escrow else 0.0)
                )
            }
            schedule.append(entry)

        return schedule

class AmortizationEntry(models.Model):
    loan_type = models.CharField(max_length=50)
    loan_id = models.IntegerField()
    payment_number = models.IntegerField()
    payment_date = models.DateField()
    payment_amount = models.FloatField()
    principal_paid = models.FloatField()
    interest_paid = models.FloatField()
    remaining_balance = models.FloatField()
    allocation_percentage = models.FloatField(null=True, blank=True)
    is_actual = models.BooleanField(default=False)
    actual_payment_date = models.DateField(null=True, blank=True)
    tax_escrow_amount = models.FloatField(default=0.0)
    insurance_escrow_amount = models.FloatField(default=0.0)
    total_payment = models.FloatField()
    property = models.ForeignKey(
        Property,
        on_delete=models.CASCADE,
        related_name='amortization_entries',
        null=True
    )

    class Meta:
        ordering = ['payment_date', 'payment_number']

@receiver(pre_delete, sender=Property)
def delete_associated_loans(sender, instance, **kwargs):
    """
    When a property is deleted:
    1. Find all loans associated with this property through allocations
    2. Delete those loans and their allocations
    """
    try:
        # Get all loan allocations for this property
        allocations = instance.loan_allocations.all()
        
        # Get unique loans from allocations
        loans_to_delete = set(allocation.loan for allocation in allocations)
        
        # Delete each loan (this will cascade delete allocations)
        for loan in loans_to_delete:
            logger.info(f"Deleting loan {loan.id} due to property {instance.id} deletion")
            loan.delete()
            
    except Exception as e:
        logger.error(f"Error deleting associated loans: {str(e)}", exc_info=True)