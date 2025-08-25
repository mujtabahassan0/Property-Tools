from django.shortcuts import render
from rest_framework import viewsets, status, permissions, parsers
from rest_framework.decorators import action
from rest_framework.response import Response
from rest_framework.permissions import IsAuthenticated
from django.db.models import Sum
from django.db import transaction as db_transaction
from .models import Account, BankAccount, Transaction, FinancialForecast, GeneralLedgerEntry, Batch
from .serializers import (
    AccountSerializer, 
    BankAccountListSerializer, BankAccountCreateSerializer,
    BankAccountUpdateSerializer, 
    FinancialForecastSerializer,
    TransactionFileUploadSerializer, 
    TransactionMappingSerializer,
    TransactionListSerializer,
    TransactionDetailSerializer,
    AccountCreateSerializer,
    AccountUpdateSerializer,
    GeneralLedgerEntrySerializer,
    BatchSerializer
)
from auth_app.authentication import JWTAuthentication
from django.core.files.storage import default_storage
from django.core.files.base import ContentFile
from datetime import datetime
import os
import logging
import io
import csv
from django.core.exceptions import ValidationError
from django.utils import timezone
from decimal import Decimal

logger = logging.getLogger(__name__)


class AccountViewSet(viewsets.ModelViewSet):
    permission_classes = [IsAuthenticated]
    
    def get_serializer_class(self):
        if self.action == 'create':
            return AccountCreateSerializer
        elif self.action in ['update', 'partial_update']:
            return AccountUpdateSerializer
        return AccountSerializer

    def get_queryset(self):
        return Account.objects.filter(user=self.request.user)

    def create(self, request, *args, **kwargs):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        account = serializer.save()
        return Response(AccountSerializer(account).data, status=status.HTTP_201_CREATED)

    def update(self, request, *args, **kwargs):
        partial = kwargs.pop('partial', False)
        instance = self.get_object()
        
        if instance.is_system:
            return Response(
                {"error": "Cannot modify system accounts"},
                status=status.HTTP_400_BAD_REQUEST
            )
            
        serializer = self.get_serializer(instance, data=request.data, partial=partial)
        serializer.is_valid(raise_exception=True)
        account = serializer.save()
        
        return Response(AccountSerializer(account).data)

    def destroy(self, request, *args, **kwargs):
        instance = self.get_object()
        
        if instance.is_system:
            return Response(
                {
                    "details": "Cannot delete system accounts",
                    "status": "False"
                },
                status=status.HTTP_400_BAD_REQUEST
            )
            
        if hasattr(instance, 'bank_account'):
            return Response(
                {
                    "details": "Cannot delete account that is linked to a bank account",
                    "status": "False"
                },
                status=status.HTTP_400_BAD_REQUEST
            )
            
        if instance.children.exists():
            return Response(
                {
                    "details": "Cannot delete account that has sub-accounts",
                    "status": "False"
                },
                status=status.HTTP_400_BAD_REQUEST
            )
            
        instance.delete()
        return Response(
            {
                "details": {
                    "message": "Account deleted successfully",
                    "account_id": kwargs['pk']
                },
                "status": "True"
            },
            status=status.HTTP_200_OK
        )

    @action(detail=False, methods=['get'])
    def system_accounts(self, request):
        accounts = self.get_queryset().filter(is_system=True)
        serializer = self.get_serializer(accounts, many=True)
        return Response(serializer.data)

