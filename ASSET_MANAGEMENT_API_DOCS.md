# Asset Management System API Documentation

## Overview

The Asset Management System provides a comprehensive REST API for managing property assets, warranties, maintenance schedules, service records, vendors, and alerts. This documentation covers all available endpoints, request/response formats, and usage examples.

**Base URL:** `http://your-domain.com/assets/`

## Authentication

All API endpoints require authentication using JWT tokens. Include the token in the Authorization header:

```
Authorization: Bearer <your-jwt-token>
```

## Response Format

All API responses follow a consistent JSON format:

```json
{
  "count": 123,
  "next": "http://api.example.org/accounts/?page=4",
  "previous": "http://api.example.org/accounts/?page=2",
  "results": [
    // Array of objects
  ]
}
```

## Error Handling

Error responses include appropriate HTTP status codes and descriptive messages:

```json
{
  "error": "Error description",
  "details": {
    "field_name": ["Field-specific error message"]
  }
}
```

---

## Asset Categories

### List Categories
```
GET /assets/categories/
```

**Query Parameters:**
- `parent_category` - Filter by parent category ID
- `expected_lifespan_years` - Filter by expected lifespan
- `search` - Search in name and description
- `ordering` - Order by: `name`, `created_at`, `-name`, `-created_at`

**Response:**
```json
{
  "count": 31,
  "results": [
    {
      "id": "uuid",
      "name": "HVAC",
      "parent_category": null,
      "expected_lifespan_years": 15,
      "maintenance_frequency_months": 6,
      "description": "Heating, Ventilation, and Air Conditioning systems",
      "full_path": "HVAC",
      "depth_level": 0,
      "asset_count": 5,
      "subcategories": [
        {
          "id": "uuid",
          "name": "Central Air Conditioning",
          "parent_category": "parent-uuid",
          "expected_lifespan_years": 15,
          "maintenance_frequency_months": 6,
          "full_path": "HVAC > Central Air Conditioning",
          "depth_level": 1,
          "asset_count": 2
        }
      ],
      "created_at": "2025-06-18T08:56:17.421Z",
      "updated_at": "2025-06-18T08:56:17.421Z"
    }
  ]
}
```

### Get Root Categories
```
GET /assets/categories/root_categories/
```

Returns only top-level categories (no parent).

### Get Subcategories
```
GET /assets/categories/{id}/subcategories/
```

Returns all direct children of a specific category.

### Create Category
```
POST /assets/categories/
```

**Request Body:**
```json
{
  "name": "New Category",
  "parent_category": "parent-uuid",
  "expected_lifespan_years": 10,
  "maintenance_frequency_months": 6,
  "description": "Category description"
}
```

---

## Assets

### List Assets
```
GET /assets/assets/
```

**Query Parameters:**
- `category` - Filter by category ID
- `is_active` - Filter by active status (true/false)
- `condition_rating` - Filter by condition rating (1-10)
- `property_obj` - Filter by property ID
- `search` - Search in name, brand, model, serial_number, location_description
- `ordering` - Order by: `name`, `install_date`, `expected_replacement_date`, `condition_rating`

**Response:**
```json
{
  "count": 25,
  "results": [
    {
      "id": "uuid",
      "name": "Kitchen Refrigerator",
      "brand": "Samsung",
      "model": "RF28R7351SG",
      "condition_rating": 8,
      "install_date": "2022-01-15",
      "expected_replacement_date": "2034-01-15",
      "is_active": true,
      "property_address": "123 Main St",
      "category_name": "Refrigerator",
      "age_years": 3.4,
      "replacement_status": "Future",
      "condition_status": "Good",
      "warranty_count": 2
    }
  ]
}
```

### Get Asset Details
```
GET /assets/assets/{id}/
```

