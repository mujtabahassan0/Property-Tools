from django.apps import AppConfig


class AssociationConfig(AppConfig):
    default_auto_field = 'django.db.models.BigAutoField'
    name = 'association'
    
    def ready(self):
        """Register signals when the app is ready"""
        import association.signals  # This will register the signal handlers
