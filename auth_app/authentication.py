import jwt
from rest_framework import authentication
from rest_framework.exceptions import AuthenticationFailed
from .services import AuthService
from .models import AllUser

class JWTAuthentication(authentication.BaseAuthentication):
    def authenticate(self, request):
        auth_header = authentication.get_authorization_header(request).decode('utf-8')
        if not auth_header or not auth_header.startswith('Bearer '):
            return None
        
        try:
            token = auth_header.split(' ')[1]
            payload = AuthService.verify_token(token)
            
            user = AllUser.objects.filter(email=payload['email']).first()
            if not user:
                raise AuthenticationFailed('User not found')
                
            return (user, None)
            
        except jwt.InvalidTokenError:
            raise AuthenticationFailed('Invalid token')
        except Exception as e:
            raise AuthenticationFailed(str(e)) 