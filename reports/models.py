from django.db import models
from django.db.models import Sum, F, Q, Case, When, Value, CharField
from django.db.models.functions import ExtractYear, ExtractMonth
from datetime import datetime
from decimal import Decimal
from auth_app.models import AllUser as User
from property.models import Property
from finance.models import Account, AccountRole, FinancialForecast
from lease.models import Lease, LeaseForecast
from insurance.models import Insurance, InsuranceForecast
from property_taxes.models import PropertyTax, PropertyTaxForecast
from association.models import AssociationFee, AssociationFeeForecast
from services.models import Service, ServiceForecast

class ReportManager:
    @staticmethod
    def get_profit_loss_data(user, year=None, property_id=None):
        if year is None:
            year = datetime.now().year

        income_accounts = Account.objects.filter(
            user=user,
            account_type='income',
            is_system=True
        ).values_list('name', flat=True)

        expense_accounts = Account.objects.filter(
            user=user,
            account_type='expense',
            is_system=True
        ).values_list('name', flat=True)

        query = FinancialForecast.objects.filter(
            date__year=year,
            account__user=user,
            account__name__in=list(income_accounts) + list(expense_accounts)
        ).annotate(
            month=ExtractMonth('date')
        ).values(
            'account__name',
            'month'
        ).annotate(
            net_amount=Sum(F('credit_amount') - F('debit_amount'))
        )

        if property_id:
            query = query.filter(property_id=property_id)

        results = query.all()

        pl_data = {}
        for result in results:
            account_name = result['account__name']
            if account_name not in pl_data:
                pl_data[account_name] = {
                    'type': 'Income' if account_name in income_accounts else 'Expense',
                    'months': {i: Decimal('0') for i in range(1, 13)},
                    'total': Decimal('0')
                }
            pl_data[account_name]['months'][result['month']] = abs(result['net_amount'])
            pl_data[account_name]['total'] += result['net_amount']

        monthly_totals = {
            'income': {i: Decimal('0') for i in range(1, 13)},
            'expenses': {i: Decimal('0') for i in range(1, 13)},
            'net': {i: Decimal('0') for i in range(1, 13)}
        }
        total_income = Decimal('0')
        total_expenses = Decimal('0')

        for account, data in pl_data.items():
            if account in income_accounts:
                for month, amount in data['months'].items():
                    monthly_totals['income'][month] += abs(amount)
                total_income += abs(data['total'])

        for account, data in pl_data.items():
            if account in expense_accounts:
                for month, amount in data['months'].items():
                    monthly_totals['expenses'][month] += abs(amount)
                total_expenses += abs(data['total'])

        for month in range(1, 13):
            monthly_totals['net'][month] = monthly_totals['income'][month] - monthly_totals['expenses'][month]

        return {
            'pl_data': pl_data,
            'monthly_totals': monthly_totals,
            'total_income': total_income,
            'total_expenses': total_expenses,
            'net_income': total_income - total_expenses
        }

    @staticmethod
    def get_profit_loss_yearly_data(user, start_year=None, end_year=None, property_id=None):
        if start_year is None:
            start_year = datetime.now().year
        if end_year is None:
            end_year = start_year + 5

        income_accounts = Account.objects.filter(
            user=user,
            account_type='income',
            is_system=True
        ).values_list('name', flat=True)

        expense_accounts = Account.objects.filter(
            user=user,
            account_type='expense',
            is_system=True
        ).values_list('name', flat=True)

        query = FinancialForecast.objects.filter(
            date__year__range=(start_year, end_year),
            account__user=user,
            account__name__in=list(income_accounts) + list(expense_accounts)
        ).annotate(
            year=ExtractYear('date')
        ).values(
            'account__name',
            'year'
        ).annotate(
            net_amount=Sum(F('credit_amount') - F('debit_amount'))
        )

        if property_id:
            query = query.filter(property_id=property_id)

        results = query.all()

        display_years = list(range(start_year, end_year + 1))
        pl_data = {}
        yearly_totals = {
            'income': {year: Decimal('0') for year in display_years},
            'expenses': {year: Decimal('0') for year in display_years},
            'net': {year: Decimal('0') for year in display_years}
        }

        for result in results:
            account = result['account__name']
            year = int(result['year'])
            
            if account not in pl_data:
                pl_data[account] = {
                    'years': {year: Decimal('0') for year in display_years},
                    'total': Decimal('0')
                }
            
            amount = abs(result['net_amount'])
            pl_data[account]['years'][year] = amount
            pl_data[account]['total'] += amount
            
            if account in income_accounts:
                yearly_totals['income'][year] += amount
            elif account in expense_accounts:
                yearly_totals['expenses'][year] += amount

        for year in display_years:
            yearly_totals['net'][year] = yearly_totals['income'][year] - yearly_totals['expenses'][year]

        total_income = sum(yearly_totals['income'].values())
        total_expenses = sum(yearly_totals['expenses'].values())
        net_income = total_income - total_expenses

        return {
            'pl_data': pl_data,
            'yearly_totals': yearly_totals,
            'total_income': total_income,
            'total_expenses': total_expenses,
            'net_income': net_income,
            'display_years': display_years
        }

    @staticmethod
    def get_profit_loss_drill_data(user, start_year=None, end_year=None, property_id=None):
        if start_year is None:
            start_year = datetime.now().year
        if end_year is None:
            end_year = start_year + 5

        income_accounts = Account.objects.filter(
            user=user,
            account_type='income',
            is_system=True
        ).values_list('name', flat=True)

        expense_accounts = Account.objects.filter(
            user=user,
            account_type='expense',
            is_system=True
        ).values_list('name', flat=True)

        summary_query = FinancialForecast.objects.filter(
            date__year__range=(start_year, end_year),
            account__user=user,
            account__name__in=list(income_accounts) + list(expense_accounts)
        ).annotate(
            year=ExtractYear('date')
        ).values(
            'account__name',
            'year'
        ).annotate(
            net_amount=Sum(F('credit_amount') - F('debit_amount'))
        )

        if property_id:
            summary_query = summary_query.filter(property_id=property_id)

        summary_results = summary_query.all()

        detail_query = FinancialForecast.objects.filter(
            date__year__range=(start_year, end_year),
            account__user=user,
            account__name__in=list(income_accounts) + list(expense_accounts)
        ).select_related(
            'account',
            'property',
            'lease_forecast',
            'insurance_forecast',
            'property_tax_forecast',
            'association_fee_forecast',
            'service_forecast'
        ).annotate(
            year=ExtractYear('date'),
            forecast_type=Case(
                When(lease_forecast__isnull=False, then=Value('Lease')),
                When(insurance_forecast__isnull=False, then=Value('Insurance')),
                When(property_tax_forecast__isnull=False, then=Value('Property Tax')),
                When(association_fee_forecast__isnull=False, then=Value('Association Fee')),
                When(service_forecast__isnull=False, then=Value('Service')),
                default=Value('Other'),
                output_field=CharField()
            )
        ).values(
            'account__name',
            'property__address1',
            'property__city',
            'forecast_type',
            'year'
        ).annotate(
            amount=Sum(F('credit_amount') - F('debit_amount'))
        ).order_by(
            'account__name',
            'property__address1',
            'forecast_type'
        )

        if property_id:
            detail_query = detail_query.filter(property_id=property_id)

        detail_results = detail_query.all()

        display_years = list(range(start_year, end_year + 1))
        pl_data = {}
        yearly_totals = {
            'income': {year: Decimal('0') for year in display_years},
            'expenses': {year: Decimal('0') for year in display_years},
            'net': {year: Decimal('0') for year in display_years}
        }

        for result in summary_results:
            account = result['account__name']
            year = int(result['year'])
            
            if account not in pl_data:
                pl_data[account] = {
                    'years': {year: Decimal('0') for year in display_years},
                    'total': Decimal('0'),
                    'details': []
                }
            
            amount = abs(result['net_amount'])
            pl_data[account]['years'][year] = amount
            pl_data[account]['total'] += amount
            
            if account in income_accounts:
                yearly_totals['income'][year] += amount
            elif account in expense_accounts:
                yearly_totals['expenses'][year] += amount

        for detail in detail_results:
            account = detail['account__name']
            year = int(detail['year'])
            property_key = f"{detail['property__address1']}, {detail['property__city']}"
            forecast_type = detail['forecast_type']
            
            detail_key = f"{property_key}|{forecast_type}"
            
            detail_row = None
            for existing_row in pl_data[account]['details']:
                if existing_row['property'] == property_key and existing_row['forecast_type'] == forecast_type:
                    detail_row = existing_row
                    break
            
            if detail_row is None:
                detail_row = {
                    'property': property_key,
                    'forecast_type': forecast_type,
                    'years': {year: Decimal('0') for year in display_years},
                    'total': Decimal('0')
                }
                pl_data[account]['details'].append(detail_row)
            
            detail_row['years'][year] = abs(detail['amount'])
            detail_row['total'] += abs(detail['amount'])

        for year in display_years:
            yearly_totals['net'][year] = yearly_totals['income'][year] - yearly_totals['expenses'][year]

        total_income = sum(yearly_totals['income'].values())
        total_expenses = abs(sum(yearly_totals['expenses'].values()))
        net_income = total_income - total_expenses

        return {
            'pl_data': pl_data,
            'yearly_totals': yearly_totals,
            'total_income': total_income,
            'total_expenses': total_expenses,
            'net_income': net_income,
            'display_years': display_years
        }