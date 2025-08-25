from rest_framework import serializers
from .models import Forecast, FinancialForecast, DefaultForecast
from property.serializers import PropertySerializer
from finance.serializers import AccountSerializer
from finance.models import Account
from property.models import Property
from auth_app.models import AllUser as User
from lease.models import LeaseForecast, LeaseForecastPeriod, Lease
from insurance.models import InsuranceForecast, InsuranceForecastPeriod, Insurance
from property_taxes.models import PropertyTaxForecast, PropertyTaxForecastPeriod, PropertyTax
from association.models import AssociationFeeForecast, AssociationFeeForecastPeriod, AssociationFee
from services.models import ServiceForecast, ServiceForecastPeriod, Service
from lease.serializers import LeaseSerializer
from insurance.serializers import InsuranceSerializer
from property_taxes.serializers import PropertyTaxSerializer
from association.serializers import AssociationFeeSerializer
from services.serializers import ServiceSerializer

class LeaseForecastPeriodSerializer(serializers.ModelSerializer):
    class Meta:
        model = LeaseForecastPeriod
        fields = ['id', 'period_date', 'projected_rent']

class LeaseForecastSerializer(serializers.ModelSerializer):
    property = PropertySerializer(read_only=True)
    property_id = serializers.PrimaryKeyRelatedField(
        queryset=Property.objects.all(),
        source='property',
        write_only=True
    )
    property_address = serializers.SerializerMethodField()
    base_forecast_name = serializers.CharField(source='base_forecast.name', read_only=True)
    annual_rent_increase = serializers.FloatField(source='base_forecast.annual_rent_increase', read_only=True)
    expected_tenant_improvements = serializers.FloatField(source='base_forecast.expected_tenant_improvements', read_only=True)
    expected_leasing_commission = serializers.FloatField(source='base_forecast.expected_leasing_commission', read_only=True)
    expected_vacancy_months = serializers.IntegerField(source='base_forecast.expected_vacancy_months', read_only=True)
    management_fee_percentage = serializers.FloatField(source='base_forecast.management_fee_percentage', read_only=True)
    forecast_periods = LeaseForecastPeriodSerializer(many=True, read_only=True)

    class Meta:
        model = LeaseForecast
        fields = [
            'id', 'name', 'property', 'property_id', 'property_address',
            'original_lease', 'base_forecast', 'base_forecast_name',
            'tenant_name', 'start_date', 'end_date',
            'base_monthly_rent', 'base_security_deposit',
            'annual_rent_increase', 'expected_tenant_improvements',
            'expected_leasing_commission', 'expected_vacancy_months',
            'management_fee_percentage', 'is_active', 'forecast_periods',
            'created_at'
        ]

    def get_property_address(self, obj):
        return f"{obj.property.address1}, {obj.property.city}"

class InsuranceForecastPeriodSerializer(serializers.ModelSerializer):
    class Meta:
        model = InsuranceForecastPeriod
        fields = ['id', 'forecast', 'start_date', 'end_date', 'premium_amount']

class InsuranceForecastSerializer(serializers.ModelSerializer):
    property = PropertySerializer(read_only=True)
    property_id = serializers.PrimaryKeyRelatedField(
        queryset=Property.objects.all(),
        source='property',
        write_only=True
    )
    periods = InsuranceForecastPeriodSerializer(many=True, read_only=True)

    class Meta:
        model = InsuranceForecast
        fields = [
            'id', 'base_forecast', 'property', 'property_id', 'original_insurance',
            'name', 'start_date', 'end_date', 'base_annual_premium',
            'payment_frequency', 'periods'
        ]

class PropertyTaxForecastPeriodSerializer(serializers.ModelSerializer):
    class Meta:
        model = PropertyTaxForecastPeriod
        fields = ['id', 'forecast', 'start_date', 'end_date', 'tax_amount']

class PropertyTaxForecastSerializer(serializers.ModelSerializer):
    property = PropertySerializer(read_only=True)
    property_id = serializers.PrimaryKeyRelatedField(
        queryset=Property.objects.all(),
        source='property',
        write_only=True
    )
    periods = PropertyTaxForecastPeriodSerializer(many=True, read_only=True)

    class Meta:
        model = PropertyTaxForecast
        fields = [
            'id', 'base_forecast', 'property', 'property_id', 'original_property_tax',
            'name', 'start_date', 'end_date', 'base_annual_tax', 'periods'
        ]

class AssociationFeeForecastPeriodSerializer(serializers.ModelSerializer):
    class Meta:
        model = AssociationFeeForecastPeriod
        fields = ['id', 'forecast', 'start_date', 'end_date', 'fee_amount']

