from django.db.models.signals import post_save, post_delete
from django.dispatch import receiver
from .models import MultiPropertyLoan
import logging

logger = logging.getLogger(__name__)


@receiver(post_save, sender=MultiPropertyLoan)
def sync_loan_events(sender, instance, created, **kwargs):
    """
    Triggered after MultiPropertyLoan save (create or update).
    Automatically syncs related events to keep calendar up-to-date.
    """
    try:
        logger.info(f"Syncing events for Loan {instance.id} (created={created})")
        instance.sync_events()
        logger.info(f"Successfully synced events for Loan {instance.id}")
    except Exception as e:
        logger.error(f"Error syncing events for loan {instance.pk}: {e}")
        # Don't raise - we don't want to break the main operation if event sync fails


@receiver(post_delete, sender=MultiPropertyLoan)
def cleanup_loan_events(sender, instance, **kwargs):
    """
    Triggered after MultiPropertyLoan deletion.
    Removes all related events to prevent orphaned calendar entries.
    """
    try:
        logger.info(f"Cleaning up events for deleted Loan {instance.id}")
        # Import here to avoid circular imports
        from events.models import Event
        deleted_count = Event.objects.filter(
            source_table='loans_multipropertyloan',
            source_id=instance.pk
        ).delete()[0]
        logger.info(f"Deleted {deleted_count} events for Loan {instance.id}")
    except Exception as e:
        logger.error(f"Error cleaning up events for loan {instance.pk}: {e}") 