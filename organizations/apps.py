from django.apps import AppConfig

class OrganizationsConfig(AppConfig):
    default_auto_field = 'django.db.models.BigAutoField'
    name = 'organizations'
    verbose_name = 'Organizations Management'
    
    def ready(self):
        """Import signals when the app is ready"""
        try:
            import organizations.signals
        except ImportError:
            pass 