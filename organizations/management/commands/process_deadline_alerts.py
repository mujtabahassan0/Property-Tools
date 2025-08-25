from django.core.management.base import BaseCommand
from organizations.signals import create_deadline_alerts_batch, cleanup_old_alerts

class Command(BaseCommand):
    help = 'Process deadline alerts and cleanup old alerts'
    
    def add_arguments(self, parser):
        parser.add_argument(
            '--cleanup-only',
            action='store_true',
            help='Only run cleanup, skip alert creation',
        )
        parser.add_argument(
            '--alerts-only',
            action='store_true',
            help='Only create alerts, skip cleanup',
        )
    
    def handle(self, *args, **options):
        if options['cleanup_only']:
            self.stdout.write('Running cleanup only...')
            cleanup_old_alerts()
        elif options['alerts_only']:
            self.stdout.write('Creating alerts only...')
            create_deadline_alerts_batch()
        else:
            self.stdout.write('Processing deadline alerts...')
            create_deadline_alerts_batch()
            
            self.stdout.write('Cleaning up old alerts...')
            cleanup_old_alerts()
        
        self.stdout.write(
            self.style.SUCCESS('Successfully processed deadline alerts')
        ) 