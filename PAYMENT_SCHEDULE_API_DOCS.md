# Payment Schedule API Documentation

## 🎯 **Testing Endpoint**

**GET** `/payment-schedule/schedules/all_for_testing/`

**Purpose**: Get all payment schedules in the system for testing (bypasses user authentication)

### Query Parameters
- `object_type` (optional): Filter by `insurance`, `lease`, `association`, `property_tax`, `service`
- `status` (optional): Filter by `pending`, `paid`, `overdue`, `partial`, `cancelled`
- `limit` (optional): Limit results (default: 100)

### Example Request
```bash
GET /payment-schedule/schedules/all_for_testing/?object_type=insurance&limit=10
```

## 📋 **Response Format**

### Main Response Structure
```json
{
  "details": {
    "schedules": [...],           // Array of payment schedule objects
    "count_returned": 20,         // Number of schedules in this response
    "total_count": 20,           // Total schedules in entire system
    "summary": {
      "by_type": {...},          // Count breakdown by object type
      "by_status": {...}         // Count breakdown by status
    }
  },
  "status": "True"
}
```

### Individual Payment Schedule Object
```json
{
  "id": 1,
  "object_type": "insurance",           // Type: insurance, lease, association, property_tax, service
  "object_id": 2,                       // ID of the related business object
  "business_object_name": "Insurance Policy #2",  // Human-readable name
  "property_obj": 1,                    // Property ID
  "property_name": "123 Main St, City", // Property address
  "sequence_number": 1,                 // Payment number in sequence (1, 2, 3...)
  "due_date": "2024-01-01",            // When payment is due (YYYY-MM-DD)
  "expected_amount": "150.00",         // Amount that should be paid (ALWAYS present)
  "description": "Insurance premium - monthly (Payment #1)",
  "frequency": "monthly",              // Payment frequency
  "status": "pending",                 // pending, paid, overdue, partial, cancelled
  "paid_date": null,                   // Date actually paid (null if unpaid)
  "paid_amount": null,                 // Amount actually paid (null if unpaid)
  "bank_transaction": null,            // ID of linked bank transaction (null if not matched)
  "gl_entry": null,                    // ID of linked GL entry (null if not created)
  "is_overdue": false,                 // Calculated: true if due_date < today and not paid
  "days_until_due": 30,                // Calculated: days until due (negative if overdue)
  "remaining_amount": "150.00",        // Calculated: expected_amount - paid_amount
  "notes": "",                         // Optional notes
  "created_at": "2024-12-22T18:03:47.531000Z",
  "updated_at": "2024-12-22T18:03:47.531000Z"
}
```

## 💰 **Understanding Amount Fields**

### 1. `expected_amount` ✅ ALWAYS PRESENT
- **What**: The amount that should be paid according to the schedule
- **When**: Set when payment schedule is created from business object
- **Type**: String (decimal format like "150.00")
- **Example**: Insurance premium $150/month → `"150.00"`

### 2. `paid_amount` ⚠️ NULL UNTIL PAID
- **What**: The actual amount that was paid
- **When**: Set when payment is marked as paid (via transaction matching)
- **Type**: String (decimal format) or `null`
- **Examples**: 
  - Unpaid: `null`
  - Fully paid: `"150.00"`
  - Partially paid: `"100.00"`

### 3. `remaining_amount` 🧮 CALCULATED
- **What**: How much is still owed
- **Formula**: `expected_amount - paid_amount` (or full amount if unpaid)
- **Type**: String (decimal format)
- **Examples**:
  - Unpaid: `"150.00"`
  - Fully paid: `"0.00"`
  - Partially paid: `"50.00"`

## 🚦 **Status Field Values**

| Status | Description | Typical Amount State |
|--------|-------------|---------------------|
| `pending` | Not yet paid, not overdue | `paid_amount: null` |
| `paid` | Fully paid | `paid_amount >= expected_amount` |
| `partial` | Partially paid | `paid_amount < expected_amount` |
| `overdue` | Past due date, unpaid | `paid_amount: null` |
| `cancelled` | Payment cancelled | `paid_amount: null` |

## 🔗 **Transaction Matching Fields**

When a bank transaction is matched to a payment schedule:

- `bank_transaction`: ID of the matched transaction
- `gl_entry`: ID of the created general ledger entry
- `paid_amount`: Amount from the bank transaction
- `paid_date`: Date from the bank transaction
- `status`: Updated to "paid" or "partial"

## 🎨 **Frontend Display Recommendations**

### For Unpaid Schedules
```javascript
// Show the expected amount prominently
const displayAmount = schedule.expected_amount;  // "150.00"
const status = schedule.status;                  // "pending" or "overdue"
const daysUntil = schedule.days_until_due;      // 30 or -5 (if overdue)
```

### For Paid Schedules
```javascript
// Show both expected and paid amounts
const expectedAmount = schedule.expected_amount;  // "150.00"
const paidAmount = schedule.paid_amount;         // "150.00" or "100.00"
const remainingAmount = schedule.remaining_amount; // "0.00" or "50.00"
```

### Amount Formatting
```javascript
// All amounts are strings in decimal format
const formatCurrency = (amount) => {
  return amount ? `$${parseFloat(amount).toFixed(2)}` : '$0.00';
};

// Usage
const display = formatCurrency(schedule.expected_amount); // "$150.00"
```

## 📊 **Summary Statistics**

The response includes helpful summary data:

```json
{
  "summary": {
    "by_type": {
      "insurance": 4,
      "lease": 12,
      "association": 1,
      "property_tax": 1,
      "service": 2
    },
    "by_status": {
      "pending": 20,
      "paid": 0,
      "overdue": 0,
      "partial": 0,
      "cancelled": 0
    }
  }
}
```

## 🚨 **Common Issues**

### "Only showing 1 amount that is empty"
- Check that you're reading `expected_amount` (not `paid_amount`)
- `expected_amount` should ALWAYS have a value like `"150.00"`
- `paid_amount` will be `null` for unpaid schedules
- Make sure to parse the string values: `parseFloat(schedule.expected_amount)`

### Authentication Required
- The testing endpoint bypasses user filtering but still requires authentication
- Include your auth token in the request headers
- For production, use the regular endpoints that filter by user

## 🔄 **Other Available Endpoints**

- `GET /payment-schedule/schedules/` - Get user's payment schedules (with filtering)
- `GET /payment-schedule/schedules/upcoming/` - Get upcoming payments
- `GET /payment-schedule/schedules/overdue/` - Get overdue payments
- `POST /payment-schedule/schedules/{id}/mark_paid/` - Mark a payment as paid
- `GET /payment-schedule/schedules/summary/` - Get summary for specific object 