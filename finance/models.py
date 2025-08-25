from django.db import models
from django.core.validators import MinValueValidator
from django.core.exceptions import ValidationError
from django.utils import timezone
from decimal import Decimal
from enum import Enum
from auth_app.models import AllUser
from property.models import Property

class AccountRole(Enum):
    """
    Enumeration of system-defined account roles used for automated accounting.
    These roles are used to identify accounts for specific purposes in the system.
    """
    CASH = "cash"  
    
    ACCOUNTS_PAYABLE = "accounts_payable"  
    SECURITY_DEPOSITS_OWED = "security_deposits_owed"
    LOANS = "loans"
    
    RENTAL_INCOME = "rental_income"
    
    INSURANCE_EXPENSE = "insurance_expense"
    PROPERTY_MANAGEMENT = "property_management"
    PROPERTY_TAX = "property_tax"
    INTEREST_EXPENSE = "interest_expense"
    ASSOCIATION_FEES = "association_fees"
    SERVICE_EXPENSE = "service_expense"
    REPAIRS_MAINTENANCE = "repairs_maintenance"


    @classmethod
    def get_required_roles(cls):
        """Returns a list of roles that must exist in the system"""
        return [
            cls.CASH,
            cls.RENTAL_INCOME,
            cls.INSURANCE_EXPENSE,
            cls.PROPERTY_MANAGEMENT,
            cls.INTEREST_EXPENSE,
            cls.LOANS,
            cls.ACCOUNTS_PAYABLE,
            cls.SECURITY_DEPOSITS_OWED,
            cls.ASSOCIATION_FEES,
            cls.PROPERTY_TAX,
            cls.SERVICE_EXPENSE,
            cls.REPAIRS_MAINTENANCE,  
        ]

    @classmethod
    def get_default_accounts(cls):
        """Returns a dictionary of default account configurations for each role"""
        return {
            cls.CASH: {
                "name": "Cash",
                "account_type": "asset",
                "account_number": "1000",
                "description": "Default cash account for tracking bank balances"
            },
            cls.RENTAL_INCOME: {
                "name": "Rental Income",
                "account_type": "income",
                "account_number": "4000",
                "description": "Income from property rentals"
            },
            cls.INSURANCE_EXPENSE: {
                "name": "Insurance Expense",
                "account_type": "expense",
                "account_number": "5000",
                "description": "Property insurance expenses"
            },
            cls.PROPERTY_MANAGEMENT: {
                "name": "Property Management",
                "account_type": "expense",
                "account_number": "5001",
                "description": "Property management fees"
            },
            cls.INTEREST_EXPENSE: {
                "name": "Interest Expense",
                "account_type": "expense",
                "account_number": "5002",
                "description": "Loan and mortgage interest expenses"
            },
            cls.LOANS: {
                "name": "Loans Payable",
                "account_type": "liability",
                "account_number": "2000",
                "description": "Property mortgages and loans"
            },
            cls.ACCOUNTS_PAYABLE: {
                "name": "Accounts Payable",
                "account_type": "liability",
                "account_number": "2001",
                "description": "Money owed to vendors and service providers"
            },
            cls.SECURITY_DEPOSITS_OWED: {
                "name": "Security Deposits Owed",
                "account_type": "liability",
                "account_number": "2002",
                "description": "Security deposits held for tenants"
            },
            cls.ASSOCIATION_FEES: {
                "name": "Association Fees",
                "account_type": "expense",
                "account_number": "5003",
                "description": "HOA and condo association fees"
            },
            cls.PROPERTY_TAX: {
                "name": "Property Tax",
                "account_type": "expense",
                "account_number": "5004",
                "description": "Property tax expenses"
            },
            cls.SERVICE_EXPENSE: {
                "name": "Service Expense",
                "account_type": "expense",
                "account_number": "5005", 
                "description": "Service provider expenses"
            },
            cls.REPAIRS_MAINTENANCE: {
                "name": "Repairs and Maintenance",
                "account_type": "expense",
                "account_number": "5006",  
                "description": "Expenses for property repairs and maintenance"
            }
        }