**Response:**
```json
{
  "id": "uuid",
  "property_obj": "property-uuid",
  "category": "category-uuid",
  "name": "Kitchen Refrigerator",
  "brand": "Samsung",
  "model": "RF28R7351SG",
  "serial_number": "ABC123456",
  "location_description": "Kitchen",
  "install_date": "2022-01-15",
  "purchase_price": "1200.00",
  "current_value": "800.00",
  "expected_replacement_date": "2034-01-15",
  "condition_rating": 8,
  "notes": "Working well, last serviced 6 months ago",
  "is_active": true,
  "property_data": {
    "id": "property-uuid",
    "address1": "123 Main St",
    "city": "Springfield",
    "state": "Illinois"
  },
  "category_data": {
    "id": "category-uuid",
    "name": "Refrigerator",
    "full_path": "Appliances > Kitchen Appliances > Refrigerator"
  },
  "warranties": [
    {
      "id": "warranty-uuid",
      "warranty_type": "manufacturer",
      "start_date": "2022-01-15",
      "end_date": "2025-01-15",
      "expiry_status": "Active",
      "vendor_name": "Samsung",
      "coverage_description": "Parts and labor"
    }
  ],
  "recent_service_records": [
    {
      "id": "service-uuid",
      "service_date": "2024-12-01",
      "service_type": "maintenance",
      "vendor_name": "ABC Appliance Repair",
      "cost": "150.00",
      "description": "Annual maintenance check"
    }
  ],
  "maintenance_schedules": [
    {
      "id": "schedule-uuid",
      "schedule_name": "Annual Maintenance",
      "frequency_months": 12,
      "next_due_date": "2025-12-01",
      "is_overdue": false,
      "vendor_name": "ABC Appliance Repair"
    }
  ],
  "age_years": 3.4,
  "replacement_status": "Future",
  "condition_status": "Good",
  "created_at": "2022-01-15T10:00:00Z",
  "updated_at": "2024-12-01T14:30:00Z"
}
```

### Create Asset
```
POST /assets/assets/
```

**Request Body:**
```json
{
  "property_obj": "property-uuid",
  "category": "category-uuid",
  "name": "Kitchen Refrigerator",
  "brand": "Samsung",
  "model": "RF28R7351SG",
  "serial_number": "ABC123456",
  "location_description": "Kitchen",
  "install_date": "2022-01-15",
  "purchase_price": "1200.00",
  "current_value": "800.00",
  "condition_rating": 8,
  "notes": "Brand new installation",
  "is_active": true
}
```

### Update Asset
```
PUT /assets/assets/{id}/
PATCH /assets/assets/{id}/
```

Use the same request body format as creation. PATCH allows partial updates.

### Asset Summary Dashboard
```
GET /assets/assets/summary/
```

**Response:**
```json
{
  "total_assets": 25,
  "assets_by_condition": {
    "1": 0,
    "2": 1,
    "3": 2,
    "4": 3,
    "5": 4,
    "6": 5,
    "7": 6,
    "8": 4,
    "9": 3,
    "10": 2
  },
  "assets_by_category": {
    "HVAC": 8,
    "Appliances": 12,
    "Plumbing": 5
  },
  "upcoming_replacements": 3,
  "expiring_warranties": 2,
  "overdue_maintenance": 1,
  "total_asset_value": "25000.00"
}
```

### Replacement Forecast
```
GET /assets/assets/replacement_forecast/
```

**Response:**
```json
{
  "next_12_months": [
    {
      "id": "uuid",
      "name": "Old Water Heater",
      "expected_replacement_date": "2025-03-15",
      "current_value": "800.00"
    }
  ],
  "next_24_months": [
    {
      "id": "uuid",
      "name": "Kitchen Dishwasher",
      "expected_replacement_date": "2026-08-20",
      "current_value": "600.00"
    }
  ],
  "estimated_costs": {
    "12_months": "1200.00",
    "24_months": "600.00",
    "total": "1800.00"
  }
}
```

### Update Asset Condition
```
POST /assets/assets/{id}/update_condition/
```

**Request Body:**
```json
{
  "condition_rating": 7
}
```

