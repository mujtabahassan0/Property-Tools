# Backend API Documentation: Payment Events and Transaction Matching System

## Overview

This document provides comprehensive API documentation for the payment events and transaction matching system. The system integrates payment schedules with the existing events framework and provides intelligent transaction matching with automatic payment tracking.

## Payment Events System

### Event Categories

The events system now supports a "payments" category alongside existing categories:

- `property` - Property-related events
- `organization` - Organization-related events  
- `general` - General events
- `payments` - Payment-related events (NEW)

### Payment Event Types

Payment events are generated based on PaymentSchedule objects with specific event types for each payment category:

| Payment Type | Due Event | Overdue Event |
|--------------|-----------|---------------|
| Association | `payment_association_due` | `payment_association_overdue` |
| Insurance | `payment_insurance_due` | `payment_insurance_overdue` |
| Lease | `payment_lease_due` | `payment_lease_overdue` |
| Property Tax | `payment_property_tax_due` | `payment_property_tax_overdue` |
| Service | `payment_service_due` | `payment_service_overdue` |
| Generic | `payment_due` | `payment_overdue` |

### Event Generation Logic

- **Due Events**: Generated 7 days before the payment due date
- **Overdue Events**: Generated on the original due date if payment remains unpaid
- **Event Sync**: Events automatically update when payment status changes
- **Direction Aware**: Event descriptions reflect payment direction (inbound vs outbound)

### API Endpoints

#### Get Events with Payment Category

```http
GET /api/events/?entity_type=payments
```

**Response:**
```json
{
  "status": "True",
  "details": {
    "events": [
      {
        "id": 123,
        "title": "Insurance Premium Due",
        "description": "Insurance premium - annually (Payment #1) - $1296.00 (Due)",
        "event_type": "payment_insurance_due",
        "event_date": "2025-06-01",
        "entity_type": "payments",
        "property_id": 45,
        "created_at": "2025-06-23T01:20:00Z"
      }
    ]
  }
}
```

#### Get Event Types Including Payments

```http
GET /api/events/event_types/
```

**Response:**
```json
{
  "status": "True",
  "details": {
    "event_types": {
      "property": [...],
      "organization": [...],
      "general": [...],
      "payments": [
        {
          "value": "payment_association_due",
          "display": "Association Payment Due"
        },
        {
          "value": "payment_association_overdue", 
          "display": "Association Payment Overdue"
        },
        // ... other payment event types
      ]
    }
  }
}
```

## Transaction Matching System

### Matching Strategy

The system uses a **Hybrid Matching Approach**:

1. **Primary**: PaymentSchedule matching with direction validation
2. **Fallback**: Legacy business object matching (if no PaymentSchedule matches found)

### PaymentSchedule Matching Logic

#### Direction Validation

Payment direction must align with transaction type:

- **Inbound Payments** (rent) → **Credit Transactions** (money coming in)
- **Outbound Payments** (expenses) → **Debit Transactions** (money going out)

#### Match Criteria

- **Amount Variance**: Within ±10% of expected amount
- **Date Variance**: Within ±2 months (62 days) of due date
- **Match Type**: All matches are classified as `potential` (no exact matches)

### API Endpoints

#### Find Matches for Transaction

```http
POST /api/finance/transactions/{transaction_id}/find_matches/
```

**Response:**
```json
{
  "status": "True",
  "details": {
    "message": "Found 2 potential matches",
    "transaction_id": "732",
    "matches": [
      {
        "id": 456,
        "match_type": "potential",
        "matched_object_type": "insurance",
        "matched_object_id": 3,
        "matched_object_name": "Insurance Payment Due 2025-06-01",
        "object_description": "Insurance premium - annually (Payment #1) - $1296.00 (Due)",
        "property_name": "123 Main St",
        "amount_variance": 0.03,
        "date_variance": 15,
        "expected_amount": 1296.00,
        "expected_date": "2025-06-01",
        "match_score": 95.5,
        "payment_schedule_id": 4,
        "payment_direction": "outbound",
        "sequence_number": 1,
        "auto_populate_preview": {
          "account_id": 12,
          "account_name": "Insurance Expense",
          "property_id": 45,
          "property_name": "123 Main St"
        }
      }
    ]
  }
}
```

#### Accept Match

```http
POST /api/finance/transactions/{transaction_id}/accept_match/
```

**Request Body:**
```json
{
  "match_id": 456
}
```

**Response:**
```json
{
  "status": "True",
  "details": {
    "message": "Match accepted - ready for form categorization",
    "transaction_id": "732",
    "match_id": 456,
    "matched_object_type": "insurance",
    "matched_object_id": 3,
    "form_suggestions": {
      "account_id": 12,
      "account_name": "Insurance Expense",
      "property_id": 45,
      "property_name": "123 Main St"
    }
  }
}
```

