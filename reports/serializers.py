from rest_framework import serializers
from decimal import Decimal

class MonthlyAmountSerializer(serializers.Serializer):
    month = serializers.IntegerField()
    amount = serializers.DecimalField(max_digits=10, decimal_places=2)

class AccountDetailSerializer(serializers.Serializer):
    type = serializers.CharField()
    months = serializers.DictField(child=serializers.DecimalField(max_digits=10, decimal_places=2))
    total = serializers.DecimalField(max_digits=10, decimal_places=2)

class MonthlyTotalsSerializer(serializers.Serializer):
    income = serializers.DictField(child=serializers.DecimalField(max_digits=10, decimal_places=2))
    expenses = serializers.DictField(child=serializers.DecimalField(max_digits=10, decimal_places=2))
    net = serializers.DictField(child=serializers.DecimalField(max_digits=10, decimal_places=2))

class ProfitLossReportSerializer(serializers.Serializer):
    pl_data = serializers.DictField(child=AccountDetailSerializer())
    monthly_totals = MonthlyTotalsSerializer()
    total_income = serializers.DecimalField(max_digits=10, decimal_places=2)
    total_expenses = serializers.DecimalField(max_digits=10, decimal_places=2)
    net_income = serializers.DecimalField(max_digits=10, decimal_places=2)

class YearlyAccountDetailSerializer(serializers.Serializer):
    years = serializers.DictField(child=serializers.DecimalField(max_digits=10, decimal_places=2))
    total = serializers.DecimalField(max_digits=10, decimal_places=2)

class YearlyTotalsSerializer(serializers.Serializer):
    income = serializers.DictField(child=serializers.DecimalField(max_digits=10, decimal_places=2))
    expenses = serializers.DictField(child=serializers.DecimalField(max_digits=10, decimal_places=2))
    net = serializers.DictField(child=serializers.DecimalField(max_digits=10, decimal_places=2))

class ProfitLossYearlyReportSerializer(serializers.Serializer):
    pl_data = serializers.DictField(child=YearlyAccountDetailSerializer())
    yearly_totals = YearlyTotalsSerializer()
    total_income = serializers.DecimalField(max_digits=10, decimal_places=2)
    total_expenses = serializers.DecimalField(max_digits=10, decimal_places=2)
    net_income = serializers.DecimalField(max_digits=10, decimal_places=2)
    display_years = serializers.ListField(child=serializers.IntegerField())

class DetailRowSerializer(serializers.Serializer):
    property = serializers.CharField()
    forecast_type = serializers.CharField()
    years = serializers.DictField(child=serializers.DecimalField(max_digits=10, decimal_places=2))
    total = serializers.DecimalField(max_digits=10, decimal_places=2)

class DrillAccountDetailSerializer(serializers.Serializer):
    years = serializers.DictField(child=serializers.DecimalField(max_digits=10, decimal_places=2))
    total = serializers.DecimalField(max_digits=10, decimal_places=2)
    details = serializers.ListField(child=DetailRowSerializer())

class ProfitLossDrillReportSerializer(serializers.Serializer):
    pl_data = serializers.DictField(child=DrillAccountDetailSerializer())
    yearly_totals = YearlyTotalsSerializer()
    total_income = serializers.DecimalField(max_digits=10, decimal_places=2)
    total_expenses = serializers.DecimalField(max_digits=10, decimal_places=2)
    net_income = serializers.DecimalField(max_digits=10, decimal_places=2)
    display_years = serializers.ListField(child=serializers.IntegerField())
