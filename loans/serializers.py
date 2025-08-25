from rest_framework import serializers
from .models import MultiPropertyLoan, MultiPropertyLoanAllocation, AmortizationEntry, Property
from django.db import models
from filesystem.models import FileSystem
from filesystem.serializers import FileSystemSerializer

class MultiPropertyLoanAllocationSerializer(serializers.ModelSerializer):
    property_address = serializers.SerializerMethodField()
    monthly_payment = serializers.SerializerMethodField()
    monthly_payment_with_escrow = serializers.SerializerMethodField()
    property_id = serializers.IntegerField(write_only=True)
    property = serializers.PrimaryKeyRelatedField(read_only=True)
    end_date = serializers.DateField(required=False, allow_null=True)
    is_active = serializers.BooleanField(default=True, required=False)
    start_date = serializers.DateField(required=False, allow_null=True)

    class Meta:
        model = MultiPropertyLoanAllocation
        fields = '__all__'
        read_only_fields = ('created_at', 'updated_at', 'loan', 'allocation_amount')

    def get_property_address(self, obj):
        return f"{obj.property.address1}, {obj.property.city}"

    def get_monthly_payment(self, obj):
        return obj.get_monthly_payment()

    def get_monthly_payment_with_escrow(self, obj):
        return obj.get_monthly_payment_with_escrow()

    def validate(self, data):
        if self.instance:
            total_allocation = MultiPropertyLoanAllocation.objects.filter(
                loan=self.instance.loan
            ).exclude(
                id=self.instance.id
            ).aggregate(
                total=models.Sum('allocation_percentage')
            )['total'] or 0
        else:
            total_allocation = MultiPropertyLoanAllocation.objects.filter(
                loan=self.context.get('loan')
            ).aggregate(
                total=models.Sum('allocation_percentage')
            )['total'] or 0

        if total_allocation + data['allocation_percentage'] > 100:
            raise serializers.ValidationError(
                "Total allocation percentage cannot exceed 100%"
            )

        # Validate start_date is not after end_date if end_date is provided
        if data.get('end_date') and data['start_date'] > data['end_date']:
            raise serializers.ValidationError(
                "Start date cannot be after end date"
            )

        return data

    def create(self, validated_data):
        property_id = validated_data.pop('property_id')
        try:
            property = Property.objects.get(id=property_id)
            validated_data['property'] = property
            
            # Calculate allocation amount based on loan amount and percentage
            loan = self.context.get('loan')
            if loan and validated_data.get('allocation_percentage'):
                validated_data['allocation_amount'] = (validated_data['allocation_percentage'] / 100) * loan.loan_amount
            
            return super().create(validated_data)
        except Property.DoesNotExist:
            raise serializers.ValidationError(f"Property with id {property_id} does not exist")

class MultiPropertyLoanSerializer(serializers.ModelSerializer):
    allocations = MultiPropertyLoanAllocationSerializer(many=True)
    monthly_payment = serializers.SerializerMethodField()
    total_monthly_payment = serializers.SerializerMethodField()
    allocation_summary = serializers.SerializerMethodField()
    is_active = serializers.BooleanField(default=True, required=False)
    document_files = serializers.PrimaryKeyRelatedField(
        many=True, queryset=FileSystem.objects.all(), required=False
    )
    document_files_details = serializers.SerializerMethodField()

    class Meta:
        model = MultiPropertyLoan
        fields = '__all__'
        read_only_fields = ('user', 'created_at', 'updated_at')

    def get_monthly_payment(self, obj):
        return obj.monthly_payment

    def get_total_monthly_payment(self, obj):
        return obj.get_total_monthly_payment()

    def get_allocation_summary(self, obj):
        return obj.get_allocation_summary()

    def get_document_files_details(self, obj):
        return FileSystemSerializer(obj.document_files.all(), many=True).data

    def validate(self, data):
        if data.get('interest_rate', 0) < 0:
            raise serializers.ValidationError("Interest rate cannot be negative")
        if data.get('loan_amount', 0) <= 0:
            raise serializers.ValidationError("Loan amount must be positive")
        allocations = data.get('allocations', [])
        if allocations:
            total_allocation = sum(alloc.get('allocation_percentage', 0) for alloc in allocations)
            if not (99.9 <= total_allocation <= 100.1):
                raise serializers.ValidationError("Total allocation percentage must equal 100%")
            loan_start_date = data.get('start_date')
            for allocation in allocations:
                if allocation.get('start_date') and loan_start_date:
                    pass
        return data

    def create(self, validated_data):
        allocations_data = validated_data.pop('allocations', [])
        document_files = validated_data.pop('document_files', [])
        loan = MultiPropertyLoan.objects.create(**validated_data)
        for allocation_data in allocations_data:
            allocation_serializer = MultiPropertyLoanAllocationSerializer(
                data=allocation_data,
                context={'loan': loan}
            )
            allocation_serializer.is_valid(raise_exception=True)
            allocation = allocation_serializer.save(loan=loan)
            # Ensure amortization entries for allocation are created
            allocation.generate_amortization_entries(allocation.property_id)
        if document_files:
            loan.document_files.set(document_files)
        return loan

