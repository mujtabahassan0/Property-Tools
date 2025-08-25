from django.shortcuts import render
from rest_framework import viewsets, status
from rest_framework.decorators import action
from rest_framework.response import Response
from rest_framework.permissions import IsAuthenticated
from django.shortcuts import get_object_or_404
from django.db import transaction
from datetime import datetime, timedelta
from dateutil.relativedelta import relativedelta
from .models import (
    Forecast, 
    FinancialForecast,
    DefaultForecast
)
from .serializers import (
    ForecastSerializer, 
    FinancialForecastSerializer,
    ListForecastSerializer,
    DefaultForecastSerializer,
    DetailedForecastTemplateSerializer
)
from lease.models import Lease, LeaseForecast, LeaseForecastPeriod
from association.models import AssociationFee, AssociationFeeForecast, AssociationFeeForecastPeriod
from property_taxes.models import PropertyTax, PropertyTaxForecast, PropertyTaxForecastPeriod
from services.models import Service, ServiceForecast, ServiceForecastPeriod
from insurance.models import Insurance, InsuranceForecast, InsuranceForecastPeriod
from property.models import Property
import logging
from django.utils import timezone
from rest_framework.views import APIView
from rest_framework import mixins
from django.db.models import Q, Value
from django.db.models.functions import Concat

logger = logging.getLogger(__name__)

class BaseForecastViewSet(viewsets.ModelViewSet):
    permission_classes = [IsAuthenticated]
    
    def get_queryset(self):
        return self.queryset.filter(property__user=self.request.user)
    
    @action(detail=False, methods=['get'])
    def check_forecast(self, request, pk=None):
        source_id = request.query_params.get('source_id')
        if not source_id:
            return Response({'error': 'source_id is required'}, status=status.HTTP_400_BAD_REQUEST)
            
        source = self.source_model.objects.get(id=source_id)
        if source.property.user != request.user:
            return Response({'error': 'Permission denied'}, status=status.HTTP_403_FORBIDDEN)
            
        existing_forecast = self.queryset.filter(
            property=source.property,
            is_active=True
        ).first()
        
        if existing_forecast:
            return Response({
                'has_forecast': True,
                'forecast_id': existing_forecast.id
            })
        return Response({'has_forecast': False})
    
    # @action(detail=True, methods=['post'])
    # def delete_forecast(self, request, pk=None):
    #     forecast = self.get_object()
    #     try:
    #         forecast.delete()
    #         return Response({'message': 'Forecast deleted successfully'})
    #     except Exception as e:
    #         logger.error(f"Error deleting forecast: {str(e)}")
    #         return Response({'error': 'Error deleting forecast'}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)

class LeaseForecastViewSet(BaseForecastViewSet):
    queryset = LeaseForecast.objects.all()
    source_model = Lease
    
    def create(self, request, *args, **kwargs):
        lease_id = request.data.get('lease_id')
        lease = get_object_or_404(Lease, id=lease_id)
        
        if lease.property.user != request.user:
            return Response({'error': 'Permission denied'}, status=status.HTTP_403_FORBIDDEN)
            
        base_forecasts = Forecast.objects.filter(
            user=request.user,
            forecast_type='lease',
            is_active=True
        )
        
        if not base_forecasts.exists():
            return Response(
                {'error': 'You need to create a base forecast template first.'},
                status=status.HTTP_400_BAD_REQUEST
            )
            
        try:
            with transaction.atomic():
                forecast = LeaseForecast(
                    base_forecast=base_forecasts.first(),
                    property=lease.property,
                    original_lease=lease,
                    name=request.data.get('name', f"Forecast {datetime.now().year}-{datetime.now().year + 3}"),
                    start_date=request.data.get('start_date', lease.end_date + timedelta(days=1)),
                    end_date=request.data.get('end_date', datetime.now() + relativedelta(years=3) - timedelta(days=1)),
                    base_monthly_rent=request.data.get('base_monthly_rent', lease.monthly_rent),
                    base_security_deposit=request.data.get('base_security_deposit', 0.0)
                )
                forecast.save()
                forecast.generate_forecast_periods()
                forecast.generate_financial_forecast()
                
                return Response({'message': 'Lease forecast created successfully'}, status=status.HTTP_201_CREATED)
                
        except Exception as e:
            logger.error(f"Error creating forecast: {str(e)}")
            return Response({'error': str(e)}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)

class AssociationFeeForecastViewSet(BaseForecastViewSet):
    queryset = AssociationFeeForecast.objects.all()
    source_model = AssociationFee
    
    def create(self, request, *args, **kwargs):
        association_fee_id = request.data.get('association_fee_id')
        association_fee = get_object_or_404(AssociationFee, id=association_fee_id)
        
        if association_fee.property.user != request.user:
            return Response({'error': 'Permission denied'}, status=status.HTTP_403_FORBIDDEN)
            
        base_forecasts = Forecast.objects.filter(
            user=request.user,
            forecast_type='association',
            is_active=True
        )
        
        if not base_forecasts.exists():
            return Response(
                {'error': 'You need to create a base forecast template first.'},
                status=status.HTTP_400_BAD_REQUEST
            )
            
        try:
            with transaction.atomic():
                # Calculate base annual fee based on payment frequency
                freq_map = {
                    'monthly': 12,
                    'quarterly': 4,
                    'semi_annually': 2,
                    'annually': 1
                }
                periods_per_year = freq_map.get(association_fee.payment_frequency, 12)
                base_annual_fee = float(association_fee.fee_amount) * periods_per_year

                # Use association fee end date as forecast start date
                forecast_start_date = association_fee.end_date
                if not forecast_start_date:
                    return Response(
                        {'error': 'Association fee must have an end date to create forecast'},
                        status=status.HTTP_400_BAD_REQUEST
                    )

                # Use forecast template end date
                forecast_end_date = request.data.get('end_date')
                if not forecast_end_date:
                    return Response(
                        {'error': 'Forecast end date is required'},
                        status=status.HTTP_400_BAD_REQUEST
                    )

                forecast = AssociationFeeForecast.objects.create(
                    base_forecast=base_forecasts.first(),
                    property=association_fee.property,
                    original_fee=association_fee,
                    name=request.data.get('name', f"Forecast {datetime.now().year}-{datetime.now().year + 3}"),
                    start_date=forecast_start_date,
                    end_date=forecast_end_date,
                    base_annual_fee=base_annual_fee,
                    payment_frequency=association_fee.payment_frequency,
                    is_active=True
                )

                # Get annual increase percentage from base forecast
                annual_increase = base_forecasts.first().annual_fee_increase or 0
                
                # Generate forecast periods with annual increase
                forecast.generate_forecast_periods(annual_increase)
                
                # Generate financial forecast entries
                forecast.generate_financial_forecast()
                
                return Response({'message': 'Association fee forecast created successfully'}, status=status.HTTP_201_CREATED)
                
        except Exception as e:
            logger.error(f"Error creating forecast: {str(e)}")
            return Response({'error': str(e)}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)

