from django.core.management.base import BaseCommand
from organizations.models import EntityType

class Command(BaseCommand):
    help = 'Create default entity types for organizations'
    
    def handle(self, *args, **options):
        entity_types = [
            # LLC Types
            {
                'name': 'Single-member LLC',
                'code': 'SMLLC',
                'category': 'llc',
                'description': 'Limited Liability Company with one owner/member'
            },
            {
                'name': 'Multi-member LLC',
                'code': 'MMLLC',
                'category': 'llc',
                'description': 'Limited Liability Company with multiple owners/members'
            },
            {
                'name': 'Professional LLC',
                'code': 'PLLC',
                'category': 'llc',
                'description': 'Professional Limited Liability Company for licensed professionals'
            },
            
            # Corporation Types
            {
                'name': 'S-Corporation',
                'code': 'SCORP',
                'category': 'corporation',
                'description': 'Small business corporation with pass-through taxation'
            },
            {
                'name': 'C-Corporation',
                'code': 'CCORP',
                'category': 'corporation',
                'description': 'Traditional corporation with double taxation'
            },
            {
                'name': 'Professional Corporation',
                'code': 'PC',
                'category': 'corporation',
                'description': 'Corporation for licensed professionals'
            },
            
            # Partnership Types
            {
                'name': 'General Partnership',
                'code': 'GP',
                'category': 'partnership',
                'description': 'Partnership where all partners share liability'
            },
            {
                'name': 'Limited Partnership',
                'code': 'LP',
                'category': 'partnership',
                'description': 'Partnership with general and limited partners'
            },
            {
                'name': 'Limited Liability Partnership',
                'code': 'LLP',
                'category': 'partnership',
                'description': 'Partnership with limited liability for partners'
            },
            
            # Other Types
            {
                'name': 'Trust',
                'code': 'TRUST',
                'category': 'other',
                'description': 'Legal arrangement for holding assets'
            },
            {
                'name': 'Sole Proprietorship',
                'code': 'SOLE',
                'category': 'other',
                'description': 'Unincorporated business owned by one person'
            }
        ]
        
        created_count = 0
        updated_count = 0
        
        for entity_data in entity_types:
            entity_type, created = EntityType.objects.get_or_create(
                code=entity_data['code'],
                defaults=entity_data
            )
            
            if created:
                created_count += 1
                self.stdout.write(
                    self.style.SUCCESS(f'Created entity type: {entity_type.name}')
                )
            else:
                # Update existing entity type
                for key, value in entity_data.items():
                    setattr(entity_type, key, value)
                entity_type.save()
                updated_count += 1
                self.stdout.write(
                    self.style.WARNING(f'Updated entity type: {entity_type.name}')
                )
        
        self.stdout.write(
            self.style.SUCCESS(
                f'Successfully processed {len(entity_types)} entity types. '
                f'Created: {created_count}, Updated: {updated_count}'
            )
        ) 