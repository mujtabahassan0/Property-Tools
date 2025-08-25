from django.db.models.signals import post_save, pre_save, post_delete
from django.dispatch import receiver
from django.utils import timezone
from datetime import date, timedelta
import logging

from .models import (
    OrganizationDeadline, OrganizationAlert, Organization,
    OrganizationScanResult
)

logger = logging.getLogger(__name__)

@receiver(post_save, sender=OrganizationDeadline)
def create_deadline_alerts(sender, instance, created, **kwargs):
    """Create alerts for new deadlines"""
    if created and instance.is_active and not instance.is_completed:
        try:
            # Create 30-day alert
            alert_30_day = date.today() + timedelta(days=30)
            if instance.due_date >= alert_30_day:
                OrganizationAlert.objects.get_or_create(
                    organization=instance.organization,
                    deadline=instance,
                    alert_type='deadline_30_day',
                    defaults={
                        'title': f'30-Day Deadline Alert: {instance.deadline_name}',
                        'message': f'Deadline "{instance.deadline_name}" is due in 30 days ({instance.due_date})',
                        'alert_date': instance.due_date - timedelta(days=30)
                    }
                )
            
            # Create 7-day alert
            alert_7_day = date.today() + timedelta(days=7)
            if instance.due_date >= alert_7_day:
                OrganizationAlert.objects.get_or_create(
                    organization=instance.organization,
                    deadline=instance,
                    alert_type='deadline_7_day',
                    defaults={
                        'title': f'7-Day Deadline Alert: {instance.deadline_name}',
                        'message': f'Deadline "{instance.deadline_name}" is due in 7 days ({instance.due_date})',
                        'alert_date': instance.due_date - timedelta(days=7)
                    }
                )
            
            logger.info(f'Created alerts for deadline: {instance.deadline_name}')
            
        except Exception as e:
            logger.error(f'Error creating alerts for deadline {instance.id}: {str(e)}')

@receiver(pre_save, sender=OrganizationDeadline)
def check_overdue_deadline(sender, instance, **kwargs):
    """Create overdue alert when deadline becomes overdue"""
    if instance.pk:  # Only for existing deadlines
        try:
            old_instance = OrganizationDeadline.objects.get(pk=instance.pk)
            
            # Check if deadline just became overdue
            if (not old_instance.is_overdue and instance.is_overdue and 
                not instance.is_completed and instance.is_active):
                
                OrganizationAlert.objects.get_or_create(
                    organization=instance.organization,
                    deadline=instance,
                    alert_type='deadline_overdue',
                    defaults={
                        'title': f'Overdue Deadline: {instance.deadline_name}',
                        'message': f'Deadline "{instance.deadline_name}" is now overdue (was due {instance.due_date})',
                        'alert_date': date.today()
                    }
                )
                
                logger.info(f'Created overdue alert for deadline: {instance.deadline_name}')
                
        except OrganizationDeadline.DoesNotExist:
            pass
        except Exception as e:
            logger.error(f'Error checking overdue deadline {instance.id}: {str(e)}')

@receiver(post_save, sender=Organization)
def log_organization_creation(sender, instance, created, **kwargs):
    """Log organization creation"""
    if created:
        logger.info(f'New organization created: {instance.legal_name} (ID: {instance.id})')

@receiver(post_save, sender=OrganizationScanResult)
def process_scan_result(sender, instance, created, **kwargs):
    """Process scan result after creation"""
    if created:
        logger.info(f'New scan result created for file: {instance.file.file_name}')
        
        # TODO: Integrate with AI processing service
        # For now, just mark as processed
        if not instance.is_processed:
            # This would be where you'd call your AI service
            # instance.process_with_ai()
            pass

# Management command signals for periodic tasks
def create_deadline_alerts_batch():
    """Batch create alerts for upcoming deadlines (called by management command)"""
    try:
        today = date.today()
        
        # Get deadlines that need 30-day alerts
        deadlines_30_day = OrganizationDeadline.objects.filter(
            due_date=today + timedelta(days=30),
            is_completed=False,
            is_active=True
        ).exclude(
            alerts__alert_type='deadline_30_day'
        )
        
        for deadline in deadlines_30_day:
            OrganizationAlert.objects.create(
                organization=deadline.organization,
                deadline=deadline,
                alert_type='deadline_30_day',
                title=f'30-Day Deadline Alert: {deadline.deadline_name}',
                message=f'Deadline "{deadline.deadline_name}" is due in 30 days ({deadline.due_date})',
                alert_date=today
            )
        
        # Get deadlines that need 7-day alerts
        deadlines_7_day = OrganizationDeadline.objects.filter(
            due_date=today + timedelta(days=7),
            is_completed=False,
            is_active=True
        ).exclude(
            alerts__alert_type='deadline_7_day'
        )
        
        for deadline in deadlines_7_day:
            OrganizationAlert.objects.create(
                organization=deadline.organization,
                deadline=deadline,
                alert_type='deadline_7_day',
                title=f'7-Day Deadline Alert: {deadline.deadline_name}',
                message=f'Deadline "{deadline.deadline_name}" is due in 7 days ({deadline.due_date})',
                alert_date=today
            )
        
        # Get overdue deadlines
        overdue_deadlines = OrganizationDeadline.objects.filter(
            due_date__lt=today,
            is_completed=False,
            is_active=True
        ).exclude(
            alerts__alert_type='deadline_overdue'
        )
        
        for deadline in overdue_deadlines:
            OrganizationAlert.objects.create(
                organization=deadline.organization,
                deadline=deadline,
                alert_type='deadline_overdue',
                title=f'Overdue Deadline: {deadline.deadline_name}',
                message=f'Deadline "{deadline.deadline_name}" is now overdue (was due {deadline.due_date})',
                alert_date=today
            )
        
        logger.info(f'Created {len(deadlines_30_day)} 30-day alerts, '
                   f'{len(deadlines_7_day)} 7-day alerts, '
                   f'{len(overdue_deadlines)} overdue alerts')
        
    except Exception as e:
        logger.error(f'Error in batch alert creation: {str(e)}')

def cleanup_old_alerts():
    """Clean up old dismissed alerts (called by management command)"""
    try:
        cutoff_date = date.today() - timedelta(days=90)
        
        deleted_count = OrganizationAlert.objects.filter(
            is_dismissed=True,
            created_at__date__lt=cutoff_date
        ).delete()[0]
        
        logger.info(f'Cleaned up {deleted_count} old alerts')
        
    except Exception as e:
        logger.error(f'Error cleaning up old alerts: {str(e)}')

@receiver(post_save, sender=OrganizationDeadline)
def sync_organization_deadline_events(sender, instance, created, **kwargs):
    """Sync events when organization deadline is created or updated"""
    try:
        instance.sync_events()
        if created:
            logger.info(f'Syncing events for new organization deadline: {instance.deadline_name}')
        else:
            logger.info(f'Syncing events for updated organization deadline: {instance.deadline_name}')
    except Exception as e:
        logger.error(f'Error syncing events for organization deadline {instance.id}: {str(e)}')

@receiver(post_delete, sender=OrganizationDeadline)
def remove_organization_deadline_events(sender, instance, **kwargs):
    """Remove events when organization deadline is deleted"""
    try:
        instance.remove_events()
        logger.info(f'Removed events for deleted organization deadline: {instance.deadline_name}')
    except Exception as e:
        logger.error(f'Error removing events for organization deadline {instance.id}: {str(e)}') 