class Account(models.Model):
    ACCOUNT_TYPES = [
        ('asset', 'Asset'),
        ('liability', 'Liability'),
        ('equity', 'Equity'),
        ('income', 'Income'),
        ('expense', 'Expense'),
    ]

    account_number = models.CharField(max_length=10)
    name = models.CharField(max_length=128)
    account_type = models.CharField(max_length=20, choices=ACCOUNT_TYPES)
    description = models.TextField(blank=True, null=True)
    user = models.ForeignKey(AllUser, on_delete=models.CASCADE, related_name='finance_accounts')
    system_role = models.CharField(max_length=50, null=True, blank=True, db_index=True)
    is_system = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    
    parent = models.ForeignKey('self', on_delete=models.CASCADE, null=True, blank=True, related_name='children')

    class Meta:
        db_table = 'finance_account'
        unique_together = ('account_number', 'user')
        ordering = ['account_number']

    def __str__(self):
        return f"{self.account_number} - {self.name}"

    @classmethod
    def get_system_account(cls, user_id, role):
        """Get a system account by role for a specific user"""
        role_value = role.value if isinstance(role, AccountRole) else role
        return cls.objects.filter(
            user_id=user_id,
            system_role=role_value
        ).first()

    @classmethod
    def get_required_accounts(cls, user_id, roles):
        """Get multiple system accounts by roles, returns dict of {role: account}"""
        role_values = [role.value if isinstance(role, AccountRole) else role for role in roles]
        accounts = cls.objects.filter(
            user_id=user_id,
            system_role__in=role_values
        )
        return {AccountRole(account.system_role): account for account in accounts}

    @classmethod
    def validate_required_accounts(cls, user_id, roles):
        """Validate that all required accounts exist for a user"""
        role_values = [role.value if isinstance(role, AccountRole) else role for role in roles]
        accounts = cls.get_required_accounts(user_id, role_values)
        
        enum_roles = [role if isinstance(role, AccountRole) else AccountRole(role) for role in roles]
        missing_roles = [role for role in enum_roles if role not in accounts]

        if missing_roles:
            raise ValueError(f"Missing required accounts: {[role.value for role in missing_roles]}")

        return accounts

    @classmethod
    def generate_account_number(cls, account_type, is_system=False, parent=None):
        """Generate a standard account number based on type and parent"""
        type_prefixes = {
            'asset': '1',
            'liability': '2',
            'equity': '3',
            'income': '4',
            'expense': '5'
        }

        prefix = type_prefixes.get(account_type)
        if not prefix:
            raise ValueError(f"Invalid account type: {account_type}")

        if parent:
            base_number = parent.account_number
            siblings = cls.objects.filter(
                parent=parent
            ).order_by('-account_number').first()

            if siblings:
                current_num = int(siblings.account_number[-1])
                next_num = f"{base_number[:-1]}{current_num + 1}"
            else:
                next_num = f"{base_number}1"
        else:
            if is_system:
                highest = cls.objects.filter(
                    account_number__startswith=f'{prefix}0',
                    is_system=True
                ).order_by('-account_number').first()

                if highest and highest.account_number:
                    current_num = int(highest.account_number[-2:])
                    if current_num >= 99:
                        raise ValueError(f"No more system account numbers available for type {account_type}")
                    next_num = int(f"{prefix}0{current_num + 1:02d}")
                else:
                    next_num = int(f"{prefix}000")
            else:
                highest = cls.objects.filter(
                    account_number__startswith=prefix,
                    is_system=False
                ).order_by('-account_number').first()

                if highest and highest.account_number:
                    current_num = int(highest.account_number)
                    next_num = current_num + 1
                else:
                    next_num = int(f"{prefix}100")

        return str(next_num)

    @classmethod
    def ensure_required_accounts_exist(cls, user_id):
        """Ensures all required system accounts exist for a user"""
        for role in AccountRole.get_required_roles():
            role_value = role.value if isinstance(role, AccountRole) else role
            existing = cls.get_system_account(user_id, role_value)
            if not existing:
                defaults = AccountRole.get_default_accounts()[role]
                account_number = cls.generate_account_number(
                    defaults['account_type'],
                    is_system=True
                )

                new_account = cls.objects.create(
                    user_id=user_id,
                    system_role=role_value,
                    is_system=True,
                    account_number=account_number,
                    **defaults
                )

    def is_system_account(self):
        """Check if this is a system account"""
        return self.system_role is not None

    def can_be_deleted(self):
        """Check if account can be safely deleted"""
        if self.is_system_account():
            other_account = Account.objects.filter(
                user_id=self.user_id,
                system_role=self.system_role
            ).exclude(id=self.id).first()
            return other_account is not None
        return True

    def get_level(self):
        """Get the level of the account in the hierarchy"""
        level = 0
        current = self
        while current.parent:
            level += 1
            current = current.parent
        return level

from forecast.models import Forecast

class FinancialForecast(models.Model):
    date = models.DateField()
    description = models.CharField(max_length=256)
    debit_amount = models.DecimalField(max_digits=10, decimal_places=2, default=0)
    credit_amount = models.DecimalField(max_digits=10, decimal_places=2, default=0)
    balance = models.DecimalField(max_digits=10, decimal_places=2, default=0)
    account = models.ForeignKey(Account, on_delete=models.CASCADE, related_name='finance_forecasts')
    property = models.ForeignKey(Property, on_delete=models.CASCADE, related_name='finance_forecasts')
    source_type = models.CharField(max_length=50)
    source_id = models.IntegerField()
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    is_forecast = models.BooleanField(default=False)
    forecast_id = models.ForeignKey(Forecast, on_delete=models.CASCADE, related_name='finance_forecasts', null=True, blank=True)

    class Meta:
        db_table = 'finance_forecast'
        ordering = ['date']

    def __str__(self):
        return f"{self.description} - {self.date}"