class BankAccountViewSet(viewsets.ModelViewSet):
    authentication_classes = [JWTAuthentication]
    permission_classes = [permissions.IsAuthenticated]
    
    def get_serializer_class(self):
        if self.action == 'create':
            return BankAccountCreateSerializer
        elif self.action in ['update', 'partial_update']:
            return BankAccountUpdateSerializer
        return BankAccountListSerializer

    def get_queryset(self):
        return BankAccount.objects.filter(
            user=self.request.user,
            is_active=True
        ).select_related('account')

    def create(self, request, *args, **kwargs):
        try:
            create_serializer = self.get_serializer(data=request.data)
            create_serializer.is_valid(raise_exception=True)
            
            data = create_serializer.validated_data
            user = request.user
            
            with db_transaction.atomic():
                if data.get('create_new_account'):
                    parent_id = data.get('parent_account')
                    parent = None
                    if parent_id:
                        try:
                            parent = Account.objects.get(
                                id=parent_id,
                                user=user
                            )
                        except Account.DoesNotExist:
                            raise ValidationError("Invalid parent account selected")

                    account = Account.objects.create(
                        user=user,
                        name=data.get('new_account_name'),
                        account_type=parent.account_type if parent else 'asset',
                        description=f"Bank account for {data.get('bank_account_name')}",
                        parent=parent,
                        account_number=Account.generate_account_number(
                            parent.account_type if parent else 'asset',
                            is_system=False,
                            parent=parent
                        )
                    )
                else:
                    try:
                        account = Account.objects.get(
                            id=data.get('account_id'),
                            user=user
                        )
                        if hasattr(account, 'bank_account'):
                            raise ValidationError("This account is already linked to a bank account")
                    except Account.DoesNotExist:
                        raise ValidationError("Invalid account ID")

                bank_account_data = {
                    'user': user,
                    'account': account,
                    'bank_account_name': data.get('bank_account_name'),
                    'description': data.get('description'),
                    'is_active': True
                }
                
                bank_account = BankAccount.objects.create(**bank_account_data)
                serializer = BankAccountListSerializer(bank_account)
                return Response(serializer.data, status=status.HTTP_201_CREATED)
            
        except ValidationError as e:
            logger.error(f"Validation error creating bank account: {str(e)}")
            return Response(
                {'error': str(e)},
                status=status.HTTP_400_BAD_REQUEST
            )
        except Exception as e:
            logger.error(f"Error creating bank account: {str(e)}", exc_info=True)
            return Response(
                {'error': str(e)},
                status=status.HTTP_400_BAD_REQUEST
            )

    def update(self, request, *args, **kwargs):
        try:
            instance = self.get_object()
            serializer = self.get_serializer(instance, data=request.data, partial=True)
            serializer.is_valid(raise_exception=True)
            self.perform_update(serializer)
            return Response({
                "details": {
                    "message": "Bank account updated successfully",
                    "bank_account": serializer.data
                },
                "status": "True"
            })
        except Exception as e:
            logger.error(f"Error updating bank account: {str(e)}", exc_info=True)
            return Response({
                "details": str(e),
                "status": "False"
            }, status=status.HTTP_400_BAD_REQUEST)

    def destroy(self, request, *args, **kwargs):
        try:
            instance = self.get_object()
            if instance.transactions.exists():
                return Response({
                    "details": "Cannot delete bank account with existing transactions",
                    "status": "False"
                }, status=status.HTTP_400_BAD_REQUEST)
            self.perform_destroy(instance)
            return Response({
                "details": {
                    "message": "Bank account deleted successfully",
                    "bank_account_id": kwargs['pk']
                },
                "status": "True"
            }, status=status.HTTP_200_OK)
        except Exception as e:
            logger.error(f"Error deleting bank account: {str(e)}", exc_info=True)
            return Response({
                "details": str(e),
                "status": "False"
            }, status=status.HTTP_400_BAD_REQUEST)

    @action(detail=True, methods=['post'], parser_classes=[parsers.MultiPartParser])
    def upload_transactions(self, request, pk=None):
        """Handle bank transaction file upload"""
        try:
            bank_account = self.get_object()
            
            if 'file' not in request.FILES:
                return Response({
                    "details": "No file provided",
                    "status": "False"
                }, status=status.HTTP_400_BAD_REQUEST)

            file = request.FILES['file']
            if not file.name.endswith('.CSV'):
                return Response({
                    "details": "File must be a CSV",
                    "status": "False"
                }, status=status.HTTP_400_BAD_REQUEST)

            try:
                import pandas as pd
            except ImportError:
                return Response({
                    "details": "Pandas is required for CSV processing. Please install pandas.",
                    "status": "False"
                }, status=status.HTTP_500_INTERNAL_SERVER_ERROR)

            df = pd.read_csv(
                file,
                encoding='utf-8-sig',
                engine='c',
                quoting=csv.QUOTE_MINIMAL,
                sep=',',
                keep_default_na=False,
                skipinitialspace=False,
                escapechar=None,
                doublequote=True,
                index_col=False
            )

            df.columns = df.columns.str.strip().str.replace(' ', '_')

            columns = df.columns.tolist()
            preview_data = df.head(5).to_dict('records')

            return Response({
                "details": {
                    "columns": columns,
                    "preview_data": preview_data,
                    "total_rows": len(df)
                },
                "status": "True"
            })

        except Exception as e:
            logger.error(f"Error analyzing file: {str(e)}", exc_info=True)
            return Response({
                "details": str(e),
                "status": "False"
            }, status=status.HTTP_400_BAD_REQUEST)

    @action(detail=True, methods=['post'])
    def process_transactions(self, request, pk=None):
        """Process the uploaded transactions with the selected column mapping"""
        try:
            bank_account = self.get_object()
            
            date_column = request.data.get('date_column')
            memo_column = request.data.get('memo_column')
            amount_column = request.data.get('amount_column')
            
            if not all([date_column, memo_column, amount_column]):
                return Response({
                    "details": "Missing required column mappings",
                    "status": "False"
                }, status=status.HTTP_400_BAD_REQUEST)

            file = request.FILES.get('file')
            if not file:
                return Response({
                    "details": "No file provided",
                    "status": "False"
                }, status=status.HTTP_400_BAD_REQUEST)

            try:
                import pandas as pd
            except ImportError:
                return Response({
                    "details": "Pandas is required for CSV processing. Please install pandas.",
                    "status": "False"
                }, status=status.HTTP_500_INTERNAL_SERVER_ERROR)

            df = pd.read_csv(
                file,
                encoding='utf-8-sig',
                engine='c',
                quoting=csv.QUOTE_MINIMAL,
                sep=',',
                keep_default_na=False,
                skipinitialspace=False,
                escapechar=None,
                doublequote=True,
                index_col=False
            )

            df.columns = df.columns.str.strip().str.replace(' ', '_')

            df[date_column] = pd.to_datetime(df[date_column])
            df = df.sort_values(by=date_column)

            latest_transaction = Transaction.objects.filter(
                bank_account=bank_account
            ).order_by('-date', '-created_at').first()

            running_balance = latest_transaction.running_balance if latest_transaction else Decimal('0.00')

            transactions = []
            for _, row in df.iterrows():
                memo = str(row[memo_column])[:256] if pd.notna(row[memo_column]) else ""
                name = memo
                
                original_amount = Decimal(str(row[amount_column]))
                amount = abs(original_amount)
                
                transaction_type = 'credit' if original_amount > 0 else 'debit'
                
                if transaction_type == 'credit':
                    running_balance += amount
                else:
                    running_balance -= amount

                transaction = Transaction(
                    user=request.user,
                    bank_account=bank_account,
                    account=bank_account.account, 
                    transaction_type=transaction_type,
                    date=row[date_column].date(),
                    memo=memo,
                    amount=amount,
                    name=name,
                    running_balance=running_balance,
                    status='for_review',
                    pending=False,
                    reconciled=False,
                    is_split=False
                )
                transactions.append(transaction)

            with db_transaction.atomic():
                created_transactions = Transaction.objects.bulk_create(transactions)

            # Run automatic matching for all uploaded transactions
            from .payment_matching import PaymentScheduleMatchingService
            match_summary = {
                'total_transactions': len(created_transactions),
                'transactions_with_matches': 0,
                'total_matches_found': 0,
                'exact_matches': 0,
                'potential_matches': 0
            }
            
            for transaction in created_transactions:
                try:
                    matches = PaymentScheduleMatchingService.run_matching_for_transaction(transaction)
                    if matches:
                        match_summary['transactions_with_matches'] += 1
                        match_summary['total_matches_found'] += len(matches)
                        
                        # Count match types
                        for match in matches:
                            if match.get('match_type') == 'exact':
                                match_summary['exact_matches'] += 1
                            else:
                                match_summary['potential_matches'] += 1
                except Exception as e:
                    logger.warning(f"Failed to run matching for transaction {transaction.id}: {str(e)}")

            return Response({
                "details": {
                    "message": f'Successfully imported {len(transactions)} transactions',
                    "count": len(transactions),
                    "matching_summary": match_summary
                },
                "status": "True"
            })

        except Exception as e:
            logger.error(f"Error processing transactions: {str(e)}", exc_info=True)
            return Response({
                "details": str(e),
                "status": "False"
            }, status=status.HTTP_400_BAD_REQUEST)

