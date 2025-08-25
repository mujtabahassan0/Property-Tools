import jwt
import datetime
from django.conf import settings
from rest_framework.exceptions import AuthenticationFailed
from .models import AllUser

class AuthService:
    @staticmethod
    def create_token(email):
        try:
            expiration_time = datetime.datetime.utcnow() + datetime.timedelta(days=1)  
            payload = {
                'email': email,
                'exp': expiration_time  
            }
           
            token = jwt.encode(payload, settings.SECRET_KEY, algorithm='HS256')
            return token
        except Exception as e:
            raise AuthenticationFailed('Failed to create token')

    @staticmethod
    def verify_token(token):
        try:
            payload = jwt.decode(token, settings.SECRET_KEY, algorithms=['HS256'])
            return payload
        except jwt.ExpiredSignatureError:
            raise AuthenticationFailed('Token has expired')
        except jwt.InvalidTokenError:
            raise AuthenticationFailed('Invalid token')

    @staticmethod
    def login(email, password):
        try:
            user = AllUser.objects.get(email=email)
            if user.check_password(password): 
                return user
            else:
                raise AuthenticationFailed('Incorrect password')
        except AllUser.DoesNotExist:
            raise AuthenticationFailed('User not found') 