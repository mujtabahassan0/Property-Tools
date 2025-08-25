from django.shortcuts import render
from rest_framework import viewsets
from rest_framework.decorators import action
from rest_framework.response import Response
from rest_framework.permissions import IsAuthenticated
from django.db.models import Sum, F, Q, Case, When, Value, CharField, DecimalField
from django.db.models.functions import ExtractYear, ExtractMonth, Coalesce
from datetime import datetime
from property.models import Property
from finance.models import Account, FinancialForecast
from lease.models import LeaseForecast
from insurance.models import InsuranceForecast
from property_taxes.models import PropertyTaxForecast
from association.models import AssociationFeeForecast
from services.models import ServiceForecast
from forecast.models import Forecast
from .serializers import (
    ProfitLossReportSerializer,
    ProfitLossYearlyReportSerializer,
    ProfitLossDrillReportSerializer
)

class ReportsViewSet(viewsets.ViewSet):
    permission_classes = [IsAuthenticated]

    @action(detail=False, methods=['get'])
    def testing(self, request):
        try:
            selected_property = request.query_params.get('property_id')
            selected_account = request.query_params.get('account_id')
            forecast_type = request.query_params.get('forecast', None)
            start_date = request.query_params.get('start_date')
            end_date = request.query_params.get('end_date')
            source_type = request.query_params.get('source_type')

            properties = Property.objects.filter(user=request.user).values('id', 'address1', 'city')
            accounts = Account.objects.filter(user=request.user)

            query = (FinancialForecast.objects
                    .select_related('account', 'property')
                    .filter(property__user=request.user)
                    .order_by('-date'))

            if selected_property:
                query = query.filter(property_id=selected_property)

            if selected_account:
                query = query.filter(account_id=selected_account)

            if start_date:
                query = query.filter(date__gte=start_date)

            if end_date:
                query = query.filter(date__lte=end_date)

            if source_type and source_type != 'All Types':
                query = query.filter(source_type=source_type)

            # Apply forecast filtering if specified
            if forecast_type:
                query = query.filter(
                    Q(is_forecast=True) | Q(forecast_id__isnull=False)  # Include both forecast types
                )
                
                # For association fees, ensure they're only counted as expenses
                query = query.exclude(
                    Q(source_type__in=['association_fee', 'association_fee_forecast']) & 
                    ~Q(account__account_type='expense')
                )
                
                if forecast_type == '5_year_forecast':
                    query = query.filter(
                        source_type__in=[
                            'lease', 'lease_forecast',
                            'insurance', 'insurance_forecast',
                            'property_tax', 'property_tax_forecast',
                            'association_fee', 'association_fee_forecast',
                            'service', 'service_forecast'
                        ]
                    )
                elif forecast_type == 'tax_forecast':
                    query = query.filter(
                        source_type__in=['property_tax', 'property_tax_forecast']
                    )
                elif forecast_type == 'lease_only':
                    query = query.filter(
                        source_type__in=['lease', 'lease_forecast']
                    )

            financial_facts = query.values(
                'id',
                'date',
                'credit_amount',
                'debit_amount',
                'description',
                'source_type',
                'created_at',
                'account__name',
                'account__account_type',
                'property__address1',
                'property__city'
            )

            return Response({
                'financial_facts': list(financial_facts),
                'properties': list(properties),
                'accounts': list(accounts.values('id', 'name', 'account_type')),
                'selected_property': int(selected_property) if selected_property else None,
                'selected_account': int(selected_account) if selected_account else None,
                'selected_source_type': source_type,
                'selected_start_date': start_date,
                'selected_end_date': end_date,
                'forecast_type': forecast_type
            })
        except Exception as e:
            print(f"ERROR: Unhandled exception in testing: {e}")
            import traceback
            traceback.print_exc()
            return Response({"error": f"An unexpected error occurred: {str(e)}"}, status=500)

    @action(detail=False, methods=['get'])
    def profit_loss(self, request):
        try:
            selected_year = request.query_params.get('year', datetime.now().year)
            selected_property = request.query_params.get('property_id', None)
            forecast_type = request.query_params.get('forecast', None)
            today = datetime.now().date()

            month_names = {
                1: "January", 2: "February", 3: "March", 4: "April", 5: "May", 6: "June",
                7: "July", 8: "August", 9: "September", 10: "October", 11: "November", 12: "December"
            }

            try:
                selected_year = int(selected_year)
            except (ValueError, TypeError):
                return Response({"error": f"Invalid year format: {selected_year}"}, status=400)

            if selected_property:
                try:
                    selected_property = int(selected_property)
                except (ValueError, TypeError):
                    return Response({"error": f"Invalid property_id format: {selected_property}"}, status=400)

            # Get properties for dropdown
            properties = Property.objects.filter(user=request.user).values('id', 'address1', 'city')

            # Get years for dropdown
            years = (FinancialForecast.objects
                    .filter(account__user=request.user)
                    .annotate(year=ExtractYear('date'))
                    .values('year')
                    .distinct()
                    .order_by('-year')
                    .values_list('year', flat=True))
            years = [int(year) for year in years]
            if not years:
                years = [datetime.now().year]

            # Use dynamic account lists as in dashboard
            income_accounts = list(Account.objects.filter(
                user=request.user,
                account_type='income',
                is_system=True
            ).values_list('name', flat=True))
            expense_accounts = list(Account.objects.filter(
                user=request.user,
                account_type='expense',
                is_system=True
            ).values_list('name', flat=True))

            # Base query
            base_query = FinancialForecast.objects.filter(
                date__year=selected_year,
                account__user=request.user
            )

            if selected_property:
                base_query = base_query.filter(property_id=selected_property)

            # Apply forecast filtering
            if forecast_type:
                # For forecast views, only show forecasted values
                base_query = base_query.filter(
                    is_forecast=True,
                    forecast_id__is_default=True  # Only default forecasts
                )

                # Apply specific forecast type filtering
                if forecast_type == '5_year_forecast':
                    forecast_sources = [
                        'lease_forecast',
                        'insurance_forecast',
                        'property_tax_forecast',
                        'association_fee_forecast',
                        'service_forecast'
                    ]
                elif forecast_type == 'tax_forecast':
                    forecast_sources = ['property_tax_forecast']
                elif forecast_type == 'lease_only':
                    forecast_sources = ['lease_forecast']
                else:
                    forecast_sources = []

                if forecast_sources:
                    base_query = base_query.filter(source_type__in=forecast_sources)
            else:
                # For non-forecast views, show actual transactions and default forecasts
                base_query = base_query.filter(
                    Q(is_forecast=False, date__lte=today) |
                    Q(is_forecast=True, forecast_id__is_default=True)
                )

            # Prepare pl_data structure
            pl_data = {}
            for account in income_accounts:
                pl_data[account] = {
                    'type': 'Income',
                    'months': {month_names[i]: "0.00" for i in range(1, 13)},
                    'total': "0.00"
                }
            for account in expense_accounts:
                pl_data[account] = {
                    'type': 'Expense',
                    'months': {month_names[i]: "0.00" for i in range(1, 13)},
                    'total': "0.00"
                }

            # Calculate monthly totals for each account
            for account_name in pl_data.keys():
                monthly_data = base_query.filter(
                    account__name=account_name
                ).annotate(
                    month=ExtractMonth('date')
                ).values('month').annotate(
                    total=Case(
                        When(
                            account__account_type='income',
                            then=Coalesce(
                                Sum(F('credit_amount') - F('debit_amount')),
                                Value(0),
                                output_field=DecimalField(max_digits=12, decimal_places=2)
                            )
                        ),
                        When(
                            account__account_type='expense',
                            then=Coalesce(
                                Sum(F('debit_amount') - F('credit_amount')),
                                Value(0),
                                output_field=DecimalField(max_digits=12, decimal_places=2)
                            )
                        ),
                        default=Value(0),
                        output_field=DecimalField(max_digits=12, decimal_places=2)
                    )
                )

                account_total = 0
                for result in monthly_data:
                    month_num = result['month']
                    month_name = month_names[month_num]
                    amount = abs(float(result['total']))
                    pl_data[account_name]['months'][month_name] = f"{amount:.2f}"
                    account_total += amount
                pl_data[account_name]['total'] = f"{account_total:.2f}"

            # Calculate monthly totals
            monthly_totals = {
                'income': {month_names[i]: "0.00" for i in range(1, 13)},
                'expenses': {month_names[i]: "0.00" for i in range(1, 13)},
                'net': {month_names[i]: "0.00" for i in range(1, 13)}
            }
            total_income = 0
            total_expenses = 0

            # Calculate income totals
            for account_name, data in pl_data.items():
                if data['type'] == 'Income':
                    for month, amount in data['months'].items():
                        monthly_totals['income'][month] = f"{float(monthly_totals['income'][month]) + float(amount):.2f}"
                    total_income += float(data['total'])

            # Calculate expense totals
            for account_name, data in pl_data.items():
                if data['type'] == 'Expense':
                    for month, amount in data['months'].items():
                        monthly_totals['expenses'][month] = f"{float(monthly_totals['expenses'][month]) + float(amount):.2f}"
                    total_expenses += float(data['total'])

            # Calculate net totals
            for month in month_names.values():
                monthly_totals['net'][month] = f"{float(monthly_totals['income'][month]) - float(monthly_totals['expenses'][month]):.2f}"

            report_data = {
                'pl_data': pl_data,
                'monthly_totals': monthly_totals,
                'total_income': f"{total_income:.2f}",
                'total_expenses': f"{total_expenses:.2f}",
                'net_income': f"{total_income - total_expenses:.2f}",
                'properties': list(properties),
                'selected_property': selected_property,
                'years': years,
                'selected_year': selected_year,
                'income_accounts': income_accounts,
                'expense_accounts': expense_accounts,
                'forecast_type': forecast_type
            }

            serializer = ProfitLossReportSerializer(report_data)
            return Response(serializer.data)
        except Exception as e:
            import traceback
            traceback.print_exc()
            return Response({"error": f"An unexpected error occurred: {str(e)}"}, status=500)

    @action(detail=False, methods=['get'])
    def profit_loss_yearly(self, request):
        try:
            current_year = datetime.now().year
            selected_start_year = int(request.query_params.get('start_year', current_year))
            selected_end_year = int(request.query_params.get('end_year', current_year + 5))
            selected_property = request.query_params.get('property_id', None)
            forecast_type = request.query_params.get('forecast', None)
            today = datetime.now().date()

            if selected_property:
                try:
                    selected_property = int(selected_property)
                except (ValueError, TypeError):
                    return Response({"error": f"Invalid property_id format: {selected_property}"}, status=400)

            # Get properties for dropdown
            properties = Property.objects.filter(user=request.user).values('id', 'address1', 'city')

            # Get years for dropdown
            years = (FinancialForecast.objects
                    .filter(account__user=request.user)
                    .annotate(year=ExtractYear('date'))
                    .values('year')
                    .distinct()
                    .order_by('-year')
                    .values_list('year', flat=True))
            years = [int(year) for year in years]
            if not years:
                years = [datetime.now().year]

            display_years = list(range(selected_start_year, selected_end_year + 1))
            pl_data = {}
            yearly_totals = {
                'income': {year: 0 for year in display_years},
                'expenses': {year: 0 for year in display_years},
                'net': {year: 0 for year in display_years}
            }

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

            for year in display_years:
                # Initialize accounts for this year
                for acc_name in account_names:
                    if acc_name not in pl_data:
                        pl_data[acc_name] = {
                            'years': {y: 0 for y in display_years},
                            'total': 0
                        }

                base_query = FinancialForecast.objects.filter(
                    date__year=year,
                    account__user=request.user
                )

                if selected_property:
                    base_query = base_query.filter(property_id=selected_property)

                # Apply forecast filtering
                if forecast_type:
                    # For forecast views, only show forecasted values
                    base_query = base_query.filter(
                        is_forecast=True,
                        forecast_id__is_default=True  # Only default forecasts
                    )

                    # Apply specific forecast type filtering
                    if forecast_type == '5_year_forecast':
                        forecast_sources = [
                            'lease_forecast',
                            'insurance_forecast',
                            'property_tax_forecast',
                            'association_fee_forecast',
                            'service_forecast'
                        ]
                    elif forecast_type == 'tax_forecast':
                        forecast_sources = ['property_tax_forecast']
                    elif forecast_type == 'lease_only':
                        forecast_sources = ['lease_forecast']
                    else:
                        forecast_sources = []

                    if forecast_sources:
                        base_query = base_query.filter(source_type__in=forecast_sources)
                else:
                    # For non-forecast views, show actual transactions and default forecasts
                    base_query = base_query.filter(
                        Q(is_forecast=False, date__lte=today) |
                        Q(is_forecast=True, forecast_id__is_default=True)
                    )

                # Income (all income accounts)
                income = base_query.filter(
                    account__account_type='income'
                ).aggregate(
                    total=Coalesce(
                        Sum(F('credit_amount') - F('debit_amount')),
                        Value(0),
                        output_field=DecimalField(max_digits=12, decimal_places=2)
                    )
                )['total']
                pl_data['Income']['years'][year] = float(income)
                pl_data['Income']['total'] += float(income)
                yearly_totals['income'][year] = float(income)

                # Rental Income (specific to rental income account)
                rental_income = base_query.filter(
                    account__account_type='income',
                    account__name='Rental Income'
                ).aggregate(
                    total=Coalesce(
                        Sum(F('credit_amount') - F('debit_amount')),
                        Value(0),
                        output_field=DecimalField(max_digits=12, decimal_places=2)
                    )
                )['total']
                pl_data['Rental Income']['years'][year] = float(rental_income)
                pl_data['Rental Income']['total'] += float(rental_income)

                # Expenses by account name
                for acc_name in account_names:
                    if acc_name in ['Income', 'Rental Income']:
                        continue

                    expense = base_query.filter(
                        account__account_type='expense',
                        account__name=acc_name
                    ).aggregate(
                        total=Coalesce(
                            Sum(F('debit_amount') - F('credit_amount')),
                            Value(0),
                            output_field=DecimalField(max_digits=12, decimal_places=2)
                        )
                    )['total']
                    pl_data[acc_name]['years'][year] = float(expense)
                    pl_data[acc_name]['total'] += float(expense)
                    yearly_totals['expenses'][year] += float(expense)

                # Calculate net income
                yearly_totals['net'][year] = yearly_totals['income'][year] - yearly_totals['expenses'][year]

            total_income = sum(yearly_totals['income'].values())
            total_expenses = sum(yearly_totals['expenses'].values())
            net_income = total_income - total_expenses

            report_data = {
                'pl_data': pl_data,
                'yearly_totals': yearly_totals,
                'total_income': total_income,
                'total_expenses': total_expenses,
                'net_income': net_income,
                'display_years': display_years,
                'properties': list(properties),
                'selected_property': selected_property,
                'years': years,
                'forecast_type': forecast_type
            }

            serializer = ProfitLossYearlyReportSerializer(report_data)
            return Response(serializer.data)
        except Exception as e:
            print(f"ERROR: Unhandled exception in profit_loss_yearly: {e}")
            import traceback
            traceback.print_exc()
            return Response({"error": f"An unexpected error occurred: {str(e)}"}, status=500)

    @action(detail=False, methods=['get'])
    def profit_loss_drill(self, request):
        try:
            current_year = datetime.now().year
            selected_start_year = int(request.query_params.get('start_year', current_year))
            selected_end_year = int(request.query_params.get('end_year', current_year + 5))
            selected_property = request.query_params.get('property_id', None)
            forecast_type = request.query_params.get('forecast', None)
            today = datetime.now().date()

            if selected_property:
                try:
                    selected_property = int(selected_property)
                except (ValueError, TypeError):
                    return Response({"error": f"Invalid property_id format: {selected_property}"}, status=400)

            # Get properties for dropdown
            properties = Property.objects.filter(user=request.user).values('id', 'address1', 'city')

            # Get years for dropdown
            years = (FinancialForecast.objects
                    .filter(account__user=request.user)
                    .annotate(year=ExtractYear('date'))
                    .values('year')
                    .distinct()
                    .order_by('-year')
                    .values_list('year', flat=True))
            years = [int(year) for year in years]
            if not years:
                years = [datetime.now().year]

            display_years = list(range(selected_start_year, selected_end_year + 1))

            # Get all accounts
            income_accounts = Account.objects.filter(
                user=request.user,
                account_type='income',
                is_system=True
            ).values_list('name', flat=True)

            expense_accounts = Account.objects.filter(
                user=request.user,
                account_type='expense',
                is_system=True
            ).values_list('name', flat=True)

            # Base query
            base_query = FinancialForecast.objects.filter(
                date__year__range=(selected_start_year, selected_end_year),
                account__user=request.user
            )

            if selected_property:
                base_query = base_query.filter(property_id=selected_property)

            # Apply forecast filtering
            if forecast_type:
                # For forecast views, only show forecasted values
                base_query = base_query.filter(
                    is_forecast=True,
                    forecast_id__is_default=True  # Only default forecasts
                )

                # Apply specific forecast type filtering
                if forecast_type == '5_year_forecast':
                    forecast_sources = [
                        'lease_forecast',
                        'insurance_forecast',
                        'property_tax_forecast',
                        'association_fee_forecast',
                        'service_forecast'
                    ]
                elif forecast_type == 'tax_forecast':
                    forecast_sources = ['property_tax_forecast']
                elif forecast_type == 'lease_only':
                    forecast_sources = ['lease_forecast']
                else:
                    forecast_sources = []

                if forecast_sources:
                    base_query = base_query.filter(source_type__in=forecast_sources)
            else:
                # For non-forecast views, show actual transactions and default forecasts
                base_query = base_query.filter(
                    Q(is_forecast=False, date__lte=today) |
                    Q(is_forecast=True, forecast_id__is_default=True)
                )

            # Get summary data
            summary_query = base_query.annotate(
                year=ExtractYear('date')
            ).values(
                'account__name',
                'account__account_type',
                'year'
            ).annotate(
                total=Case(
                    When(
                        account__account_type='income',
                        then=Coalesce(
                            Sum(F('credit_amount') - F('debit_amount')),
                            Value(0),
                            output_field=DecimalField(max_digits=12, decimal_places=2)
                        )
                    ),
                    When(
                        account__account_type='expense',
                        then=Coalesce(
                            Sum(F('debit_amount') - F('credit_amount')),
                            Value(0),
                            output_field=DecimalField(max_digits=12, decimal_places=2)
                        )
                    ),
                    default=Value(0),
                    output_field=DecimalField(max_digits=12, decimal_places=2)
                )
            )

            # Get detail data
            detail_query = base_query.select_related(
                'account',
                'property'
            ).annotate(
                year=ExtractYear('date')
            ).values(
                'account__name',
                'account__account_type',
                'property__address1',
                'property__city',
                'source_type',
                'year'
            ).annotate(
                total=Case(
                    When(
                        account__account_type='income',
                        then=Coalesce(
                            Sum(F('credit_amount') - F('debit_amount')),
                            Value(0),
                            output_field=DecimalField(max_digits=12, decimal_places=2)
                        )
                    ),
                    When(
                        account__account_type='expense',
                        then=Coalesce(
                            Sum(F('debit_amount') - F('credit_amount')),
                            Value(0),
                            output_field=DecimalField(max_digits=12, decimal_places=2)
                        )
                    ),
                    default=Value(0),
                    output_field=DecimalField(max_digits=12, decimal_places=2)
                )
            ).order_by(
                'account__name',
                'property__address1',
                'source_type'
            )

            # Initialize data structures
            pl_data = {}
            yearly_totals = {
                'income': {year: "0.00" for year in display_years},
                'expenses': {year: "0.00" for year in display_years},
                'net': {year: "0.00" for year in display_years}
            }

            # Process summary data
            for result in summary_query:
                account_name = result['account__name']
                account_type = result['account__account_type']
                year = int(result['year'])
                amount = abs(float(result['total']))

                if account_name not in pl_data:
                    pl_data[account_name] = {
                        'years': {y: "0.00" for y in display_years},
                        'total': "0.00",
                        'details': []
                    }

                pl_data[account_name]['years'][year] = f"{amount:.2f}"
                pl_data[account_name]['total'] = f"{float(pl_data[account_name]['total']) + amount:.2f}"

                if account_type == 'income':
                    yearly_totals['income'][year] = f"{float(yearly_totals['income'][year]) + amount:.2f}"
                elif account_type == 'expense':
                    yearly_totals['expenses'][year] = f"{float(yearly_totals['expenses'][year]) + amount:.2f}"

            # Process detail data
            for detail in detail_query:
                account_name = detail['account__name']
                account_type = detail['account__account_type']
                year = int(detail['year'])
                property_key = f"{detail['property__address1']}, {detail['property__city']}"
                source_type = detail['source_type'].replace('_forecast', '').title()
                amount = abs(float(detail['total']))

                if account_name not in pl_data:
                    continue

                # Find or create detail row
                detail_row = None
                for existing_row in pl_data[account_name]['details']:
                    if existing_row['property'] == property_key and existing_row['forecast_type'] == source_type:
                        detail_row = existing_row
                        break

                if detail_row is None:
                    detail_row = {
                        'property': property_key,
                        'forecast_type': source_type,
                        'years': {y: "0.00" for y in display_years},
                        'total': "0.00"
                    }
                    pl_data[account_name]['details'].append(detail_row)

                detail_row['years'][year] = f"{amount:.2f}"
                detail_row['total'] = f"{float(detail_row['total']) + amount:.2f}"

            # Calculate net income for each year
            for year in display_years:
                yearly_totals['net'][year] = f"{float(yearly_totals['income'][year]) - float(yearly_totals['expenses'][year]):.2f}"

            total_income = sum(float(val) for val in yearly_totals['income'].values())
            total_expenses = sum(float(val) for val in yearly_totals['expenses'].values())
            net_income = total_income - total_expenses

            report_data = {
                'pl_data': pl_data,
                'yearly_totals': yearly_totals,
                'total_income': f"{total_income:.2f}",
                'total_expenses': f"{total_expenses:.2f}",
                'net_income': f"{net_income:.2f}",
                'display_years': display_years,
                'properties': list(properties),
                'selected_property': selected_property,
                'years': years,
                'forecast_type': forecast_type
            }

            serializer = ProfitLossDrillReportSerializer(report_data)
            return Response(serializer.data)
        except Exception as e:
            print(f"ERROR: Unhandled exception in profit_loss_drill: {e}")
            import traceback
            traceback.print_exc()
            return Response({"error": f"An unexpected error occurred: {str(e)}"}, status=500)

    @action(detail=False, methods=['get'])
    def budget_actual(self, request):
        try:
            return Response({
                'message': 'Budget vs Actual report endpoint',
                'status': 'under_development'
            })
        except Exception as e:
            print(f"ERROR: Unhandled exception in budget_actual: {e}")
            import traceback
            traceback.print_exc()
            return Response({"error": f"An unexpected error occurred: {str(e)}"}, status=500)

    @action(detail=False, methods=['get'])
    def profit_loss_by_forecast(self, request):
        try:
            selected_year = request.query_params.get('year', datetime.now().year)
            selected_property = request.query_params.get('property_id', None)
            forecast_id = request.query_params.get('forecast_id')

            if not forecast_id:
                return Response({"error": "forecast_id is required"}, status=400)

            # Get the forecast
            forecast = Forecast.objects.filter(id=forecast_id, user=request.user).first()
            if not forecast:
                return Response({"error": "Forecast not found"}, status=404)

            month_names = {
                1: "January", 2: "February", 3: "March", 4: "April", 5: "May", 6: "June",
                7: "July", 8: "August", 9: "September", 10: "October", 11: "November", 12: "December"
            }

            try:
                selected_year = int(selected_year)
            except (ValueError, TypeError):
                return Response({"error": f"Invalid year format: {selected_year}"}, status=400)

            if selected_property:
                try:
                    selected_property = int(selected_property)
                except (ValueError, TypeError):
                    return Response({"error": f"Invalid property_id format: {selected_property}"}, status=400)

            # Get properties for dropdown
            properties = Property.objects.filter(user=request.user).values('id', 'address1', 'city')

            # Get years for dropdown
            years = (FinancialForecast.objects
                    .filter(account__user=request.user)
                    .annotate(year=ExtractYear('date'))
                    .values('year')
                    .distinct()
                    .order_by('-year')
                    .values_list('year', flat=True))
            years = [int(year) for year in years]
            if not years:
                years = [datetime.now().year]

            # Use dynamic account lists as in dashboard
            income_accounts = list(Account.objects.filter(
                user=request.user,
                account_type='income',
                is_system=True
            ).values_list('name', flat=True))
            expense_accounts = list(Account.objects.filter(
                user=request.user,
                account_type='expense',
                is_system=True
            ).values_list('name', flat=True))

            # Base query
            base_query = FinancialForecast.objects.filter(
                date__year=selected_year,
                account__user=request.user,
                forecast_id=forecast_id,  # Filter by specific forecast ID
                is_forecast=True  # Only show forecasted values
            )

            if selected_property:
                base_query = base_query.filter(property_id=selected_property)

            # Prepare pl_data structure
            pl_data = {}
            for account in income_accounts:
                pl_data[account] = {
                    'type': 'Income',
                    'months': {month_names[i]: "0.00" for i in range(1, 13)},
                    'total': "0.00"
                }
            for account in expense_accounts:
                pl_data[account] = {
                    'type': 'Expense',
                    'months': {month_names[i]: "0.00" for i in range(1, 13)},
                    'total': "0.00"
                }

            # Calculate monthly totals for each account
            for account_name in pl_data.keys():
                monthly_data = base_query.filter(
                    account__name=account_name
                ).annotate(
                    month=ExtractMonth('date')
                ).values('month').annotate(
                    total=Case(
                        When(
                            account__account_type='income',
                            then=Coalesce(
                                Sum(F('credit_amount') - F('debit_amount')),
                                Value(0),
                                output_field=DecimalField(max_digits=12, decimal_places=2)
                            )
                        ),
                        When(
                            account__account_type='expense',
                            then=Coalesce(
                                Sum(F('debit_amount') - F('credit_amount')),
                                Value(0),
                                output_field=DecimalField(max_digits=12, decimal_places=2)
                            )
                        ),
                        default=Value(0),
                        output_field=DecimalField(max_digits=12, decimal_places=2)
                    )
                )

                account_total = 0
                for result in monthly_data:
                    month_num = result['month']
                    month_name = month_names[month_num]
                    amount = abs(float(result['total']))
                    pl_data[account_name]['months'][month_name] = f"{amount:.2f}"
                    account_total += amount
                pl_data[account_name]['total'] = f"{account_total:.2f}"

            # Calculate monthly totals
            monthly_totals = {
                'income': {month_names[i]: "0.00" for i in range(1, 13)},
                'expenses': {month_names[i]: "0.00" for i in range(1, 13)},
                'net': {month_names[i]: "0.00" for i in range(1, 13)}
            }
            total_income = 0
            total_expenses = 0

            # Calculate income totals
            for account_name, data in pl_data.items():
                if data['type'] == 'Income':
                    for month, amount in data['months'].items():
                        monthly_totals['income'][month] = f"{float(monthly_totals['income'][month]) + float(amount):.2f}"
                    total_income += float(data['total'])

            # Calculate expense totals
            for account_name, data in pl_data.items():
                if data['type'] == 'Expense':
                    for month, amount in data['months'].items():
                        monthly_totals['expenses'][month] = f"{float(monthly_totals['expenses'][month]) + float(amount):.2f}"
                    total_expenses += float(data['total'])

            # Calculate net totals
            for month in month_names.values():
                monthly_totals['net'][month] = f"{float(monthly_totals['income'][month]) - float(monthly_totals['expenses'][month]):.2f}"

            report_data = {
                'pl_data': pl_data,
                'monthly_totals': monthly_totals,
                'total_income': f"{total_income:.2f}",
                'total_expenses': f"{total_expenses:.2f}",
                'net_income': f"{total_income - total_expenses:.2f}",
                'properties': list(properties),
                'selected_property': selected_property,
                'years': years,
                'selected_year': selected_year,
                'income_accounts': income_accounts,
                'expense_accounts': expense_accounts,
                'forecast_id': forecast_id,
                'forecast_name': forecast.name if forecast else None
            }

            serializer = ProfitLossReportSerializer(report_data)
            return Response(serializer.data)
        except Exception as e:
            import traceback
            traceback.print_exc()
            return Response({"error": f"An unexpected error occurred: {str(e)}"}, status=500)
