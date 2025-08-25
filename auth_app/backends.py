from django.contrib.auth.backends import BaseBackend
from .models import AllUser

class CustomAuthBackend(BaseBackend):
    def authenticate(self, request, email=None, password=None):
        try:
            user = AllUser.objects.get(email=email)
            if user.check_password(password):
                return user
        except AllUser.DoesNotExist:
            return None

    def get_user(self, user_id):
        try:
            return AllUser.objects.get(pk=user_id)
        except AllUser.DoesNotExist:
            return None 