from django.apps import AppConfig


class PropertyConfig(AppConfig):
    default_auto_field = 'django.db.models.BigAutoField'
    name = 'property'
    verbose_name = 'Property Management'


    def create_default_roles(self, **kwargs):
        """
        Create default roles needed for the property app.
        This runs after migrations are complete.
        """
        from finance.models import AccountRole

        # Define default roles
        default_roles = [
            ('CASH', 'Cash Account'),
            ('RENTAL_INCOME', 'Rental Income'),
            ('PROPERTY_MANAGEMENT', 'Property Management')
        ]

        # Create roles if they don't exist
        for role_id, description in default_roles:
            AccountRole.objects.get_or_create(
                id=role_id,
                defaults={'description': description}
            )
