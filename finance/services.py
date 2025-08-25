from django.db import transaction
import logging
from django.utils import timezone
from decimal import Decimal
from datetime import timedelta

logger = logging.getLogger(__name__)

class FinancialForecastGenerator:
    """Helper class to generate financial forecasts"""
    def __init__(self, source_object, source_type):
        self.source_object = source_object
        self.source_type = source_type
        
        # Get property instance
        if hasattr(source_object, 'property_id'):
            prop = source_object.property_id
            from property.models import Property
            if isinstance(prop, Property):
                self.property = prop
            else:
                self.property = Property.objects.get(id=prop)
        elif hasattr(source_object, 'property'):
            self.property = source_object.property
        else:
            raise ValueError("Source object must have property or property_id attribute")

        # Get user from property
        self.user = self.property.user
        self.user_id = self.user.id
       
     
    def __str__(self):
        """Print debug information about the forecast generator"""
        return (
            f"FinancialForecastGenerator:\n"
            f"  Source Type: {self.source_type}\n"
            f"  Source Object ID: {self.source_object.id}\n" 
            f"  Property ID: {self.property.id}\n"
            f"  User ID: {self.user_id}\n"
        )

        
    def clear_existing_forecasts(self):
        from finance.models import FinancialForecast
        """Clear existing forecasts for this source"""
        from finance.models import FinancialForecast
        FinancialForecast.objects.filter(
            source_type=self.source_type,
            source_id=self.source_object.id
        ).delete()

    def get_required_accounts(self, roles):
        from finance.models import Account, AccountRole
        """Get or create required accounts"""
        from .models import Account,AccountRole
        try:
            enum_roles = [
                role if isinstance(role, AccountRole) else AccountRole(role)
                for role in roles
            ]
            accounts = Account.validate_required_accounts(self.user_id, enum_roles)
            
            return accounts
        except ValueError as e:
            print(f"Error getting accounts: {str(e)}") 
            raise
         

    @transaction.atomic
    def create_double_entry(self, date, description, amount, debit_account_id, credit_account_id):
        from finance.models import FinancialForecast
        """Create a double-entry (debit and credit) in the financial forecast"""
        from finance.models import FinancialForecast
        debit_entry = FinancialForecast.objects.create(
            date=date,
            description=description,
            debit_amount=amount,
            credit_amount=0,
            account_id=debit_account_id,
            property=self.property,
            source_type=self.source_type,
            source_id=self.source_object.id  
        )
        
        credit_entry = FinancialForecast.objects.create(
            date=date,
            description=description,
            debit_amount=0,
            credit_amount=amount,
            account_id=credit_account_id,
            property=self.property,
            source_type=self.source_type,
            source_id=self.source_object.id  
        )
        
        return (debit_entry, credit_entry) 