class PropertyTaxForecastViewSet(BaseForecastViewSet):
    queryset = PropertyTaxForecast.objects.all()
    source_model = PropertyTax
    
    def create(self, request, *args, **kwargs):
        property_tax_id = request.data.get('property_tax_id')
        property_tax = get_object_or_404(PropertyTax, id=property_tax_id)
        
        if property_tax.property.user != request.user:
            return Response({'error': 'Permission denied'}, status=status.HTTP_403_FORBIDDEN)
            
        base_forecasts = Forecast.objects.filter(
            user=request.user,
            forecast_type='property_tax',
            is_active=True
        )
        
        if not base_forecasts.exists():
            return Response(
                {'error': 'You need to create a base forecast template first.'},
                status=status.HTTP_400_BAD_REQUEST
            )
            
        try:
            with transaction.atomic():
                forecast = PropertyTaxForecast(
                    base_forecast=base_forecasts.first(),
                    property=property_tax.property,
                    original_property_tax=property_tax,
                    name=request.data.get('name', f"Forecast {datetime.now().year}-{datetime.now().year + 3}"),
                    start_date=request.data.get('start_date', datetime.now()),
                    end_date=request.data.get('end_date', datetime.now() + relativedelta(years=3)),
                    base_annual_tax=property_tax.amount
                )
                forecast.save()
                forecast.generate_forecast_periods()
                forecast.generate_financial_forecast()
                
                return Response({'message': 'Property tax forecast created successfully'}, status=status.HTTP_201_CREATED)
                
        except Exception as e:
            logger.error(f"Error creating forecast: {str(e)}")
            return Response({'error': str(e)}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)

class ServiceForecastViewSet(BaseForecastViewSet):
    queryset = ServiceForecast.objects.all()
    source_model = Service
    
    def create(self, request, *args, **kwargs):
        service_id = request.data.get('service_id')
        service = get_object_or_404(Service, id=service_id)
        
        if service.property.user != request.user:
            return Response({'error': 'Permission denied'}, status=status.HTTP_403_FORBIDDEN)
            
        base_forecasts = Forecast.objects.filter(
            user=request.user,
            forecast_type='service',
            is_active=True
        )
        
        if not base_forecasts.exists():
            return Response(
                {'error': 'You need to create a base forecast template first.'},
                status=status.HTTP_400_BAD_REQUEST
            )

        # Get forecast end date from request
        forecast_end_date = request.data.get('end_date')
        if not forecast_end_date:
            return Response(
                {'error': 'Forecast end date is required'},
                status=status.HTTP_400_BAD_REQUEST
            )

        # Validate service has end date
        if not service.end_date:
            return Response(
                {'error': 'Service must have an end date to create forecast'},
                status=status.HTTP_400_BAD_REQUEST
            )
            
        try:
            with transaction.atomic():
                # Calculate base annual amount based on payment frequency
                freq_map = {
                    'monthly': 12,
                    'quarterly': 4,
                    'semi_annually': 2,
                    'annually': 1,
                    'one_time': 1
                }
                periods_per_year = freq_map.get(service.payment_frequency, 12)
                base_annual_amount = float(service.amount) * periods_per_year

                # Convert forecast_end_date to datetime if it's a string
                if isinstance(forecast_end_date, str):
                    forecast_end_date = datetime.strptime(forecast_end_date, '%Y-%m-%d').date()

                # Create the forecast with the correct dates
                forecast = ServiceForecast.objects.create(
                    base_forecast=base_forecasts.first(),
                    property=service.property,
                    original_service=service,
                    name=request.data.get('name', f"Forecast {service_id} {datetime.now().year}-{datetime.now().year + 3}"),
                    start_date=service.end_date,  # Start from service end date
                    end_date=forecast_end_date,  # Use forecast end date from request
                    base_annual_amount=base_annual_amount,
                    payment_frequency=service.payment_frequency,
                    category=service.category,
                    is_active=True
                )

                # Get annual increase percentage from base forecast
                annual_increase = base_forecasts.first().annual_service_increase or 0
                
                # Generate forecast periods with annual increase
                forecast.generate_forecast_periods(annual_increase)
                
                # Generate financial forecast entries
                forecast.generate_financial_forecast()
                
                return Response({'message': 'Service forecast created successfully'}, status=status.HTTP_201_CREATED)
                
        except Exception as e:
            logger.error(f"Error creating forecast: {str(e)}")
            return Response({'error': str(e)}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)

