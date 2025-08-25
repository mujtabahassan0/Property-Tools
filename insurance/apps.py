from django.apps import AppConfig


class InsuranceConfig(AppConfig):
    default_auto_field = 'django.db.models.BigAutoField'
    name = 'insurance'
    
    def ready(self):
        """Register signals when the app is ready"""
        import insurance.signals  # This will register the signal handlers