class AssociationFeeForecastSerializer(serializers.ModelSerializer):
    property = PropertySerializer(read_only=True)
    property_id = serializers.PrimaryKeyRelatedField(
        queryset=Property.objects.all(),
        source='property',
        write_only=True
    )
    periods = AssociationFeeForecastPeriodSerializer(many=True, read_only=True)

    class Meta:
        model = AssociationFeeForecast
        fields = [
            'id', 'base_forecast', 'property', 'property_id', 'original_association_fee',
            'name', 'start_date', 'end_date', 'base_annual_fee',
            'payment_frequency', 'periods'
        ]

class ServiceForecastPeriodSerializer(serializers.ModelSerializer):
    class Meta:
        model = ServiceForecastPeriod
        fields = ['id', 'forecast', 'start_date', 'end_date', 'amount']

class ServiceForecastSerializer(serializers.ModelSerializer):
    property = PropertySerializer(read_only=True)
    property_id = serializers.PrimaryKeyRelatedField(
        queryset=Property.objects.all(),
        source='property',
        write_only=True
    )
    periods = ServiceForecastPeriodSerializer(many=True, read_only=True)

    class Meta:
        model = ServiceForecast
        fields = [
            'id', 'base_forecast', 'property', 'property_id', 'original_service',
            'name', 'start_date', 'end_date', 'base_annual_amount',
            'payment_frequency', 'periods'
        ]

class ForecastTypeSerializer(serializers.Serializer):
    forecast_type = serializers.CharField()
    annual_rent_increase = serializers.FloatField(required=False)
    renewal_probability = serializers.FloatField(required=False)
    expected_vacancy_months = serializers.IntegerField(required=False)
    expected_tenant_improvements = serializers.FloatField(required=False)
    expected_leasing_commission = serializers.FloatField(required=False)
    management_fee_percentage = serializers.FloatField(required=False)
    repairs_budget_percentage = serializers.FloatField(required=False)
    annual_premium_increase = serializers.FloatField(required=False)
    annual_tax_increase = serializers.FloatField(required=False)
    annual_fee_increase = serializers.FloatField(required=False)
    annual_service_increase = serializers.FloatField(required=False)
    selected_leases = serializers.ListField(child=serializers.IntegerField(), required=False)
    selected_insurance = serializers.ListField(child=serializers.IntegerField(), required=False)
    selected_property_taxes = serializers.ListField(child=serializers.IntegerField(), required=False)
    selected_association_fees = serializers.ListField(child=serializers.IntegerField(), required=False)
    selected_services = serializers.ListField(child=serializers.IntegerField(), required=False)

class ListForecastSerializer(serializers.ModelSerializer):
    forecasts = serializers.SerializerMethodField()
    
    class Meta:
        model = Forecast
        fields = ['id', 'name', 'description', 'is_active', 'created_at', 'forecasts', 'is_default']
        
    def get_forecasts(self, obj):
        forecasts = []
        
        # Add lease forecast if exists
        if obj.selected_leases.exists():
            forecasts.append({
                'forecast_type': 'lease',
                'annual_rent_increase': obj.annual_rent_increase,
                'renewal_probability': obj.renewal_probability,
                'expected_vacancy_months': obj.expected_vacancy_months,
                'expected_tenant_improvements': obj.expected_tenant_improvements,
                'expected_leasing_commission': obj.expected_leasing_commission,
                'management_fee_percentage': obj.management_fee_percentage,
                'repairs_budget_percentage': obj.repairs_budget_percentage,
                'selected_leases': list(obj.selected_leases.values_list('id', flat=True))
            })
            
        # Add insurance forecast if exists
        if obj.selected_insurance.exists():
            forecasts.append({
                'forecast_type': 'insurance',
                'annual_premium_increase': obj.annual_premium_increase,
                'selected_insurance': list(obj.selected_insurance.values_list('id', flat=True))
            })
            
        # Add property tax forecast if exists
        if obj.selected_property_taxes.exists():
            forecasts.append({
                'forecast_type': 'property_tax',
                'annual_tax_increase': obj.annual_tax_increase,
                'selected_property_taxes': list(obj.selected_property_taxes.values_list('id', flat=True))
            })
            
        # Add association fee forecast if exists
        if obj.selected_association_fees.exists():
            forecasts.append({
                'forecast_type': 'association_fee',
                'annual_fee_increase': obj.annual_fee_increase,
                'selected_association_fees': list(obj.selected_association_fees.values_list('id', flat=True))
            })
            
        # Add service forecast if exists
        if obj.selected_services.exists():
            forecasts.append({
                'forecast_type': 'service',
                'annual_service_increase': obj.annual_service_increase,
                'selected_services': list(obj.selected_services.values_list('id', flat=True))
            })
            
        return forecasts

class ForecastSerializer(ListForecastSerializer):
    class Meta(ListForecastSerializer.Meta):
        pass