class InsuranceForecastViewSet(BaseForecastViewSet):
    queryset = InsuranceForecast.objects.all()
    source_model = Insurance
    
    def create(self, request, *args, **kwargs):
        insurance_id = request.data.get('insurance_id')
        insurance = get_object_or_404(Insurance, id=insurance_id)
        
        if insurance.property.user != request.user:
            return Response({'error': 'Permission denied'}, status=status.HTTP_403_FORBIDDEN)
            
        base_forecasts = Forecast.objects.filter(
            user=request.user,
            forecast_type='insurance',
            is_active=True
        )
        
        if not base_forecasts.exists():
            return Response(
                {'error': 'You need to create a base forecast template first.'},
                status=status.HTTP_400_BAD_REQUEST
            )
            
        try:
            with transaction.atomic():
                forecast = InsuranceForecast(
                    base_forecast=base_forecasts.first(),
                    property=insurance.property,
                    original_insurance=insurance,
                    name=request.data.get('name', f"Forecast {datetime.now().year}-{datetime.now().year + 3}"),
                    start_date=request.data.get('start_date', datetime.now()),
                    end_date=request.data.get('end_date', datetime.now() + relativedelta(years=3)),
                    base_annual_premium=insurance.premium,
                    payment_frequency=insurance.payment_frequency
                )
                forecast.save()
                forecast.generate_forecast_periods()
                forecast.generate_financial_forecast()
                
                return Response({'message': 'Insurance forecast created successfully'}, status=status.HTTP_201_CREATED)
                
        except Exception as e:
            logger.error(f"Error creating forecast: {str(e)}")
            return Response({'error': str(e)}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)

