from django.shortcuts import render
from rest_framework import viewsets, status
from rest_framework.decorators import action
from rest_framework.response import Response
from rest_framework.permissions import IsAuthenticated
from django.db.models import Sum, F, Q, Count, Case, When, Subquery, OuterRef, Value, DecimalField, FloatField, ExpressionWrapper
from django.db.models.functions import ExtractYear, ExtractMonth, Coalesce, Cast
from decimal import Decimal
from datetime import datetime, date, timedelta
from .models import DashboardMetric, DashboardWidget, DashboardFilter
from .serializers import DashboardMetricSerializer, DashboardWidgetSerializer, DashboardFilterSerializer
from property.models import Property
from lease.models import Lease
from insurance.models import Insurance
from services.models import Service
from association.models import AssociationFee
from finance.models import FinancialForecast, Account
from loans.models import AmortizationEntry
from property_taxes.models import PropertyTax
from property.serializers import FileSystemSerializer, PropertyImageSerializer
from loans.models import MultiPropertyLoanAllocation
from insurance.serializers import InsuranceSerializer
import logging
from filesystem.models import FileSystem
from django.db.models import Func
from services.serializers import ServiceSerializer
from property_taxes.serializers import PropertyTaxSerializer
from lease.serializers import LeaseSerializer

logger = logging.getLogger(__name__)

