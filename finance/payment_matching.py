from decimal import Decimal
from datetime import timedelta
import logging

logger = logging.getLogger(__name__)


class PaymentScheduleMatchingService:
    """Service for matching bank transactions to PaymentSchedule objects"""
    
    def __init__(self, bank_transaction):
        self.bank_transaction = bank_transaction
        self.user = bank_transaction.user
        
    def find_matches(self):
        """Find all potential PaymentSchedule matches for this transaction"""
        matches = []
        
        logger.info(f"Starting PaymentSchedule match search for transaction {self.bank_transaction.id}")
        logger.info(f"Transaction details: amount={self.bank_transaction.amount}, date={self.bank_transaction.date}, type={self.bank_transaction.transaction_type}")
        
        # Get unpaid payment schedules that could match
        candidates = self._get_payment_schedule_candidates()
        logger.info(f"Found {len(candidates)} PaymentSchedule candidates")
        
        # Calculate matches for each candidate
        for schedule in candidates:
            match = self._calculate_schedule_match(schedule)
            if match:
                matches.append(match)
                logger.debug(f"Found match: PaymentSchedule #{schedule.id}, variance: {match['amount_variance']}%, date_diff: {match['date_variance']} days")
        
        # Create TransactionMatch records
        self._create_transaction_matches(matches)
        
        # Update transaction match status
        self.bank_transaction.update_match_status()
        
        logger.info(f"PaymentSchedule match search completed. Found {len(matches)} matches")
        return matches
    
    def _get_payment_schedule_candidates(self):
        """Get PaymentSchedule objects that could potentially match this transaction"""
        from payment_schedule.models import PaymentSchedule
        
        try:
            # Get unpaid schedules within date range
            candidates = PaymentSchedule.get_unpaid_schedules_for_matching(
                user=self.user,
                date_range_days=62  # ±2 months
            )
            
            # Filter by payment direction (inbound/outbound vs credit/debit)
            filtered_candidates = []
            for schedule in candidates:
                if self._validate_payment_direction(schedule):
                    filtered_candidates.append(schedule)
                else:
                    logger.debug(f"Skipping PaymentSchedule #{schedule.id} due to direction mismatch: {schedule.payment_direction} vs {self.bank_transaction.transaction_type}")
            
            logger.info(f"Direction filtering: {len(candidates)} → {len(filtered_candidates)} candidates")
            return filtered_candidates
            
        except Exception as e:
            logger.error(f"Error getting PaymentSchedule candidates: {str(e)}", exc_info=True)
            return []
    
    def _validate_payment_direction(self, schedule):
        """Validate that transaction type matches payment direction"""
        # Inbound payments (rent) should match credit transactions (money coming in)
        if schedule.payment_direction == 'inbound':
            return self.bank_transaction.transaction_type == 'credit'
        
        # Outbound payments (expenses) should match debit transactions (money going out)
        elif schedule.payment_direction == 'outbound':
            return self.bank_transaction.transaction_type == 'debit'
        
        return False
    
    def _calculate_schedule_match(self, schedule):
        """Calculate match score between transaction and payment schedule"""
        try:
            # Convert amounts to Decimal for consistent calculations
            transaction_amount = Decimal(str(self.bank_transaction.amount))
            expected_amount = Decimal(str(schedule.expected_amount))
            
            # Calculate variances
            amount_difference = abs(transaction_amount - expected_amount)
            amount_variance = (amount_difference / expected_amount) * Decimal('100')
            date_variance = (self.bank_transaction.date - schedule.due_date).days
            
            # Determine match type
            match_type = self._determine_match_type(float(amount_variance), date_variance)
            
            if match_type:
                return {
                    'payment_schedule': schedule,
                    'match_type': match_type,
                    'amount_variance': amount_variance.quantize(Decimal('0.01')),
                    'date_variance': date_variance,
                    'expected_amount': expected_amount,
                    'expected_date': schedule.due_date,
                }
            
            return None
            
        except Exception as e:
            logger.error(f"Error calculating match for PaymentSchedule {schedule.id}: {str(e)}", exc_info=True)
            return None
    
    def _determine_match_type(self, amount_variance, date_variance):
        """Determine if this is an exact or potential match (using legacy logic)"""
        # Potential match: within ±10% amount, within ±2 months
        if amount_variance <= 10 and abs(date_variance) <= 62:
            return 'potential'
        
        return None
    
    def _create_transaction_matches(self, matches):
        """Create TransactionMatch records for the found matches"""
        try:
            from .models import TransactionMatch
            
            for match_data in matches:
                schedule = match_data['payment_schedule']
                
                # Create TransactionMatch with PaymentSchedule
                match, created = TransactionMatch.objects.get_or_create(
                    bank_transaction=self.bank_transaction,
                    payment_schedule=schedule,
                    defaults={
                        'match_type': match_data['match_type'],
                        'amount_variance': match_data['amount_variance'],
                        'date_variance': match_data['date_variance'],
                        'expected_amount': match_data['expected_amount'],
                        'expected_date': match_data['expected_date'],
                        # Also populate legacy fields for compatibility
                        'matched_object_type': schedule.object_type,
                        'matched_object_id': schedule.object_id,
                    }
                )
                
                if created:
                    logger.info(f"Created TransactionMatch for PaymentSchedule {schedule.id}")
                    
        except Exception as e:
            logger.error(f"Error creating TransactionMatch records: {str(e)}", exc_info=True)
    
    @classmethod
    def run_matching_for_transaction(cls, bank_transaction):
        """Run PaymentSchedule matching for a single transaction"""
        service = cls(bank_transaction)
        return service.find_matches()
    
    @classmethod
    def run_matching_for_all_unmatched(cls, user):
        """Run PaymentSchedule matching for all unmatched transactions for a user"""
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


 