class BankAccount(models.Model):
    user = models.ForeignKey(AllUser, on_delete=models.CASCADE, related_name='finance_bank_accounts')
    account = models.OneToOneField('Account', on_delete=models.CASCADE, related_name='bank_account')
    bank_account_name = models.CharField(max_length=128)
    description = models.TextField(blank=True, null=True)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'finance_bank_account'

    def __str__(self):
        return f"{self.bank_account_name}"

    def validate_account(self):
        if not self.account:
            raise ValueError("Bank account must be associated with an account")

class Transaction(models.Model):
    TRANSACTION_TYPES = [
        ('debit', 'Debit'),
        ('credit', 'Credit'),
        ('transfer', 'Transfer'),
    ]

    STATUS_CHOICES = [
        ('for_review', 'For Review'),
        ('categorized', 'Categorized'),
        ('ignored', 'Ignored'),
        ('reconciled', 'Reconciled')
    ]

    user = models.ForeignKey(AllUser, on_delete=models.CASCADE, related_name='finance_transactions')
    bank_account = models.ForeignKey(BankAccount, on_delete=models.CASCADE, related_name='transactions')
    transaction_type = models.CharField(max_length=50, choices=TRANSACTION_TYPES)
    amount = models.DecimalField(max_digits=10, decimal_places=2, validators=[MinValueValidator(Decimal('0.01'))])
    running_balance = models.DecimalField(max_digits=10, decimal_places=2)
    
    date = models.DateField()
    post_date = models.DateField(null=True, blank=True)
    name = models.CharField(max_length=256)
    memo = models.TextField(blank=True, null=True)
    check_number = models.CharField(max_length=50, blank=True, null=True)
    
    category = models.CharField(max_length=256, blank=True, null=True)
    pending = models.BooleanField(default=False)
    
    status = models.CharField(max_length=50, choices=STATUS_CHOICES, default='for_review')
    processed_date = models.DateTimeField(null=True, blank=True)
    
    reconciled = models.BooleanField(default=False)
    reconciled_date = models.DateTimeField(null=True, blank=True)
    
    parent_transaction = models.ForeignKey('self', on_delete=models.CASCADE, null=True, blank=True, related_name='split_transactions')
    is_split = models.BooleanField(default=False)
    
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    source = models.CharField(max_length=50)  # plaid, manual, import, etc.
    import_id = models.CharField(max_length=128, blank=True, null=True)
    
    # Match status tracking
    has_matches = models.BooleanField(default=False, help_text="Whether this transaction has potential matches")
    match_count = models.PositiveIntegerField(default=0, help_text="Number of potential matches found")
    best_match_type = models.CharField(max_length=20, null=True, blank=True, help_text="Type of best match (exact/potential)")
    last_match_check = models.DateTimeField(null=True, blank=True, help_text="When matches were last checked")
    
    account = models.ForeignKey(Account, on_delete=models.CASCADE, related_name='bank_transactions', null=True, blank=True)

    class Meta:
        db_table = 'finance_transaction'
        ordering = ['-date', '-created_at']

    def __str__(self):
        return f"{self.name} - {self.amount} ({self.transaction_type})"

    def validate_amount(self):
        if self.amount <= 0:
            raise ValueError("Amount must be positive")

    def validate_status(self):
        if self.status not in dict(self.STATUS_CHOICES):
            raise ValueError("Invalid status")

    def process(self):
        """Process the transaction and update running balance"""
        if self.status not in ['for_review', 'categorized']:
            return

        last_transaction = Transaction.objects.filter(
            bank_account=self.bank_account,
            date__lte=self.date
        ).exclude(id=self.id).order_by('-date', '-created_at').first()

        if last_transaction:
            if self.transaction_type == 'debit':
                self.running_balance = last_transaction.running_balance - self.amount
            else:  
                self.running_balance = last_transaction.running_balance + self.amount
        else:
            if self.transaction_type == 'debit':
                self.running_balance = -self.amount
            else:  
                self.running_balance = self.amount

        self.processed_date = timezone.now()
        self.save()

    def reconcile(self):
        """Mark transaction as reconciled"""
        self.reconciled = True
        self.reconciled_date = timezone.now()
        self.status = 'reconciled'
        self.save()

    def categorize(self, account_id, property_id=None, category=None, matched_object_type=None, matched_object_id=None):
        """Mark transaction as categorized after review and create general ledger entries"""
        if self.status != 'for_review':
            raise ValueError("Can only categorize transactions that are for review")
        
        # Validate the account belongs to the user
        try:
            account = Account.objects.get(id=account_id, user=self.user)
        except Account.DoesNotExist:
            raise ValueError("Account not found or access denied")
            
        # Validate property if provided
        property_obj = None
        if property_id:
            try:
                property_obj = Property.objects.get(id=property_id, user=self.user)
            except Property.DoesNotExist:
                raise ValueError("Property not found or access denied")
        
        # If no explicit match object provided, check for accepted matches
        if not matched_object_type or not matched_object_id:
            accepted_match = self.matches.filter(status='accepted').first()
            if accepted_match:
                matched_object_type = accepted_match.matched_object_type
                matched_object_id = accepted_match.matched_object_id
        
        # Update transaction
        if category:
            self.category = category
        self.status = 'categorized'
        self.processed_date = timezone.now()
        
        # Create general ledger entries (double-entry bookkeeping)
        self._create_ledger_entries(account, property_obj, matched_object_type, matched_object_id)
        
        self.save()

    def categorize_with_splits(self, splits):
        """Mark transaction as categorized with multiple splits and create GL entries"""
        if self.status != 'for_review':
            raise ValueError("Can only categorize transactions that are for review")
        
        # Validate splits and get total amount
        from decimal import Decimal
        total_split_amount = Decimal('0')
        validated_splits = []
        
        for split in splits:
            # Validate account
            try:
                account = Account.objects.get(id=split['account_id'], user=self.user)
            except Account.DoesNotExist:
                raise ValueError(f"Account {split['account_id']} not found or access denied")
            
            # Validate property if provided
            property_obj = None
            if split.get('property_id'):
                try:
                    property_obj = Property.objects.get(id=split['property_id'], user=self.user)
                except Property.DoesNotExist:
                    raise ValueError(f"Property {split['property_id']} not found or access denied")
            
            # Convert amount to Decimal and add to total
            amount = Decimal(str(split['amount']))
            total_split_amount += amount
            
            validated_splits.append({
                'account': account,
                'property_obj': property_obj,
                'amount': amount,
                'description': split.get('description', ''),
                'memo': split.get('memo', '')
            })
        
        # Validate that splits add up to transaction amount (allow small rounding differences)
        if abs(total_split_amount - self.amount) > Decimal('0.01'):
            raise ValueError(f"Split amounts ({total_split_amount}) don't match transaction amount ({self.amount})")
        
        # Check for accepted matches to link
        matched_object_type = None
        matched_object_id = None
        accepted_match = self.matches.filter(status='accepted').first()
        if accepted_match:
            matched_object_type = accepted_match.matched_object_type
            matched_object_id = accepted_match.matched_object_id
        
        # Update transaction status
        self.status = 'categorized'
        self.processed_date = timezone.now()
        
        # Create general ledger entries for splits
        self._create_split_ledger_entries(validated_splits, matched_object_type, matched_object_id)
        
        self.save()

    def _create_ledger_entries(self, account, property_obj=None, matched_object_type=None, matched_object_id=None):
        """Create double-entry bookkeeping entries in the general ledger"""
        # Create or get batch for this transaction
        batch = Batch.objects.create(
            batch_number=Batch.generate_batch_number(),
            batch_type='bank_upload',
            description=f'Bank transaction categorization - {self.name}',
            user=self.user
        )
        
        # Get the cash account (bank account's linked account)
        cash_account = self.bank_account.account
        
        # Determine debit/credit based on transaction type and account type
        if self.transaction_type == 'debit':
            # Money going out of bank account
            if account.account_type in ['expense', 'asset']:
                # Debit expense/asset, Credit cash
                debit_account = account
                credit_account = cash_account
            elif account.account_type in ['liability', 'equity']:
                # Debit liability/equity (paying down debt), Credit cash  
                debit_account = account
                credit_account = cash_account
            else:  # income
                # This would be unusual for a debit transaction (refund?)
                debit_account = cash_account
                credit_account = account
        else:  # credit transaction
            # Money coming into bank account
            if account.account_type == 'income':
                # Debit cash, Credit income
                debit_account = cash_account
                credit_account = account
            elif account.account_type in ['liability', 'equity']:
                # Debit cash, Credit liability/equity (receiving loan/investment)
                debit_account = cash_account
                credit_account = account
            else:  # expense/asset
                # This would be unusual for a credit transaction (refund?)
                debit_account = account
                credit_account = cash_account

        # Create the debit entry
        debit_entry = GeneralLedgerEntry.objects.create(
            date=self.date,
            description=f"{self.name} - {self.memo or ''}".strip(' -'),
            debit_amount=self.amount,
            credit_amount=0,
            account=debit_account,
            property_obj=property_obj,
            batch=batch,
            bank_transaction=self,
            entry_type='bank_transaction',
            matched_object_type=matched_object_type,
            matched_object_id=matched_object_id,
            match_confidence='manual' if matched_object_type else None,
            created_by=self.user,
            memo=self.memo
        )
        
        # Create the credit entry
        credit_entry = GeneralLedgerEntry.objects.create(
            date=self.date,
            description=f"{self.name} - {self.memo or ''}".strip(' -'),
            debit_amount=0,
            credit_amount=self.amount,
            account=credit_account,
            property_obj=property_obj,
            batch=batch,
            bank_transaction=self,
            entry_type='bank_transaction',
            matched_object_type=matched_object_type,
            matched_object_id=matched_object_id,
            match_confidence='manual' if matched_object_type else None,
            created_by=self.user,
            memo=self.memo
        )
        
        # Update batch totals and post it
        batch.calculate_totals()
        batch.post(self.user)

    def _create_split_ledger_entries(self, validated_splits, matched_object_type=None, matched_object_id=None):
        """Create double-entry bookkeeping entries for split transactions"""
        from decimal import Decimal
        
        # Create a batch for this transaction
        batch = Batch.objects.create(
            user=self.user,
            batch_type='bank_transaction_split',
            description=f"Split transaction categorization: {self.name}"
        )
        
        # Determine the bank account (credit side for debits, debit side for credits)
        bank_account = self.bank_account.account
        
        # Create entries for each split
        for split in validated_splits:
            if self.transaction_type == 'debit':
                # Money going out: Debit expense/asset account, Credit bank account
                debit_account = split['account']
                credit_account = bank_account
                debit_amount = split['amount']
                credit_amount = split['amount']
            else:
                # Money coming in: Debit bank account, Credit income account
                debit_account = bank_account
                credit_account = split['account']
                debit_amount = split['amount']
                credit_amount = split['amount']
            
            # Create description from split description or transaction memo
            description = split['description'] or split['memo'] or self.memo or self.name
            description = description.strip()
            
            # Create the debit entry
            GeneralLedgerEntry.objects.create(
                date=self.date,
                description=description,
                debit_amount=debit_amount,
                credit_amount=0,
                account=debit_account,
                property_obj=split['property_obj'],
                batch=batch,
                bank_transaction=self,
                entry_type='bank_transaction_split',
                matched_object_type=matched_object_type,
                matched_object_id=matched_object_id,
                match_confidence='manual' if matched_object_type else None,
                created_by=self.user,
                memo=split['memo'] or self.memo
            )
            
            # Create the credit entry
            GeneralLedgerEntry.objects.create(
                date=self.date,
                description=description,
                debit_amount=0,
                credit_amount=credit_amount,
                account=credit_account,
                property_obj=split['property_obj'],
                batch=batch,
                bank_transaction=self,
                entry_type='bank_transaction_split',
                matched_object_type=matched_object_type,
                matched_object_id=matched_object_id,
                match_confidence='manual' if matched_object_type else None,
                created_by=self.user,
                memo=split['memo'] or self.memo
            )
        
        # Update batch totals and post it
        batch.calculate_totals()
        batch.post(self.user)

    def _cleanup_gl_entries(self):
        """Remove all GL entries and batches associated with this transaction"""
        try:
            # Get all GL entries for this transaction
            gl_entries = GeneralLedgerEntry.objects.filter(bank_transaction=self)
            
            # Get all batches associated with these entries
            batch_ids = gl_entries.values_list('batch_id', flat=True).distinct()
            
            # Delete the GL entries first
            deleted_entries_count = gl_entries.delete()[0]
            
            # Delete the batches (they should be empty now)
            deleted_batches_count = 0
            for batch_id in batch_ids:
                try:
                    batch = Batch.objects.get(id=batch_id)
                    # Only delete if this batch has no other entries
                    if not batch.gl_entries.exists():
                        batch.delete()
                        deleted_batches_count += 1
                except Batch.DoesNotExist:
                    pass
            
            import logging
            logger = logging.getLogger(__name__)
            logger.info(f"Cleaned up {deleted_entries_count} GL entries and {deleted_batches_count} batches for transaction {self.id}")
            
        except Exception as e:
            import logging
            logger = logging.getLogger(__name__)
            logger.error(f"Error cleaning up GL entries for transaction {self.id}: {str(e)}", exc_info=True)

    def ignore(self):
        """Mark transaction as ignored after review"""
        if self.status != 'for_review':
            raise ValueError("Can only ignore transactions that are for review")
        
        self.status = 'ignored'
        self.processed_date = timezone.now()
        self.save()

    def review(self):
        """Move transaction back to review status and clean up GL entries"""
        if self.status in ['categorized', 'ignored']:
            # Clean up any existing GL entries for this transaction
            self._cleanup_gl_entries()
            
            self.status = 'for_review'
            self.processed_date = None
            self.save()
        else:
            raise ValueError("Can only move categorized or ignored transactions back to review")

    def create_split(self, amount, category=None, memo=None):
        """Create a split transaction"""
        if self.is_split:
            raise ValueError("Transaction is already split")

        split = Transaction.objects.create(
            user=self.user,
            bank_account=self.bank_account,
            transaction_type=self.transaction_type,
            amount=amount,
            date=self.date,
            post_date=self.post_date,
            name=self.name,
            memo=memo or self.memo,
            category=category or self.category,
            parent_transaction=self,
            is_split=True
        )
        return split

    def get_split_summary(self):
        """Get summary of split transactions"""
        if not self.is_split:
            return None

        splits = self.split_transactions.all()
        return {
            'total_amount': sum(split.amount for split in splits),
            'splits': [{
                'amount': split.amount,
                'category': split.category,
                'memo': split.memo
            } for split in splits]
        }

    def update_match_status(self):
        """Update match status fields based on current matches"""
        matches = self.matches.filter(status='pending')
        
        self.match_count = matches.count()
        self.has_matches = self.match_count > 0
        self.last_match_check = timezone.now()
        
        if self.has_matches:
            # Find best match type (exact > potential)
            if matches.filter(match_type='exact').exists():
                self.best_match_type = 'exact'
            else:
                self.best_match_type = 'potential'
        else:
            self.best_match_type = None
            
        self.save(update_fields=['match_count', 'has_matches', 'best_match_type', 'last_match_check'])

