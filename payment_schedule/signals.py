from django.db.models.signals import post_save, post_delete
from django.dispatch import receiver
from .services import PaymentCalculatorService
import logging

logger = logging.getLogger(__name__)


@receiver(post_save, sender='insurance.Insurance')
def create_insurance_payment_schedule(sender, instance, created, **kwargs):
    """Create payment schedule when Insurance is created or updated"""
    try:
        if created:
            logger.info(f"Creating payment schedule for new Insurance #{instance.id}")
        else:
            logger.info(f"Updating payment schedule for Insurance #{instance.id}")
        
        PaymentCalculatorService.create_payment_schedules_for_object(instance, 'insurance')
        
    except Exception as e:
        logger.error(f"Error creating payment schedule for Insurance #{instance.id}: {str(e)}")


@receiver(post_save, sender='lease.Lease')
def create_lease_payment_schedule(sender, instance, created, **kwargs):
    """Create payment schedule when Lease is created or updated"""
    try:
        if created:
            logger.info(f"Creating payment schedule for new Lease #{instance.id}")
        else:
            logger.info(f"Updating payment schedule for Lease #{instance.id}")
        
        PaymentCalculatorService.create_payment_schedules_for_object(instance, 'lease')
        
    except Exception as e:
        logger.error(f"Error creating payment schedule for Lease #{instance.id}: {str(e)}")


@receiver(post_save, sender='association.AssociationFee')
def create_association_payment_schedule(sender, instance, created, **kwargs):
    """Create payment schedule when AssociationFee is created or updated"""
    try:
        if created:
            logger.info(f"Creating payment schedule for new AssociationFee #{instance.id}")
        else:
            logger.info(f"Updating payment schedule for AssociationFee #{instance.id}")
        
        PaymentCalculatorService.create_payment_schedules_for_object(instance, 'association')
        
    except Exception as e:
        logger.error(f"Error creating payment schedule for AssociationFee #{instance.id}: {str(e)}")


@receiver(post_save, sender='property_taxes.PropertyTax')
def create_property_tax_payment_schedule(sender, instance, created, **kwargs):
    """Create payment schedule when PropertyTax is created or updated"""
    try:
        if created:
            logger.info(f"Creating payment schedule for new PropertyTax #{instance.id}")
        else:
            logger.info(f"Updating payment schedule for PropertyTax #{instance.id}")
        
        PaymentCalculatorService.create_payment_schedules_for_object(instance, 'property_tax')
        
    except Exception as e:
        logger.error(f"Error creating payment schedule for PropertyTax #{instance.id}: {str(e)}")


@receiver(post_save, sender='services.Service')
def create_service_payment_schedule(sender, instance, created, **kwargs):
    """Create payment schedule when Service is created or updated"""
    try:
        if created:
            logger.info(f"Creating payment schedule for new Service #{instance.id}")
        else:
            logger.info(f"Updating payment schedule for Service #{instance.id}")
        
        PaymentCalculatorService.create_payment_schedules_for_object(instance, 'service')
        
    except Exception as e:
        logger.error(f"Error creating payment schedule for Service #{instance.id}: {str(e)}")


# Cleanup signals - remove payment schedules when business objects are deleted
@receiver(post_delete, sender='insurance.Insurance')
def cleanup_insurance_payment_schedule(sender, instance, **kwargs):
    """Remove payment schedules when Insurance is deleted"""
    try:
        from .models import PaymentSchedule
        deleted_count = PaymentSchedule.objects.filter(
            object_type='insurance',
            object_id=instance.id
        ).delete()[0]
        
        logger.info(f"Deleted {deleted_count} payment schedules for Insurance #{instance.id}")
        
    except Exception as e:
        logger.error(f"Error deleting payment schedules for Insurance #{instance.id}: {str(e)}")


@receiver(post_delete, sender='lease.Lease')
def cleanup_lease_payment_schedule(sender, instance, **kwargs):
    """Remove payment schedules when Lease is deleted"""
    try:
        from .models import PaymentSchedule
        deleted_count = PaymentSchedule.objects.filter(
            object_type='lease',
            object_id=instance.id
        ).delete()[0]
        
        logger.info(f"Deleted {deleted_count} payment schedules for Lease #{instance.id}")
        
    except Exception as e:
        logger.error(f"Error deleting payment schedules for Lease #{instance.id}: {str(e)}")


@receiver(post_delete, sender='association.AssociationFee')
def cleanup_association_payment_schedule(sender, instance, **kwargs):
    """Remove payment schedules when AssociationFee is deleted"""
    try:
        from .models import PaymentSchedule
        deleted_count = PaymentSchedule.objects.filter(
            object_type='association',
            object_id=instance.id
        ).delete()[0]
        
        logger.info(f"Deleted {deleted_count} payment schedules for AssociationFee #{instance.id}")
        
    except Exception as e:
        logger.error(f"Error deleting payment schedules for AssociationFee #{instance.id}: {str(e)}")


@receiver(post_delete, sender='property_taxes.PropertyTax')
def cleanup_property_tax_payment_schedule(sender, instance, **kwargs):
    """Remove payment schedules when PropertyTax is deleted"""
    try:
        from .models import PaymentSchedule
        deleted_count = PaymentSchedule.objects.filter(
            object_type='property_tax',
            object_id=instance.id
        ).delete()[0]
        
        logger.info(f"Deleted {deleted_count} payment schedules for PropertyTax #{instance.id}")
        
    except Exception as e:
        logger.error(f"Error deleting payment schedules for PropertyTax #{instance.id}: {str(e)}")


@receiver(post_delete, sender='services.Service')
def cleanup_service_payment_schedule(sender, instance, **kwargs):
    """Remove payment schedules when Service is deleted"""
    try:
        from .models import PaymentSchedule
        deleted_count = PaymentSchedule.objects.filter(
            object_type='service',
            object_id=instance.id
        ).delete()[0]
        
        logger.info(f"Deleted {deleted_count} payment schedules for Service #{instance.id}")
        
    except Exception as e:
        logger.error(f"Error deleting payment schedules for Service #{instance.id}: {str(e)}")


# Payment Schedule Event Generation Signals
@receiver(post_save, sender='payment_schedule.PaymentSchedule')
def sync_payment_schedule_events(sender, instance, created, **kwargs):
    """Generate or update events when PaymentSchedule is created or updated"""
    try:
        if created:
            logger.info(f"Generating events for new PaymentSchedule #{instance.id}")
        else:
            logger.info(f"Syncing events for updated PaymentSchedule #{instance.id}")
        
        # Use the sync_payment_events method which handles event generation
        instance.sync_payment_events()
        
    except Exception as e:
        logger.error(f"Error syncing events for PaymentSchedule #{instance.id}: {str(e)}")


@receiver(post_delete, sender='payment_schedule.PaymentSchedule')
def cleanup_payment_schedule_events(sender, instance, **kwargs):
    """Remove events when PaymentSchedule is deleted"""
    try:
        # Remove events associated with this payment schedule
        instance.remove_events()
        
        logger.info(f"Cleaned up events for deleted PaymentSchedule #{instance.id}")
        
    except Exception as e:
        logger.error(f"Error cleaning up events for PaymentSchedule #{instance.id}: {str(e)}") 