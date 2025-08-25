from django.apps import AppConfig


class PaymentScheduleConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "payment_schedule"

    def ready(self):
        import payment_schedule.signals
