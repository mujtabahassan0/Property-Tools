from rest_framework import viewsets, status
from rest_framework.response import Response
from rest_framework.decorators import action
from django.contrib.auth import authenticate, login
from rest_framework.permissions import AllowAny, IsAuthenticated
from auth_app.authentication import JWTAuthentication
from django.db import transaction
from .models import AllUser, UserSettings
from finance.models import Account
from .serializers import UserRegistrationSerializer, UserLoginSerializer, AccountSerializer, AccountCreateSerializer, LeaseSettingsSerializer, LeaseSettingsUpdateSerializer, AccountUpdateSerializer, ChangePasswordSerializer
from .services import AuthService
import logging
from rest_framework.exceptions import AuthenticationFailed

logger = logging.getLogger(__name__)

class UserSignUpAPIView(viewsets.ViewSet):
    queryset = AllUser.objects.all()
    serializer_class = UserRegistrationSerializer
    permission_classes = [AllowAny]

    def get_permissions(self):
        if self.action == 'create':
            return [AllowAny()]
        return super().get_permissions()

    def create(self, request):
        try:
            if AllUser.objects.filter(email=request.data.get('email')).exists():
                return Response({
                    "details": "Email address already registered. Please use a different email.",
                    "status": "False"
                }, status=status.HTTP_400_BAD_REQUEST)

            serializer = UserRegistrationSerializer(data=request.data)
            if not serializer.is_valid():
                return Response({
                    "details": serializer.errors,
                    "status": "False"
                }, status=status.HTTP_400_BAD_REQUEST)

            user = serializer.save()

            return Response({
                "details": {
                    "message": "Your account has been created successfully! Please login.",
                    "email": user.email,
                    "user_id": user.id,
                    "is_owner": user.is_owner,
                    "is_partner": user.is_partner
                },
                "status": "True"
            }, status=status.HTTP_201_CREATED)

        except Exception as e:
            logger.error(f"Registration error: {str(e)}")
            return Response({
                "details": f"An error occurred during registration: {str(e)}",
                "status": "False"
            }, status=status.HTTP_500_INTERNAL_SERVER_ERROR)

class UserLoginAPIView(viewsets.ViewSet):
    permission_classes = [AllowAny]
    serializer_class = UserLoginSerializer

    def create(self, request):
        try:
            serializer = UserLoginSerializer(data=request.data)

            if not serializer.is_valid():
                return Response({
                    "details": serializer.errors,
                    "status": "False"
                }, status=status.HTTP_400_BAD_REQUEST)

            email = serializer.validated_data['email']
            password = serializer.validated_data['password']

            try:
                user = AuthService.login(email, password)
                token = AuthService.create_token(user.email)

                return Response({
                    "details": {
                        "access_token": token,
                        "user_id": user.id,
                        "email": user.email,
                        "is_owner": user.is_owner,
                        "is_partner": user.is_partner
                    },
                    "status": "True"
                }, status=status.HTTP_200_OK)

            except AuthenticationFailed as e:
                return Response({
                    "details": str(e),
                    "status": "False"
                }, status=status.HTTP_401_UNAUTHORIZED)

        except Exception as e:
            logger.error(f"Login error: {str(e)}")
            return Response({
                "details": f"An error occurred during login: {str(e)}",
                "status": "False"
            }, status=status.HTTP_500_INTERNAL_SERVER_ERROR)