class FinancialForecastViewSet(viewsets.ModelViewSet):
    serializer_class = FinancialForecastSerializer
    permission_classes = [IsAuthenticated]

    def get_queryset(self):
        return FinancialForecast.objects.filter(
            property__owner=self.request.user
        )

    @action(detail=False, methods=['get'])
    def by_property(self, request):
        property_id = request.query_params.get('property_id')
        if not property_id:
            return Response(
                {'error': 'property_id parameter is required'},
                status=status.HTTP_400_BAD_REQUEST
            )
        
        forecasts = self.get_queryset().filter(property_id=property_id)
        serializer = self.get_serializer(forecasts, many=True)
        return Response(serializer.data)

class TransactionViewSet(viewsets.ModelViewSet):
    authentication_classes = [JWTAuthentication]
    permission_classes = [permissions.IsAuthenticated]
    
    def get_serializer_class(self):
        if self.action in ['list', 'by_bank_account']:
            return TransactionListSerializer
        return TransactionDetailSerializer

    def get_queryset(self):
        queryset = Transaction.objects.filter(
            user=self.request.user
        ).select_related('bank_account', 'account').order_by('-date', '-created_at')
        
        bank_account_id = self.request.query_params.get('bank_account_id')
        if bank_account_id:
            queryset = queryset.filter(bank_account_id=bank_account_id)
        
        return queryset

    @action(detail=False)
    def by_bank_account(self, request):
        """Get transactions for a specific bank account"""
        bank_account_id = request.query_params.get('bank_account_id')
        if not bank_account_id:
            return Response({
                "details": "bank_account_id is required",
                "status": "False"
            }, status=status.HTTP_400_BAD_REQUEST)
            
        try:
            bank_account = BankAccount.objects.get(
                id=bank_account_id,
                user=request.user
            )
        except BankAccount.DoesNotExist:
            return Response({
                "details": "Bank account not found or access denied",
                "status": "False"
            }, status=status.HTTP_404_NOT_FOUND)
            
        transactions = Transaction.objects.filter(
            bank_account=bank_account
        ).order_by('-date', '-created_at')
        
        serializer = self.get_serializer(transactions, many=True)
        return Response({
            "details": {
                "transactions": serializer.data
            },
            "status": "True"
        })

    def create(self, request, *args, **kwargs):
        try:
            request.data['user'] = request.user.id
            
            serializer = TransactionDetailSerializer(data=request.data, context={'request': request})
            serializer.is_valid(raise_exception=True)
            
            validated_data = serializer.validated_data
            bank_account = validated_data.get('bank_account')
            
            if not bank_account:
                raise ValidationError("bank_account is required")
                
            amount = validated_data.get('amount')
            transaction_type = validated_data.get('transaction_type')

            validated_data['account'] = bank_account.account
            
            validated_data['user'] = request.user

            latest_transaction = Transaction.objects.filter(
                bank_account=bank_account
            ).order_by('-date', '-created_at').first()

            running_balance = latest_transaction.running_balance if latest_transaction else Decimal('0.00')

            if transaction_type == 'credit':
                running_balance += amount
            else: 
                running_balance -= amount

            serializer.validated_data['running_balance'] = running_balance

            self.perform_create(serializer)
            return Response({
                "details": {
                    "message": "Transaction created successfully",
                    "transaction": TransactionListSerializer(serializer.instance).data
                },
                "status": "True"
            }, status=status.HTTP_201_CREATED)
        except ValidationError as e:
            logger.error(f"Validation error creating transaction: {str(e)}")
            return Response({
                "details": str(e),
                "status": "False"
            }, status=status.HTTP_400_BAD_REQUEST)
        except Exception as e:
            logger.error(f"Error creating transaction: {str(e)}", exc_info=True)
            return Response({
                "details": str(e),
                "status": "False"
            }, status=status.HTTP_400_BAD_REQUEST)

    def update(self, request, *args, **kwargs):
        try:
            instance = self.get_object()
            serializer = TransactionDetailSerializer(instance, data=request.data, partial=True)
            serializer.is_valid(raise_exception=True)
            self.perform_update(serializer)
            return Response({
                "details": {
                    "message": "Transaction updated successfully",
                    "transaction": TransactionListSerializer(serializer.instance).data
                },
                "status": "True"
            })
        except Exception as e:
            logger.error(f"Error updating transaction: {str(e)}", exc_info=True)
            return Response({
                "details": str(e),
                "status": "False"
            }, status=status.HTTP_400_BAD_REQUEST)

    def destroy(self, request, *args, **kwargs):
        try:
            instance = self.get_object()
            self.perform_destroy(instance)
            return Response({
                "details": {
                    "message": "Transaction deleted successfully",
                    "transaction_id": kwargs['pk']
                },
                "status": "True"
            }, status=status.HTTP_200_OK)
        except Exception as e:
            logger.error(f"Error deleting transaction: {str(e)}", exc_info=True)
            return Response({
                "details": str(e),
                "status": "False"
            }, status=status.HTTP_400_BAD_REQUEST)

    @action(detail=True, methods=['post'])
    def process(self, request, pk=None):
        """Process a transaction and update running balance"""
        try:
            transaction = self.get_object()
            transaction.process()
            return Response({
                "details": {
                    "message": "Transaction processed successfully",
                    "transaction_id": pk
                },
                "status": "True"
            }, status=status.HTTP_200_OK)
        except Exception as e:
            logger.error(f"Error processing transaction: {str(e)}", exc_info=True)
            return Response({
                "details": str(e),
                "status": "False"
            }, status=status.HTTP_400_BAD_REQUEST)

    @action(detail=True, methods=['post'])
    def reconcile(self, request, pk=None):
        """Mark a transaction as reconciled"""
        try:
            transaction = self.get_object()
            transaction.reconcile()
            return Response({
                "details": {
                    "message": "Transaction reconciled successfully",
                    "transaction_id": pk
                },
                "status": "True"
            }, status=status.HTTP_200_OK)
        except Exception as e:
            logger.error(f"Error reconciling transaction: {str(e)}", exc_info=True)
            return Response({
                "details": str(e),
                "status": "False"
            }, status=status.HTTP_400_BAD_REQUEST)

    @action(detail=True, methods=['post'])
    def categorize(self, request, pk=None):
        """Mark a transaction as categorized after review and create GL entries"""
        try:
            transaction = self.get_object()
            
            # Check if this is a single split or multiple splits
            if 'splits' in request.data:
                # Handle multiple splits
                splits = request.data.get('splits', [])
                if not splits:
                    return Response({
                        "details": "splits array cannot be empty",
                        "status": "False"
                    }, status=status.HTTP_400_BAD_REQUEST)
                
                # Validate splits format
                for i, split in enumerate(splits):
                    if 'account_id' not in split:
                        return Response({
                            "details": f"splits[{i}].account_id is required",
                            "status": "False"
                        }, status=status.HTTP_400_BAD_REQUEST)
                    if 'amount' not in split:
                        return Response({
                            "details": f"splits[{i}].amount is required",
                            "status": "False"
                        }, status=status.HTTP_400_BAD_REQUEST)
                
                # Categorize with multiple splits
                transaction.categorize_with_splits(splits)
                
                return Response({
                    "details": {
                        "message": "Transaction categorized successfully with multiple splits",
                        "transaction_id": pk,
                        "splits_count": len(splits),
                        "splits": splits
                    },
                    "status": "True"
                }, status=status.HTTP_200_OK)
                
            else:
                # Handle single split (backward compatibility)
                account_id = request.data.get('account_id')
                if not account_id:
                    return Response({
                        "details": "account_id is required",
                        "status": "False"
                    }, status=status.HTTP_400_BAD_REQUEST)
                
                # Optional fields
                property_id = request.data.get('property_id')
                category = request.data.get('category')
                matched_object_type = request.data.get('matched_object_type')
                matched_object_id = request.data.get('matched_object_id')
                
                transaction.categorize(
                    account_id=account_id,
                    property_id=property_id,
                    category=category,
                    matched_object_type=matched_object_type,
                    matched_object_id=matched_object_id
                )
                
                return Response({
                    "details": {
                        "message": "Transaction categorized successfully and GL entries created",
                        "transaction_id": pk,
                        "account_id": account_id,
                        "property_id": property_id,
                        "category": category
                    },
                    "status": "True"
                }, status=status.HTTP_200_OK)
                
        except Exception as e:
            logger.error(f"Error categorizing transaction: {str(e)}", exc_info=True)
            return Response({
                "details": str(e),
                "status": "False"
            }, status=status.HTTP_400_BAD_REQUEST)

    @action(detail=True, methods=['post'])
    def ignore(self, request, pk=None):
        """Mark a transaction as ignored after review"""
        try:
            transaction = self.get_object()
            transaction.ignore()
            return Response({
                "details": {
                    "message": "Transaction ignored successfully",
                    "transaction_id": pk
                },
                "status": "True"
            }, status=status.HTTP_200_OK)
        except Exception as e:
            logger.error(f"Error ignoring transaction: {str(e)}", exc_info=True)
            return Response({
                "details": str(e),
                "status": "False"
            }, status=status.HTTP_400_BAD_REQUEST)

    @action(detail=True, methods=['post'])
    def unmatch(self, request, pk=None):
        """Unmatch a transaction - reject accepted matches and move back to review"""
        try:
            transaction = self.get_object()
            
            # Reject any accepted matches
            accepted_matches = transaction.matches.filter(status='accepted')
            rejected_count = accepted_matches.update(status='rejected')
            
            # Move transaction back to review (this will also clean up GL entries)
            transaction.review()
            
            return Response({
                "details": {
                    "message": "Transaction unmatched successfully",
                    "transaction_id": pk,
                    "rejected_matches": rejected_count,
                    "status": "for_review"
                },
                "status": "True"
            }, status=status.HTTP_200_OK)
        except Exception as e:
            logger.error(f"Error unmatching transaction: {str(e)}", exc_info=True)
            return Response({
                "details": str(e),
                "status": "False"
            }, status=status.HTTP_400_BAD_REQUEST)

    @action(detail=True, methods=['post'])
    def uncategorize(self, request, pk=None):
        """Uncategorize a transaction - move back to review and clean up GL entries (preserves matches)"""
        try:
            transaction = self.get_object()
            transaction.review()
            return Response({
                "details": {
                    "message": "Transaction uncategorized successfully",
                    "transaction_id": pk,
                    "status": "for_review"
                },
                "status": "True"
            }, status=status.HTTP_200_OK)
        except Exception as e:
            logger.error(f"Error uncategorizing transaction: {str(e)}", exc_info=True)
            return Response({
                "details": str(e),
                "status": "False"
            }, status=status.HTTP_400_BAD_REQUEST)

    @action(detail=True, methods=['post'])
    def review(self, request, pk=None):
        """Move a transaction back to review status"""
        try:
            transaction = self.get_object()
            transaction.review()
            return Response({
                "details": {
                    "message": "Transaction moved back to review successfully",
                    "transaction_id": pk
                },
                "status": "True"
            }, status=status.HTTP_200_OK)
        except Exception as e:
            logger.error(f"Error moving transaction to review: {str(e)}", exc_info=True)
            return Response({
                "details": str(e),
                "status": "False"
            }, status=status.HTTP_400_BAD_REQUEST)

    @action(detail=False, methods=['get'])
    def for_review(self, request):
        """Get all transactions that need review"""
        try:
            transactions = Transaction.objects.filter(
                user=request.user,
                status='for_review'
            ).select_related('bank_account', 'account').order_by('-date', '-created_at')
            
            serializer = self.get_serializer(transactions, many=True)
            return Response({
                "details": {
                    "transactions": serializer.data,
                    "count": transactions.count()
                },
                "status": "True"
            })
        except Exception as e:
            logger.error(f"Error getting transactions for review: {str(e)}", exc_info=True)
            return Response({
                "details": str(e),
                "status": "False"
            }, status=status.HTTP_400_BAD_REQUEST)

    @action(detail=True, methods=['post'])
    def find_matches(self, request, pk=None):
        """Find potential matches for a transaction"""
        try:
            from .payment_matching import PaymentScheduleMatchingService
            
            transaction = self.get_object()
            matches = PaymentScheduleMatchingService.run_matching_for_transaction(transaction)
            
            # Get the created TransactionMatch objects
            match_objects = transaction.matches.filter(status='pending').order_by('match_type', 'amount_variance')
            
            # Sort by match score (highest first) since it's a computed property
            match_objects = sorted(match_objects, key=lambda m: m.match_score, reverse=True)
            
            match_data = []
            for match in match_objects:
                matched_object = match.get_matched_object()
                
                # Get property information and object details
                property_name = 'Unknown Property'
                object_name = 'Unknown Object'
                object_description = ''
                
                if matched_object:
                    # Handle PaymentSchedule matches (only type we support now)
                    if match.payment_schedule:
                        schedule = match.payment_schedule
                        property_name = str(schedule.property_obj) if schedule.property_obj else 'Unknown Property'
                        object_name = f"{schedule.get_object_type_display()} Payment Due {schedule.due_date}"
                        object_description = f"{schedule.description} - ${match.expected_amount}"
                        
                        # Add payment direction info
                        direction = "Expected" if schedule.payment_direction == 'inbound' else "Due"
                        object_description += f" ({direction})"
                    else:
                        # This shouldn't happen anymore, but handle gracefully
                        object_name = 'Unknown Match'
                        object_description = f"Amount: ${match.expected_amount}"
                
                # Get account and property that would be auto-populated
                account, property_for_match = match._get_account_and_property_for_match()
                
                match_data.append({
                    'id': match.id,
                    'match_type': match.match_type,
                    'matched_object_type': match.matched_object_type,
                    'matched_object_id': match.matched_object_id,
                    'matched_object_name': object_name,
                    'object_description': object_description,
                    'property_name': property_name,
                    'amount_variance': float(match.amount_variance),
                    'date_variance': match.date_variance,
                    'expected_amount': float(match.expected_amount),
                    'expected_date': match.expected_date.isoformat(),
                    'match_score': float(match.match_score),
                    # PaymentSchedule-specific fields
                    'payment_schedule_id': match.payment_schedule.id if match.payment_schedule else None,
                    'payment_direction': match.payment_schedule.payment_direction if match.payment_schedule else None,
                    'sequence_number': match.payment_schedule.sequence_number if match.payment_schedule else None,
                    'auto_populate_preview': {
                        'account_id': account.id if account else None,
                        'account_name': str(account) if account else None,
                        'property_id': property_for_match.id if property_for_match else None,
                        'property_name': str(property_for_match) if property_for_match else None,
                    }
                })
            
            return Response({
                "details": {
                    "message": f"Found {len(match_data)} potential matches",
                    "transaction_id": pk,
                    "matches": match_data
                },
                "status": "True"
            }, status=status.HTTP_200_OK)
        except Exception as e:
            logger.error(f"Error finding matches for transaction: {str(e)}", exc_info=True)
            return Response({
                "details": str(e),
                "status": "False"
            }, status=status.HTTP_400_BAD_REQUEST)

    @action(detail=True, methods=['post'])
    def accept_match(self, request, pk=None):
        """Accept a specific match for a transaction"""
        try:
            from .models import TransactionMatch
            
            transaction = self.get_object()
            match_id = request.data.get('match_id')
            
            if not match_id:
                return Response({
                    "details": "match_id is required",
                    "status": "False"
                }, status=status.HTTP_400_BAD_REQUEST)
            
            # Get the match
            try:
                match = TransactionMatch.objects.get(
                    id=match_id,
                    bank_transaction=transaction,
                    status='pending'
                )
            except TransactionMatch.DoesNotExist:
                return Response({
                    "details": "Match not found or already processed",
                    "status": "False"
                }, status=status.HTTP_404_NOT_FOUND)
            
            # Get account and property info before accepting (for response)
            account, property_obj = match._get_account_and_property_for_match()
            
            # Accept the match (this just marks it as accepted, doesn't categorize)
            match.accept(request.user)
            
            # Prepare response with auto-populated information for the form
            response_data = {
                "message": "Match accepted - ready for form categorization",
                "transaction_id": pk,
                "match_id": match_id,
                "matched_object_type": match.matched_object_type,
                "matched_object_id": match.matched_object_id,
                "form_suggestions": {
                    "account_id": account.id if account else None,
                    "account_name": str(account) if account else None,
                    "property_id": property_obj.id if property_obj else None,
                    "property_name": str(property_obj) if property_obj else None,
                }
            }
            
            return Response({
                "details": response_data,
                "status": "True"
            }, status=status.HTTP_200_OK)
        except Exception as e:
            logger.error(f"Error accepting match: {str(e)}", exc_info=True)
            return Response({
                "details": str(e),
                "status": "False"
            }, status=status.HTTP_400_BAD_REQUEST)

    @action(detail=False, methods=['post'])
    def run_matching(self, request):
        """Run matching algorithm for all unmatched transactions"""
        try:
            from .services import TransactionMatchingService
            
            results = TransactionMatchingService.run_matching_for_all_unmatched(request.user)
            
            total_transactions = len(results)
            total_matches = sum(results.values())
            
            return Response({
                "details": {
                    "message": "Matching completed",
                    "transactions_processed": total_transactions,
                    "total_matches_found": total_matches,
                    "results": results
                },
                "status": "True"
            }, status=status.HTTP_200_OK)
        except Exception as e:
            logger.error(f"Error running matching: {str(e)}", exc_info=True)
            return Response({
                "details": str(e),
                "status": "False"
            }, status=status.HTTP_400_BAD_REQUEST)

    @action(detail=False, methods=['post'])
    def bulk_rematch(self, request):
        """Re-run matching for all transactions (or filtered subset)"""
        try:
            from .payment_matching import PaymentScheduleMatchingService
            
            # Get filter parameters
            bank_account_id = request.data.get('bank_account_id')
            status_filter = request.data.get('status', 'for_review')
            force_rematch = request.data.get('force_rematch', False)  # Re-match even if already matched
            
            # Build queryset
            queryset = Transaction.objects.filter(user=request.user)
            
            if bank_account_id:
                queryset = queryset.filter(bank_account_id=bank_account_id)
            
            if status_filter:
                queryset = queryset.filter(status=status_filter)
            
            if not force_rematch:
                # Only re-match transactions without existing matches or old matches
                from django.utils import timezone
                from datetime import timedelta
                from django.db import models as django_models
                week_ago = timezone.now() - timedelta(days=7)
                queryset = queryset.filter(
                    django_models.Q(has_matches=False) | 
                    django_models.Q(last_match_check__lt=week_ago) |
                    django_models.Q(last_match_check__isnull=True)
                )
            
            transactions = queryset.order_by('-date')
            
            # Clear existing matches if force_rematch
            if force_rematch:
                from .models import TransactionMatch
                TransactionMatch.objects.filter(
                    bank_transaction__in=transactions
                ).delete()
            
            # Run matching
            match_summary = {
                'total_transactions': transactions.count(),
                'transactions_with_matches': 0,
                'total_matches_found': 0,
                'exact_matches': 0,
                'potential_matches': 0,
                'processing_errors': 0
            }
            
            for transaction in transactions:
                try:
                    matches = PaymentScheduleMatchingService.run_matching_for_transaction(transaction)
                    if matches:
                        match_summary['transactions_with_matches'] += 1
                        match_summary['total_matches_found'] += len(matches)
                        
                        # Count match types
                        for match in matches:
                            if match.get('match_type') == 'exact':
                                match_summary['exact_matches'] += 1
                            else:
                                match_summary['potential_matches'] += 1
                except Exception as e:
                    logger.warning(f"Failed to run matching for transaction {transaction.id}: {str(e)}")
                    match_summary['processing_errors'] += 1
            
            return Response({
                "details": {
                    "message": "Bulk re-matching completed",
                    "summary": match_summary,
                    "filters_applied": {
                        "bank_account_id": bank_account_id,
                        "status": status_filter,
                        "force_rematch": force_rematch
                    }
                },
                "status": "True"
            }, status=status.HTTP_200_OK)
        except Exception as e:
            logger.error(f"Error running bulk re-matching: {str(e)}", exc_info=True)
            return Response({
                "details": str(e),
                "status": "False"
            }, status=status.HTTP_400_BAD_REQUEST)

    @action(detail=True, methods=['get'])
    def accepted_match_info(self, request, pk=None):
        """Get information about the accepted match for form population"""
        try:
            transaction = self.get_object()
            accepted_match = transaction.matches.filter(status='accepted').first()
            
            if not accepted_match:
                return Response({
                    "details": {
                        "has_accepted_match": False,
                        "message": "No accepted match found"
                    },
                    "status": "True"
                })
            
            # Get account and property suggestions
            account, property_obj = accepted_match._get_account_and_property_for_match()
            matched_object = accepted_match.get_matched_object()
            
            return Response({
                "details": {
                    "has_accepted_match": True,
                    "match_id": accepted_match.id,
                    "matched_object_type": accepted_match.matched_object_type,
                    "matched_object_id": accepted_match.matched_object_id,
                    "matched_object_name": str(matched_object) if matched_object else None,
                    "form_suggestions": {
                        "account_id": account.id if account else None,
                        "account_name": str(account) if account else None,
                        "property_id": property_obj.id if property_obj else None,
                        "property_name": str(property_obj) if property_obj else None,
                    }
                },
                "status": "True"
            })
        except Exception as e:
            logger.error(f"Error getting accepted match info: {str(e)}", exc_info=True)
            return Response({
                "details": str(e),
                "status": "False"
            }, status=status.HTTP_400_BAD_REQUEST)

    @action(detail=False, methods=['get'])
    def match_summary(self, request):
        """Get summary of transaction matching status"""
        try:
            bank_account_id = request.query_params.get('bank_account_id')
            
            queryset = Transaction.objects.filter(user=request.user, status='for_review')
            if bank_account_id:
                queryset = queryset.filter(bank_account_id=bank_account_id)
            
            summary = {
                'total_transactions': queryset.count(),
                'transactions_with_matches': queryset.filter(has_matches=True).count(),
                'transactions_without_matches': queryset.filter(has_matches=False).count(),
                'exact_matches': queryset.filter(best_match_type='exact').count(),
                'potential_matches': queryset.filter(best_match_type='potential').count(),
                'never_checked': queryset.filter(last_match_check__isnull=True).count()
            }
            
            return Response({
                "details": {
                    "summary": summary
                },
                "status": "True"
            })
        except Exception as e:
            logger.error(f"Error getting match summary: {str(e)}", exc_info=True)
            return Response({
                "details": str(e),
                "status": "False"
            }, status=status.HTTP_400_BAD_REQUEST)


