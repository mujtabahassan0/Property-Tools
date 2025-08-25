from django.apps import AppConfig
import logging

logger = logging.getLogger(__name__)


class AssetsConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "assets"

    def ready(self):
        """Import signals when app is ready."""
        import assets.signals

    def create_default_categories(self):
        """Create default asset categories if they don't exist."""
        try:
            from .models import AssetCategory
            
            # Check if categories already exist
            if AssetCategory.objects.exists():
                return
            
            logger.info("Creating default asset categories...")
            
            # Define default categories with their expected lifespans and maintenance frequencies
            categories = [
                # HVAC Systems
                {
                    'name': 'HVAC',
                    'description': 'Heating, Ventilation, and Air Conditioning systems',
                    'expected_lifespan_years': 15,
                    'maintenance_frequency_months': 6,
                    'children': [
                        {
                            'name': 'Central Air Conditioning',
                            'expected_lifespan_years': 15,
                            'maintenance_frequency_months': 6
                        },
                        {
                            'name': 'Furnace',
                            'expected_lifespan_years': 20,
                            'maintenance_frequency_months': 12
                        },
                        {
                            'name': 'Heat Pump',
                            'expected_lifespan_years': 15,
                            'maintenance_frequency_months': 6
                        },
                        {
                            'name': 'Ductwork',
                            'expected_lifespan_years': 25,
                            'maintenance_frequency_months': 24
                        },
                    ]
                },
                
                # Appliances
                {
                    'name': 'Appliances',
                    'description': 'Kitchen and laundry appliances',
                    'expected_lifespan_years': 12,
                    'maintenance_frequency_months': 12,
                    'children': [
                        {
                            'name': 'Kitchen Appliances',
                            'children': [
                                {
                                    'name': 'Refrigerator',
                                    'expected_lifespan_years': 12,
                                    'maintenance_frequency_months': 12
                                },
                                {
                                    'name': 'Dishwasher',
                                    'expected_lifespan_years': 10,
                                    'maintenance_frequency_months': 6
                                },
                                {
                                    'name': 'Range/Oven',
                                    'expected_lifespan_years': 15,
                                    'maintenance_frequency_months': 12
                                },
                                {
                                    'name': 'Microwave',
                                    'expected_lifespan_years': 8,
                                    'maintenance_frequency_months': 6
                                },
                            ]
                        },
                        {
                            'name': 'Laundry Appliances',
                            'children': [
                                {
                                    'name': 'Washer',
                                    'expected_lifespan_years': 11,
                                    'maintenance_frequency_months': 6
                                },
                                {
                                    'name': 'Dryer',
                                    'expected_lifespan_years': 13,
                                    'maintenance_frequency_months': 6
                                },
                            ]
                        },
                    ]
                },
                
                # Structural Elements
                {
                    'name': 'Structural',
                    'description': 'Building structure and exterior elements',
                    'expected_lifespan_years': 30,
                    'maintenance_frequency_months': 12,
                    'children': [
                        {
                            'name': 'Roofing',
                            'expected_lifespan_years': 25,
                            'maintenance_frequency_months': 12
                        },
                        {
                            'name': 'Windows',
                            'expected_lifespan_years': 25,
                            'maintenance_frequency_months': 12
                        },
                        {
                            'name': 'Siding',
                            'expected_lifespan_years': 30,
                            'maintenance_frequency_months': 24
                        },
                        {
                            'name': 'Flooring',
                            'expected_lifespan_years': 20,
                            'maintenance_frequency_months': 6
                        },
                    ]
                },
                
                # Plumbing
                {
                    'name': 'Plumbing',
                    'description': 'Water systems and fixtures',
                    'expected_lifespan_years': 20,
                    'maintenance_frequency_months': 12,
                    'children': [
                        {
                            'name': 'Water Heater',
                            'expected_lifespan_years': 12,
                            'maintenance_frequency_months': 12
                        },
                        {
                            'name': 'Fixtures',
                            'expected_lifespan_years': 15,
                            'maintenance_frequency_months': 6
                        },
                        {
                            'name': 'Main Lines',
                            'expected_lifespan_years': 50,
                            'maintenance_frequency_months': 24
                        },
                    ]
                },
                
                # Electrical
                {
                    'name': 'Electrical',
                    'description': 'Electrical systems and components',
                    'expected_lifespan_years': 30,
                    'maintenance_frequency_months': 24,
                    'children': [
                        {
                            'name': 'Electrical Panel',
                            'expected_lifespan_years': 40,
                            'maintenance_frequency_months': 24
                        },
                        {
                            'name': 'Outlets & Switches',
                            'expected_lifespan_years': 20,
                            'maintenance_frequency_months': 12
                        },
                        {
                            'name': 'Lighting',
                            'expected_lifespan_years': 10,
                            'maintenance_frequency_months': 6
                        },
                    ]
                },
                
                # Safety & Security
                {
                    'name': 'Safety & Security',
                    'description': 'Safety and security systems',
                    'expected_lifespan_years': 10,
                    'maintenance_frequency_months': 6,
                    'children': [
                        {
                            'name': 'Smoke Detectors',
                            'expected_lifespan_years': 10,
                            'maintenance_frequency_months': 6
                        },
                        {
                            'name': 'Security System',
                            'expected_lifespan_years': 8,
                            'maintenance_frequency_months': 12
                        },
                        {
                            'name': 'Fire Extinguishers',
                            'expected_lifespan_years': 12,
                            'maintenance_frequency_months': 12
                        },
                    ]
                },
            ]
            
            created_count = 0
            
            def create_category(cat_data, parent=None):
                nonlocal created_count
                
                # Check if category already exists
                existing = AssetCategory.objects.filter(
                    name=cat_data['name'],
                    parent_category=parent
                ).first()
                
                if existing:
                    return existing
                
                # Create the category
                category = AssetCategory.objects.create(
                    name=cat_data['name'],
                    parent_category=parent,
                    description=cat_data.get('description', ''),
                    expected_lifespan_years=cat_data.get('expected_lifespan_years'),
                    maintenance_frequency_months=cat_data.get('maintenance_frequency_months')
                )
                
                created_count += 1
                
                # Create children if they exist
                if 'children' in cat_data:
                    for child_data in cat_data['children']:
                        create_category(child_data, parent=category)
                
                return category
            
            # Create all categories
            for category_data in categories:
                create_category(category_data)
            
            logger.info(f"Successfully created {created_count} asset categories!")
            
        except Exception as e:
            # Don't let category creation errors prevent app startup
            logger.error(f"Failed to create default asset categories: {e}")
            pass
