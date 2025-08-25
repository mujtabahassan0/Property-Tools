from django.db.models.signals import post_save, post_delete
from django.dispatch import receiver
from .models import Insurance
import logging

logger = logging.getLogger(__name__)


@receiver(post_save, sender=Insurance)
def sync_insurance_events(sender, instance, created, **kwargs):
    """
    Triggered after every Insurance save operation.
    - created=True: New insurance policy
    - created=False: Updated existing insurance policy
    """
    try:
        logger.info(f"Syncing events for Insurance {instance.id} (created={created})")
        instance.sync_events()  # Remove old events, create new ones
        logger.info(f"Successfully synced events for Insurance {instance.id}")
    except Exception as e:
        # Log error but don't break the insurance save
        logger.error(f"Error syncing events for insurance {instance.pk}: {e}")


@receiver(post_delete, sender=Insurance)
def cleanup_insurance_events(sender, instance, **kwargs):
    """
    Triggered after Insurance deletion.
    Removes all related events to prevent orphaned calendar entries.
    """
    try:
        logger.info(f"Cleaning up events for deleted Insurance {instance.id}")
        # Import here to avoid circular imports
        from events.models import Event
        deleted_count = Event.objects.filter(
            source_table='insurance_insurance',
            source_id=instance.pk
        ).delete()[0]
        logger.info(f"Deleted {deleted_count} events for Insurance {instance.id}")
    except Exception as e:
        logger.error(f"Error cleaning up events for insurance {instance.pk}: {e}") 