class GeneralLedgerEntryViewSet(viewsets.ReadOnlyModelViewSet):
    """ViewSet for General Ledger entries (read-only)"""
    serializer_class = GeneralLedgerEntrySerializer
    permission_classes = [IsAuthenticated]
    
    def get_queryset(self):
        queryset = GeneralLedgerEntry.objects.filter(
            account__user=self.request.user
        ).select_related(
            'account', 'batch', 'bank_transaction', 'created_by', 'property_obj'
        ).order_by('-date', '-created_at')
        
        # Filter by account
        account_id = self.request.query_params.get('account_id')
        if account_id:
            queryset = queryset.filter(account_id=account_id)
            
        # Filter by property
        property_id = self.request.query_params.get('property_id')
        if property_id:
            queryset = queryset.filter(property_obj_id=property_id)
            
        # Filter by batch
        batch_id = self.request.query_params.get('batch_id')
        if batch_id:
            queryset = queryset.filter(batch_id=batch_id)
            
        # Filter by entry type
        entry_type = self.request.query_params.get('entry_type')
        if entry_type:
            queryset = queryset.filter(entry_type=entry_type)
            
        # Filter by status
        status_filter = self.request.query_params.get('status')
        if status_filter:
            queryset = queryset.filter(status=status_filter)
            
        # Filter by date range
        start_date = self.request.query_params.get('start_date')
        end_date = self.request.query_params.get('end_date')
        if start_date:
            queryset = queryset.filter(date__gte=start_date)
        if end_date:
            queryset = queryset.filter(date__lte=end_date)
            
        return queryset

    @action(detail=False, methods=['get'])
    def summary(self, request):
        """Get summary statistics for general ledger entries"""
        try:
            queryset = self.get_queryset()
            
            total_entries = queryset.count()
            total_debits = queryset.aggregate(Sum('debit_amount'))['debit_amount__sum'] or 0
            total_credits = queryset.aggregate(Sum('credit_amount'))['credit_amount__sum'] or 0
            
            summary = {
                'total_entries': total_entries,
                'total_debits': float(total_debits),
                'total_credits': float(total_credits),
                'balance_difference': float(total_debits - total_credits),
                'is_balanced': total_debits == total_credits
            }
            
            return Response({
                "details": {
                    "summary": summary
                },
                "status": "True"
            })
        except Exception as e:
            logger.error(f"Error getting GL summary: {str(e)}", exc_info=True)
            return Response({
                "details": str(e),
                "status": "False"
            }, status=status.HTTP_400_BAD_REQUEST)


class BatchViewSet(viewsets.ReadOnlyModelViewSet):
    """ViewSet for Batches (read-only)"""
    serializer_class = BatchSerializer
    permission_classes = [IsAuthenticated]
    
    def get_queryset(self):
        return Batch.objects.filter(
            user=self.request.user
        ).order_by('-created_at')
        
    @action(detail=True, methods=['get'])
    def entries(self, request, pk=None):
        """Get all general ledger entries for a specific batch"""
        try:
            batch = self.get_object()
            entries = batch.gl_entries.all().select_related(
                'account', 'bank_transaction', 'created_by', 'property_obj'
            ).order_by('created_at')
            
            serializer = GeneralLedgerEntrySerializer(entries, many=True)
            return Response({
                "details": {
                    "batch": BatchSerializer(batch).data,
                    "entries": serializer.data,
                    "entry_count": entries.count()
                },
                "status": "True"
            })
        except Exception as e:
            logger.error(f"Error getting batch entries: {str(e)}", exc_info=True)
            return Response({
                "details": str(e),
                "status": "False"
            }, status=status.HTTP_400_BAD_REQUEST)
