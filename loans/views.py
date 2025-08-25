from rest_framework import viewsets, status
from rest_framework.decorators import action
from rest_framework.response import Response
from rest_framework.permissions import IsAuthenticated
from django.db.models import Sum
from django.core.exceptions import ValidationError
from django.http import HttpResponse
import csv
from io import StringIO
from .models import MultiPropertyLoan, MultiPropertyLoanAllocation, AmortizationEntry
from .serializers import (
    MultiPropertyLoanSerializer,
    MultiPropertyLoanAllocationSerializer,
    AmortizationEntrySerializer,
    LoanListSerializer,
    LoanFrontendDetailSerializer
)
from property.models import Property
import logging
from django.db import models
from rest_framework import serializers
from filesystem.models import FileSystem
from rest_framework.parsers import MultiPartParser, FormParser, JSONParser
from finance.models import FinancialForecast, Account, AccountRole

logger = logging.getLogger(__name__)

class MultiPropertyLoanViewSet(viewsets.ModelViewSet):
    serializer_class = MultiPropertyLoanSerializer
    permission_classes = [IsAuthenticated]
    parser_classes = (MultiPartParser, FormParser, JSONParser)

    def get_queryset(self):
        return MultiPropertyLoan.objects.filter(user=self.request.user)

    def destroy(self, request, *args, **kwargs):
        instance = self.get_object()
        self.perform_destroy(instance)
        return Response({'message': 'Loan deleted successfully'}, status=status.HTTP_200_OK)

    def create(self, request, *args, **kwargs):
        try:
            logger.info(f"Creating loan with data: {request.data}")

            # Accept all fields from form data
            data = request.data.copy()
            
            # Handle allocations properly
            allocations_value = data.get('allocations', [])
            if isinstance(allocations_value, str):
                import json
                try:
                    allocations_list = json.loads(allocations_value)
                    # Ensure the allocations field is properly processed
                    if not allocations_list and allocations_value.strip():
                        # Try again with possible JSON string formatting issues
                        allocations_value = allocations_value.replace("'", '"')
                        allocations_list = json.loads(allocations_value)
                except Exception as e:
                    logger.error(f"Error parsing allocations JSON: {str(e)}")
                    allocations_list = []
            elif isinstance(allocations_value, list):
                allocations_list = allocations_value
            else:
                allocations_list = []
            
            # Make sure allocations list is not empty to pass validation
            if not allocations_list:
                return Response(
                    {"error": {"allocations": ["This field is required."]}},
                    status=status.HTTP_400_BAD_REQUEST
                )

            # Handle file uploads (optional)
            files = request.FILES.getlist('document_files')
            file_ids = []
            for file in files:
                file_record = FileSystem.objects.create(
                    user=request.user,
                    file_name=file.name,
                    file_type=file.content_type,
                    file_size=file.size,
                    file_path=file,  # S3 upload via FileSystem model
                    object_type='loan',
                    document_subtype='other'
                )
                file_ids.append(file_record.id)

            # Allow document_files to be set by ID as well
            document_files_ids = data.get('document_files', [])
            if isinstance(document_files_ids, str):
                import json
                try:
                    document_files_ids = json.loads(document_files_ids)
                except Exception:
                    document_files_ids = []
            if isinstance(document_files_ids, list):
                file_ids.extend(document_files_ids)

            # Build a plain dict for the serializer
            serializer_data = {
                'loan_amount': data.get('loan_amount'),
                'interest_rate': data.get('interest_rate'),
                'start_date': data.get('start_date'),
                'term_years': data.get('term_years'),
                'lender_name': data.get('lender_name'),
                'allocations': allocations_list,
            }
            # Add optional fields if present
            if 'description' in data:
                serializer_data['description'] = data.get('description')
            if file_ids:
                serializer_data['document_files'] = file_ids

            # Validate property ownership
            property_ids = [alloc.get('property_id') for alloc in allocations_list if isinstance(alloc, dict) and 'property_id' in alloc]
            if not property_ids:
                return Response(
                    {"error": {"allocations": ["Invalid allocation data. Each allocation must include a property_id."]}},
                    status=status.HTTP_400_BAD_REQUEST
                )
                
            user_properties = Property.objects.filter(
                id__in=property_ids,
                user=request.user
            ).values_list('id', flat=True)

            if len(user_properties) != len(property_ids):
                return Response(
                    {"error": "One or more properties do not belong to the user"},
                    status=status.HTTP_400_BAD_REQUEST
                )

            # Log the serializer data for debugging
            logger.info(f"Serializer data before validation: {serializer_data}")
            
            serializer = self.get_serializer(data=serializer_data)
            if not serializer.is_valid():
                logger.error(f"Serializer validation errors: {serializer.errors}")
                return Response(
                    {"error": serializer.errors},
                    status=status.HTTP_400_BAD_REQUEST
                )

            # Save the loan
            try:
                loan = serializer.save(user=self.request.user)
                if file_ids:
                    loan.document_files.set(file_ids)
                if loan.id:
                    loan.generate_amortization_schedule()

                    # --- Generate FinancialForecast for interest expense ---
                    for allocation in loan.allocations.all():
                        schedule = allocation.get_property_amortization_schedule()
                        # Ensure required accounts exist
                        Account.ensure_required_accounts_exist(self.request.user.id)
                        accounts = Account.validate_required_accounts(self.request.user.id, [AccountRole.CASH, AccountRole.INTEREST_EXPENSE])
                        for payment in schedule:
                            interest = payment['interest_paid']
                            if interest > 0:
                                FinancialForecast.objects.create(
                                    date=payment['payment_date'],
                                    description=f"Loan interest payment for {loan.lender_name}",
                                    debit_amount=interest,
                                    credit_amount=0,
                                    account=accounts[AccountRole.INTEREST_EXPENSE],
                                    property=allocation.property,
                                    source_type='loan',
                                    source_id=loan.id
                                )
                                FinancialForecast.objects.create(
                                    date=payment['payment_date'],
                                    description=f"Loan interest payment for {loan.lender_name}",
                                    debit_amount=0,
                                    credit_amount=interest,
                                    account=accounts[AccountRole.CASH],
                                    property=allocation.property,
                                    source_type='loan',
                                    source_id=loan.id
                                )
                return Response(
                    self.get_serializer(loan).data,
                    status=status.HTTP_201_CREATED
                )
            except Exception as e:
                logger.error(f"Error saving loan: {str(e)}", exc_info=True)
                return Response(
                    {"error": "Failed to create loan. Please try again."},
                    status=status.HTTP_500_INTERNAL_SERVER_ERROR
                )

        except Exception as e:
            logger.error(f"Error in loan creation: {str(e)}", exc_info=True)
            return Response(
                {"error": "An unexpected error occurred"},
                status=status.HTTP_500_INTERNAL_SERVER_ERROR
            )

    def perform_create(self, serializer):
        try:
            loan = serializer.save(user=self.request.user)
            if loan.id:
                loan.generate_amortization_schedule()
            return loan
        except Exception as e:
            logger.error(f"Error in perform_create: {str(e)}", exc_info=True)
            raise

    @action(detail=True)
    def allocation_summary(self, request, pk=None):
        loan = self.get_object()
        summary = loan.get_allocation_summary()
        return Response({
            'allocation_summary': summary
        })

    @action(detail=True, methods=['post'])
    def regenerate_schedule(self, request, pk=None):
        loan = self.get_object()
        AmortizationEntry.objects.filter(
            loan_type='loan',
            loan_id=loan.id
        ).delete()
        loan.generate_amortization_schedule()
        return Response({'status': 'Amortization schedule regenerated'})

    @action(detail=True)
    def schedule(self, request, pk=None):
        loan = self.get_object()
        schedule = loan.get_master_amortization_schedule()
        return Response(schedule)

    @action(detail=True, url_path='schedule/(?P<property_id>[^/.]+)')
    def property_schedule(self, request, pk=None, property_id=None):
        loan = self.get_object()
        try:
            schedule = loan.get_property_amortization_schedule(property_id)
            return Response(schedule)
        except ValueError as e:
            return Response({'error': str(e)}, status=status.HTTP_400_BAD_REQUEST)

    @action(detail=True, url_path='download/(?P<property_id>[^/.]+)')
    def download_property_schedule(self, request, pk=None, property_id=None):
        loan = self.get_object()
        try:
            schedule = loan.get_property_amortization_schedule(property_id)

            output = StringIO()
            writer = csv.writer(output)
            writer.writerow(['Payment #', 'Date', 'Payment Amount', 'Principal',
                           'Interest', 'Remaining Balance', 'Allocation %'])

            for payment in schedule:
                writer.writerow([
                    payment['payment_number'],
                    payment['payment_date'].strftime('%Y-%m-%d'),
                    f"${payment['payment_amount']:.2f}",
                    f"${payment['principal_paid']:.2f}",
                    f"${payment['interest_paid']:.2f}",
                    f"${payment['remaining_balance']:.2f}",
                    f"{payment['allocation_percentage']}%"
                ])

            output.seek(0)
            response = HttpResponse(output.getvalue(), content_type='text/csv')
            response['Content-Disposition'] = f'attachment; filename="loan_{pk}_property_{property_id}_schedule.csv"'
            return response
        except ValueError as e:
            return Response({'error': str(e)}, status=status.HTTP_400_BAD_REQUEST)

    @action(detail=True, url_path='download/full')
    def download_full_schedule(self, request, pk=None):
        loan = self.get_object()
        try:
            schedule = loan.get_master_amortization_schedule()

            output = StringIO()
            writer = csv.writer(output)
            writer.writerow(['Payment #', 'Date', 'Payment Amount', 'Principal',
                           'Interest', 'Remaining Balance'])

            for payment in schedule:
                writer.writerow([
                    payment['payment_number'],
                    payment['payment_date'].strftime('%Y-%m-%d'),
                    f"${payment['payment_amount']:.2f}",
                    f"${payment['principal_paid']:.2f}",
                    f"${payment['interest_paid']:.2f}",
                    f"${payment['remaining_balance']:.2f}"
                ])

            output.seek(0)
            response = HttpResponse(output.getvalue(), content_type='text/csv')
            response['Content-Disposition'] = f'attachment; filename="loan_{pk}_full_schedule.csv"'
            return response
        except ValueError as e:
            return Response({'error': str(e)}, status=status.HTTP_400_BAD_REQUEST)

    def get_serializer_class(self):
        # Use the same serializer for both list and retrieve
        if self.action in ['list', 'retrieve']:
            return LoanFrontendDetailSerializer
        return MultiPropertyLoanSerializer