class AmortizationEntrySerializer(serializers.ModelSerializer):
    class Meta:
        model = AmortizationEntry
        fields = '__all__'

class LoanListSerializer(serializers.ModelSerializer):
    properties = serializers.SerializerMethodField()
    monthly_payment = serializers.SerializerMethodField()
    term = serializers.SerializerMethodField()

    class Meta:
        model = MultiPropertyLoan
        fields = [
            'id',
            'lender_name',
            'loan_amount',
            'interest_rate',
            'start_date',
            'term',
            'properties',
            'monthly_payment',
        ]

    def get_properties(self, obj):
        return obj.allocations.count()

    def get_monthly_payment(self, obj):
        return obj.monthly_payment

    def get_term(self, obj):
        return f"{obj.term_years} years"

class LoanDetailSerializer(serializers.ModelSerializer):
    properties = serializers.SerializerMethodField()
    monthly_payment = serializers.SerializerMethodField()
    term = serializers.SerializerMethodField()

    class Meta:
        model = MultiPropertyLoan
        fields = [
            'id',
            'lender_name',
            'loan_amount',
            'interest_rate',
            'start_date',
            'term',
            'properties',
            'monthly_payment',
        ]

    def get_properties(self, obj):
        return obj.allocations.count()

    def get_monthly_payment(self, obj):
        return obj.monthly_payment

    def get_term(self, obj):
        return f"{obj.term_years} years"

class PropertyAllocationFrontendSerializer(serializers.Serializer):
    address = serializers.CharField()
    percentage = serializers.FloatField()
    allocated = serializers.FloatField()
    monthly = serializers.FloatField()
    escrow = serializers.FloatField()

class LoanFrontendDetailSerializer(serializers.ModelSerializer):
    lender = serializers.CharField(source='lender_name')
    loanAmount = serializers.FloatField(source='loan_amount')
    interestRate = serializers.FloatField(source='interest_rate')
    startDate = serializers.DateField(source='start_date')
    term = serializers.SerializerMethodField()
    properties = serializers.SerializerMethodField()
    monthlyPayment = serializers.SerializerMethodField()
    amortization = serializers.SerializerMethodField()
    fileCount = serializers.SerializerMethodField()
    files = serializers.SerializerMethodField()
    allocations = serializers.SerializerMethodField()

    class Meta:
        model = MultiPropertyLoan
        fields = [
            'id', 'lender', 'loanAmount', 'interestRate', 'startDate', 'term',
            'properties', 'monthlyPayment', 'amortization', 'fileCount', 'files', 'allocations'
        ]

    def get_term(self, obj):
        return f"{obj.term_years} years"

    def get_properties(self, obj):
        return obj.allocations.count()

    def get_monthlyPayment(self, obj):
        return obj.monthly_payment

    def get_amortization(self, obj):
        return ""

    def get_fileCount(self, obj):
        return obj.document_files.count()

    def get_files(self, obj):
        return [
            {
                "id": f.id,
                "file_name": f.file_name,
                "file_url": getattr(f, "file_url", None) or getattr(f, "file_path", None),
                "file_type": f.file_type,
                "file_size": f.file_size,
                "created_at": f.created_at,
            }
            for f in obj.document_files.all()
        ]

    def get_allocations(self, obj):
        allocations = obj.allocations.all()
        return [
            {
                "id": alloc.id,
                "propertyId": alloc.property.id,
                "address": f"{alloc.property.address1}, {alloc.property.city}",
                "percentage": alloc.allocation_percentage,
                "allocated": alloc.allocation_amount,
                "monthly": alloc.get_monthly_payment(),
                "escrow": (alloc.tax_escrow_amount + alloc.insurance_escrow_amount) if alloc.has_escrow else 0.0,
            }
            for alloc in allocations
        ]