---

## Vendors

### List Vendors
```
GET /assets/vendors/
```

**Query Parameters:**
- `is_active` - Filter by active status
- `state` - Filter by state
- `rating` - Filter by rating
- `search` - Search in company_name, contact_person, specialties
- `ordering` - Order by: `company_name`, `rating`, `created_at`

**Response:**
```json
{
  "count": 10,
  "results": [
    {
      "id": "uuid",
      "company_name": "ABC Appliance Repair",
      "contact_person": "John Smith",
      "phone": "555-123-4567",
      "email": "john@abcrepair.com",
      "address_line1": "456 Service St",
      "city": "Springfield",
      "state": "Illinois",
      "zip_code": "62701",
      "license_number": "LIC123456",
      "insurance_expiry": "2025-12-31",
      "rating": "4.5",
      "specialties": "Appliance repair and maintenance",
      "is_active": true,
      "insurance_status": "Current",
      "full_address": "456 Service St, Springfield, Illinois 62701",
      "service_count": 15,
      "created_at": "2024-01-01T10:00:00Z"
    }
  ]
}
```

### Create Vendor
```
POST /assets/vendors/
```

**Request Body:**
```json
{
  "company_name": "ABC Appliance Repair",
  "contact_person": "John Smith",
  "phone": "555-123-4567",
  "email": "john@abcrepair.com",
  "address_line1": "456 Service St",
  "city": "Springfield",
  "state": "Illinois",
  "zip_code": "62701",
  "license_number": "LIC123456",
  "insurance_expiry": "2025-12-31",
  "rating": "4.5",
  "specialties": "Appliance repair and maintenance",
  "notes": "Reliable vendor, quick response time",
  "is_active": true
}
```

### Get Active Vendors
```
GET /assets/vendors/active/
```

### Vendor Performance
```
GET /assets/vendors/{id}/performance/
```

**Response:**
```json
{
  "vendor": {
    "id": "uuid",
    "company_name": "ABC Appliance Repair",
    "rating": "4.5"
  },
  "service_count": 15,
  "total_cost": "2250.00",
  "average_rating": "4.5",
  "warranty_work_percentage": 20.5
}
```

---

## Warranties

### List Warranties
```
GET /assets/warranties/
```

**Query Parameters:**
- `warranty_type` - Filter by type: manufacturer, extended, labor, parts
- `vendor` - Filter by vendor ID
- `asset` - Filter by asset ID
- `search` - Search in coverage_description, asset__name
- `ordering` - Order by: `start_date`, `end_date`, `created_at`

**Response:**
```json
{
  "count": 8,
  "results": [
    {
      "id": "uuid",
      "asset": "asset-uuid",
      "vendor": "vendor-uuid",
      "warranty_type": "manufacturer",
      "start_date": "2022-01-15",
      "end_date": "2025-01-15",
      "coverage_description": "Parts and labor coverage",
      "claim_phone": "1-800-SAMSUNG",
      "claim_email": "warranty@samsung.com",
      "claim_website": "https://warranty.samsung.com",
      "is_transferable": false,
      "vendor_name": "Samsung",
      "asset_name": "Kitchen Refrigerator",
      "is_active": true,
      "days_until_expiry": 45,
      "expiry_status": "Expiring Soon",
      "created_at": "2022-01-15T10:00:00Z"
    }
  ]
}
```

### Create Warranty
```
POST /assets/warranties/
```

**Request Body:**
```json
{
  "asset": "asset-uuid",
  "vendor": "vendor-uuid",
  "warranty_type": "manufacturer",
  "start_date": "2022-01-15",
  "end_date": "2025-01-15",
  "coverage_description": "Parts and labor coverage",
  "claim_phone": "1-800-SAMSUNG",
  "claim_email": "warranty@samsung.com",
  "claim_website": "https://warranty.samsung.com",
  "is_transferable": false
}
```