class FinancialForecastSerializer(serializers.ModelSerializer):
    account = AccountSerializer(read_only=True)
    account_id = serializers.PrimaryKeyRelatedField(
        queryset=Account.objects.all(),
        source='account',
        write_only=True
    )
    property = PropertySerializer(read_only=True)
    property_id = serializers.PrimaryKeyRelatedField(
        queryset=Property.objects.all(),
        source='property',
        write_only=True
    )

    class Meta:
        model = FinancialForecast
        fields = '__all__'

    def validate(self, data):
        if data.get('debit_amount') < 0 or data.get('credit_amount') < 0:
            raise serializers.ValidationError("Amounts cannot be negative")
        return data

class DefaultForecastSerializer(serializers.ModelSerializer):
    class Meta:
        model = DefaultForecast
        fields = [
            'annual_rent_increase',
            'renewal_probability',
            'expected_vacancy_months',
            'expected_tenant_improvements',
            'expected_leasing_commission',
            'management_fee_percentage',
            'repairs_budget_percentage',
            'annual_premium_increase',
            'annual_tax_increase',
            'annual_fee_increase',
            'annual_service_increase',
        ]

class DetailedForecastTemplateSerializer(serializers.ModelSerializer):
    lease_forecasts = serializers.SerializerMethodField()
    insurance_forecasts = serializers.SerializerMethodField()
    property_tax_forecasts = serializers.SerializerMethodField()
    association_fee_forecasts = serializers.SerializerMethodField()
    service_forecasts = serializers.SerializerMethodField()

    class Meta:
        model = Forecast
        fields = [
            'id', 'name', 'description', 'is_active', 'created_at',
            'lease_forecasts', 'insurance_forecasts', 'property_tax_forecasts',
            'association_fee_forecasts', 'service_forecasts'
        ]

    def get_lease_forecasts(self, obj):
        from lease.models import LeaseForecast
        from lease.serializers import LeaseForecastSerializer
        from forecast.serializers import FinancialForecastSerializer
        forecasts = LeaseForecast.objects.filter(base_forecast=obj)
        result = []
        for forecast in forecasts:
            data = LeaseForecastSerializer(forecast).data
            # Attach financials
            from forecast.models import FinancialForecast
            financials = FinancialForecast.objects.filter(source_type='lease_forecast', source_id=forecast.id)
            data['financials'] = FinancialForecastSerializer(financials, many=True).data
            result.append(data)
        return result

    def get_insurance_forecasts(self, obj):
        from insurance.models import InsuranceForecast
        from insurance.serializers import InsuranceForecastSerializer
        from forecast.models import FinancialForecast
        from forecast.serializers import FinancialForecastSerializer
        forecasts = InsuranceForecast.objects.filter(base_forecast=obj)
        result = []
        for forecast in forecasts:
            data = InsuranceForecastSerializer(forecast).data
            financials = FinancialForecast.objects.filter(source_type='insurance_forecast', source_id=forecast.id)
            data['financials'] = FinancialForecastSerializer(financials, many=True).data
            result.append(data)
        return result

    def get_property_tax_forecasts(self, obj):
        from property_taxes.models import PropertyTaxForecast
        from property_taxes.serializers import PropertyTaxForecastSerializer
        from forecast.models import FinancialForecast
        from forecast.serializers import FinancialForecastSerializer
        forecasts = PropertyTaxForecast.objects.filter(base_forecast=obj)
        result = []
        for forecast in forecasts:
            data = PropertyTaxForecastSerializer(forecast).data
            financials = FinancialForecast.objects.filter(source_type='property_tax_forecast', source_id=forecast.id)
            data['financials'] = FinancialForecastSerializer(financials, many=True).data
            result.append(data)
        return result

    def get_association_fee_forecasts(self, obj):
        from association.models import AssociationFeeForecast
        from association.serializers import AssociationFeeForecastSerializer
        from forecast.models import FinancialForecast
        from forecast.serializers import FinancialForecastSerializer
        forecasts = AssociationFeeForecast.objects.filter(base_forecast=obj)
        result = []
        for forecast in forecasts:
            data = AssociationFeeForecastSerializer(forecast).data
            financials = FinancialForecast.objects.filter(source_type='association_fee_forecast', source_id=forecast.id)
            data['financials'] = FinancialForecastSerializer(financials, many=True).data
            result.append(data)
        return result

    def get_service_forecasts(self, obj):
        from services.models import ServiceForecast
        from services.serializers import ServiceForecastSerializer
        from forecast.models import FinancialForecast
        from forecast.serializers import FinancialForecastSerializer
        forecasts = ServiceForecast.objects.filter(base_forecast=obj)
        result = []
        for forecast in forecasts:
            data = ServiceForecastSerializer(forecast).data
            financials = FinancialForecast.objects.filter(source_type='service_forecast', source_id=forecast.id)
            data['financials'] = FinancialForecastSerializer(financials, many=True).data
            result.append(data)
        return result