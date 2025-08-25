from django.db.models.signals import post_save, post_delete
from django.dispatch import receiver
from .models import AssociationFee
import logging

logger = logging.getLogger(__name__)


@receiver(post_save, sender=AssociationFee)
def sync_association_fee_events(sender, instance, created, **kwargs):
    """
    Triggered after every AssociationFee save operation.
    - created=True: New association fee
    - created=False: Updated existing association fee
    """
    try:
        logger.info(f"Syncing events for AssociationFee {instance.id} (created={created})")
        instance.sync_events()  # Remove old events, create new ones
        logger.info(f"Successfully synced events for AssociationFee {instance.id}")
    except Exception as e:
        # Log error but don't break the association fee save
        logger.error(f"Error syncing events for association fee {instance.pk}: {e}")


@receiver(post_delete, sender=AssociationFee)
def cleanup_association_fee_events(sender, instance, **kwargs):
    """
    Triggered after AssociationFee deletion.
    Removes all related events to prevent orphaned calendar entries.
    """
    try:
        logger.info(f"Cleaning up events for deleted AssociationFee {instance.id}")
        # Import here to avoid circular imports
        from events.models import Event
        deleted_count = Event.objects.filter(
            source_table='association_associationfee',
            source_id=instance.pk
        ).delete()[0]
        logger.info(f"Deleted {deleted_count} events for AssociationFee {instance.id}")
    except Exception as e:
        logger.error(f"Error cleaning up events for association fee {instance.pk}: {e}") 