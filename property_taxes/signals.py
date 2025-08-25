from django.db.models.signals import post_save, post_delete
from django.dispatch import receiver
from .models import PropertyTax
import logging

logger = logging.getLogger(__name__)


@receiver(post_save, sender=PropertyTax)
def sync_property_tax_events(sender, instance, created, **kwargs):
    """
    Triggered after every PropertyTax save operation.
    - created=True: New property tax record
    - created=False: Updated existing property tax record
    """
    try:
        logger.info(f"Syncing events for PropertyTax {instance.id} (created={created})")
        instance.sync_events()  # Remove old events, create new ones
        logger.info(f"Successfully synced events for PropertyTax {instance.id}")
    except Exception as e:
        # Log error but don't break the property tax save
        logger.error(f"Error syncing events for property tax {instance.pk}: {e}")


@receiver(post_delete, sender=PropertyTax)
def cleanup_property_tax_events(sender, instance, **kwargs):
    """
    Triggered after PropertyTax deletion.
    Removes all related events to prevent orphaned calendar entries.
    """
    try:
        logger.info(f"Cleaning up events for deleted PropertyTax {instance.id}")
        # Import here to avoid circular imports
        from events.models import Event
        deleted_count = Event.objects.filter(
            source_table='property_tax',
            source_id=instance.pk
        ).delete()[0]
        logger.info(f"Deleted {deleted_count} events for PropertyTax {instance.id}")
    except Exception as e:
        logger.error(f"Error cleaning up events for property tax {instance.pk}: {e}") 