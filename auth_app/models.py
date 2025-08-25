from django.contrib.auth.models import AbstractUser, BaseUserManager
from django.db import models
from django.utils import timezone
from django.contrib.auth.hashers import make_password, check_password

class AllUserManager(BaseUserManager):
    def create_user(self, email, password=None, **extra_fields):
        if not email:
            raise ValueError('The Email field must be set')
        email = self.normalize_email(email)
        user = self.model(email=email, **extra_fields)
        user.set_password(password)
        user.save(using=self._db)
        return user

    def create_superuser(self, email, password=None, **extra_fields):
        extra_fields.setdefault('is_staff', True)
        extra_fields.setdefault('is_superuser', True)
        extra_fields.setdefault('is_owner', True)
        return self.create_user(email, password, **extra_fields)

class AllUser(AbstractUser):
    username = None  # Disable username field
    email = models.EmailField(unique=True)
    is_owner = models.BooleanField(default=True)
    is_partner = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    USERNAME_FIELD = 'email'
    REQUIRED_FIELDS = []

    objects = AllUserManager()

    @property
    def is_authenticated(self):
        return True

    @property 
    def is_anonymous(self):
        return False

    @property
    def is_active(self):
        return True

    @property
    def is_staff(self):
        return False

    @property
    def is_superuser(self):
        return False

    def get_username(self):
        return self.email

    def has_perm(self, perm, obj=None):
        return True

    def has_module_perms(self, app_label):
        return True

    def set_password(self, raw_password):
        self.password = make_password(raw_password)
        self._password = raw_password

    def check_password(self, raw_password):
        return check_password(raw_password, self.password)

    def create_default_accounts(self):
        from finance.models import Account, AccountRole
        
        for role in AccountRole.get_required_roles():
            existing = Account.get_system_account(self.id, role)
            if not existing:
                defaults = AccountRole.get_default_accounts()[role]
                new_account = Account(
                    user=self,
                    system_role=role.value if isinstance(role, AccountRole) else role,
                    is_system=True,
                    **defaults
                )
                new_account.save()

class UserSettings(models.Model):
    user = models.ForeignKey(AllUser, on_delete=models.CASCADE, related_name='settings')
    category = models.CharField(max_length=50)
    setting_key = models.CharField(max_length=100)
    setting_value = models.CharField(max_length=255)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        unique_together = ('user', 'category', 'setting_key')
        verbose_name_plural = 'User Settings'

    @classmethod
    def get_setting(cls, user_id, category, key, default=None):
        try:
            setting = cls.objects.get(
                user_id=user_id,
                category=category,
                setting_key=key
            )
            return setting.setting_value
        except cls.DoesNotExist:
            return default

    @classmethod
    def set_setting(cls, user_id, category, key, value):
        setting, created = cls.objects.update_or_create(
            user_id=user_id,
            category=category,
            setting_key=key,
            defaults={'setting_value': str(value)}
        )
        return setting    
    
    def __str__(self):
        return f"{self.user.email} - {self.category} - {self.setting_key}"

