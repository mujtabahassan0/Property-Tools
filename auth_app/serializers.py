from rest_framework import serializers
from django.contrib.auth import get_user_model
from .models import UserSettings, AllUser
from finance.models import Account

# User = get_user_model()


# class UserSettingsSerializer(serializers.ModelSerializer):
#     class Meta:
#         model = UserSettings
#         fields = ('id', 'category', 'setting_key', 'setting_value', 'created_at', 'updated_at')
#         read_only_fields = ('created_at', 'updated_at')

#     def validate(self, data):
#         # Add any validation logic here
#         return data

class UserRegistrationSerializer(serializers.ModelSerializer):
    password = serializers.CharField(write_only=True, required=True, style={'input_type': 'password'})
    
    class Meta:
        model = AllUser
        fields = ['email', 'password']

    def create(self, validated_data):
        user = AllUser(
            email=validated_data['email'],
        )
        user.set_password(validated_data['password'])
        user.save()
        
        try:
            user.create_default_accounts()
        except Exception as e:
            import logging
            logger = logging.getLogger(__name__)
            logger.error(f"Error creating default accounts for user {user.email}: {str(e)}")
        
        return user

class UserLoginSerializer(serializers.Serializer):
    email = serializers.EmailField(required=True)
    password = serializers.CharField(required=True, write_only=True, style={'input_type': 'password'})

    def validate(self, data):
        email = data.get('email')
        password = data.get('password')
        
        if not email or not password:
            raise serializers.ValidationError("Must provide email and password")
            
        return data



class AccountSerializer(serializers.ModelSerializer):
    class Meta:
        model = Account
        fields = ['id', 'name', 'account_type', 'description', 'parent_id', 'account_number', 'is_system']

class AccountCreateSerializer(serializers.ModelSerializer):
    parent_account = serializers.IntegerField(required=False, allow_null=True)

    class Meta:
        model = Account
        fields = ['name', 'account_type', 'description', 'parent_account']

    def validate(self, data):
        if 'parent_account' in data and data['parent_account']:
            try:
                parent = Account.objects.get(id=data['parent_account'])
                if parent.account_type != data['account_type']:
                    raise serializers.ValidationError({"parent_account": "Parent account must be of same type"})
            except Account.DoesNotExist:
                raise serializers.ValidationError({"parent_account": "Invalid parent account"})
        return data

class AccountUpdateSerializer(serializers.ModelSerializer):
    class Meta:
        model = Account
        fields = ['name', 'account_type', 'description']

    def validate(self, data):
        if 'account_type' in data and data['account_type'] != self.instance.account_type:
            if hasattr(self.instance, 'financial_forecasts') and self.instance.financial_forecasts.exists():
                raise serializers.ValidationError({
                    "account_type": "Cannot change account type for accounts with financial forecasts"
                })
        return data



class LeaseSettingsSerializer(serializers.ModelSerializer):
    class Meta:
        model = UserSettings
        fields = ['setting_key', 'setting_value']

class LeaseSettingsUpdateSerializer(serializers.Serializer):
    default_management_fee = serializers.CharField(required=False)
    default_leasing_commission = serializers.CharField(required=False)
    default_tenant_improvement = serializers.CharField(required=False)
    default_renewal_probability = serializers.CharField(required=False)
    default_vacancy_months = serializers.CharField(required=False)
    default_monthly_repairs = serializers.CharField(required=False)

class UserSettingsSerializer(serializers.ModelSerializer):
    class Meta:
        model = UserSettings
        fields = ['category', 'setting_key', 'setting_value', 'created_at', 'updated_at']

class UserDetailSerializer(serializers.ModelSerializer):
    settings = UserSettingsSerializer(many=True, read_only=True)
    
    class Meta:
        model = AllUser
        fields = [
            'id', 'email', 'is_owner', 'is_partner', 
            'created_at', 'updated_at', 'settings'
        ]
        read_only_fields = ['id', 'email', 'created_at', 'updated_at']

class ChangePasswordSerializer(serializers.Serializer):
    current_password = serializers.CharField(required=True, write_only=True)
    new_password = serializers.CharField(required=True, write_only=True)
    confirm_new_password = serializers.CharField(required=True, write_only=True)

    def validate(self, data):
        if data['new_password'] != data['confirm_new_password']:
            raise serializers.ValidationError({
                "confirm_new_password": "New password and confirm password do not match."
            })
        return data
