from datetime import date
from dateutil.relativedelta import relativedelta
from decimal import Decimal
from typing import List, Tuple, Optional
import logging

logger = logging.getLogger(__name__)


class PaymentCalculatorService:
    """
    Service to calculate payment schedules for business objects.
    Extracts payment logic from financial forecasting but applies it to payment schedules.
    """
    
    @staticmethod
    def extract_payment_info(business_object, object_type: str) -> dict:
        """Extract payment information from a business object"""
        
        if object_type == 'insurance':
            return {
                'start_date': business_object.policy_start_date,
                'end_date': business_object.policy_end_date,
                'amount': Decimal(str(business_object.premium)),
                'frequency': business_object.payment_frequency,
                'direction': 'outbound',
                'description_template': f"Insurance payment - {business_object.payment_frequency}",
                'property': business_object.property,
                'user': business_object.property.user
            }
            
        elif object_type == 'lease':
            return {
                'start_date': business_object.start_date,
                'end_date': business_object.end_date,
                'amount': Decimal(str(business_object.monthly_rent)),
                'frequency': business_object.payment_frequency,
                'direction': 'inbound',
                'description_template': f"Rent receivable - {business_object.tenant_name}",
                'property': business_object.property,
                'user': business_object.property.user
            }
            
        elif object_type == 'association':
            return {
                'start_date': business_object.start_date,
                'end_date': business_object.end_date,
                'amount': Decimal(str(business_object.fee_amount)),
                'frequency': business_object.payment_frequency,
                'direction': 'outbound',
                'description_template': f"Association fee payment - {business_object.association}",
                'property': business_object.property,
                'user': business_object.property.user
            }
            
        elif object_type == 'property_tax':
            return {
                'start_date': business_object.due_date,
                'end_date': business_object.due_date,  # Property tax is one-time
                'amount': business_object.amount,
                'frequency': 'one_time',
                'direction': 'outbound',
                'description_template': f"Property tax payment - {business_object.assessment_year}",
                'property': business_object.property_id,
                'user': business_object.property_id.user
            }
            
        elif object_type == 'service':
            return {
                'start_date': business_object.start_date,
                'end_date': business_object.end_date,
                'amount': Decimal(str(business_object.amount)),
                'frequency': business_object.payment_frequency,
                'direction': 'outbound',
                'description_template': f"Service payment - {business_object.provider_name}",
                'property': business_object.property,
                'user': business_object.property.user
            }
            
        else:
            raise ValueError(f"Unsupported object type: {object_type}")
    
    @staticmethod
    def calculate_payment_dates_and_amounts(
        start_date: date,
        end_date: date,
        amount: Decimal,
        frequency: str,
        description_template: str
    ) -> List[Tuple[date, Decimal, str]]:
        """
        Calculate payment dates and amounts based on frequency.
        Returns list of (due_date, amount, description) tuples.
        
        This logic is extracted from the financial forecasting code but adapted for payment schedules.
        """
        
        if not start_date or not end_date or not amount:
            logger.warning("Missing required fields for payment calculation")
            return []
        
        payments = []
        
        # Handle one-time payments (like property tax)
        if frequency == 'one_time':
            payments.append((
                start_date,
                amount,
                description_template
            ))
            return payments
        
        # Handle recurring payments (insurance, lease, association, services)
        current_date = start_date
        payment_number = 1
        
        # Calculate month increment based on frequency
        if frequency == 'monthly':
            months_increment = 1
        elif frequency == 'quarterly':
            months_increment = 3
        elif frequency == 'semi_annually':
            months_increment = 6
        elif frequency == 'annually':
            months_increment = 12
        else:
            logger.warning(f"Unknown frequency: {frequency}, defaulting to monthly")
            months_increment = 1
        
        while current_date <= end_date:
            # Create payment entry
            description = f"{description_template} (Payment #{payment_number})"
            payments.append((
                current_date,
                amount,
                description
            ))
            
            # Calculate next payment date
            # This logic is copied from insurance/models.py lines 120-128
            if current_date.month + months_increment > 12:
                new_year = current_date.year + ((current_date.month + months_increment - 1) // 12)
                new_month = ((current_date.month + months_increment - 1) % 12) + 1
                current_date = current_date.replace(year=new_year, month=new_month)
            else:
                current_date = current_date.replace(month=current_date.month + months_increment)
            
            payment_number += 1
            
            # Safety check to prevent infinite loops
            if payment_number > 1000:
                logger.error("Payment calculation exceeded 1000 payments, breaking loop")
                break
        
        return payments
    
    @classmethod
    def generate_payment_schedule(cls, business_object, object_type: str) -> List[Tuple[date, Decimal, str]]:
        """
        Main method to generate payment schedule for any business object.
        Returns list of (due_date, amount, description) tuples ready for PaymentSchedule creation.
        """
        try:
            # Extract payment info from business object
            payment_info = cls.extract_payment_info(business_object, object_type)
            
            # Calculate payment dates and amounts
            payments = cls.calculate_payment_dates_and_amounts(
                start_date=payment_info['start_date'],
                end_date=payment_info['end_date'],
                amount=payment_info['amount'],
                frequency=payment_info['frequency'],
                description_template=payment_info['description_template']
            )
            
            logger.info(f"Generated {len(payments)} payments for {object_type} #{business_object.id}")
            return payments
            
        except Exception as e:
            logger.error(f"Error generating payment schedule for {object_type} #{business_object.id}: {str(e)}")
            raise
    
    @classmethod
    def create_payment_schedules_for_object(cls, business_object, object_type: str):
        """
        Generate and create PaymentSchedule records for a business object.
        This is the main entry point for automatic payment schedule creation.
        """
        from .models import PaymentSchedule
        
        try:
            # Extract basic info
            payment_info = cls.extract_payment_info(business_object, object_type)
            user = payment_info['user']
            property_obj = payment_info['property']
            
            # Clear existing payment schedules for this object
            PaymentSchedule.objects.filter(
                object_type=object_type,
                object_id=business_object.id,
                user=user
            ).delete()
            
            # Generate new payment schedule
            payments = cls.generate_payment_schedule(business_object, object_type)
            
            # Create PaymentSchedule records
            schedules = []
            for i, (due_date, amount, description) in enumerate(payments, 1):
                schedule = PaymentSchedule.objects.create(
                    user=user,
                    object_type=object_type,
                    object_id=business_object.id,
                    property_obj=property_obj,
                    sequence_number=i,
                    due_date=due_date,
                    expected_amount=amount,
                    description=description,
                    frequency=payment_info['frequency'],
                    payment_direction=payment_info['direction'],
                    created_by=user
                )
                schedules.append(schedule)
            
            logger.info(f"Created {len(schedules)} payment schedule entries for {object_type} #{business_object.id}")
            return schedules
            
        except Exception as e:
            logger.error(f"Error creating payment schedules for {object_type} #{business_object.id}: {str(e)}")
            raise 