class Batch(models.Model):
    """Groups related accounting entries together"""
    BATCH_TYPES = [
        ('bank_upload', 'Bank Upload'),
        ('manual_journal', 'Manual Journal Entry'),
        ('month_end', 'Month End Adjustment'),
        ('correction', 'Correction Entry'),
    ]
    
    STATUS_CHOICES = [
        ('draft', 'Draft'),
        ('posted', 'Posted'),
        ('closed', 'Closed'),
    ]
    
    batch_number = models.CharField(max_length=20, unique=True)
    batch_type = models.CharField(max_length=20, choices=BATCH_TYPES)
    description = models.CharField(max_length=256)
    
    # Balancing validation
    total_debits = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    total_credits = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    
    # Status and audit
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='draft')
    user = models.ForeignKey(AllUser, on_delete=models.CASCADE, related_name='finance_batches')
    
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    posted_by = models.ForeignKey(AllUser, on_delete=models.CASCADE, related_name='posted_batches', null=True, blank=True)
    posted_date = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = 'finance_batch'
        ordering = ['-created_at']

    def __str__(self):
        return f"{self.batch_number} - {self.description}"

    @classmethod
    def generate_batch_number(cls):
        """Generate unique batch number like BATCH-2024-001"""
        from django.utils import timezone
        year = timezone.now().year
        
        # Get the latest batch number for this year
        latest_batch = cls.objects.filter(
            batch_number__startswith=f'BATCH-{year}-'
        ).order_by('-batch_number').first()
        
        if latest_batch:
            # Extract number and increment
            last_number = int(latest_batch.batch_number.split('-')[-1])
            new_number = last_number + 1
        else:
            new_number = 1
            
        return f'BATCH-{year}-{new_number:03d}'

    def validate_balance(self):
        """Ensure debits equal credits"""
        if self.total_debits != self.total_credits:
            raise ValueError(f"Batch is unbalanced: Debits {self.total_debits} != Credits {self.total_credits}")

    def calculate_totals(self):
        """Recalculate total debits and credits from entries"""
        entries = self.gl_entries.all()
        self.total_debits = sum(entry.debit_amount for entry in entries)
        self.total_credits = sum(entry.credit_amount for entry in entries)
        self.save()

    def post(self, posted_by):
        """Post the batch - makes entries permanent"""
        self.validate_balance()
        self.status = 'posted'
        self.posted_by = posted_by
        self.posted_date = timezone.now()
        self.save()
        
        # Update all entries in this batch to posted status
        self.gl_entries.update(status='posted')