class DashboardViewSet(viewsets.ViewSet):
    permission_classes = [IsAuthenticated]

    @action(detail=False, methods=['get'])
    def property_detail(self, request):
        try:
            property_id = request.query_params.get('property_id')
            if not property_id:
                return Response(
                    {'error': 'Property ID is required'},
                    status=status.HTTP_400_BAD_REQUEST
                )

            today = date.today()
            
            # Get base property data
            property = Property.objects.filter(
                user=request.user,
                id=property_id
            ).first()

            if not property:
                return Response(
                    {'error': 'Property not found'},
                    status=status.HTTP_404_NOT_FOUND
                )

            # Get property objects (insurance, lease, etc.)
            property_objects = []
            
            # Insurance
            insurances = property.insurances.all().values('id', 'premium', 'policy_end_date')
            logger.info(f"Found {len(insurances)} insurance records for property {property_id}")
            for insurance in insurances:
                file_count = FileSystem.objects.filter(object_type='insurance', object_id=insurance['id']).count()
                property_objects.append({
                    'type': 'Insurance',
                    'amount': insurance['premium'],
                    'date': insurance['policy_end_date'],
                    'status': 'Active',
                    'files': file_count
                })

            # Lease
            leases = property.leases.all().values('id', 'monthly_rent', 'end_date')
            logger.info(f"Found {len(leases)} lease records for property {property_id}")
            for lease in leases:
                file_count = FileSystem.objects.filter(object_type='lease', object_id=lease['id']).count()
                property_objects.append({
                    'type': 'Lease',
                    'amount': lease['monthly_rent'],
                    'date': lease['end_date'],
                    'status': 'Renewal Soon',
                    'files': file_count
                })

            # Loan - Get from AmortizationEntry
            latest_loan = AmortizationEntry.objects.filter(
                property=property
            ).order_by('-payment_date').first()
            
            if latest_loan:
                # Find the related loan allocation or loan object
                loan_files_count = 0
                if hasattr(latest_loan, 'loan_id'):
                    # Try to find MultiPropertyLoanAllocation or MultiPropertyLoan
                    from loans.models import MultiPropertyLoan, MultiPropertyLoanAllocation
                    alloc = MultiPropertyLoanAllocation.objects.filter(property=property, loan_id=latest_loan.loan_id).first()
                    if alloc:
                        loan_files_count = FileSystem.objects.filter(object_type='loan', object_id=alloc.loan_id).count()
                    else:
                        loan_files_count = FileSystem.objects.filter(object_type='loan', object_id=latest_loan.loan_id).count()
                property_objects.append({
                    'type': 'Loan',
                    'amount': latest_loan.remaining_balance,
                    'date': latest_loan.payment_date,
                    'status': 'Active',
                    'files': loan_files_count
                })

            # Property Tax
            taxes = property.property_taxes.all().values('id', 'amount', 'due_date')
            logger.info(f"Found {len(taxes)} property tax records for property {property_id}")
            for tax in taxes:
                file_count = FileSystem.objects.filter(object_type='propertytax', object_id=tax['id']).count()
                property_objects.append({
                    'type': 'Property Tax',
                    'amount': tax['amount'],
                    'date': tax['due_date'],
                    'status': 'Upcoming',
                    'files': file_count
                })

            # Services
            services = property.services.all().values('id', 'amount', 'end_date')
            logger.info(f"Found {len(services)} service records for property {property_id}")
            for service in services:
                file_count = FileSystem.objects.filter(object_type='service', object_id=service['id']).count()
                property_objects.append({
                    'type': 'Services',
                    'amount': service['amount'],
                    'date': service['end_date'],
                    'status': 'Active',
                    'files': file_count
                })

            # Association
            associations = property.association_fees.all().values('id', 'fee_amount', 'created_at')
            logger.info(f"Found {len(associations)} association fee records for property {property_id}")
            for assoc in associations:
                file_count = FileSystem.objects.filter(object_type='association', object_id=assoc['id']).count()
                property_objects.append({
                    'type': 'Association',
                    'amount': assoc['fee_amount'] / 12,  # Convert to monthly
                    'date': assoc['created_at'],
                    'status': 'Active',
                    'files': file_count
                })

            # Get financial projections using only FinancialForecast for this property (same logic as dashboard summary)
            current_year = today.year
            years = range(current_year, current_year + 5)
            account_names = [
                'Income',
                'Rental Income',
                'Association Fees',
                'Insurance Expense',
                'Interest Expense',
                'Property Management',
                'Property Tax',
                'Repairs and Maintenance',
                'Service Expense'
            ]
            years_data = {}
            yearly_total_expenses = {}
            yearly_net_income = {}
            for year in years:
                years_data[year] = {name: 0.0 for name in account_names}
                # Income
                income = FinancialForecast.objects.filter(
                    property=property,
                    date__year=year,
                    account__account_type='income',
                ).filter(
                    Q(is_forecast=False, date__lte=today) |  # Include all past actual transactions
                    Q(is_forecast=True, forecast_id__is_default=True)  # Only default forecasts for future
                ).aggregate(
                    total=Coalesce(Sum(F('credit_amount') - F('debit_amount'), output_field=DecimalField(max_digits=12, decimal_places=2)), Value(0, output_field=DecimalField(max_digits=12, decimal_places=2)))
                )['total']
                years_data[year]['Income'] = float(income)
                # Rental Income
                rental_income = FinancialForecast.objects.filter(
                    property=property,
                    date__year=year,
                    account__account_type='income',
                    account__name='Rental Income',
                ).filter(
                    Q(is_forecast=False, date__lte=today) |  # Include all past actual transactions
                    Q(is_forecast=True, forecast_id__is_default=True)  # Only default forecasts for future
                ).aggregate(
                    total=Coalesce(Sum(F('credit_amount') - F('debit_amount'), output_field=DecimalField(max_digits=12, decimal_places=2)), Value(0, output_field=DecimalField(max_digits=12, decimal_places=2)))
                )['total']
                years_data[year]['Rental Income'] = float(rental_income)
                # Expenses by account name
                for acc_name in account_names:
                    if acc_name in ['Income', 'Rental Income']:
                        continue
                    expense = FinancialForecast.objects.filter(
                        property=property,
                        date__year=year,
                        account__account_type='expense',
                        account__name=acc_name,
                    ).filter(
                        Q(is_forecast=False, date__lte=today) |  # Include all past actual transactions
                        Q(is_forecast=True, forecast_id__is_default=True)  # Only default forecasts for future
                    ).aggregate(
                        total=Coalesce(Sum(F('debit_amount') - F('credit_amount'), output_field=DecimalField(max_digits=12, decimal_places=2)), Value(0, output_field=DecimalField(max_digits=12, decimal_places=2)))
                    )['total']
                    years_data[year][acc_name] = float(expense)
                # Calculate total expenses (sum all except Income and Rental Income)
                total_exp = sum(
                    float(years_data[year][acc]) for acc in account_names if acc not in ['Income', 'Rental Income']
                )
                yearly_total_expenses[year] = total_exp
                yearly_net_income[year] = float(years_data[year]['Rental Income']) - total_exp
            financial_projections = {
                'years': years_data,
                'total_expenses': yearly_total_expenses,
                'net_income': yearly_net_income
            }

            # Monthly projections (next 5 months)
            months_data = {}
            monthly_total_expenses = {}
            monthly_net_income = {}
            for i in range(5):
                month = (today.replace(day=1) + timedelta(days=32 * i)).replace(day=1)
                month_key = month.strftime('%b %Y')
                month_short = month.strftime('%b')
                months_data[month_key] = {name: 0.0 for name in account_names}
                monthly_total_expenses[month_short] = 0.0
                monthly_net_income[month_short] = 0.0
                # Income
                income = FinancialForecast.objects.filter(
                    property=property,
                    date__year=month.year,
                    date__month=month.month,
                    account__account_type='income',
                    account__name='Income',
                ).filter(
                    Q(is_forecast=False, date__lte=today) |  # Include all past actual transactions
                    Q(is_forecast=True, forecast_id__is_default=True)  # Only default forecasts for future
                ).aggregate(
                    total=Coalesce(Sum(F('credit_amount') - F('debit_amount'), output_field=DecimalField(max_digits=12, decimal_places=2)), Value(0, output_field=DecimalField(max_digits=12, decimal_places=2)))
                )['total']
                months_data[month_key]['Income'] = float(income)
                # Rental Income
                rental_income = FinancialForecast.objects.filter(
                    property=property,
                    date__year=month.year,
                    date__month=month.month,
                    account__account_type='income',
                    account__name='Rental Income',
                ).filter(
                    Q(is_forecast=False, date__lte=today) |  # Include all past actual transactions
                    Q(is_forecast=True, forecast_id__is_default=True)  # Only default forecasts for future
                ).aggregate(
                    total=Coalesce(Sum(F('credit_amount') - F('debit_amount'), output_field=DecimalField(max_digits=12, decimal_places=2)), Value(0, output_field=DecimalField(max_digits=12, decimal_places=2)))
                )['total']
                months_data[month_key]['Rental Income'] = float(rental_income)
                # Expenses by account name
                for acc_name in account_names:
                    if acc_name in ['Income', 'Rental Income']:
                        continue
                    expense = FinancialForecast.objects.filter(
                        property=property,
                        date__year=month.year,
                        date__month=month.month,
                        account__account_type='expense',
                        account__name=acc_name,
                    ).filter(
                        Q(is_forecast=False, date__lte=today) |  # Include all past actual transactions
                        Q(is_forecast=True, forecast_id__is_default=True)  # Only default forecasts for future
                    ).aggregate(
                        total=Coalesce(Sum(F('debit_amount') - F('credit_amount'), output_field=DecimalField(max_digits=12, decimal_places=2)), Value(0, output_field=DecimalField(max_digits=12, decimal_places=2)))
                    )['total']
                    months_data[month_key][acc_name] = float(expense)
                # Calculate total expenses (sum all except Income and Rental Income)
                total_exp = sum(
                    float(months_data[month_key][acc]) for acc in account_names if acc not in ['Income', 'Rental Income']
                )
                monthly_total_expenses[month_short] = total_exp
                monthly_net_income[month_short] = float(months_data[month_key]['Rental Income']) - total_exp
            monthly_financial_projections = {
                'months': months_data,
                'total_expenses': monthly_total_expenses,
                'net_income': monthly_net_income
            }

            # Get all related files (union of M2M and direct FK, avoiding duplicates)
            m2m_files = property.files.all()
            direct_files = property.document_files.all()
            all_files = m2m_files | direct_files
            all_files = all_files.distinct()

            files_data = FileSystemSerializer(all_files, many=True, context={'request': request}).data

            # Get images associated with the property
            images = property.images.all()
            images_data = PropertyImageSerializer(images, many=True, context={'request': request}).data

            response_data = {
                'property_details': {
                    'address': property.address1,
                    'address2': property.address2,
                    'city': property.city,
                    'state': property.state,
                    'zip_code': property.zip_code,
                    'purchase_price': property.purchase_price,
                    'purchase_date': property.purchase_date,
                    'bedrooms': property.bedrooms,
                    'bathrooms': property.bathrooms,
                    'square_feet': property.square_feet,
                    'zestimate': property.zestimate,
                    'property_type': 'Single Family',
                    'files': files_data,
                    'images': images_data,
                },
                'property_objects': property_objects,
                'financial_projections': financial_projections,
                'monthly_financial_projections': monthly_financial_projections
            }

            return Response(response_data)

        except Exception as e:
            logger.error(f"Error fetching property detail: {str(e)}")
            return Response(
                {'error': str(e)},
                status=status.HTTP_500_INTERNAL_SERVER_ERROR
            )

    def list(self, request):
        try:
            today = date.today()
            expiration_window = today + timedelta(days=90)
            
            expiring_items = []
            
            try:
                # Insurance expirations
                insurances = Insurance.objects.filter(
                    property__user=request.user,
                    policy_end_date__range=(today, expiration_window)
                ).select_related('property')
                
                for insurance in insurances:
                    days_remaining = (insurance.policy_end_date - today).days
                    expiring_items.append({
                        'type': 'Insurance',
                        'property': insurance.property.address1 if hasattr(insurance.property, 'address1') else str(insurance.property),
                        'status': f"{days_remaining}d"
                    })

                # Association fee expirations
                association_fees = AssociationFee.objects.filter(
                    property__user=request.user,
                    end_date__range=(today, expiration_window)
                ).select_related('property')
                
                for fee in association_fees:
                    days_remaining = (fee.end_date - today).days
                    expiring_items.append({
                        'type': 'Association Fee',
                        'property': fee.property.address1 if hasattr(fee.property, 'address1') else str(fee.property),
                        'status': f"{days_remaining}d"
                    })

                # Lease expirations
                leases = Lease.objects.filter(
                    property__user=request.user,
                    end_date__range=(today, expiration_window)
                ).select_related('property')
                
                for lease in leases:
                    days_remaining = (lease.end_date - today).days
                    expiring_items.append({
                        'type': 'Lease',
                        'property': lease.property.address1 if hasattr(lease.property, 'address1') else str(lease.property),
                        'status': f"{days_remaining}d"
                    })

                # Property tax expirations
                property_taxes = PropertyTax.objects.filter(
                    property_id__user=request.user,
                    due_date__range=(today, expiration_window)
                ).select_related('property_id')
                
                for tax in property_taxes:
                    days_remaining = (tax.due_date - today).days
                    expiring_items.append({
                        'type': 'Property Tax',
                        'property': tax.property_id.address1 if hasattr(tax.property_id, 'address1') else str(tax.property_id),
                        'status': f"{days_remaining}d"
                    })

                # Service expirations
                services = Service.objects.filter(
                    property__user=request.user,
                    status='active',
                    end_date__range=(today, expiration_window)
                ).select_related('property')
                
                for service in services:
                    days_remaining = (service.end_date - today).days
                    expiring_items.append({
                        'type': 'Service',
                        'property': service.property.address1 if hasattr(service.property, 'address1') else str(service.property),
                        'status': f"{days_remaining}d"
                    })

            except Exception as e:
                logger.error(f"Error fetching expirations: {str(e)}")

            current_year = today.year
            years = range(current_year, current_year + 5)

            # Only use FinancialForecast for all financial calculations
            financial_data = {}
            total_expenses = {}
            net_income = {}
            account_names = [
                'Income',
                'Rental Income',
                'Association Fees',
                'Insurance Expense',
                'Interest Expense',
                'Property Management',
                'Property Tax',
                'Repairs and Maintenance',
                'Service Expense'
            ]
            for year in years:
                # Initialize all accounts to 0
                financial_data[year] = {name: 0.0 for name in account_names}

                # Income (all income accounts)
                income = FinancialForecast.objects.filter(
                    account__user=request.user,
                    date__year=year,
                    account__account_type='income',
                ).filter(
                    Q(is_forecast=False, date__lte=today) |  # Include all past actual transactions
                    Q(is_forecast=True, forecast_id__is_default=True)  # Only default forecasts for future
                ).aggregate(
                    total=Coalesce(Sum(F('credit_amount') - F('debit_amount'), output_field=DecimalField(max_digits=12, decimal_places=2)), Value(0, output_field=DecimalField(max_digits=12, decimal_places=2)))
                )['total']
                financial_data[year]['Income'] = float(income)

                # Rental Income (specific to rental income account)
                rental_income = FinancialForecast.objects.filter(
                    account__user=request.user,
                    date__year=year,
                    account__account_type='income',
                    account__name='Rental Income',
                ).filter(
                    Q(is_forecast=False, date__lte=today) |  # Include all past actual transactions
                    Q(is_forecast=True, forecast_id__is_default=True)  # Only default forecasts for future
                ).aggregate(
                    total=Coalesce(Sum(F('credit_amount') - F('debit_amount'), output_field=DecimalField(max_digits=12, decimal_places=2)), Value(0, output_field=DecimalField(max_digits=12, decimal_places=2)))
                )['total']
                financial_data[year]['Rental Income'] = float(rental_income)

                # Expenses by account name
                for acc_name in account_names:
                    if acc_name in ['Income', 'Rental Income']:
                        continue
                    
                    # Get the account type based on the name
                    account_type = 'expense'
                    if acc_name in ['Income', 'Rental Income']:
                        account_type = 'income'
                    
                    expense = FinancialForecast.objects.filter(
                        account__user=request.user,
                        date__year=year,
                        account__account_type=account_type,
                        account__name=acc_name,
                    ).filter(
                        Q(is_forecast=False, date__lte=today) |  # Include all past actual transactions
                        Q(is_forecast=True, forecast_id__is_default=True)  # Only default forecasts for future
                    ).aggregate(
                        total=Coalesce(
                            Sum(
                                Case(
                                    When(account__account_type='expense', then=F('debit_amount') - F('credit_amount')),
                                    When(account__account_type='income', then=F('credit_amount') - F('debit_amount')),
                                    default=Value(0),
                                    output_field=DecimalField(max_digits=12, decimal_places=2)
                                )
                            ),
                            Value(0, output_field=DecimalField(max_digits=12, decimal_places=2))
                        )
                    )['total']
                    financial_data[year][acc_name] = float(expense)

                # Calculate total expenses (sum all except Income and Rental Income)
                total_exp = sum(
                    float(financial_data[year][acc]) for acc in account_names if acc not in ['Income', 'Rental Income']
                )
                total_expenses[year] = total_exp
                net_income[year] = float(financial_data[year]['Rental Income']) - total_exp

            property_overview = []
            property_financial_overview = []
            try:
                properties = Property.objects.filter(user=request.user).prefetch_related(
                    'insurances',
                    'leases',
                    'document_files',
                    'services',
                    'finance_forecasts',
                    'association_fees',
                    'property_taxes',
                    'files',
                    'amortization_entries',
                    'loan_allocations'
                ).annotate(
                    association_fee_count=Count(
                        'association_fees',
                        distinct=True
                    ),
                    insurance_count=Count(
                        'insurances',
                        distinct=True
                    ),
                    lease_count=Count(
                        'leases',
                        distinct=True
                    ),
                    loan_count=Count(
                        'loan_allocations__loan',
                        distinct=True
                    ),
                    property_tax_count=Count(
                        'property_taxes',
                        distinct=True
                    ),
                    service_count=Count(
                        'services',
                        distinct=True
                    ),
                    current_mortgage_balance=Cast(
                        Coalesce(
                            Subquery(
                                AmortizationEntry.objects.filter(
                                    Q(property=OuterRef('pk')) &
                                    Q(payment_date__lte=date.today()) &
                                    (Q(loan_type='loan') | Q(loan_type='allocation'))
                                ).order_by('-payment_date').values('remaining_balance')[:1]
                            ),
                            Value(0)
                        ),
                        output_field=DecimalField(max_digits=12, decimal_places=2)
                    ),
                    allocation_amount=Cast(
                        Coalesce(
                            Subquery(
                                MultiPropertyLoanAllocation.objects.filter(
                                    property=OuterRef('pk'),
                                    is_active=True
                                ).values('allocation_amount')[:1]
                            ),
                            Value(0)
                        ),
                        output_field=DecimalField(max_digits=12, decimal_places=2)
                    ),
                    purchase_price_decimal=Cast(
                        F('purchase_price'),
                        output_field=DecimalField(max_digits=12, decimal_places=2)
                    ),
                    square_feet_decimal=Cast(
                        F('square_feet'),
                        output_field=DecimalField(max_digits=12, decimal_places=2)
                    ),
                    bedrooms_decimal=Cast(
                        F('bedrooms'),
                        output_field=DecimalField(max_digits=12, decimal_places=2)
                    ),
                    bathrooms_decimal=Cast(
                        F('bathrooms'),
                        output_field=DecimalField(max_digits=12, decimal_places=2)
                    )
                )

                total_zestimate = Decimal('0.00')
                total_purchase_price = Decimal('0.00')
                total_mortgage_balance = Decimal('0.00')
                total_property_equity = Decimal('0.00')

                for prop in properties:
                    purchase_price = getattr(prop, 'purchase_price_decimal', Decimal('0.00'))
                    
                    # FIXED: Get the current mortgage balance by using active loan allocations
                    # This approach uses the loan allocation records instead of amortization entries
                    # to avoid issues with duplicate or incorrect amortization data
                    
                    mortgage_balance = Decimal('0.00')
                    
                    # Method 1: Try to get balance from active loan allocations and their current balance
                    active_loans = prop.loan_allocations.filter(is_active=True)
                    
                    if active_loans.exists():
                        for allocation in active_loans:
                            loan = allocation.loan
                            
                            # Get the most recent amortization entry for this loan
                            latest_entry = AmortizationEntry.objects.filter(
                                loan_id=loan.id,
                                payment_date__lte=today
                            ).order_by('-payment_date').first()
                            
                            if latest_entry:
                                # Use the remaining balance from the latest payment
                                loan_balance = Decimal(str(latest_entry.remaining_balance))
                            else:
                                # No payments made yet, use original loan amount
                                loan_balance = Decimal(str(loan.loan_amount))
                            
                            # Calculate this property's portion based on allocation percentage
                            if hasattr(allocation, 'allocation_percentage') and allocation.allocation_percentage:
                                property_portion = loan_balance * (Decimal(str(allocation.allocation_percentage)) / Decimal('100'))
                            else:
                                # If no percentage, assume full allocation to this property
                                property_portion = loan_balance
                                
                            mortgage_balance += property_portion
                    else:
                        # Method 2: Fallback to direct amortization entries (original method but with safeguards)
                        loan_ids = AmortizationEntry.objects.filter(
                            property=prop
                        ).values_list('loan_id', flat=True).distinct()
                        
                        for loan_id in loan_ids:
                            # Find the most recent payment entry for this loan that's on or before today
                            latest_entry = AmortizationEntry.objects.filter(
                                property=prop,
                                loan_id=loan_id,
                                payment_date__lte=today
                            ).order_by('-payment_date').first()
                            
                            if latest_entry:
                                # Safeguard: ensure the remaining balance is reasonable
                                remaining_balance = Decimal(str(latest_entry.remaining_balance))
                                if remaining_balance > 0 and remaining_balance <= Decimal('10000000'):  # Max 10M sanity check
                                    mortgage_balance += remaining_balance
                            else:
                                # If no payment has been made yet, get original loan amount
                                # Try to get from loan record first
                                try:
                                    # Assuming you have a MultiPropertyLoan model
                                    loan_record = MultiPropertyLoan.objects.get(id=loan_id)
                                    original_amount = Decimal(str(loan_record.loan_amount))
                                    if original_amount > 0 and original_amount <= Decimal('10000000'):  # Sanity check
                                        mortgage_balance += original_amount
                                except:
                                    # Fallback to first amortization entry
                                    first_entry = AmortizationEntry.objects.filter(
                                        property=prop,
                                        loan_id=loan_id
                                    ).order_by('payment_date').first()
                                    
                                    if first_entry:
                                        initial_balance = (Decimal(str(first_entry.remaining_balance)) + 
                                                        Decimal(str(first_entry.principal_payment)))
                                        if initial_balance > 0 and initial_balance <= Decimal('10000000'):  # Sanity check
                                            mortgage_balance += initial_balance

                    # Get zestimate from property
                    zestimate = Decimal(str(prop.zestimate)) if prop.zestimate is not None else purchase_price

                    # Calculate property equity and appreciation
                    property_equity = zestimate - mortgage_balance
                    appreciation = ((zestimate - purchase_price) / purchase_price * Decimal('100')) if purchase_price else Decimal('0.00')

                    # Add to totals
                    total_zestimate += zestimate
                    total_purchase_price += purchase_price
                    total_mortgage_balance += mortgage_balance
                    total_property_equity += property_equity

                    property_financial_overview.append({
                        'property': prop.address1 if hasattr(prop, 'address1') else str(prop),
                        'zestimate': float(zestimate),
                        'purchase_price': float(purchase_price),
                        'mortgage_balance': float(mortgage_balance),
                        'property_equity': float(property_equity),
                        'appreciation': f"{float(appreciation):.1f}%"
                    })

                # Calculate total appreciation
                total_appreciation = ((total_zestimate - total_purchase_price) / total_purchase_price * Decimal('100')) if total_purchase_price else Decimal('0.00')

                # Add totals row
                property_financial_overview.append({
                    'property': 'Total',
                    'zestimate': float(total_zestimate),
                    'purchase_price': float(total_purchase_price),
                    'mortgage_balance': float(total_mortgage_balance),
                    'property_equity': float(total_property_equity),
                    'appreciation': f"{float(total_appreciation):.1f}%"
                })

                for prop in properties:
                    purchase_price = getattr(prop, 'purchase_price_decimal', Decimal('0.00'))
                    
                    # Get status information for each metric
                    association_fees = prop.association_fees.all()
                    today = date.today()
                    
                    # Filter out replaced association fees first
                    replaced_association_fees = [fee for fee in association_fees if fee.end_date and fee.end_date < today and AssociationFee.objects.filter(
                        property=fee.property,
                        start_date__lte=today,
                        end_date__gt=today
                    ).exclude(id=fee.id).exists()]
                    
                    non_replaced_association_fees = [fee for fee in association_fees if fee not in replaced_association_fees]
                    
                    association_fee_status = {
                        'active': sum(1 for fee in non_replaced_association_fees 
                                    if fee.start_date and fee.end_date 
                                    and fee.start_date <= today 
                                    and fee.end_date >= today
                                    and fee.end_date > today + timedelta(days=10)),  # Not deadline soon
                        'expired': sum(1 for fee in non_replaced_association_fees 
                                    if fee.end_date and fee.end_date < today),
                        'upcoming': sum(1 for fee in non_replaced_association_fees 
                                    if fee.start_date and fee.start_date > today),
                        'replaced': len(replaced_association_fees),
                        'deadline soon': sum(1 for fee in non_replaced_association_fees 
                                        if fee.end_date 
                                        and fee.end_date >= today 
                                        and fee.end_date <= today + timedelta(days=10))
                    }

                    insurances = prop.insurances.all()
                    insurance_serializer = InsuranceSerializer(insurances, many=True, context={'request': request})
                    insurance_data = insurance_serializer.data
                    replaced_insurances = [item for item in insurance_data if item['status'] == 'replaced']
                    non_replaced_insurances = [item for item in insurance_data if item['status'] != 'replaced']
                    insurance_status = {
                        'active': sum(1 for item in non_replaced_insurances if item['status'] == 'active'),
                        'expired': sum(1 for item in non_replaced_insurances if item['status'] == 'expired'),
                        'upcoming': sum(1 for item in non_replaced_insurances if item['status'] == 'upcoming'),
                        'replaced': len(replaced_insurances),
                        'deadline soon': sum(1 for item in non_replaced_insurances if item['status'] == 'deadline soon')
                    }

                    leases = prop.leases.all()
                    lease_serializer = LeaseSerializer(leases, many=True, context={'request': request})
                    lease_data = lease_serializer.data
                    replaced_leases = [item for item in lease_data if item['status'] == 'replaced']
                    non_replaced_leases = [item for item in lease_data if item['status'] != 'replaced']
                    lease_status = {
                        'active': sum(1 for item in non_replaced_leases if item['status'] == 'active'),
                        'expired': sum(1 for item in non_replaced_leases if item['status'] == 'expired'),
                        'upcoming': sum(1 for item in non_replaced_leases if item['status'] == 'upcoming'),
                        'replaced': len(replaced_leases),
                        'deadline soon': sum(1 for item in non_replaced_leases if item['status'] == 'deadline soon')
                    }

                    loans = prop.loan_allocations.all()
                    loan_status = {
                        'active': sum(1 for loan in loans if loan.is_active),
                        'inactive': sum(1 for loan in loans if not loan.is_active)
                    }

                    from property_taxes.serializers import PropertyTaxSerializer
                    property_taxes = prop.property_taxes.all()
                    property_tax_serializer = PropertyTaxSerializer(property_taxes, many=True, context={'request': request})
                    property_tax_data = property_tax_serializer.data
                    replaced_property_taxes = [item for item in property_tax_data if item['status'] == 'replaced']
                    non_replaced_property_taxes = [item for item in property_tax_data if item['status'] != 'replaced']
                    property_tax_status = {
                        'active': sum(1 for item in non_replaced_property_taxes if item['status'] == 'active'),
                        'expired': sum(1 for item in non_replaced_property_taxes if item['status'] == 'expired'),
                        'upcoming': sum(1 for item in non_replaced_property_taxes if item['status'] == 'upcoming'),
                        'replaced': len(replaced_property_taxes),
                        'deadline soon': sum(1 for item in non_replaced_property_taxes if item['status'] == 'deadline soon')
                    }

                    services = prop.services.all()
                    service_serializer = ServiceSerializer(services, many=True, context={'request': request})
                    service_data = service_serializer.data
                    replaced_services = [item for item in service_data if item['status'] == 'replaced']
                    non_replaced_services = [item for item in service_data if item['status'] != 'replaced']
                    service_status = {
                        'active': sum(1 for item in non_replaced_services if item['status'] == 'active'),
                        'expired': sum(1 for item in non_replaced_services if item['status'] == 'expired'),
                        'upcoming': sum(1 for item in non_replaced_services if item['status'] == 'upcoming'),
                        'replaced': len(replaced_services),
                        'deadline soon': sum(1 for item in non_replaced_services if item['status'] == 'deadline soon')
                    }
                    
                    property_overview.append({
                        'property_id': prop.id,
                        'property': prop.address1 if hasattr(prop, 'address1') else str(prop),
                        'metrics': {
                            'association_fee': {
                                'count': len(non_replaced_association_fees),
                                'status': association_fee_status
                            },
                            'insurance': {
                                'count': len(non_replaced_insurances),
                                'status': insurance_status
                            },
                            'lease': {
                                'count': len(non_replaced_leases),
                                'status': lease_status
                            },
                            'loan': {
                                'count': sum(1 for loan in loans if loan.is_active),
                                'status': loan_status
                            },
                            'property_tax': {
                                'count': len(non_replaced_property_taxes),
                                'status': property_tax_status
                            },
                            'service': {
                                'count': len(non_replaced_services),
                                'status': service_status
                            }
                        }
                    })

            except Exception as e:
                logger.error(f"Error calculating property overview: {str(e)}")

            return Response({
                'expiring_items': expiring_items,
                'profit_loss_summary': {
                    'years': {
                        year: {k: float(v) for k, v in data.items()}
                        for year, data in financial_data.items()
                    },
                    'total_expenses': total_expenses,
                    'net_income': net_income
                },
                'property_overview': property_overview,
                'property_financial_overview': property_financial_overview
            })

        except Exception as e:
            logger.error(f"Dashboard view error: {str(e)}")
            return Response({
                'error': str(e),
                'status': 'error'
            }, status=status.HTTP_500_INTERNAL_SERVER_ERROR)

class DashboardMetricViewSet(viewsets.ModelViewSet):
    serializer_class = DashboardMetricSerializer
    permission_classes = [IsAuthenticated]

    def get_queryset(self):
        return DashboardMetric.objects.filter(user=self.request.user)

    def perform_create(self, serializer):
        serializer.save(user=self.request.user)

class DashboardWidgetViewSet(viewsets.ModelViewSet):
    serializer_class = DashboardWidgetSerializer
    permission_classes = [IsAuthenticated]

    def get_queryset(self):
        return DashboardWidget.objects.filter(user=self.request.user)

    def perform_create(self, serializer):
        serializer.save(user=self.request.user)

class DashboardFilterViewSet(viewsets.ModelViewSet):
    serializer_class = DashboardFilterSerializer
    permission_classes = [IsAuthenticated]

    def get_queryset(self):
        return DashboardFilter.objects.filter(user=self.request.user)

    def perform_create(self, serializer):
        serializer.save(user=self.request.user)