class AccountViewSet(viewsets.ModelViewSet):
    authentication_classes = [JWTAuthentication]
    permission_classes = [IsAuthenticated]
    serializer_class = AccountSerializer

    def get_queryset(self):
        return Account.objects.filter(user=self.request.user).order_by('account_type', 'name')

    def get_serializer_class(self):
        if self.action == 'create':
            return AccountCreateSerializer
        elif self.action in ['update', 'partial_update']:
            return AccountUpdateSerializer
        return AccountSerializer

    def create(self, request, *args, **kwargs):
        try:
            serializer = self.get_serializer(data=request.data)
            if not serializer.is_valid():
                return Response({
                    "details": serializer.errors,
                    "status": "False"
                }, status=status.HTTP_400_BAD_REQUEST)

            account = Account(
                user=request.user,
                name=serializer.validated_data['name'],
                account_type=serializer.validated_data['account_type'],
                description=serializer.validated_data.get('description', ''),
                is_system=False
            )

            parent_id = serializer.validated_data.get('parent_account')
            if parent_id:
                try:
                    parent = Account.objects.get(id=parent_id, user=request.user)
                    account.parent = parent
                    account.account_number = Account.generate_account_number(
                        account.account_type,
                        is_system=False,
                        parent=parent
                    )
                except Account.DoesNotExist:
                    return Response({
                        "details": "Parent account not found",
                        "status": "False"
                    }, status=status.HTTP_400_BAD_REQUEST)
            else:
                account.account_number = Account.generate_account_number(
                    account.account_type,
                    is_system=False
                )

            account.save()

            return Response({
                "details": AccountSerializer(account).data,
                "status": "True"
            }, status=status.HTTP_201_CREATED)

        except Exception as e:
            logger.error(f"Error creating account: {str(e)}")
            return Response({
                "details": f"Error creating account: {str(e)}",
                "status": "False"
            }, status=status.HTTP_500_INTERNAL_SERVER_ERROR)

    def update(self, request, *args, **kwargs):
        try:
            account = self.get_object()

            if account.user != request.user:
                return Response({
                    "details": "You don't have permission to edit this account",
                    "status": "False"
                }, status=status.HTTP_403_FORBIDDEN)

            if account.is_system:
                return Response({
                    "details": "Cannot edit system accounts",
                    "status": "False"
                }, status=status.HTTP_400_BAD_REQUEST)

            serializer = self.get_serializer(account, data=request.data, partial=kwargs.get('partial', False))
            if not serializer.is_valid():
                return Response({
                    "details": serializer.errors,
                    "status": "False"
                }, status=status.HTTP_400_BAD_REQUEST)

            try:
                updated_account = serializer.save()
                return Response({
                    "details": {
                        "message": "Account updated successfully",
                        "account": AccountSerializer(updated_account).data
                    },
                    "status": "True"
                }, status=status.HTTP_200_OK)

            except Exception as e:
                logger.error(f"Error updating account: {str(e)}")
                return Response({
                    "details": f"Error updating account: {str(e)}",
                    "status": "False"
                }, status=status.HTTP_500_INTERNAL_SERVER_ERROR)

        except Exception as e:
            logger.error(f"Error in update process: {str(e)}")
            return Response({
                "details": f"Error processing update request: {str(e)}",
                "status": "False"
            }, status=status.HTTP_500_INTERNAL_SERVER_ERROR)

    def partial_update(self, request, *args, **kwargs):
        kwargs['partial'] = True
        return self.update(request, *args, **kwargs)

    def destroy(self, request, *args, **kwargs):
        try:
            account = self.get_object()

            if account.is_system and not account.can_be_deleted():
                return Response({
                    "details": "Cannot delete this system account as it has no replacement.",
                    "status": "False"
                }, status=status.HTTP_400_BAD_REQUEST)

            if account.children.exists():
                return Response({
                    "details": "Cannot delete account with sub-accounts. Please delete sub-accounts first.",
                    "status": "False"
                }, status=status.HTTP_400_BAD_REQUEST)

            if account.financial_forecasts.exists():
                return Response({
                    "details": "Cannot delete account that has financial forecasts.",
                    "status": "False"
                }, status=status.HTTP_400_BAD_REQUEST)

            account.delete()
            return Response({
                "details": "Account deleted successfully",
                "status": "True"
            }, status=status.HTTP_200_OK)

        except Exception as e:
            return Response({
                "details": f"Error deleting account: {str(e)}",
                "status": "False"
            }, status=status.HTTP_500_INTERNAL_SERVER_ERROR)