#### Bulk Re-matching

```http
POST /api/finance/transactions/bulk_rematch/
```

**Request Body:**
```json
{
  "bank_account_id": 5,
  "status": "for_review",
  "force_rematch": false
}
```

**Response:**
```json
{
  "status": "True",
  "details": {
    "message": "Bulk re-matching completed",
    "summary": {
      "total_transactions": 25,
      "transactions_with_matches": 18,
      "total_matches_found": 34,
      "exact_matches": 0,
      "potential_matches": 34,
      "processing_errors": 0
    },
    "filters_applied": {
      "bank_account_id": 5,
      "status": "for_review",
      "force_rematch": false
    }
  }
}
```

### Match Response Fields

#### PaymentSchedule Match Fields

| Field | Type | Description |
|-------|------|-------------|
| `payment_schedule_id` | Integer | ID of matched PaymentSchedule |
| `payment_direction` | String | `inbound` or `outbound` |
| `sequence_number` | Integer | Payment sequence number |
| `matched_object_name` | String | Format: `"{Type} Payment Due {date}"` |
| `object_description` | String | Includes amount and direction |

#### Legacy Match Fields

| Field | Type | Description |
|-------|------|-------------|
| `matched_object_type` | String | Business object type (lease, insurance, etc.) |
| `matched_object_id` | Integer | Business object ID |
| `matched_object_name` | String | Object-specific naming |

#### Common Fields

| Field | Type | Description |
|-------|------|-------------|
| `match_type` | String | Always `potential` |
| `amount_variance` | Float | Percentage difference from expected |
| `date_variance` | Integer | Days difference from expected date |
| `expected_amount` | Float | Expected payment amount |
| `expected_date` | String | Expected payment date (ISO format) |
| `match_score` | Float | Calculated match confidence score |

### Automatic Payment Tracking

When a PaymentSchedule match is accepted:

1. **Payment Status Update**: PaymentSchedule automatically marked as `paid` or `partial`
2. **Event Synchronization**: Related payment events updated to reflect new status
3. **Transaction Linking**: Bank transaction linked to PaymentSchedule for audit trail

### Direction Validation Examples

#### Valid Matches

```
Credit Transaction ($1200) + Inbound Payment (Rent) = ✅ Valid
Debit Transaction ($500) + Outbound Payment (Insurance) = ✅ Valid
```

#### Invalid Matches (Filtered Out)

```
Credit Transaction ($1200) + Outbound Payment (Insurance) = ❌ Invalid
Debit Transaction ($500) + Inbound Payment (Rent) = ❌ Invalid
```

## Database Schema Changes

### TransactionMatch Model Updates

```python
class TransactionMatch(models.Model):
    # Existing fields
    bank_transaction = models.ForeignKey(Transaction, ...)
    matched_object_type = models.CharField(..., null=True, blank=True)  # Now nullable
    matched_object_id = models.PositiveIntegerField(..., null=True, blank=True)  # Now nullable
    
    # New PaymentSchedule integration
    payment_schedule = models.ForeignKey(PaymentSchedule, null=True, blank=True, ...)
    
    # Match metadata
    match_type = models.CharField(...)
    amount_variance = models.DecimalField(...)
    date_variance = models.IntegerField(...)
    expected_amount = models.DecimalField(...)
    expected_date = models.DateField(...)
```

### PaymentSchedule Integration

```python
class PaymentSchedule(EventGeneratorMixin, models.Model):
    # Existing fields...
    payment_direction = models.CharField(choices=[('inbound', 'Inbound'), ('outbound', 'Outbound')])
    
    def generate_events(self):
        """Generate payment due/overdue events"""
        
    def sync_payment_events(self):
        """Sync events when payment status changes"""
```

## Migration Strategy

### Backward Compatibility

- **Legacy Matches**: Existing TransactionMatch records remain functional
- **Gradual Migration**: New matches prefer PaymentSchedule, fallback to legacy
- **API Compatibility**: All existing API endpoints continue to work

### Database Migrations

1. **events.0008_add_payment_event_types**: Added payment event types
2. **finance.0007_add_payment_schedule_matching**: Added PaymentSchedule foreign key

## Error Handling

### Common Error Scenarios

#### Invalid Direction Match
```json
{
  "status": "False",
  "details": "No matches found - payment direction validation failed"
}
```

#### Missing PaymentSchedule
```json
{
  "status": "False", 
  "details": "PaymentSchedule not found for matching"
}
```

#### Match Already Processed
```json
{
  "status": "False",
  "details": "Match not found or already processed"
}
```

## Performance Considerations

### Optimizations Implemented