class TransactionMatchingService:
    """Service for matching bank transactions to business objects"""
    
    def __init__(self, bank_transaction):
        self.bank_transaction = bank_transaction
        self.user = bank_transaction.user
        
    def find_matches(self):
        """Find all potential matches for this transaction"""
        matches = []
        
        logger.info(f"Starting match search for transaction {self.bank_transaction.id}")
        logger.info(f"Transaction details: amount={self.bank_transaction.amount}, date={self.bank_transaction.date}, user={self.user.id}")
        
        # Search each object type
        object_types = [
            ('lease', self._get_lease_candidates),
            ('insurance', self._get_insurance_candidates),
            ('property_tax', self._get_property_tax_candidates),
            ('service', self._get_service_candidates),
            ('association', self._get_association_candidates),
        ]
        
        for obj_type, get_candidates_func in object_types:
            try:
                logger.info(f"Searching for {obj_type} candidates...")
                candidates = get_candidates_func()
                logger.info(f"Found {len(candidates)} {obj_type} candidates")
                
                for candidate in candidates:
                    try:
                        logger.debug(f"Processing {obj_type} candidate: {candidate.id}")
                        match_data = self._calculate_match(candidate, obj_type)
                        if match_data:
                            logger.info(f"Found match for {obj_type} {candidate.id}: {match_data['match_type']}")
                            matches.append(match_data)
                        else:
                            logger.debug(f"No match for {obj_type} {candidate.id}")
                    except Exception as e:
                        logger.error(f"Error calculating match for {obj_type} {candidate.id}: {str(e)}", exc_info=True)
                        continue
                        
            except Exception as e:
                logger.error(f"Error getting {obj_type} candidates: {str(e)}", exc_info=True)
                continue
        
        # Create TransactionMatch records
        try:
            from .models import TransactionMatch
            for match_data in matches:
                match, created = TransactionMatch.objects.get_or_create(
                    bank_transaction=self.bank_transaction,
                    matched_object_type=match_data['object_type'],
                    matched_object_id=match_data['object_id'],
                    defaults={
                        'match_type': match_data['match_type'],
                        'amount_variance': match_data['amount_variance'],
                        'date_variance': match_data['date_variance'],
                        'expected_amount': match_data['expected_amount'],
                        'expected_date': match_data['expected_date'],
                    }
                )
                if created:
                    logger.info(f"Created TransactionMatch record for {match_data['object_type']} {match_data['object_id']}")
        except Exception as e:
            logger.error(f"Error creating TransactionMatch records: {str(e)}", exc_info=True)
        
        logger.info(f"Match search completed. Found {len(matches)} total matches")
        
        # Update transaction match status
        self.bank_transaction.update_match_status()
        
        return matches
    
    def _calculate_match(self, candidate, obj_type):
        """Calculate match score for a candidate object"""
        expected_amount = self._get_expected_amount(candidate, obj_type)
        expected_date = self._get_expected_date(candidate, obj_type)
        
        if not expected_amount or not expected_date:
            return None
            
        # Convert to Decimal for consistent calculations
        transaction_amount = Decimal(str(self.bank_transaction.amount))
        expected_amount_decimal = Decimal(str(expected_amount))
        
        # Calculate variances
        amount_difference = abs(transaction_amount - expected_amount_decimal)
        amount_variance = (amount_difference / expected_amount_decimal) * Decimal('100')
        date_variance = (self.bank_transaction.date - expected_date).days
        
        # Determine match type
        match_type = self._determine_match_type(float(amount_variance), date_variance)
        
        if match_type:
            return {
                'object_type': obj_type,
                'object_id': candidate.id,
                'match_type': match_type,
                'amount_variance': amount_variance.quantize(Decimal('0.01')),
                'date_variance': date_variance,
                'expected_amount': expected_amount_decimal,
                'expected_date': expected_date,
            }
        
        return None
    
    def _determine_match_type(self, amount_variance, date_variance):
        """Determine if this is an exact or potential match"""
        # Exact match: exact amount, within ±1 month
        if amount_variance == 0 and abs(date_variance) <= 31:
            return 'exact'
        
        # Potential match: within ±10% amount, within ±2 months
        if amount_variance <= 10 and abs(date_variance) <= 62:
            return 'potential'
        
        return None
    
    def _get_lease_candidates(self):
        """Get lease objects that could match"""
        try:
            from lease.models import Lease
            candidates = Lease.objects.filter(
                property__user=self.user,
                start_date__lte=self.bank_transaction.date + timedelta(days=62),
                end_date__gte=self.bank_transaction.date - timedelta(days=62)
            )
            logger.debug(f"Lease query executed successfully, found {candidates.count()} candidates")
            return candidates
        except ImportError as e:
            logger.warning(f"Lease model not available: {str(e)}")
            return []
        except Exception as e:
            logger.error(f"Error querying lease candidates: {str(e)}", exc_info=True)
            return []
    
    def _get_insurance_candidates(self):
        """Get insurance objects that could match"""
        try:
            from insurance.models import Insurance
            candidates = Insurance.objects.filter(
                property__user=self.user,
                policy_start_date__lte=self.bank_transaction.date + timedelta(days=62),
                policy_end_date__gte=self.bank_transaction.date - timedelta(days=62)
            )
            logger.debug(f"Insurance query executed successfully, found {candidates.count()} candidates")
            return candidates
        except ImportError as e:
            logger.warning(f"Insurance model not available: {str(e)}")
            return []
        except Exception as e:
            logger.error(f"Error querying insurance candidates: {str(e)}", exc_info=True)
            return []
    
    def _get_property_tax_candidates(self):
        """Get property tax objects that could match"""
        try:
            from property_taxes.models import PropertyTax
            candidates = PropertyTax.objects.filter(
                property_id__user=self.user,
                due_date__gte=self.bank_transaction.date - timedelta(days=62),
                due_date__lte=self.bank_transaction.date + timedelta(days=62)
            )
            logger.debug(f"PropertyTax query executed successfully, found {candidates.count()} candidates")
            return candidates
        except ImportError as e:
            logger.warning(f"PropertyTax model not available: {str(e)}")
            return []
        except Exception as e:
            logger.error(f"Error querying property tax candidates: {str(e)}", exc_info=True)
            return []
    
    def _get_service_candidates(self):
        """Get service objects that could match"""
        try:
            from services.models import Service
            candidates = Service.objects.filter(
                property__user=self.user,
                start_date__lte=self.bank_transaction.date + timedelta(days=62),
                end_date__gte=self.bank_transaction.date - timedelta(days=62)
            )
            logger.debug(f"Service query executed successfully, found {candidates.count()} candidates")
            return candidates
        except ImportError as e:
            logger.warning(f"Service model not available: {str(e)}")
            return []
        except Exception as e:
            logger.error(f"Error querying service candidates: {str(e)}", exc_info=True)
            return []
    
    def _get_association_candidates(self):
        """Get association fee objects that could match"""
        try:
            from association.models import AssociationFee
            candidates = AssociationFee.objects.filter(
                property__user=self.user,
                start_date__lte=self.bank_transaction.date + timedelta(days=62),
                end_date__gte=self.bank_transaction.date - timedelta(days=62)
            )
            logger.debug(f"AssociationFee query executed successfully, found {candidates.count()} candidates")
            return candidates
        except ImportError as e:
            logger.warning(f"AssociationFee model not available: {str(e)}")
            return []
        except Exception as e:
            logger.error(f"Error querying association fee candidates: {str(e)}", exc_info=True)
            return []
    
    def _get_expected_amount(self, candidate, obj_type):
        """Get expected amount for the candidate object"""
        try:
            if obj_type == 'lease':
                amount = getattr(candidate, 'monthly_rent', None)
            elif obj_type == 'insurance':
                amount = getattr(candidate, 'premium', None)
            elif obj_type == 'property_tax':
                amount = getattr(candidate, 'amount', None)
            elif obj_type == 'service':
                amount = getattr(candidate, 'amount', None)
            elif obj_type == 'association':
                amount = getattr(candidate, 'fee_amount', None)
            else:
                logger.warning(f"Unknown object type for amount: {obj_type}")
                return None
                
            logger.debug(f"Expected amount for {obj_type} {candidate.id}: {amount}")
            return amount
        except Exception as e:
            logger.error(f"Error getting expected amount for {obj_type} {candidate.id}: {str(e)}", exc_info=True)
            return None
    
    def _get_expected_date(self, candidate, obj_type):
        """Get expected date for the candidate object"""
        try:
            if obj_type == 'lease':
                # For leases, we'd need to calculate the expected payment date
                # This is a simplified version - you might want more sophisticated logic
                date = self._calculate_lease_payment_date(candidate)
            elif obj_type == 'insurance':
                date = getattr(candidate, 'policy_start_date', None)
            elif obj_type == 'property_tax':
                date = getattr(candidate, 'due_date', None)
            elif obj_type == 'service':
                date = getattr(candidate, 'start_date', None)
            elif obj_type == 'association':
                date = getattr(candidate, 'start_date', None)
            else:
                logger.warning(f"Unknown object type for date: {obj_type}")
                return None
                
            logger.debug(f"Expected date for {obj_type} {candidate.id}: {date}")
            return date
        except Exception as e:
            logger.error(f"Error getting expected date for {obj_type} {candidate.id}: {str(e)}", exc_info=True)
            return None
    
    def _calculate_lease_payment_date(self, lease):
        """Calculate expected payment date for a lease"""
        # Simplified: return the start of the month containing the transaction date
        transaction_date = self.bank_transaction.date
        return transaction_date.replace(day=1)
    
    @classmethod
    def run_matching_for_transaction(cls, bank_transaction):
        """Run matching algorithm for a single transaction"""
        service = cls(bank_transaction)
        return service.find_matches()
    
    @classmethod
    def run_matching_for_all_unmatched(cls, user):
        """Run matching for all unmatched transactions for a user"""
        from .models import Transaction
        
        unmatched_transactions = Transaction.objects.filter(
            user=user,
            status='for_review'
        ).exclude(
            matches__status='accepted'
        )
        
        results = {}
        for transaction in unmatched_transactions:
            matches = cls.run_matching_for_transaction(transaction)
            results[transaction.id] = len(matches)
        
        return results 