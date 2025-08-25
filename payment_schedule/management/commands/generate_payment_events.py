from django.core.management.base import BaseCommand
from payment_schedule.models import PaymentSchedule
from events.models import Event
import logging

logger = logging.getLogger(__name__)


class Command(BaseCommand):
    help = 'Generate payment events for all existing payment schedules'

    def add_arguments(self, parser):
        parser.add_argument(
            '--dry-run',
            action='store_true',
            help='Show what would be generated without actually creating events',
        )
        parser.add_argument(
            '--force',
            action='store_true',
            help='Regenerate events even if they already exist',
        )

    def handle(self, *args, **options):
        dry_run = options['dry_run']
        force = options['force']
        
        self.stdout.write(
            self.style.SUCCESS(
                f'{"DRY RUN: " if dry_run else ""}Generating payment events for all payment schedules...'
            )
        )
        
        # Get all payment schedules
        all_schedules = PaymentSchedule.objects.all().order_by('due_date')
        
        # Find schedules that need events
        schedules_to_process = []
        
        if force:
            schedules_to_process = list(all_schedules)
            self.stdout.write(f'Force mode: Processing all {len(schedules_to_process)} schedules')
        else:
            # Find schedules without events
            existing_event_source_ids = set(
                Event.objects.filter(
                    event_type__startswith='payment_'
                ).values_list('source_id', flat=True)
            )
            
            for schedule in all_schedules:
                if str(schedule.id) not in existing_event_source_ids:
                    schedules_to_process.append(schedule)
            
            self.stdout.write(f'Found {len(schedules_to_process)} schedules without events')
        
        if not schedules_to_process:
            self.stdout.write(self.style.WARNING('No schedules need event generation'))
            return
        
        # Group by status for reporting
        pending_count = 0
        overdue_count = 0
        paid_count = 0
        other_count = 0
        
        events_created = 0
        errors = 0
        
        for schedule in schedules_to_process:
            try:
                # Count by status
                if schedule.status == 'pending':
                    if schedule.is_overdue:
                        overdue_count += 1
                    else:
                        pending_count += 1
                elif schedule.status == 'paid':
                    paid_count += 1
                else:
                    other_count += 1
                
                if not dry_run:
                    if force:
                        # Remove existing events first
                        schedule.remove_events()
                    
                    # Generate events
                    schedule.sync_payment_events()
                    events_created += 1
                
                if events_created % 10 == 0 and events_created > 0:
                    self.stdout.write(f'  Processed {events_created} schedules...')
                    
            except Exception as e:
                errors += 1
                self.stdout.write(
                    self.style.ERROR(f'Error processing schedule #{schedule.id}: {e}')
                )
        
        # Summary
        self.stdout.write('\n' + '='*50)
        self.stdout.write('SUMMARY:')
        self.stdout.write(f'Total schedules processed: {len(schedules_to_process)}')
        self.stdout.write(f'  - Pending (future): {pending_count}')
        self.stdout.write(f'  - Overdue: {overdue_count}')
        self.stdout.write(f'  - Paid: {paid_count}')
        self.stdout.write(f'  - Other status: {other_count}')
        
        if not dry_run:
            self.stdout.write(f'Events created: {events_created}')
            if errors > 0:
                self.stdout.write(self.style.ERROR(f'Errors: {errors}'))
            else:
                self.stdout.write(self.style.SUCCESS('✓ All events generated successfully'))
        else:
            self.stdout.write(self.style.WARNING('DRY RUN - No events were actually created'))
        
        # Show final counts
        if not dry_run:
            total_payment_events = Event.objects.filter(event_type__startswith='payment_').count()
            self.stdout.write(f'Total payment events in system: {total_payment_events}') 