from rest_framework import serializers
from .models import Account, BankAccount, Transaction, FinancialForecast, GeneralLedgerEntry, Batch

class AccountSerializer(serializers.ModelSerializer):
    class Meta:
        model = Account
        fields = [
            'id', 'account_number', 'name', 'account_type', 'description',
            'user', 'system_role', 'is_system', 'created_at', 'updated_at',
            'parent'
        ]
        read_only_fields = ['created_at', 'updated_at', 'account_number', 'user', 'system_role', 'is_system']

    def validate(self, data):
        if data.get('is_system') and not data.get('system_role'):
            raise serializers.ValidationError("System accounts must have a system role")
        return data

class AccountCreateSerializer(serializers.ModelSerializer):
    class Meta:
        model = Account
        fields = ['name', 'account_type', 'description']

    def create(self, validated_data):
        request = self.context.get('request')
        if not request or not request.user:
            raise serializers.ValidationError("User context is required")

        account_type = validated_data.get('account_type')
        
        # Generate account number
        account_number = Account.generate_account_number(
            account_type=account_type,
            is_system=False
        )
        
        # Create account with auto-generated number and user
        account = Account.objects.create(
            user=request.user,
            account_number=account_number,
            **validated_data
        )
        
        return account

    def validate_account_type(self, value):
        valid_types = ['asset', 'liability', 'equity', 'income', 'expense']
        if value not in valid_types:
            raise serializers.ValidationError(
                f"Invalid account type. Must be one of: {', '.join(valid_types)}"
            )
        return value

class AccountUpdateSerializer(serializers.ModelSerializer):
    class Meta:
        model = Account
        fields = ['name', 'description']
        read_only_fields = ['account_type', 'account_number', 'user', 'system_role', 'is_system']

    def validate(self, data):
        instance = self.instance
        if instance and instance.is_system:
            raise serializers.ValidationError("Cannot modify system accounts")
        return data

class BankAccountListSerializer(serializers.ModelSerializer):
    account = AccountSerializer(read_only=True)
    user = serializers.PrimaryKeyRelatedField(read_only=True)

    class Meta:
        model = BankAccount
        fields = [
            'id', 'user', 'account', 'bank_account_name',
            'description', 'is_active', 'created_at', 'updated_at'
        ]
        read_only_fields = ['created_at', 'updated_at']

class BankAccountCreateSerializer(serializers.Serializer):
    bank_account_name = serializers.CharField(max_length=128)
    description = serializers.CharField(required=False, allow_blank=True)
    create_new_account = serializers.BooleanField(default=False)
    account_id = serializers.IntegerField(required=False)  
    new_account_name = serializers.CharField(required=False) 
    parent_account = serializers.IntegerField(required=False, allow_null=True) 

    def validate(self, data):
        if data.get('create_new_account'):
            if not data.get('new_account_name'):
                raise serializers.ValidationError(
                    {"new_account_name": "New account name is required when creating a new account"}
                )
            # Validate parent account if provided
            parent_id = data.get('parent_account')
            if parent_id:
                try:
                    parent = Account.objects.get(
                        id=parent_id,
                        user=self.context['request'].user
                    )
                except Account.DoesNotExist:
                    raise serializers.ValidationError(
                        {"parent_account": "Invalid parent account selected"}
                    )
        else:
            if not data.get('account_id'):
                raise serializers.ValidationError(
                    {"account_id": "Account ID is required when linking to existing account"}
                )
            try:
                account = Account.objects.get(
                    id=data['account_id'],
                    user=self.context['request'].user
                )
                if hasattr(account, 'bank_account'):
                    raise serializers.ValidationError(
                        {"account_id": "This account is already linked to a bank account"}
                    )
            except Account.DoesNotExist:
                raise serializers.ValidationError(
                    {"account_id": "Invalid account ID"}
                )
        return data

class BankAccountUpdateSerializer(serializers.ModelSerializer):
    account_id = serializers.IntegerField(required=True)

    class Meta:
        model = BankAccount
        fields = ['bank_account_name', 'description', 'account_id']

    def validate_account_id(self, value):
        try:
            account = Account.objects.get(
                id=value,
                user=self.context['request'].user
            )
            return value
        except Account.DoesNotExist:
            raise serializers.ValidationError("Invalid account selected")