class GeneralLedgerEntry(models.Model):
    """Core general ledger entries for double-entry bookkeeping"""
    ENTRY_TYPES = [
        ('bank_transaction', 'Bank Transaction'),
        ('journal_entry', 'Manual Journal Entry'),
        ('adjustment', 'Adjustment Entry'),
        ('correction', 'Correction Entry'),
    ]
    
    STATUS_CHOICES = [
        ('draft', 'Draft'),
        ('posted', 'Posted'),
        ('locked', 'Locked'),
    ]
    
    MATCH_CONFIDENCE = [
        ('exact', 'Exact Match'),
        ('potential', 'Potential Match'),
        ('manual', 'Manual Assignment'),
    ]
    
    # Core accounting fields
    reference_number = models.CharField(max_length=20, unique=True)
    date = models.DateField()
    description = models.CharField(max_length=256)
    debit_amount = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    credit_amount = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    
    # Categorization
    account = models.ForeignKey(Account, on_delete=models.CASCADE, related_name='gl_entries')
    property_obj = models.ForeignKey('property.Property', on_delete=models.CASCADE, related_name='gl_entries', null=True, blank=True)
    
    # Source tracking
    batch = models.ForeignKey(Batch, on_delete=models.CASCADE, related_name='gl_entries')
    bank_transaction = models.ForeignKey(Transaction, on_delete=models.CASCADE, related_name='gl_entries', null=True, blank=True)
    entry_type = models.CharField(max_length=20, choices=ENTRY_TYPES)
    
    # Object matching
    matched_object_type = models.CharField(max_length=50, null=True, blank=True)  # lease, insurance, property_tax, service, association
    matched_object_id = models.PositiveIntegerField(null=True, blank=True)
    match_confidence = models.CharField(max_length=20, choices=MATCH_CONFIDENCE, null=True, blank=True)
    
    # Status and audit
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='draft')
    created_by = models.ForeignKey(AllUser, on_delete=models.CASCADE, related_name='created_gl_entries')
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    
    # Additional fields
    memo = models.TextField(blank=True, null=True)

    class Meta:
        db_table = 'finance_general_ledger_entry'
        ordering = ['-date', '-created_at']
        verbose_name = 'General Ledger Entry'
        verbose_name_plural = 'General Ledger Entries'

    def __str__(self):
        return f"{self.reference_number} - {self.description}"

    @classmethod
    def generate_reference_number(cls):
        """Generate unique reference number like GL-2024-001234"""
        from django.utils import timezone
        year = timezone.now().year
        
        # Get the latest reference number for this year
        latest_entry = cls.objects.filter(
            reference_number__startswith=f'GL-{year}-'
        ).order_by('-reference_number').first()
        
        if latest_entry:
            # Extract number and increment
            last_number = int(latest_entry.reference_number.split('-')[-1])
            new_number = last_number + 1
        else:
            new_number = 1
            
        return f'GL-{year}-{new_number:06d}'

    def clean(self):
        """Validate the entry"""
        # Ensure either debit or credit is set, but not both
        if self.debit_amount > 0 and self.credit_amount > 0:
            raise ValidationError("Entry cannot have both debit and credit amounts")
        if self.debit_amount == 0 and self.credit_amount == 0:
            raise ValidationError("Entry must have either debit or credit amount")

    def save(self, *args, **kwargs):
        if not self.reference_number:
            self.reference_number = self.generate_reference_number()
        self.clean()
        super().save(*args, **kwargs)

    @property
    def amount(self):
        """Return the non-zero amount"""
        return self.debit_amount if self.debit_amount > 0 else self.credit_amount

    @property
    def is_debit(self):
        """Check if this is a debit entry"""
        return self.debit_amount > 0

    def get_matched_object(self):
        """Get the matched business object"""
        if not self.matched_object_type or not self.matched_object_id:
            return None
            
        # Import models dynamically to avoid circular imports
        if self.matched_object_type == 'lease':
            from lease.models import Lease
            return Lease.objects.filter(id=self.matched_object_id).first()
        elif self.matched_object_type == 'insurance':
            from insurance.models import Insurance
            return Insurance.objects.filter(id=self.matched_object_id).first()
        elif self.matched_object_type == 'property_tax':
            from property_taxes.models import PropertyTax
            return PropertyTax.objects.filter(id=self.matched_object_id).first()
        elif self.matched_object_type == 'service':
            from services.models import Service
            return Service.objects.filter(id=self.matched_object_id).first()
        elif self.matched_object_type == 'association':
            from association.models import AssociationFee
            return AssociationFee.objects.filter(id=self.matched_object_id).first()
        
        return None