### Warranty Expiry Report
```
GET /assets/warranties/expiry_report/
```

### Active Warranties
```
GET /assets/warranties/active/
```

---

## Service Records

### List Service Records
```
GET /assets/service-records/
```

**Query Parameters:**
- `service_type` - Filter by type: installation, maintenance, repair, inspection, replacement
- `vendor` - Filter by vendor ID
- `asset` - Filter by asset ID
- `warranty_work` - Filter by warranty work (true/false)
- `search` - Search in description, work_performed, asset__name
- `ordering` - Order by: `service_date`, `cost`, `created_at`

**Response:**
```json
{
  "count": 20,
  "results": [
    {
      "id": "uuid",
      "asset": "asset-uuid",
      "vendor": "vendor-uuid",
      "service_type": "maintenance",
      "service_date": "2024-12-01",
      "description": "Annual maintenance check",
      "cost": "150.00",
      "warranty_work": false,
      "next_service_due": "2025-12-01",
      "condition_before": 7,
      "condition_after": 8,
      "work_performed": "Cleaned coils, checked refrigerant levels",
      "parts_replaced": "Air filter",
      "recommendations": "Schedule next service in 12 months",
      "vendor_name": "ABC Appliance Repair",
      "asset_name": "Kitchen Refrigerator",
      "condition_improvement": 1,
      "created_at": "2024-12-01T14:30:00Z"
    }
  ]
}
```

### Create Service Record
```
POST /assets/service-records/
```

### Recent Service Records
```
GET /assets/service-records/recent/
```

### Service Costs Summary
```
GET /assets/service-records/costs_summary/
```

---

## Maintenance Schedules

### List Maintenance Schedules
```
GET /assets/maintenance-schedules/
```

### Create Maintenance Schedule
```
POST /assets/maintenance-schedules/
```

### Maintenance Due Report
```
GET /assets/maintenance-schedules/due_report/
```

### Mark Maintenance Completed
```
POST /assets/maintenance-schedules/{id}/mark_completed/
```

---

## Alerts

### List Alerts
```
GET /assets/alerts/
```

### Get Unread Alerts
```
GET /assets/alerts/unread/
```

### Get Urgent Alerts
```
GET /assets/alerts/urgent/
```

### Mark Alert as Read
```
POST /assets/alerts/{id}/mark_read/
```

### Dismiss Alert
```
POST /assets/alerts/{id}/dismiss/
```

### Mark All Alerts as Read
```
POST /assets/alerts/mark_all_read/
```

---

## Frontend Integration Example

```javascript
// API client setup
const API_BASE_URL = 'http://your-domain.com/assets/';
const token = localStorage.getItem('jwt_token');

const apiClient = {
  get: async (endpoint) => {
    const response = await fetch(`${API_BASE_URL}${endpoint}`, {
      headers: {
        'Authorization': `Bearer ${token}`,
        'Content-Type': 'application/json',
      },
    });
    return response.json();
  },
  
  post: async (endpoint, data) => {
    const response = await fetch(`${API_BASE_URL}${endpoint}`, {
      method: 'POST',
      headers: {
        'Authorization': `Bearer ${token}`,
        'Content-Type': 'application/json',
      },
      body: JSON.stringify(data),
    });
    return response.json();
  }
};

// Usage examples
const getAssets = () => apiClient.get('assets/');
const getAssetSummary = () => apiClient.get('assets/summary/');
const createAsset = (assetData) => apiClient.post('assets/', assetData);
const getUnreadAlerts = () => apiClient.get('alerts/unread/');
```

## Error Codes

| Status Code | Description |
|-------------|-------------|
| 200 | Success |
| 201 | Created |
| 400 | Bad Request |
| 401 | Unauthorized |
| 403 | Forbidden |
| 404 | Not Found |
| 500 | Internal Server Error |

## Authentication

All endpoints require JWT authentication. Include the token in the Authorization header:
```
Authorization: Bearer <your-jwt-token>
``` 