class ForecastTemplateViewSet(viewsets.ModelViewSet):
    permission_classes = [IsAuthenticated]
    
    def get_queryset(self):
        return Forecast.objects.filter(user=self.request.user).order_by('-created_at')

    def get_serializer_class(self):
        if self.action == 'list' or self.action == 'retrieve':
            return ListForecastSerializer
        return ForecastSerializer

    @action(detail=False, methods=['post'])
    def create_template(self, request):
        try:
            # Only create and save the Forecast object inside the atomic block
            with transaction.atomic():
                # If this forecast is being set as default, unset any existing default forecasts
                if request.data.get('is_default', False):
                    Forecast.objects.filter(user=request.user, is_default=True).update(is_default=False)

                # Validate leases if provided
                if 'selected_leases' in request.data:
                    lease_ids = request.data['selected_leases']
                    existing_leases = Lease.objects.filter(id__in=lease_ids)
                    if len(existing_leases) != len(lease_ids):
                        missing_leases = set(lease_ids) - set(existing_leases.values_list('id', flat=True))
                        return Response({
                            'error': f'The following lease(s) do not exist: {", ".join(map(str, missing_leases))}'
                        }, status=status.HTTP_400_BAD_REQUEST)

                # Validate insurance if provided
                if 'selected_insurance' in request.data:
                    insurance_ids = request.data['selected_insurance']
                    existing_insurance = Insurance.objects.filter(id__in=insurance_ids)
                    if len(existing_insurance) != len(insurance_ids):
                        missing_insurance = set(insurance_ids) - set(existing_insurance.values_list('id', flat=True))
                        return Response({
                            'error': f'The following insurance(s) do not exist: {", ".join(map(str, missing_insurance))}'
                        }, status=status.HTTP_400_BAD_REQUEST)

                # Validate property taxes if provided
                if 'selected_property_taxes' in request.data:
                    tax_ids = request.data['selected_property_taxes']
                    existing_taxes = PropertyTax.objects.filter(id__in=tax_ids)
                    if len(existing_taxes) != len(tax_ids):
                        missing_taxes = set(tax_ids) - set(existing_taxes.values_list('id', flat=True))
                        return Response({
                            'error': f'The following property tax(es) do not exist: {", ".join(map(str, missing_taxes))}'
                        }, status=status.HTTP_400_BAD_REQUEST)

                # Validate association fees if provided
                if 'selected_association_fees' in request.data:
                    fee_ids = request.data['selected_association_fees']
                    existing_fees = AssociationFee.objects.filter(id__in=fee_ids)
                    if len(existing_fees) != len(fee_ids):
                        missing_fees = set(fee_ids) - set(existing_fees.values_list('id', flat=True))
                        return Response({
                            'error': f'The following association fee(s) do not exist: {", ".join(map(str, missing_fees))}'
                        }, status=status.HTTP_400_BAD_REQUEST)

                # Validate services if provided
                if 'selected_services' in request.data:
                    service_ids = request.data['selected_services']
                    existing_services = Service.objects.filter(id__in=service_ids)
                    if len(existing_services) != len(service_ids):
                        missing_services = set(service_ids) - set(existing_services.values_list('id', flat=True))
                        return Response({
                            'error': f'The following service(s) do not exist: {", ".join(map(str, missing_services))}'
                        }, status=status.HTTP_400_BAD_REQUEST)

                forecast = Forecast.objects.create(
                    user=request.user,
                    name=request.data['name'],
                    description=request.data.get('description', ''),
                    is_active=True,
                    is_default=request.data.get('is_default', False),  # Set is_default from request data
                    forecast_type='comprehensive'
                )

                if 'selected_leases' in request.data:
                    forecast.selected_leases.set(request.data['selected_leases'])
                    forecast.annual_rent_increase = float(request.data.get('annual_rent_increase', 0))
                    forecast.renewal_probability = float(request.data.get('renewal_probability', 0))
                    forecast.expected_vacancy_months = int(request.data.get('expected_vacancy_months', 0))
                    forecast.expected_tenant_improvements = float(request.data.get('expected_tenant_improvements', 0))
                    forecast.expected_leasing_commission = float(request.data.get('expected_leasing_commission', 0))
                    forecast.management_fee_percentage = float(request.data.get('management_fee_percentage', 0))
                    forecast.repairs_budget_percentage = float(request.data.get('repairs_budget_percentage', 0))

                if 'selected_insurance' in request.data:
                    forecast.selected_insurance.set(request.data['selected_insurance'])
                    forecast.annual_premium_increase = float(request.data.get('annual_premium_increase', 0))

                if 'selected_property_taxes' in request.data:
                    forecast.selected_property_taxes.set(request.data['selected_property_taxes'])
                    forecast.annual_tax_increase = float(request.data.get('annual_tax_increase', 0))

                if 'selected_association_fees' in request.data:
                    forecast.selected_association_fees.set(request.data['selected_association_fees'])
                    forecast.annual_fee_increase = float(request.data.get('annual_fee_increase', 0))

                if 'selected_services' in request.data:
                    forecast.annual_service_increase = float(request.data.get('annual_service_increase', 0))
                    forecast.selected_services.set(request.data['selected_services'])
                    for service_id in request.data['selected_services']:
                        try:
                            service = Service.objects.get(id=service_id)
                            if not service.start_date:
                                errors.append(f"Service {service_id}: Service is missing start_date.")
                                continue
                            if not service.end_date:
                                errors.append(f"Service {service_id}: Service is missing end_date.")
                                continue
                            # Ensure we have proper date objects
                            forecast_end_date = datetime.strptime(request.data.get('forecast_end_date'), '%Y-%m-%d').date()
                            # Start forecast on the 1st of the next month after service ends
                            forecast_start_date = (service.end_date + relativedelta(months=1)).replace(day=1)
                            # Uniqueness check: only create if not already exists for this service/template
                            existing = ServiceForecast.objects.filter(
                                original_service=service,
                                name=f"Forecast {service_id} {forecast.name}",
                                start_date=forecast_start_date,  # Use the calculated start date
                                end_date=forecast_end_date       # Use the forecast end date
                            ).first()
                            if not existing:
                                service_forecast = ServiceForecast.objects.create(
                                    property=service.property,
                                    original_service=service,
                                    category=service.category,
                                    name=f"Forecast {service_id} {forecast.name}",
                                    start_date=forecast_start_date,  # Start after service ends
                                    end_date=forecast_end_date,      # End at forecast end date
                                    base_annual_amount=service.amount,
                                    payment_frequency=service.payment_frequency,
                                    base_forecast=forecast
                                )
                                # Get annual increase percentage from base forecast
                                annual_increase = forecast.annual_service_increase or 0
                                service_forecast.generate_forecast_periods(annual_increase)
                                service_forecast.generate_financial_forecast()
                        except Exception as e:
                            errors.append(f"Service {service_id}: {str(e)}")

                forecast.save()

            # --- AUTO-GENERATE FORECASTS AND FINANCIALFORECAST RECORDS ---
            errors = []
            # For Leases
            if 'selected_leases' in request.data:
                for lease_id in request.data['selected_leases']:
                    try:
                        lease = Lease.objects.get(id=lease_id)
                        # Ensure we have proper date objects
                        forecast_end_date = datetime.strptime(request.data.get('forecast_end_date'), '%Y-%m-%d').date()
                        if not lease.end_date:
                            errors.append(f"Lease {lease_id}: Lease must have an end date")
                            continue

                        # Start forecast one day after lease ends
                        forecast_start_date = lease.end_date + timedelta(days=1)

                        lease_forecast = LeaseForecast.objects.create(
                            base_forecast=forecast,
                            property=lease.property,
                            original_lease=lease,
                            name=f"Forecast {lease_id} {forecast.name}",
                            tenant_name=lease.tenant_name,
                            start_date=forecast_start_date,
                            end_date=forecast_end_date,
                            base_monthly_rent=lease.monthly_rent,
                            base_security_deposit=getattr(lease, 'security_deposit', 0.0),
                            payment_frequency=lease.payment_frequency
                        )
                        lease_forecast.generate_forecast_periods()
                        lease_forecast.generate_financial_forecast()
                    except Exception as e:
                        errors.append(f"Lease {lease_id}: {str(e)}")

            # For Insurance
            if 'selected_insurance' in request.data:
                for insurance_id in request.data['selected_insurance']:
                    try:
                        insurance = Insurance.objects.get(id=insurance_id)
                        # Calculate base annual premium based on payment frequency
                        freq_map = {
                            'monthly': 12,
                            'quarterly': 4,
                            'semi_annually': 2,
                            'annually': 1
                        }
                        periods_per_year = freq_map.get(insurance.payment_frequency, 12)
                        base_annual_premium = float(insurance.premium) * periods_per_year

                        # Ensure we have proper date objects
                        forecast_end_date = datetime.strptime(request.data.get('forecast_end_date'), '%Y-%m-%d').date()
                        if not insurance.policy_end_date:
                            errors.append(f"Insurance {insurance_id}: Insurance must have an end date")
                            continue

                        # Start forecast one day after insurance policy ends
                        forecast_start_date = insurance.policy_end_date + timedelta(days=1)

                        insurance_forecast = InsuranceForecast.objects.create(
                            property=insurance.property,
                            original_insurance=insurance,
                            name=f"Forecast {insurance_id} {forecast.name}",
                            start_date=forecast_start_date,
                            end_date=forecast_end_date,
                            base_annual_premium=base_annual_premium,
                            payment_frequency=insurance.payment_frequency,
                            base_forecast=forecast
                        )
                        # Get annual increase percentage from base forecast
                        annual_increase = forecast.annual_premium_increase or 0
                        insurance_forecast.generate_forecast_periods(annual_increase)
                        insurance_forecast.generate_financial_forecast()
                    except Exception as e:
                        errors.append(f"Insurance {insurance_id}: {str(e)}")

            # For Property Taxes
            if 'selected_property_taxes' in request.data:
                for tax_id in request.data['selected_property_taxes']:
                    try:
                        tax = PropertyTax.objects.get(id=tax_id)
                        # Ensure we have proper date objects
                        forecast_end_date = datetime.strptime(request.data.get('forecast_end_date'), '%Y-%m-%d').date()
                        if not tax.due_date:
                            errors.append(f"PropertyTax {tax_id}: Property tax must have a due date")
                            continue

                        # Start forecast one day after property tax due date
                        forecast_start_date = tax.due_date + timedelta(days=1)

                        tax_forecast = PropertyTaxForecast.objects.create(
                            base_forecast=forecast,
                            property_id=tax.property_id,
                            original_property_tax=tax,
                            name=f"Forecast {tax_id} {forecast.name}",
                            start_date=forecast_start_date,
                            end_date=forecast_end_date,
                            base_annual_tax=tax.amount
                        )
                        tax_forecast.generate_forecast_periods()
                        tax_forecast.generate_financial_forecast()
                    except Exception as e:
                        errors.append(f"PropertyTax {tax_id}: {str(e)}")

            # For Association Fees
            if 'selected_association_fees' in request.data:
                for fee_id in request.data['selected_association_fees']:
                    try:
                        fee = AssociationFee.objects.get(id=fee_id)
                        # Calculate base annual fee based on payment frequency
                        freq_map = {
                            'monthly': 12,
                            'quarterly': 4,
                            'semi_annually': 2,
                            'annually': 1
                        }
                        periods_per_year = freq_map.get(fee.payment_frequency, 12)
                        base_annual_fee = float(fee.fee_amount) * periods_per_year

                        # Ensure we have proper date objects
                        forecast_end_date = datetime.strptime(request.data.get('forecast_end_date'), '%Y-%m-%d').date()
                        if not fee.end_date:
                            errors.append(f"AssociationFee {fee_id}: Association fee must have an end date")
                            continue

                        # Start forecast one day after association fee ends
                        forecast_start_date = fee.end_date + timedelta(days=1)

                        fee_forecast = AssociationFeeForecast.objects.create(
                            property=fee.property,
                            original_fee=fee,
                            name=f"Forecast {fee_id} {forecast.name}",
                            start_date=forecast_start_date,
                            end_date=forecast_end_date,
                            base_annual_fee=base_annual_fee,
                            payment_frequency=fee.payment_frequency,
                            base_forecast=forecast
                        )
                        # Get annual increase percentage from base forecast
                        annual_increase = forecast.annual_fee_increase or 0
                        fee_forecast.generate_forecast_periods(annual_increase)
                        fee_forecast.generate_financial_forecast()
                    except Exception as e:
                        errors.append(f"AssociationFee {fee_id}: {str(e)}")

            # For Services
            if 'selected_services' in request.data:
                for service_id in request.data['selected_services']:
                    try:
                        service = Service.objects.get(id=service_id)
                        if not service.start_date:
                            errors.append(f"Service {service_id}: Service is missing start_date.")
                            continue
                        if not service.end_date:
                            errors.append(f"Service {service_id}: Service is missing end_date.")
                            continue
                        
                        # Ensure we have proper date objects
                        forecast_end_date = datetime.strptime(request.data.get('forecast_end_date'), '%Y-%m-%d').date()
                        
                        # Start forecast on the 1st of the next month after service ends
                        forecast_start_date = (service.end_date + relativedelta(months=1)).replace(day=1)
                        
                        # Uniqueness check: only create if not already exists for this service/template
                        existing = ServiceForecast.objects.filter(
                            original_service=service,
                            name=f"Forecast {service_id} {forecast.name}",
                            start_date=forecast_start_date,  # Use the calculated start date
                            end_date=forecast_end_date       # Use the forecast end date
                        ).first()
                        
                        if not existing:
                            service_forecast = ServiceForecast.objects.create(
                                property=service.property,
                                original_service=service,
                                category=service.category,
                                name=f"Forecast {service_id} {forecast.name}",
                                start_date=forecast_start_date,  # Start after service ends
                                end_date=forecast_end_date,      # End at forecast end date
                                base_annual_amount=service.amount,
                                payment_frequency=service.payment_frequency,
                                base_forecast=forecast
                            )
                            # Get annual increase percentage from base forecast
                            annual_increase = forecast.annual_service_increase or 0
                            service_forecast.generate_forecast_periods(annual_increase)
                            service_forecast.generate_financial_forecast()
                    except Exception as e:
                        errors.append(f"Service {service_id}: {str(e)}")

            forecast_data = {
                'id': forecast.id,
                'name': forecast.name,
                'description': forecast.description,
                'forecast_end_date': request.data.get('forecast_end_date'),
                'is_active': forecast.is_active,
                'created_at': forecast.created_at,
                'forecasts': [],
                'errors': errors
            }

            if forecast.selected_leases.exists():
                forecast_data['forecasts'].append({
                    'forecast_type': 'lease',
                    'annual_rent_increase': forecast.annual_rent_increase,
                    'renewal_probability': forecast.renewal_probability,
                    'expected_vacancy_months': forecast.expected_vacancy_months,
                    'expected_tenant_improvements': forecast.expected_tenant_improvements,
                    'expected_leasing_commission': forecast.expected_leasing_commission,
                    'management_fee_percentage': forecast.management_fee_percentage,
                    'repairs_budget_percentage': forecast.repairs_budget_percentage,
                    'selected_leases': [lease.id for lease in forecast.selected_leases.all()],
                    'selected_lease_properties': list(forecast.selected_leases.values('property_id__address1', 'property_id__city').annotate(
                        property_name=Concat('property_id__address1', Value(', '), 'property_id__city')
                    ).values_list('property_name', flat=True))
                })

            if forecast.selected_insurance.exists():
                forecast_data['forecasts'].append({
                    'forecast_type': 'insurance',
                    'annual_premium_increase': forecast.annual_premium_increase,
                    'selected_insurance': [insurance.id for insurance in forecast.selected_insurance.all()],
                    'selected_insurance_properties': list(forecast.selected_insurance.values('property_id__address1', 'property_id__city').annotate(
                        property_name=Concat('property_id__address1', Value(', '), 'property_id__city')
                    ).values_list('property_name', flat=True))
                })

            if forecast.selected_property_taxes.exists():
                forecast_data['forecasts'].append({
                    'forecast_type': 'property_tax',
                    'annual_tax_increase': forecast.annual_tax_increase,
                    'selected_property_taxes': [tax.id for tax in forecast.selected_property_taxes.all()],
                    'selected_property_tax_properties': list(forecast.selected_property_taxes.values('property_id__address1', 'property_id__city').annotate(
                        property_name=Concat('property_id__address1', Value(', '), 'property_id__city')
                    ).values_list('property_name', flat=True))
                })

            if forecast.selected_association_fees.exists():
                forecast_data['forecasts'].append({
                    'forecast_type': 'association_fee',
                    'annual_fee_increase': forecast.annual_fee_increase,
                    'selected_association_fees': [fee.id for fee in forecast.selected_association_fees.all()],
                    'selected_association_fee_properties': list(forecast.selected_association_fees.values('property_id__address1', 'property_id__city').annotate(
                        property_name=Concat('property_id__address1', Value(', '), 'property_id__city')
                    ).values_list('property_name', flat=True))
                })

            if forecast.selected_services.exists():
                forecast_data['forecasts'].append({
                    'forecast_type': 'service',
                    'annual_service_increase': forecast.annual_service_increase,
                    'selected_services': [service.id for service in forecast.selected_services.all()],
                    'selected_service_properties': list(forecast.selected_services.values('property_id__address1', 'property_id__city').annotate(
                        property_name=Concat('property_id__address1', Value(', '), 'property_id__city')
                    ).values_list('property_name', flat=True))
                })

            return Response({
                'success': True,
                'forecast': forecast_data
            })

        except Exception as e:
            logger.error(f"Error creating forecast: {str(e)}")
            return Response({'error': str(e)}, status=status.HTTP_400_BAD_REQUEST)

    @action(detail=False, methods=['get'])
    def list_templates(self, request):
        try:
            forecast_type = request.query_params.get('forecast_type')
            
            forecasts = self.get_queryset()
            
            if forecast_type:
                forecasts = forecasts.filter(forecast_type=forecast_type)
            
            data = []
            
            for forecast in forecasts:
                try:
                    forecast_data = {
                        'id': forecast.id,
                        'name': forecast.name,
                        'description': forecast.description,
                        'is_active': forecast.is_active,
                        'created_at': forecast.created_at,
                        'forecast_type': forecast.forecast_type,
                        'is_default': forecast.is_default,
                        'forecasts': []
                    }
                    
                    if hasattr(forecast, 'forecast_end_date'):
                        forecast_data['forecast_end_date'] = forecast.forecast_end_date

                    # Only include forecast types that were actually selected
                    if (not forecast_type or forecast_type == 'lease') and hasattr(forecast, 'selected_leases') and forecast.selected_leases.exists():
                        lease_data = {
                            'forecast_type': 'lease',
                            'annual_rent_increase': getattr(forecast, 'annual_rent_increase', 0),
                            'renewal_probability': getattr(forecast, 'renewal_probability', 0),
                            'expected_vacancy_months': getattr(forecast, 'expected_vacancy_months', 0),
                            'expected_tenant_improvements': getattr(forecast, 'expected_tenant_improvements', 0),
                            'expected_leasing_commission': getattr(forecast, 'expected_leasing_commission', 0),
                            'management_fee_percentage': getattr(forecast, 'management_fee_percentage', 0),
                            'repairs_budget_percentage': getattr(forecast, 'repairs_budget_percentage', 0),
                            'selected_leases': list(forecast.selected_leases.values_list('id', flat=True)),
                            'selected_lease_properties': list(forecast.selected_leases.values('property_id__address1', 'property_id__city').annotate(
                                property_name=Concat('property_id__address1', Value(', '), 'property_id__city')
                            ).values_list('property_name', flat=True))
                        }
                        forecast_data['forecasts'].append(lease_data)

                    if (not forecast_type or forecast_type == 'insurance') and hasattr(forecast, 'selected_insurance') and forecast.selected_insurance.exists():
                        insurance_data = {
                            'forecast_type': 'insurance',
                            'annual_premium_increase': getattr(forecast, 'annual_premium_increase', 0),
                            'selected_insurance': list(forecast.selected_insurance.values_list('id', flat=True)),
                            'selected_insurance_properties': list(forecast.selected_insurance.values('property_id__address1', 'property_id__city').annotate(
                                property_name=Concat('property_id__address1', Value(', '), 'property_id__city')
                            ).values_list('property_name', flat=True))
                        }
                        forecast_data['forecasts'].append(insurance_data)

                    if (not forecast_type or forecast_type == 'property_tax') and hasattr(forecast, 'selected_property_taxes') and forecast.selected_property_taxes.exists():
                        tax_data = {
                            'forecast_type': 'property_tax',
                            'annual_tax_increase': getattr(forecast, 'annual_tax_increase', 0),
                            'selected_property_taxes': list(forecast.selected_property_taxes.values_list('id', flat=True)),
                            'selected_property_tax_properties': list(forecast.selected_property_taxes.values('property_id__address1', 'property_id__city').annotate(
                                property_name=Concat('property_id__address1', Value(', '), 'property_id__city')
                            ).values_list('property_name', flat=True))
                        }
                        forecast_data['forecasts'].append(tax_data)

                    if (not forecast_type or forecast_type == 'association_fee') and hasattr(forecast, 'selected_association_fees') and forecast.selected_association_fees.exists():
                        fee_data = {
                            'forecast_type': 'association_fee',
                            'annual_fee_increase': getattr(forecast, 'annual_fee_increase', 0),
                            'selected_association_fees': list(forecast.selected_association_fees.values_list('id', flat=True)),
                            'selected_association_fee_properties': list(forecast.selected_association_fees.values('property_id__address1', 'property_id__city').annotate(
                                property_name=Concat('property_id__address1', Value(', '), 'property_id__city')
                            ).values_list('property_name', flat=True))
                        }
                        forecast_data['forecasts'].append(fee_data)

                    if (not forecast_type or forecast_type == 'service') and hasattr(forecast, 'selected_services') and forecast.selected_services.exists():
                        service_data = {
                            'forecast_type': 'service',
                            'annual_service_increase': getattr(forecast, 'annual_service_increase', 0),
                            'selected_services': list(forecast.selected_services.values_list('id', flat=True)),
                            'selected_service_properties': list(forecast.selected_services.values('property_id__address1', 'property_id__city').annotate(
                                property_name=Concat('property_id__address1', Value(', '), 'property_id__city')
                            ).values_list('property_name', flat=True))
                        }
                        forecast_data['forecasts'].append(service_data)

                    data.append(forecast_data)
                except Exception as e:
                    logger.error(f"Error processing forecast {forecast.id}: {str(e)}")
                    continue

            return Response({
                'success': True,
                'forecasts': data
            })
            
        except Exception as e:
            logger.error(f"Error in list_templates: {str(e)}")
            return Response(
                {'error': 'An error occurred while fetching forecasts'},
                status=status.HTTP_500_INTERNAL_SERVER_ERROR
            )

    @action(detail=True, methods=['delete'])
    def delete_forecast(self, request, pk=None):
        forecast = self.get_object()
        try:
            # Import models for periods and financials
            from services.models import ServiceForecast, ServiceForecastPeriod
            from lease.models import LeaseForecast, LeaseForecastPeriod
            from association.models import AssociationFeeForecast, AssociationFeeForecastPeriod
            from property_taxes.models import PropertyTaxForecast, PropertyTaxForecastPeriod
            from insurance.models import InsuranceForecast, InsuranceForecastPeriod
            from .models import FinancialForecast

            with transaction.atomic():
                # First, delete all financial forecasts linked to this forecast
                FinancialForecast.objects.filter(forecast=forecast).delete()

                # Delete Service Forecasts and their periods/financials
                if hasattr(forecast, 'selected_services'):
                    service_forecasts = ServiceForecast.objects.filter(
                        Q(original_service__in=forecast.selected_services.all()) |
                        Q(base_forecast=forecast)
                    )
                    for sf in service_forecasts:
                        ServiceForecastPeriod.objects.filter(forecast=sf).delete()
                        FinancialForecast.objects.filter(
                            source_type='service_forecast',
                            source_id=sf.id,
                            is_forecast=True
                        ).delete()
                    service_forecasts.delete()

                # Lease Forecasts
                lease_forecasts = LeaseForecast.objects.filter(
                    Q(original_lease__in=forecast.selected_leases.all()) |
                    Q(base_forecast=forecast)
                )
                for lf in lease_forecasts:
                    LeaseForecastPeriod.objects.filter(forecast=lf).delete()
                    FinancialForecast.objects.filter(
                        source_type='lease_forecast',
                        source_id=lf.id,
                        is_forecast=True
                    ).delete()
                lease_forecasts.delete()

                # Association Fee Forecasts
                if hasattr(forecast, 'selected_association_fees'):
                    fee_forecasts = AssociationFeeForecast.objects.filter(
                        Q(original_fee__in=forecast.selected_association_fees.all()) |
                        Q(base_forecast=forecast)
                    )
                    for ff in fee_forecasts:
                        AssociationFeeForecastPeriod.objects.filter(forecast=ff).delete()
                        FinancialForecast.objects.filter(
                            source_type='association_fee_forecast',
                            source_id=ff.id,
                            is_forecast=True
                        ).delete()
                    fee_forecasts.delete()

                # Property Tax Forecasts
                property_tax_forecasts = PropertyTaxForecast.objects.filter(
                    Q(original_property_tax__in=forecast.selected_property_taxes.all()) |
                    Q(base_forecast=forecast)
                )
                for ptf in property_tax_forecasts:
                    PropertyTaxForecastPeriod.objects.filter(forecast=ptf).delete()
                    FinancialForecast.objects.filter(
                        source_type='property_tax_forecast',
                        source_id=ptf.id,
                        is_forecast=True
                    ).delete()
                property_tax_forecasts.delete()

                # Insurance Forecasts
                if hasattr(forecast, 'selected_insurance'):
                    insurance_forecasts = InsuranceForecast.objects.filter(
                        Q(original_insurance__in=forecast.selected_insurance.all()) |
                        Q(base_forecast=forecast)
                    )
                    for inf in insurance_forecasts:
                        InsuranceForecastPeriod.objects.filter(forecast=inf).delete()
                        FinancialForecast.objects.filter(
                            source_type='insurance_forecast',
                            source_id=inf.id,
                            is_forecast=True
                        ).delete()
                    insurance_forecasts.delete()

                # Delete any remaining financial forecasts that might be linked
                FinancialForecast.objects.filter(
                    Q(source_type='forecast', source_id=forecast.id) |
                    Q(forecast=forecast)
                ).delete()

                # Finally, delete the forecast itself
                forecast.delete()

            return Response({'message': 'Forecast deleted successfully'}, status=status.HTTP_200_OK)
        except Exception as e:
            logger.error(f"Error deleting forecast: {str(e)}")
            return Response({'error': str(e)}, status=status.HTTP_400_BAD_REQUEST)

    @action(detail=False, methods=['get'])
    def active_leases(self, request):
        try:
            leases = Lease.objects.filter(
                property__user=request.user,
                is_active=True
            ).select_related('property')
            
            data = [{
                'id': lease.id,
                'property_address': f"{lease.property.address}, {lease.property.city}",
                'tenant_name': lease.tenant_name,
                'monthly_rent': float(lease.monthly_rent),
                'lease_end_date': lease.end_date.isoformat()
            } for lease in leases]
            
            return Response(data)
        except Exception as e:
            logger.error(f"Error fetching active leases: {str(e)}")
            return Response({'error': str(e)}, status=status.HTTP_400_BAD_REQUEST)

    @action(detail=False, methods=['get'])
    def active_insurance(self, request):
        try:
            policies = Insurance.objects.filter(
                property__user=request.user
            ).select_related('property')
            
            data = [{
                'id': policy.id,
                'property_address': f"{policy.property.address}, {policy.property.city}",
                'provider': policy.provider,
                'premium': float(policy.premium),
                'policy_end_date': policy.policy_end_date.isoformat()
            } for policy in policies]
            
            return Response(data)
        except Exception as e:
            logger.error(f"Error fetching active insurance: {str(e)}")
            return Response({'error': str(e)}, status=status.HTTP_400_BAD_REQUEST)

    @action(detail=False, methods=['get'])
    def active_property_taxes(self, request):
        try:
            taxes = PropertyTax.objects.filter(
                property__user=request.user
            ).select_related('property')
            
            data = [{
                'id': tax.id,
                'property_address': f"{tax.property.address}, {tax.property.city}",
                'assessment_year': tax.assessment_year,
                'amount': float(tax.amount),
                'due_date': tax.due_date.isoformat() if tax.due_date else None
            } for tax in taxes]
            
            return Response(data)
        except Exception as e:
            logger.error(f"Error fetching property taxes: {str(e)}")
            return Response({'error': str(e)}, status=status.HTTP_400_BAD_REQUEST)

    @action(detail=False, methods=['get'])
    def active_association_fees(self, request):
        try:
            fees = AssociationFee.objects.filter(
                property__user=request.user
            ).select_related('property')
            
            data = [{
                'id': fee.id,
                'property_address': f"{fee.property.address}, {fee.property.city}",
                'association_name': fee.association_name,
                'fee_type': fee.fee_type,
                'fee_amount': float(fee.fee_amount),
                'payment_frequency': fee.payment_frequency
            } for fee in fees]
            
            return Response(data)
        except Exception as e:
            logger.error(f"Error fetching association fees: {str(e)}")
            return Response({'error': str(e)}, status=status.HTTP_400_BAD_REQUEST)

    @action(detail=False, methods=['get'])
    def active_services(self, request):
        try:
            services = Service.objects.filter(
                property__user=request.user,
                status='active'
            ).select_related('property', 'category')
            
            data = [{
                'id': service.id,
                'property_address': f"{service.property.address}, {service.property.city}",
                'provider_name': service.provider_name,
                'category': service.category.name,
                'amount': float(service.amount),
                'payment_frequency': service.payment_frequency
            } for service in services]
            
            return Response(data)
        except Exception as e:
            logger.error(f"Error fetching services: {str(e)}")
            return Response({'error': str(e)}, status=status.HTTP_400_BAD_REQUEST)

    def update(self, request, *args, **kwargs):
        instance = self.get_object()
        forecast_type = request.query_params.get('forecast_type')
        
        if not forecast_type:
            return Response({
                'error': 'forecast_type parameter is required for update'
            }, status=status.HTTP_400_BAD_REQUEST)
            
        try:
            update_data = {
                'name': request.data.get('name', instance.name),
                'description': request.data.get('description', instance.description),
            }
            
            if forecast_type == 'lease':
                if 'annual_rent_increase' in request.data:
                    update_data['annual_rent_increase'] = float(request.data['annual_rent_increase'])
                if 'renewal_probability' in request.data:
                    update_data['renewal_probability'] = float(request.data['renewal_probability'])
                if 'expected_vacancy_months' in request.data:
                    update_data['expected_vacancy_months'] = int(request.data['expected_vacancy_months'])
                if 'expected_tenant_improvements' in request.data:
                    update_data['expected_tenant_improvements'] = float(request.data['expected_tenant_improvements'])
                if 'expected_leasing_commission' in request.data:
                    update_data['expected_leasing_commission'] = float(request.data['expected_leasing_commission'])
                if 'management_fee_percentage' in request.data:
                    update_data['management_fee_percentage'] = float(request.data['management_fee_percentage'])
                if 'repairs_budget_percentage' in request.data:
                    update_data['repairs_budget_percentage'] = float(request.data['repairs_budget_percentage'])
                message = 'Lease forecast settings updated successfully'
                
            elif forecast_type == 'insurance':
                if 'annual_premium_increase' in request.data:
                    update_data['annual_premium_increase'] = float(request.data['annual_premium_increase'])
                message = 'Insurance forecast settings updated successfully'
                
            elif forecast_type == 'property_tax':
                if 'annual_tax_increase' in request.data:
                    update_data['annual_tax_increase'] = float(request.data['annual_tax_increase'])
                message = 'Property tax forecast settings updated successfully'
                
            elif forecast_type == 'association_fee':
                if 'annual_fee_increase' in request.data:
                    update_data['annual_fee_increase'] = float(request.data['annual_fee_increase'])
                message = 'Association fee forecast settings updated successfully'
                
            elif forecast_type == 'service':
                if 'annual_service_increase' in request.data:
                    update_data['annual_service_increase'] = float(request.data['annual_service_increase'])
                message = 'Service forecast settings updated successfully'
                
            else:
                return Response({
                    'error': 'Invalid forecast_type'
                }, status=status.HTTP_400_BAD_REQUEST)
                
            for key, value in update_data.items():
                setattr(instance, key, value)
            instance.save()

            serializer = self.get_serializer(instance)
            return Response({
                'message': message,
                'forecast': serializer.data
            })
            
        except Exception as e:
            logger.error(f"Error updating forecast settings: {str(e)}")
            return Response({'error': str(e)}, status=status.HTTP_400_BAD_REQUEST)

    @action(detail=True, methods=['get'])
    def detailed(self, request, pk=None):
        forecast = self.get_object()
        serializer = DetailedForecastTemplateSerializer(forecast)
        return Response(serializer.data)

    @action(detail=True, methods=['post'])
    def set_as_default(self, request, pk=None):
        try:
            forecast = self.get_object()
            
            # First, remove default status from all other forecasts
            Forecast.objects.filter(user=request.user, is_default=True).update(is_default=False)
            
            # Set this forecast as default
            forecast.is_default = True
            forecast.save()
            
            return Response({
                'success': True,
                'message': 'Forecast set as default successfully',
                'forecast_id': forecast.id,
                'is_default': True
            })
            
        except Exception as e:
            logger.error(f"Error setting forecast as default: {str(e)}")
            return Response(
                {'error': str(e)},
                status=status.HTTP_500_INTERNAL_SERVER_ERROR
            )

class DefaultForecastViewSet(viewsets.GenericViewSet, mixins.UpdateModelMixin, mixins.ListModelMixin):
    queryset = DefaultForecast.objects.all()
    serializer_class = DefaultForecastSerializer
    permission_classes = [IsAuthenticated]

    def get_queryset(self):
        obj, _ = DefaultForecast.objects.get_or_create(id=1)
        return DefaultForecast.objects.filter(id=obj.id)

    def list(self, request, *args, **kwargs):
        queryset = self.get_queryset()
        serializer = self.get_serializer(queryset, many=True)
        return Response(serializer.data)

    @action(detail=False, methods=['put', 'patch'], url_path='', url_name='set_default')
    def set_default(self, request):
        obj, _ = DefaultForecast.objects.get_or_create(id=1)
        serializer = self.get_serializer(obj, data=request.data, partial=True)
        if serializer.is_valid():
            serializer.save()
            return Response(serializer.data)
        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)