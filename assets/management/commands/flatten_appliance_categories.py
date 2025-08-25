from django.core.management.base import BaseCommand
from assets.models import AssetCategory


class Command(BaseCommand):
    help = 'Flattens appliance categories by removing Kitchen Appliances and Laundry Appliances intermediate levels'

    def handle(self, *args, **options):
        """Flatten the appliance category structure."""
        self.stdout.write('Flattening appliance category structure...')
        
        try:
            # Find the main Appliances category
            appliances_category = AssetCategory.objects.get(
                name='Appliances',
                parent_category__isnull=True
            )
            self.stdout.write(f'Found Appliances category: {appliances_category.id}')
            
            # Find the intermediate categories to remove
            kitchen_appliances = AssetCategory.objects.get(
                name='Kitchen Appliances',
                parent_category=appliances_category
            )
            
            laundry_appliances = AssetCategory.objects.get(
                name='Laundry Appliances', 
                parent_category=appliances_category
            )
            
            self.stdout.write(f'Found Kitchen Appliances: {kitchen_appliances.id}')
            self.stdout.write(f'Found Laundry Appliances: {laundry_appliances.id}')
            
            # Get all child categories that need to be moved up
            kitchen_children = list(kitchen_appliances.subcategories.all())
            laundry_children = list(laundry_appliances.subcategories.all())
            
            self.stdout.write(f'Kitchen appliances to move: {[cat.name for cat in kitchen_children]}')
            self.stdout.write(f'Laundry appliances to move: {[cat.name for cat in laundry_children]}')
            
            # Move kitchen appliances directly under Appliances
            moved_count = 0
            for child in kitchen_children:
                old_parent = child.parent_category.name
                child.parent_category = appliances_category
                child.save()
                moved_count += 1
                self.stdout.write(f'  ✓ Moved "{child.name}" from "{old_parent}" to "Appliances"')
            
            # Move laundry appliances directly under Appliances  
            for child in laundry_children:
                old_parent = child.parent_category.name
                child.parent_category = appliances_category
                child.save()
                moved_count += 1
                self.stdout.write(f'  ✓ Moved "{child.name}" from "{old_parent}" to "Appliances"')
            
            # Check if any assets are linked to the intermediate categories
            kitchen_assets = kitchen_appliances.assets.count()
            laundry_assets = laundry_appliances.assets.count()
            
            if kitchen_assets > 0:
                self.stdout.write(self.style.WARNING(
                    f'WARNING: {kitchen_assets} assets are still linked to Kitchen Appliances category'
                ))
            
            if laundry_assets > 0:
                self.stdout.write(self.style.WARNING(
                    f'WARNING: {laundry_assets} assets are still linked to Laundry Appliances category'
                ))
            
            # Only delete if no assets are linked
            if kitchen_assets == 0 and laundry_assets == 0:
                # Delete the now-empty intermediate categories
                kitchen_appliances.delete()
                laundry_appliances.delete()
                
                self.stdout.write(f'  ✓ Deleted "Kitchen Appliances" category')
                self.stdout.write(f'  ✓ Deleted "Laundry Appliances" category')
            else:
                self.stdout.write(self.style.WARNING(
                    'Intermediate categories NOT deleted because they have linked assets. '
                    'Please move any assets to specific appliance categories first.'
                ))
            
            self.stdout.write(
                self.style.SUCCESS(
                    f'\nSuccessfully flattened appliance categories!'
                )
            )
            
            # Show final structure
            self.stdout.write('\nFinal Appliances category structure:')
            appliance_children = AssetCategory.objects.filter(parent_category=appliances_category).order_by('name')
            for child in appliance_children:
                self.stdout.write(f'  - {child.name}')
            
            # Show summary
            total_categories = AssetCategory.objects.count()
            root_categories = AssetCategory.objects.filter(parent_category__isnull=True).count()
            
            self.stdout.write(f'\nSummary:')
            self.stdout.write(f'  Total categories: {total_categories}')
            self.stdout.write(f'  Root categories: {root_categories}')
            self.stdout.write(f'  Categories moved: {moved_count}')
            
        except AssetCategory.DoesNotExist as e:
            self.stdout.write(
                self.style.ERROR(f'Error: Required category not found - {e}')
            )
        except Exception as e:
            self.stdout.write(
                self.style.ERROR(f'Error: {e}')
            ) 