- **Direction Pre-filtering**: Reduces candidate pool by ~50% through direction validation
- **Date Range Limiting**: Only considers payments within ±2 months
- **Selective Matching**: PaymentSchedule matching preferred over expensive legacy matching
- **Bulk Operations**: Efficient bulk re-matching with progress tracking

### Monitoring Metrics

- **Match Success Rate**: Percentage of transactions with found matches
- **Direction Validation Rate**: Percentage of candidates passing direction validation  
- **PaymentSchedule vs Legacy Ratio**: Adoption rate of new matching system
- **Processing Time**: Average time per transaction matching operation

## Testing Examples

### Test PaymentSchedule Matching

```python
from finance.payment_matching import HybridMatchingService
from finance.models import Transaction

transaction = Transaction.objects.get(id=732)
matches = HybridMatchingService.run_matching_for_transaction(transaction)

# Verify PaymentSchedule match
assert len(matches) > 0
assert matches[0]['payment_schedule'] is not None
assert matches[0]['match_type'] == 'potential'
```

### Test Direction Validation

```python
# Credit transaction should only match inbound payments
credit_transaction = Transaction.objects.filter(transaction_type='credit').first()
matches = HybridMatchingService.run_matching_for_transaction(credit_transaction)

for match in matches:
    if match['payment_schedule']:
        assert match['payment_schedule'].payment_direction == 'inbound'
```

### Test Match Acceptance

```python
from finance.models import TransactionMatch

match = TransactionMatch.objects.filter(payment_schedule__isnull=False).first()
match.accept(user)

# Verify payment marked as paid
assert match.payment_schedule.status in ['paid', 'partial']

# Verify events synced
events = match.payment_schedule.get_related_events()
assert any(e.event_type.endswith('_due') for e in events)
```

## Match Score Algorithm

### Overview

The match score algorithm ranks how good a potential match is between a bank transaction and a payment schedule. **Higher scores = better matches**.

### Algorithm Formula

```python
@property
def match_score(self):
    """Calculate overall match score (higher is better)"""
    # Calculate penalty components
    amount_penalty = amount_variance * 2
    date_penalty = abs(date_variance) / 30
    raw_penalty = amount_penalty + date_penalty
    
    # Return inverted score (100 - penalty) so higher = better
    return 100 - raw_penalty
```

### Components

#### 1. **Amount Penalty** (Weighted 2x)
- **Formula**: `amount_variance × 2`
- **Purpose**: Penalizes amount differences more heavily than date differences
- **Example**: 5% variance → penalty of 10

#### 2. **Date Penalty** (Normalized)
- **Formula**: `abs(date_variance) ÷ 30`
- **Purpose**: Converts days to "months" for balanced scoring
- **Example**: 15 days late → penalty of 0.5

#### 3. **Final Score**
- **Formula**: `100 - (amount_penalty + date_penalty)`
- **Range**: 0-100 (higher is better)
- **Perfect match**: Score of 100

### Scoring Examples

#### **Excellent Match** (Score: 99.4)
- Transaction: $1296 on June 16th
- Expected: $1296 on June 1st
- Amount variance: 0.03% → penalty: 0.06
- Date variance: 15 days → penalty: 0.5
- **Final Score: 100 - 0.56 = 99.44**

#### **Good Match** (Score: 83.6)
- Transaction: $1296 on June 16th
- Expected: $1200 on June 1st  
- Amount variance: 7.97% → penalty: 15.94
- Date variance: 15 days → penalty: 0.5
- **Final Score: 100 - 16.44 = 83.56**

#### **Poor Match** (Score: 49.0)
- Transaction: $900 on July 1st
- Expected: $1200 on June 1st
- Amount variance: 25% → penalty: 50
- Date variance: 30 days → penalty: 1
- **Final Score: 100 - 51 = 49**

### Match Quality Interpretation

- **95-100**: Excellent match (likely correct)
- **85-94**: Very good match (probably correct)
- **70-84**: Good match (worth reviewing)
- **50-69**: Fair match (questionable)
- **Below 50**: Poor match (likely incorrect)

### API Response Sorting

Matches in API responses are automatically sorted by score (highest first), so the best matches appear at the top of the list for efficient user review.

## Summary

The enhanced payment events and transaction matching system provides:

1. **Unified Calendar**: Payment reminders integrated with existing events
2. **Intelligent Matching**: Direction-aware matching with PaymentSchedule priority
3. **Intuitive Scoring**: Higher match scores indicate better matches
4. **Automatic Tracking**: Payment status updates and event synchronization
5. **Backward Compatibility**: Seamless integration with existing systems
6. **Performance Optimization**: Efficient matching with reduced false positives

The system maintains the proven legacy matching logic while adding PaymentSchedule-specific enhancements for better accuracy and automatic payment tracking. 