from django.db.models.signals import post_save, pre_delete
from django.dispatch import receiver
from auth_app.models import AllUser
from .models import Warranty
import logging

logger = logging.getLogger(__name__)


@receiver(post_save, sender=AllUser)
def create_default_categories_on_first_user(sender, instance, created, **kwargs):
    """Create default asset categories when the first user is created."""
    if created:
        from .models import AssetCategory
        from .apps import AssetsConfig
        
        # Only create categories if none exist (first user scenario)
        if not AssetCategory.objects.exists():
            logger.info("Creating default asset categories for first user...")
            apps_config = AssetsConfig('assets', __import__('assets'))
            apps_config.create_default_categories()


@receiver(post_save, sender=Warranty)
def handle_warranty_events(sender, instance, created, **kwargs):
    """Handle warranty event creation/updates"""
    try:
        # Always sync events when warranty is saved
        # This removes any existing events and creates new ones
        logger.info(f"{'Creating' if created else 'Updating'} events for warranty {instance.id}")
        instance.sync_events()
    except Exception as e:
        logger.error(f"Error handling warranty events for {instance.id}: {e}")


@receiver(pre_delete, sender=Warranty)
def cleanup_warranty_events(sender, instance, **kwargs):
    """Remove events when warranty is deleted"""
    try:
        logger.info(f"Cleaning up events for warranty {instance.id}")
        instance.remove_events()
    except Exception as e:
        logger.error(f"Error cleaning up warranty events for {instance.id}: {e}") 