class MultiPropertyLoanAllocationViewSet(viewsets.ModelViewSet):
    serializer_class = MultiPropertyLoanAllocationSerializer
    permission_classes = [IsAuthenticated]

    def get_queryset(self):
        queryset = MultiPropertyLoanAllocation.objects.filter(
            loan__user=self.request.user
        )
        logger.info(f"User {self.request.user.id} requesting allocations")
        logger.info(f"Found {queryset.count()} allocations")

        for allocation in queryset:
            logger.info(f"Allocation ID: {allocation.id}, Loan ID: {allocation.loan.id}, Property ID: {allocation.property.id}")

        return queryset

    def destroy(self, request, *args, **kwargs):
        instance = self.get_object()
        self.perform_destroy(instance)
        return Response({'message': 'Loan allocation deleted successfully'}, status=status.HTTP_200_OK)

    def update(self, request, *args, **kwargs):
        try:
            instance = self.get_object()
            new_allocation = float(request.data.get('allocation_percentage', instance.allocation_percentage))

            current_total = MultiPropertyLoanAllocation.objects.filter(
                loan_id=instance.loan_id
            ).exclude(
                id=instance.id
            ).aggregate(
                total=models.Sum('allocation_percentage')
            )['total'] or 0

            if current_total + new_allocation > 100:
                return Response(
                    {'error': f'Total allocation cannot exceed 100%. Current total (excluding this allocation): {current_total}%, New allocation: {new_allocation}%'},
                    status=status.HTTP_400_BAD_REQUEST
                )

            serializer = self.get_serializer(instance, data=request.data, partial=kwargs.pop('partial', False))
            serializer.is_valid(raise_exception=True)
            self.perform_update(serializer)
            return Response(serializer.data)

        except Exception as e:
            logger.error(f"Error updating allocation: {str(e)}", exc_info=True)
            return Response(
                {'error': str(e)},
                status=status.HTTP_400_BAD_REQUEST
            )

    def create(self, request, *args, **kwargs):
        try:
            loan_id = request.data.get('loan')
            if not loan_id:
                return Response(
                    {'error': 'loan field is required'},
                    status=status.HTTP_400_BAD_REQUEST
                )

            current_total = MultiPropertyLoanAllocation.objects.filter(
                loan_id=loan_id
            ).aggregate(
                total=models.Sum('allocation_percentage')
            )['total'] or 0

            new_allocation = float(request.data.get('allocation_percentage', 0))

            if current_total + new_allocation > 100:
                return Response(
                    {'error': f'Total allocation cannot exceed 100%. Current total: {current_total}%, New allocation: {new_allocation}%'},
                    status=status.HTTP_400_BAD_REQUEST
                )

            serializer = self.get_serializer(data=request.data)
            serializer.is_valid(raise_exception=True)
            self.perform_create(serializer)
            headers = self.get_success_headers(serializer.data)
            return Response(serializer.data, status=status.HTTP_201_CREATED, headers=headers)

        except Exception as e:
            logger.error(f"Error creating allocation: {str(e)}", exc_info=True)
            return Response(
                {'error': str(e)},
                status=status.HTTP_400_BAD_REQUEST
            )

    def list(self, request, *args, **kwargs):
        logger.info("Listing allocations")
        queryset = self.get_queryset()
        serializer = self.get_serializer(queryset, many=True)
        logger.info(f"Returning {len(serializer.data)} allocations")
        return Response(serializer.data)

    @action(detail=False, url_path='by_property/(?P<property_id>[^/.]+)')
    def by_property(self, request, property_id=None):
        if not property_id:
            return Response(
                {'error': 'property_id parameter is required'},
                status=status.HTTP_400_BAD_REQUEST
            )

        allocations = self.get_queryset().filter(property_id=property_id)
        logger.info(f"Found {allocations.count()} allocations for property {property_id}")
        serializer = self.get_serializer(allocations, many=True)
        return Response(serializer.data)

    @action(detail=True, methods=['get'])
    def escrow(self, request, pk=None):
        allocation = self.get_object()
        return Response({
            'has_escrow': allocation.has_escrow,
            'tax_escrow_amount': allocation.tax_escrow_amount,
            'insurance_escrow_amount': allocation.insurance_escrow_amount
        })

    @action(detail=True, methods=['post'])
    def update_escrow(self, request, pk=None):
        allocation = self.get_object()
        try:
            data = request.data
            old_has_escrow = allocation.has_escrow
            old_tax = allocation.tax_escrow_amount
            old_insurance = allocation.insurance_escrow_amount

            allocation.has_escrow = data['has_escrow']
            allocation.tax_escrow_amount = data['tax_escrow_amount']
            allocation.insurance_escrow_amount = data['insurance_escrow_amount']

            allocation.generate_amortization_entries(allocation.property_id)
            allocation.loan.generate_amortization_schedule()

            allocation.save()
            return Response({'success': True})

        except Exception as e:
            return Response({'success': False, 'error': str(e)}, status=status.HTTP_400_BAD_REQUEST)

    @action(detail=True, methods=['post'])
    def add_escrow(self, request, pk=None):
        allocation = self.get_object()
        tax_escrow = request.data.get('tax_escrow_amount')
        insurance_escrow = request.data.get('insurance_escrow_amount')

        if tax_escrow is not None:
            allocation.tax_escrow_amount = tax_escrow
        if insurance_escrow is not None:
            allocation.insurance_escrow_amount = insurance_escrow
        allocation.has_escrow = True
        allocation.save()

        # Only regenerate amortization entries for this allocation
        allocation.generate_amortization_entries(allocation.property_id)

        return Response({
            "success": True,
            "allocation_id": allocation.id,
            "tax_escrow_amount": allocation.tax_escrow_amount,
            "insurance_escrow_amount": allocation.insurance_escrow_amount
        }, status=status.HTTP_200_OK)

class AmortizationEntryViewSet(viewsets.ReadOnlyModelViewSet):
    serializer_class = AmortizationEntrySerializer
    permission_classes = [IsAuthenticated]

    def get_queryset(self):
        return AmortizationEntry.objects.filter(
            loan_type='loan',
            loan_id__in=MultiPropertyLoan.objects.filter(
                user=self.request.user
            ).values_list('id', flat=True)
        )

    @action(detail=False, url_path='by_loan/(?P<loan_id>[^/.]+)')
    def by_loan(self, request, loan_id=None):
        if not loan_id:
            return Response(
                {'error': 'loan_id parameter is required'},
                status=status.HTTP_400_BAD_REQUEST
            )

        entries = self.get_queryset().filter(loan_id=loan_id)
        serializer = self.get_serializer(entries, many=True)
        return Response(serializer.data)