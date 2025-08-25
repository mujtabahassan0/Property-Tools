from rest_framework import status, permissions
from rest_framework.decorators import api_view, permission_classes
from rest_framework.response import Response
from django.db import transaction
from django.utils import timezone
from django.views.decorators.csrf import csrf_exempt
from django.utils.decorators import method_decorator
import logging

logger = logging.getLogger(__name__)


@csrf_exempt
@api_view(['POST'])
@permission_classes([permissions.IsAuthenticated])
def generate_payment_schedules(request):
    """
    Generate payment schedules for all business objects for the current user.
    Clears existing payment schedules and regenerates them.
    """
    try:
        user = request.user
        
        with transaction.atomic():
            # Clear existing payment schedules for this user
            from payment_schedule.models import PaymentSchedule
            existing_schedules = PaymentSchedule.objects.filter(user=user)
            cleared_count = existing_schedules.count()
            existing_schedules.delete()
            
            # Import business object models
            from lease.models import Lease
            from insurance.models import Insurance
            from property_taxes.models import PropertyTax
            from association.models import AssociationFee
            from services.models import Service
            from payment_schedule.services import PaymentCalculatorService
            
            # Counters for response
            created_schedules = 0
            objects_processed = {
                'leases': 0,
                'insurance': 0,
                'property_tax': 0,
                'association': 0,
                'service': 0
            }
            errors = []
            
            # Process Leases
            try:
                leases = Lease.objects.filter(property__user=user, is_active=True)
                for lease in leases:
                    try:
                        schedules = PaymentCalculatorService.create_payment_schedules_for_object(lease, 'lease')
                        created_schedules += len(schedules)
                        objects_processed['leases'] += 1
                    except Exception as e:
                        errors.append(f"Lease {lease.id}: {str(e)}")
                        logger.error(f"Error creating schedules for lease {lease.id}: {str(e)}")
            except Exception as e:
                errors.append(f"Error processing leases: {str(e)}")
            
            # Process Insurance
            try:
                insurance_policies = Insurance.objects.filter(property__user=user)
                for insurance in insurance_policies:
                    try:
                        schedules = PaymentCalculatorService.create_payment_schedules_for_object(insurance, 'insurance')
                        created_schedules += len(schedules)
                        objects_processed['insurance'] += 1
                    except Exception as e:
                        errors.append(f"Insurance {insurance.id}: {str(e)}")
                        logger.error(f"Error creating schedules for insurance {insurance.id}: {str(e)}")
            except Exception as e:
                errors.append(f"Error processing insurance: {str(e)}")
            
            # Process Property Tax
            try:
                property_taxes = PropertyTax.objects.filter(property_id__user=user, payment_status='unpaid')
                for tax in property_taxes:
                    try:
                        schedules = PaymentCalculatorService.create_payment_schedules_for_object(tax, 'property_tax')
                        created_schedules += len(schedules)
                        objects_processed['property_tax'] += 1
                    except Exception as e:
                        errors.append(f"PropertyTax {tax.id}: {str(e)}")
                        logger.error(f"Error creating schedules for property tax {tax.id}: {str(e)}")
            except Exception as e:
                errors.append(f"Error processing property taxes: {str(e)}")
            
            # Process Association Fees (handle gracefully if model doesn't exist)
            try:
                association_fees = AssociationFee.objects.filter(property__user=user, is_active=True)
                for fee in association_fees:
                    try:
                        # Only process if fee has required dates
                        if fee.start_date and fee.end_date:
                            schedules = PaymentCalculatorService.create_payment_schedules_for_object(fee, 'association')
                            created_schedules += len(schedules)
                            objects_processed['association'] += 1
                        else:
                            errors.append(f"AssociationFee {fee.id}: Missing start_date or end_date")
                    except Exception as e:
                        errors.append(f"AssociationFee {fee.id}: {str(e)}")
                        logger.error(f"Error creating schedules for association fee {fee.id}: {str(e)}")
            except ImportError:
                logger.info("AssociationFee model not available, skipping")
            except Exception as e:
                errors.append(f"Error processing association fees: {str(e)}")
            
            # Process Services (handle gracefully if model doesn't exist)
            try:
                services = Service.objects.filter(property__user=user, status='active')
                for service in services:
                    try:
                        # Only process if service has required dates
                        if service.start_date and service.end_date:
                            schedules = PaymentCalculatorService.create_payment_schedules_for_object(service, 'service')
                            created_schedules += len(schedules)
                            objects_processed['service'] += 1
                        else:
                            errors.append(f"Service {service.id}: Missing start_date or end_date")
                    except Exception as e:
                        errors.append(f"Service {service.id}: {str(e)}")
                        logger.error(f"Error creating schedules for service {service.id}: {str(e)}")
            except ImportError:
                logger.info("Service model not available, skipping")
            except Exception as e:
                errors.append(f"Error processing services: {str(e)}")
            
            response_data = {
                "message": "Payment schedules regenerated successfully",
                "details": {
                    "cleared": {
                        "payment_schedules": cleared_count
                    },
                    "created": {
                        "payment_schedules": created_schedules
                    },
                    "objects_processed": objects_processed
                }
            }
            
            if errors:
                response_data["warnings"] = errors
                response_data["message"] += f" (with {len(errors)} warnings)"
            
            return Response({
                "status": "success",
                **response_data
            }, status=status.HTTP_200_OK)
            
    except Exception as e:
        logger.error(f"Error generating payment schedules for user {request.user.id}: {str(e)}", exc_info=True)
        return Response({
            "status": "error",
            "message": "Failed to generate payment schedules",
            "details": str(e)
        }, status=status.HTTP_500_INTERNAL_SERVER_ERROR)