class TransactionMatch(models.Model):
    """Stores potential matches between bank transactions and payment schedules or business objects"""
    MATCH_TYPES = [
        ('exact', 'Exact Match'),
        ('potential', 'Potential Match'),
    ]
    
    STATUS_CHOICES = [
        ('pending', 'Pending Review'),
        ('accepted', 'Accepted'),
        ('rejected', 'Rejected'),
    ]
    
    bank_transaction = models.ForeignKey(Transaction, on_delete=models.CASCADE, related_name='matches')
    
    # NEW: PaymentSchedule matching (preferred)
    payment_schedule = models.ForeignKey(
        'payment_schedule.PaymentSchedule',
        on_delete=models.CASCADE,
        null=True, blank=True,
        related_name='transaction_matches'
    )
    
    # Legacy: Business object matching (for backward compatibility)
    matched_object_type = models.CharField(max_length=50, null=True, blank=True)  # lease, insurance, property_tax, service, association
    matched_object_id = models.PositiveIntegerField(null=True, blank=True)
    match_type = models.CharField(max_length=20, choices=MATCH_TYPES)
    
    # Match scoring
    amount_variance = models.DecimalField(max_digits=5, decimal_places=2)  # percentage difference
    date_variance = models.IntegerField()  # days difference
    expected_amount = models.DecimalField(max_digits=12, decimal_places=2)
    expected_date = models.DateField()
    
    # Status and review
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='pending')
    reviewed_by = models.ForeignKey(AllUser, on_delete=models.CASCADE, related_name='reviewed_matches', null=True, blank=True)
    reviewed_at = models.DateTimeField(null=True, blank=True)
    
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = 'finance_transaction_match'
        ordering = ['match_type', 'amount_variance', 'date_variance']  # Note: match_score is a property, can't order by it in Meta
        # Note: Removed unique_together constraint to allow PaymentSchedule matches

    def __str__(self):
        if self.payment_schedule:
            return f"{self.bank_transaction} → PaymentSchedule #{self.payment_schedule.id} ({self.match_type})"
        else:
            return f"{self.bank_transaction} → {self.matched_object_type} #{self.matched_object_id} ({self.match_type})"

    def get_matched_object(self):
        """Get the matched object - prefer PaymentSchedule, fall back to business object"""
        if self.payment_schedule:
            return self.payment_schedule
        elif self.matched_object_type and self.matched_object_id:
            # Legacy business object matching
            if self.matched_object_type == 'lease':
                from lease.models import Lease
                return Lease.objects.filter(id=self.matched_object_id).first()
            elif self.matched_object_type == 'insurance':
                from insurance.models import Insurance
                return Insurance.objects.filter(id=self.matched_object_id).first()
            elif self.matched_object_type == 'property_tax':
                from property_taxes.models import PropertyTax
                return PropertyTax.objects.filter(id=self.matched_object_id).first()
            elif self.matched_object_type == 'service':
                from services.models import Service
                return Service.objects.filter(id=self.matched_object_id).first()
            elif self.matched_object_type == 'association':
                from association.models import AssociationFee
                return AssociationFee.objects.filter(id=self.matched_object_id).first()
        
        return None

    @property
    def match_score(self):
        """Calculate overall match score (higher is better)"""
        # Weight amount variance more heavily than date variance
        # Convert to Decimal for consistent arithmetic
        amount_score = self.amount_variance * Decimal('2')
        date_score = Decimal(str(abs(self.date_variance))) / Decimal('30')
        raw_score = amount_score + date_score
        
        # Return inverted score so higher = better
        # Use 100 as base to ensure positive scores for reasonable matches
        return Decimal('100') - raw_score

    def accept(self, user):
        """Accept this match and mark PaymentSchedule as paid if applicable"""
        self.status = 'accepted'
        self.reviewed_by = user
        self.reviewed_at = timezone.now()
        self.save()
        
        # If this is a PaymentSchedule match, mark the payment as paid
        if self.payment_schedule:
            self.payment_schedule.mark_paid(
                amount=self.bank_transaction.amount,
                paid_date=self.bank_transaction.date,
                bank_transaction=self.bank_transaction
            )
        
        # Reject all other matches for this transaction
        TransactionMatch.objects.filter(
            bank_transaction=self.bank_transaction
        ).exclude(id=self.id).update(status='rejected')

    def _get_account_and_property_for_match(self):
        """Get the appropriate account and property for this matched object"""
        matched_object = self.get_matched_object()
        if not matched_object:
            return None, None
        
        # Handle PaymentSchedule matches
        if self.payment_schedule:
            schedule = self.payment_schedule
            property_obj = schedule.property_obj
            
            # Map PaymentSchedule object types to account roles
            object_to_account_role = {
                'lease': AccountRole.RENTAL_INCOME,
                'insurance': AccountRole.INSURANCE_EXPENSE,
                'property_tax': AccountRole.PROPERTY_TAX,
                'service': AccountRole.SERVICE_EXPENSE,
                'association': AccountRole.ASSOCIATION_FEES,
            }
            
            account_role = object_to_account_role.get(schedule.object_type)
            if not account_role:
                return None, property_obj
                
            # Get the system account for this role
            try:
                account = Account.get_system_account(self.bank_transaction.user.id, account_role)
                return account, property_obj
            except Exception as e:
                import logging
                logger = logging.getLogger(__name__)
                logger.error(f"Error getting system account for {account_role}: {str(e)}")
                return None, property_obj
        
        # Legacy business object handling
        else:
            # Get the property from the matched object
            property_obj = None
            if hasattr(matched_object, 'property'):
                property_obj = matched_object.property
            elif hasattr(matched_object, 'property_id'):
                property_obj = matched_object.property_id
                
            # Map object types to their corresponding system account roles
            object_to_account_role = {
                'lease': AccountRole.RENTAL_INCOME,
                'insurance': AccountRole.INSURANCE_EXPENSE,
                'property_tax': AccountRole.PROPERTY_TAX,
                'service': AccountRole.SERVICE_EXPENSE,
                'association': AccountRole.ASSOCIATION_FEES,
            }
            
            account_role = object_to_account_role.get(self.matched_object_type)
            if not account_role:
                return None, property_obj
                
            # Get the system account for this role
            try:
                account = Account.get_system_account(self.bank_transaction.user.id, account_role)
                return account, property_obj
            except Exception as e:
                import logging
                logger = logging.getLogger(__name__)
                logger.error(f"Error getting system account for {account_role}: {str(e)}")
                return None, property_obj

    def reject(self, user):
        """Reject this match"""
        self.status = 'rejected'
        self.reviewed_by = user
        self.reviewed_at = timezone.now()
        self.save()
