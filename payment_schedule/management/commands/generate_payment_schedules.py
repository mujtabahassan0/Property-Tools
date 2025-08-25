from django.core.management.base import BaseCommand
from django.apps import apps
from payment_schedule.services import PaymentCalculatorService
import logging

logger = logging.getLogger(__name__)


class Command(BaseCommand):
    help = 'Generate payment schedules for existing business objects'

    def add_arguments(self, parser):
        parser.add_argument(
            '--object-type',
            choices=['insurance', 'lease', 'association', 'property_tax', 'service', 'all'],
            default='all',
            help='Type of business object to process (default: all)'
        )
        parser.add_argument(
            '--dry-run',
            action='store_true',
            help='Show what would be created without actually creating payment schedules'
        )

    def handle(self, *args, **options):
        object_type = options['object_type']
        dry_run = options['dry_run']
        
        if dry_run:
            self.stdout.write(self.style.WARNING('DRY RUN MODE - No payment schedules will be created'))
        
        # Define the object types and their model paths
        object_configs = {
            'insurance': ('insurance', 'Insurance'),
            'lease': ('lease', 'Lease'),
            'association': ('association', 'AssociationFee'),
            'property_tax': ('property_taxes', 'PropertyTax'),
            'service': ('services', 'Service'),
        }
        
        # Determine which object types to process
        if object_type == 'all':
            types_to_process = object_configs.keys()
        else:
            types_to_process = [object_type]
        
        total_created = 0
        
        for obj_type in types_to_process:
            if obj_type not in object_configs:
                self.stdout.write(
                    self.style.ERROR(f'Unknown object type: {obj_type}')
                )
                continue
            
            app_name, model_name = object_configs[obj_type]
            
            try:
                # Get the model class
                Model = apps.get_model(app_name, model_name)
                
                # Get all objects of this type
                objects = Model.objects.all()
                count = objects.count()
                
                self.stdout.write(f'Processing {count} {obj_type} objects...')
                
                created_count = 0
                for obj in objects:
                    try:
                        if dry_run:
                            # Just calculate what would be created
                            payments = PaymentCalculatorService.generate_payment_schedule(obj, obj_type)
                            self.stdout.write(
                                f'  {obj_type} #{obj.id}: Would create {len(payments)} payment schedules'
                            )
                            created_count += len(payments)
                        else:
                            # Actually create the payment schedules
                            schedules = PaymentCalculatorService.create_payment_schedules_for_object(obj, obj_type)
                            created_count += len(schedules)
                            self.stdout.write(
                                f'  {obj_type} #{obj.id}: Created {len(schedules)} payment schedules'
                            )
                    
                    except Exception as e:
                        self.stdout.write(
                            self.style.ERROR(f'  Error processing {obj_type} #{obj.id}: {str(e)}')
                        )
                
                total_created += created_count
                
                if dry_run:
                    self.stdout.write(
                        self.style.SUCCESS(f'Would create {created_count} payment schedules for {obj_type}')
                    )
                else:
                    self.stdout.write(
                        self.style.SUCCESS(f'Created {created_count} payment schedules for {obj_type}')
                    )
                
            except Exception as e:
                self.stdout.write(
                    self.style.ERROR(f'Error processing {obj_type}: {str(e)}')
                )
        
        if dry_run:
            self.stdout.write(
                self.style.SUCCESS(f'DRY RUN COMPLETE: Would create {total_created} total payment schedules')
            )
        else:
            self.stdout.write(
                self.style.SUCCESS(f'COMPLETE: Created {total_created} total payment schedules')
            ) 