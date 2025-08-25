from rest_framework import serializers
from .models import PaymentSchedule, PaymentScheduleTemplate
from property.models import Property


class PaymentScheduleSerializer(serializers.ModelSerializer):
    business_object_name = serializers.SerializerMethodField()
    property_name = serializers.CharField(source='property_obj.__str__', read_only=True)
    is_overdue = serializers.ReadOnlyField()
    days_until_due = serializers.ReadOnlyField()
    remaining_amount = serializers.ReadOnlyField()
    
    class Meta:
        model = PaymentSchedule
        fields = [
            'id', 'object_type', 'object_id', 'business_object_name',
            'property_obj', 'property_name', 'sequence_number', 'due_date',
            'expected_amount', 'description', 'frequency', 'payment_direction',
            'status', 'paid_date', 'paid_amount', 'bank_transaction', 'gl_entry',
            'is_overdue', 'days_until_due', 'remaining_amount',
            'notes', 'created_at', 'updated_at'
        ]
        read_only_fields = ['created_at', 'updated_at', 'user', 'created_by']
    
    def get_business_object_name(self, obj):
        """Get the name/description of the related business object"""
        business_obj = obj.get_business_object()
        if business_obj:
            return str(business_obj)
        return f"{obj.get_object_type_display()} #{obj.object_id}"


class PaymentScheduleCreateSerializer(serializers.ModelSerializer):
    property_id = serializers.PrimaryKeyRelatedField(
        queryset=Property.objects.all(),
        source='property_obj',
        required=False,
        allow_null=True
    )
    
    class Meta:
        model = PaymentSchedule
        fields = [
            'object_type', 'object_id', 'property_id', 'sequence_number',
            'due_date', 'expected_amount', 'description', 'frequency',
            'payment_direction', 'notes'
        ]
    
    def validate_property_id(self, value):
        if value and value.user != self.context['request'].user:
            raise serializers.ValidationError("Invalid property selection")
        return value


class PaymentScheduleUpdateSerializer(serializers.ModelSerializer):
    class Meta:
        model = PaymentSchedule
        fields = [
            'due_date', 'expected_amount', 'description', 'frequency',
            'payment_direction', 'status', 'paid_date', 'paid_amount', 'notes'
        ]
    
    def validate(self, data):
        # If marking as paid, ensure paid_amount and paid_date are provided
        if data.get('status') == 'paid':
            if not data.get('paid_amount') and not self.instance.paid_amount:
                raise serializers.ValidationError("paid_amount is required when marking as paid")
            if not data.get('paid_date') and not self.instance.paid_date:
                raise serializers.ValidationError("paid_date is required when marking as paid")
        
        return data


class PaymentScheduleBulkCreateSerializer(serializers.Serializer):
    """Serializer for creating multiple payment schedules at once"""
    object_type = serializers.ChoiceField(choices=PaymentSchedule.OBJECT_TYPES)
    object_id = serializers.IntegerField()
    property_id = serializers.PrimaryKeyRelatedField(
        queryset=Property.objects.all(),
        required=False,
        allow_null=True
    )
    
    payment_schedules = serializers.ListField(
        child=serializers.DictField(
            child=serializers.CharField()
        ),
        min_length=1
    )
    
    def validate_property_id(self, value):
        if value and value.user != self.context['request'].user:
            raise serializers.ValidationError("Invalid property selection")
        return value
    
    def validate_payment_schedules(self, value):
        """Validate each payment schedule entry"""
        required_fields = ['due_date', 'expected_amount', 'description']
        
        for i, schedule in enumerate(value):
            for field in required_fields:
                if field not in schedule:
                    raise serializers.ValidationError(
                        f"Payment schedule {i+1}: {field} is required"
                    )
            
            # Validate date format
            try:
                from datetime import datetime
                datetime.strptime(schedule['due_date'], '%Y-%m-%d')
            except ValueError:
                raise serializers.ValidationError(
                    f"Payment schedule {i+1}: due_date must be in YYYY-MM-DD format"
                )
            
            # Validate amount
            try:
                float(schedule['expected_amount'])
            except ValueError:
                raise serializers.ValidationError(
                    f"Payment schedule {i+1}: expected_amount must be a valid number"
                )
        
        return value


class PaymentScheduleTemplateSerializer(serializers.ModelSerializer):
    class Meta:
        model = PaymentScheduleTemplate
        fields = [
            'id', 'name', 'object_type', 'frequency', 'number_of_payments',
            'description_template', 'is_active', 'created_at'
        ]
        read_only_fields = ['created_at']


class PaymentScheduleSummarySerializer(serializers.Serializer):
    """Serializer for payment schedule summary data"""
    object_type = serializers.CharField()
    object_id = serializers.IntegerField()
    business_object_name = serializers.CharField()
    property_name = serializers.CharField()
    
    total_schedules = serializers.IntegerField()
    total_expected_amount = serializers.DecimalField(max_digits=12, decimal_places=2)
    total_paid_amount = serializers.DecimalField(max_digits=12, decimal_places=2)
    total_remaining_amount = serializers.DecimalField(max_digits=12, decimal_places=2)
    
    pending_count = serializers.IntegerField()
    paid_count = serializers.IntegerField()
    overdue_count = serializers.IntegerField()
    partial_count = serializers.IntegerField()
    
    next_due_date = serializers.DateField()
    next_due_amount = serializers.DecimalField(max_digits=12, decimal_places=2)


class PaymentScheduleMatchingSerializer(serializers.ModelSerializer):
    """Simplified serializer for transaction matching purposes"""
    business_object_name = serializers.SerializerMethodField()
    property_name = serializers.CharField(source='property_obj.__str__', read_only=True)
    days_until_due = serializers.ReadOnlyField()
    
    class Meta:
        model = PaymentSchedule
        fields = [
            'id', 'object_type', 'object_id', 'business_object_name',
            'property_name', 'sequence_number', 'due_date', 'expected_amount',
            'description', 'payment_direction', 'status', 'days_until_due'
        ]
    
    def get_business_object_name(self, obj):
        """Get the name/description of the related business object"""
        business_obj = obj.get_business_object()
        if business_obj:
            return str(business_obj)
        return f"{obj.get_object_type_display()} #{obj.object_id}" 