@csrf_exempt
@api_view(['POST'])
@permission_classes([permissions.IsAuthenticated])
def generate_payment_events(request):
    """
    Generate ALL events (property, payment, organization) for the current user.
    Clears existing events and regenerates them from all business objects.
    """
    try:
        user = request.user
        
        with transaction.atomic():
            # Clear ALL existing events for this user (except system events)
            from events.models import Event
            from payment_schedule.models import PaymentSchedule
            
            # Clear all user-generated events
            existing_events = Event.objects.filter(created_by=user)
            cleared_events = existing_events.count()
            existing_events.delete()
            
            # Counters for response
            created_events = 0
            events_by_category = {
                'payment': 0,
                'property': 0,
                'organization': 0
            }
            events_by_object_type = {}
            errors = []
            
            # 1. Generate PAYMENT events from PaymentSchedule objects
            try:
                payment_schedules = PaymentSchedule.objects.filter(
                    user=user,
                    status__in=['pending', 'overdue', 'partial']  # Don't generate events for paid/cancelled
                )
                
                for schedule in payment_schedules:
                    try:
                        schedule.generate_events()
                        created_events += 1
                        events_by_category['payment'] += 1
                        
                        # Track by object type
                        obj_type = schedule.object_type
                        if obj_type not in events_by_object_type:
                            events_by_object_type[obj_type] = 0
                        events_by_object_type[obj_type] += 1
                        
                    except Exception as e:
                        errors.append(f"PaymentSchedule {schedule.id}: {str(e)}")
                        logger.error(f"Error creating events for payment schedule {schedule.id}: {str(e)}")
            except Exception as e:
                errors.append(f"Error processing payment schedules: {str(e)}")
            
            # 2. Generate PROPERTY events from business objects
            try:
                # Import business object models
                from lease.models import Lease
                from insurance.models import Insurance
                from property_taxes.models import PropertyTax
                
                # Generate events from Leases (lease expiration, renewal reminders)
                leases = Lease.objects.filter(property__user=user, is_active=True)
                for lease in leases:
                    try:
                        lease.generate_events()
                        events_by_category['property'] += 1
                        if 'lease_events' not in events_by_object_type:
                            events_by_object_type['lease_events'] = 0
                        events_by_object_type['lease_events'] += 1
                        created_events += 1
                    except Exception as e:
                        errors.append(f"Lease {lease.id}: {str(e)}")
                        logger.error(f"Error creating events for lease {lease.id}: {str(e)}")
                
                # Generate events from Insurance (policy expiration, renewal reminders)
                insurance_policies = Insurance.objects.filter(property__user=user)
                for insurance in insurance_policies:
                    try:
                        insurance.generate_events()
                        events_by_category['property'] += 1
                        if 'insurance_events' not in events_by_object_type:
                            events_by_object_type['insurance_events'] = 0
                        events_by_object_type['insurance_events'] += 1
                        created_events += 1
                    except Exception as e:
                        errors.append(f"Insurance {insurance.id}: {str(e)}")
                        logger.error(f"Error creating events for insurance {insurance.id}: {str(e)}")
                
                # Generate events from PropertyTax (tax deadlines, assessment reminders)
                property_taxes = PropertyTax.objects.filter(property_id__user=user)
                for tax in property_taxes:
                    try:
                        tax.generate_events()
                        events_by_category['property'] += 1
                        if 'property_tax_events' not in events_by_object_type:
                            events_by_object_type['property_tax_events'] = 0
                        events_by_object_type['property_tax_events'] += 1
                        created_events += 1
                    except Exception as e:
                        errors.append(f"PropertyTax {tax.id}: {str(e)}")
                        logger.error(f"Error creating events for property tax {tax.id}: {str(e)}")
                
                # Generate events from Association Fees (HOA fees, condo fees, etc.)
                from association.models import AssociationFee
                association_fees = AssociationFee.objects.filter(property__user=user, is_active=True)
                for fee in association_fees:
                    try:
                        fee.generate_events()
                        events_by_category['property'] += 1
                        if 'association_events' not in events_by_object_type:
                            events_by_object_type['association_events'] = 0
                        events_by_object_type['association_events'] += 1
                        created_events += 1
                    except Exception as e:
                        errors.append(f"AssociationFee {fee.id}: {str(e)}")
                        logger.error(f"Error creating events for association fee {fee.id}: {str(e)}")
                
            except Exception as e:
                errors.append(f"Error processing property events: {str(e)}")
            
            # 3. Generate ORGANIZATION events from organization-related objects
            try:
                # Organization Deadlines (primary source of organization events)
                from organizations.models import OrganizationDeadline
                organization_deadlines = OrganizationDeadline.objects.filter(
                    organization__user=user, 
                    is_active=True, 
                    is_completed=False
                )
                for deadline in organization_deadlines:
                    try:
                        deadline.generate_events()
                        events_by_category['organization'] += 1
                        if 'organization_deadline_events' not in events_by_object_type:
                            events_by_object_type['organization_deadline_events'] = 0
                        events_by_object_type['organization_deadline_events'] += 1
                        created_events += 1
                    except Exception as e:
                        errors.append(f"OrganizationDeadline {deadline.id}: {str(e)}")
                        logger.error(f"Error creating events for organization deadline {deadline.id}: {str(e)}")
                        
            except ImportError as e:
                logger.info(f"Organization models not available: {str(e)}")
            except Exception as e:
                errors.append(f"Error processing organization events: {str(e)}")
            
            response_data = {
                "message": "All events regenerated successfully",
                "details": {
                    "cleared": {
                        "events": cleared_events
                    },
                    "created": {
                        "total_events": created_events
                    },
                    "events_by_category": events_by_category,
                    "events_by_object_type": events_by_object_type
                }
            }
            
            if errors:
                response_data["warnings"] = errors
                response_data["message"] += f" (with {len(errors)} warnings)"
            
            return Response({
                "status": "success",
                **response_data
            }, status=status.HTTP_200_OK)
            
    except Exception as e:
        logger.error(f"Error generating all events for user {request.user.id}: {str(e)}", exc_info=True)
        return Response({
            "status": "error",
            "message": "Failed to generate events",
            "details": str(e)
        }, status=status.HTTP_500_INTERNAL_SERVER_ERROR) 