class TransactionFileUploadSerializer(serializers.Serializer):
    file = serializers.FileField()

class TransactionMappingSerializer(serializers.Serializer):
    date_column = serializers.CharField()
    memo_column = serializers.CharField()
    amount_column = serializers.CharField()

class TransactionListSerializer(serializers.ModelSerializer):
    description = serializers.CharField(source='memo')
    
    class Meta:
        model = Transaction
        fields = [
            'id', 'date', 'description', 'amount', 'transaction_type', 'status',
            'has_matches', 'match_count', 'best_match_type', 'last_match_check'
        ]

class TransactionDetailSerializer(serializers.ModelSerializer):
    bank_account = BankAccountListSerializer(read_only=True)
    bank_account_id = serializers.PrimaryKeyRelatedField(
        source='bank_account',
        queryset=BankAccount.objects.all(),
        write_only=True
    )
    user = serializers.PrimaryKeyRelatedField(read_only=True)
    account = AccountSerializer(read_only=True)
    parent_transaction = serializers.PrimaryKeyRelatedField(read_only=True)
    split_transactions = serializers.SerializerMethodField()

    class Meta:
        model = Transaction
        fields = [
            'id', 'user', 'bank_account', 'bank_account_id', 'transaction_type', 'amount',
            'running_balance', 'date', 'post_date', 'name', 'memo',
            'check_number', 'category', 'pending', 'status', 'processed_date',
            'reconciled', 'reconciled_date', 'parent_transaction', 'is_split',
            'created_at', 'updated_at', 'source', 'import_id', 'account',
            'split_transactions'
        ]
        read_only_fields = ['created_at', 'updated_at', 'running_balance']

    def get_split_transactions(self, obj):
        if not obj.is_split:
            return None
        splits = obj.split_transactions.all()
        return [{
            'id': split.id,
            'amount': split.amount,
            'category': split.category,
            'memo': split.memo
        } for split in splits]

    def validate_bank_account_id(self, value):
        request = self.context.get('request')
        if request and value.user != request.user:
            raise serializers.ValidationError("You can only create transactions for your own bank accounts")
        return value

class FinancialForecastSerializer(serializers.ModelSerializer):
    account = AccountSerializer(read_only=True)

    class Meta:
        model = FinancialForecast
        fields = [
            'id', 'date', 'description', 'debit_amount', 'credit_amount',
            'balance', 'account', 'property', 'source_type', 'source_id',
            'created_at', 'updated_at', 'is_forecast'
        ]
        read_only_fields = ['created_at', 'updated_at']

class BatchSerializer(serializers.ModelSerializer):
    class Meta:
        model = Batch
        fields = [
            'id', 'batch_number', 'batch_type', 'description',
            'total_debits', 'total_credits', 'status',
            'user', 'created_at', 'updated_at', 'posted_by', 'posted_date'
        ]
        read_only_fields = ['created_at', 'updated_at', 'batch_number', 'total_debits', 'total_credits']

class GeneralLedgerEntrySerializer(serializers.ModelSerializer):
    account = AccountSerializer(read_only=True)
    batch = BatchSerializer(read_only=True)
    property_name = serializers.CharField(source='property_obj.__str__', read_only=True)
    matched_object_name = serializers.SerializerMethodField()
    
    class Meta:
        model = GeneralLedgerEntry
        fields = [
            'id', 'reference_number', 'date', 'description',
            'debit_amount', 'credit_amount', 'account', 'property_obj', 'property_name',
            'batch', 'bank_transaction', 'entry_type',
            'matched_object_type', 'matched_object_id', 'matched_object_name', 'match_confidence',
            'status', 'created_by', 'created_at', 'updated_at', 'memo'
        ]
        read_only_fields = ['created_at', 'updated_at', 'reference_number']
    
    def get_matched_object_name(self, obj):
        """Get the name of the matched business object"""
        if not obj.matched_object_type or not obj.matched_object_id:
            return None
        
        matched_obj = obj.get_matched_object()
        return str(matched_obj) if matched_obj else f"{obj.matched_object_type} #{obj.matched_object_id}" 