class UserSettingsViewSet(viewsets.ViewSet):
    authentication_classes = [JWTAuthentication]
    permission_classes = [IsAuthenticated]

    @action(detail=False, methods=['get'], url_path='lease-settings')
    def lease_settings(self, request):
        try:
            settings = UserSettings.objects.filter(
                user=request.user,
                category='lease'
            )

            settings_dict = {
                setting.setting_key: setting.setting_value
                for setting in settings
            }

            return Response({
                "details": {
                    "renewal_probability": settings_dict.get('default_renewal_probability', ''),
                    "vacancy_months": settings_dict.get('default_vacancy_months', ''),
                    "tenant_improvements": settings_dict.get('default_tenant_improvement', ''),
                    "leasing_commission": settings_dict.get('default_leasing_commission', ''),
                    "management_fee": settings_dict.get('default_management_fee', ''),
                    "default_monthly_repairs": settings_dict.get('default_monthly_repairs', '')
                },
                "status": "True"
            }, status=status.HTTP_200_OK)

        except Exception as e:
            return Response({
                "details": f"Error fetching lease settings: {str(e)}",
                "status": "False"
            }, status=status.HTTP_500_INTERNAL_SERVER_ERROR)

    @action(detail=False, methods=['post'], url_path='update-lease-settings')
    def update_lease_settings(self, request):
        try:
            serializer = LeaseSettingsUpdateSerializer(data=request.data)
            if not serializer.is_valid():
                return Response({
                    "details": serializer.errors,
                    "status": "False"
                }, status=status.HTTP_400_BAD_REQUEST)

            settings_to_save = [
                'default_management_fee',
                'default_leasing_commission',
                'default_tenant_improvement',
                'default_renewal_probability',
                'default_vacancy_months',
                'default_monthly_repairs'
            ]

            for key in settings_to_save:
                value = serializer.validated_data.get(key)
                if value:
                    UserSettings.set_setting(
                        user_id=request.user.id,
                        category='lease',
                        key=key,
                        value=value
                    )

            return Response({
                "details": "Lease settings updated successfully",
                "status": "True"
            }, status=status.HTTP_200_OK)

        except Exception as e:
            return Response({
                "details": f"Error updating lease settings: {str(e)}",
                "status": "False"
            }, status=status.HTTP_500_INTERNAL_SERVER_ERROR)

class UserDetailViewSet(viewsets.ViewSet):
    permission_classes = [IsAuthenticated]
    authentication_classes = [JWTAuthentication]

    def list(self, request):
        try:
            user = request.user
            return Response({
                "details": {
                    "user_id": user.id,
                    "email": user.email,
                    "is_owner": user.is_owner,
                    "is_partner": user.is_partner,
                    "created_at": user.created_at,
                    "updated_at": user.updated_at
                },
                "status": "True"
            }, status=status.HTTP_200_OK)
        except Exception as e:
            logger.error(f"Error fetching user details: {str(e)}")
            return Response({
                "details": f"Error fetching user details: {str(e)}",
                "status": "False"
            }, status=status.HTTP_500_INTERNAL_SERVER_ERROR)

    @action(detail=False, methods=['post'])
    def change_password(self, request):
        try:
            serializer = ChangePasswordSerializer(data=request.data)
            if not serializer.is_valid():
                return Response({
                    "details": serializer.errors,
                    "status": "False"
                }, status=status.HTTP_400_BAD_REQUEST)

            user = request.user
            current_password = serializer.validated_data['current_password']
            new_password = serializer.validated_data['new_password']

            # Verify current password
            if not user.check_password(current_password):
                return Response({
                    "details": {
                        "current_password": "Current password is incorrect."
                    },
                    "status": "False"
                }, status=status.HTTP_400_BAD_REQUEST)

            # Set new password
            user.set_password(new_password)
            user.save()

            return Response({
                "details": "Password changed successfully",
                "status": "True"
            }, status=status.HTTP_200_OK)

        except Exception as e:
            logger.error(f"Error changing password: {str(e)}")
            return Response({
                "details": f"Error changing password: {str(e)}",
                "status": "False"
            }, status=status.HTTP_500_INTERNAL_SERVER_ERROR)