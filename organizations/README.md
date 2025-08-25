# Organizations Management System - Backend Documentation

## Overview

This Django backend implementation provides a comprehensive Organizations Management System for Phase 1 MVP as specified in the Product Requirements Document. The system manages business entities (LLCs, Corporations, Partnerships, etc.), their properties, deadlines, and compliance requirements.

## Models Architecture

### Core Models

#### 1. EntityType
Pre-populated entity types for organizations with categories:
- **LLC**: Single-member LLC, Multi-member LLC, Professional LLC
- **Corporation**: S-Corp, C-Corp, Professional Corporation  
- **Partnership**: General Partnership, Limited Partnership, LLP
- **Other**: Trust, Sole Proprietorship

#### 2. Organization
Main organization model with comprehensive fields:
- **Basic Info**: Legal name, DBA, entity type, formation details, EIN
- **Addresses**: Business, registered agent, mailing addresses
- **Contact**: Primary contact information
- **Status**: Active, Dissolved, Suspended
- **Relationships**: Properties, deadlines, files, alerts

#### 3. PropertyOrganization
Property-to-organization assignment relationship (1:1):
- Links properties to owning organizations
- Tracks assignment history
- Ensures only one current assignment per property

#### 4. OrganizationDeadline
Deadline management for compliance and filings:
- **Types**: Annual reports, tax returns, license renewals, franchise tax
- **Priority**: High, Medium, Low with color coding
- **Cost Tracking**: Estimated costs for budgeting
- **Status**: Completed/pending with completion dates

#### 5. OrganizationAlert
Automated alert system for deadline notifications:
- **30-day alerts**: Early warning system
- **7-day alerts**: Final reminders
- **Overdue alerts**: Past due notifications
- **Read/dismiss status**: User interaction tracking

#### 6. OrganizationFileRelation
Document management integration:
- Links files to organizations
- Document type categorization
- Integration with existing FileSystem

#### 7. OrganizationScanResult
AI document scanning results:
- Extracted organization data from documents
- Confidence scoring
- Approval workflow for creating organizations

## API Endpoints

### Organizations (`/api/organizations/`)
- **GET** `/` - List organizations with filtering/search
- **POST** `/` - Create new organization
- **GET** `/{id}/` - Get organization details
- **PUT/PATCH** `/{id}/` - Update organization
- **DELETE** `/{id}/` - Delete organization
- **GET** `/{id}/with-deadlines/` - Organization with nested deadlines
- **GET** `/{id}/with-properties/` - Organization with property assignments
- **GET** `/{id}/with-files/` - Organization with document files
- **GET** `/stats/` - Dashboard statistics
- **POST** `/bulk-property-assignment/` - Bulk assign properties

### Entity Types (`/api/entity-types/`)
- **GET** `/` - List available entity types (read-only)

### Property Assignments (`/api/property-assignments/`)
- **GET** `/` - List property-organization assignments
- **POST** `/` - Create new assignment
- **PUT/PATCH** `/{id}/` - Update assignment
- **DELETE** `/{id}/` - Remove assignment

### Deadlines (`/api/deadlines/`)
- **GET** `/` - List deadlines with filtering
- **POST** `/` - Create new deadline
- **PUT/PATCH** `/{id}/` - Update deadline
- **DELETE** `/{id}/` - Delete deadline
- **POST** `/{id}/mark-completed/` - Mark deadline as completed
- **GET** `/stats/` - Deadline statistics
- **POST** `/bulk-create/` - Create deadlines for multiple organizations

### Alerts (`/api/alerts/`)
- **GET** `/` - List alerts
- **POST** `/{id}/mark-read/` - Mark alert as read
- **POST** `/{id}/dismiss/` - Dismiss alert

### File Relations (`/api/files/`)
- **GET** `/` - List organization files
- **POST** `/` - Upload new file
- **DELETE** `/{id}/` - Remove file

### Scan Results (`/api/scan-results/`)
- **GET** `/` - List scan results
- **POST** `/upload-and-scan/` - Upload and scan document
- **PUT/PATCH** `/{id}/` - Update scan result data
- **POST** `/{id}/approve/` - Approve and create organization
- **POST** `/{id}/reject/` - Reject scan result

### Dashboard (`/api/dashboard/`)
- **GET** `/` - Dashboard overview data

## Features

### 1. Comprehensive CRUD Operations
- Full create, read, update, delete for all entities
- Proper validation and error handling
- User-scoped data access

### 2. Advanced Filtering & Search
- Filter by entity type, status, state, priority
- Search across names, EIN, contact information
- Ordering by multiple fields

### 3. Property Assignment Management
- 1:1 property-to-organization relationship
- Assignment history tracking
- Bulk assignment capabilities
- Validation to ensure user ownership

### 4. Deadline Management
- Multiple deadline types with priorities
- Cost estimation and tracking
- Automated alert generation
- Bulk deadline creation
- Completion tracking

### 5. Alert System
- Automated 30-day and 7-day alerts
- Overdue deadline notifications
- Read/dismiss functionality
- Batch processing via management commands

### 6. Document Management
- Integration with existing FileSystem
- Document type categorization
- AI scanning workflow
- File upload and organization

### 7. AI Document Scanning
- Upload and scan organization documents
- Extract key organization data
- Review and edit extracted data
- Approve to create organizations

### 8. Dashboard & Analytics
- Organization statistics
- Deadline metrics
- Recent activity tracking
- Cost summaries

## Database Relationships

```
User (1) -----> (*) Organization
Organization (1) -----> (*) OrganizationDeadline
Organization (1) -----> (*) OrganizationAlert
Organization (1) -----> (*) PropertyOrganization
Organization (*) -----> (*) FileSystem (through OrganizationFileRelation)
Property (1) -----> (1) PropertyOrganization (current assignment)
EntityType (1) -----> (*) Organization
OrganizationDeadline (1) -----> (*) OrganizationAlert
FileSystem (1) -----> (*) OrganizationScanResult
```

## Security & Permissions

### User-Scoped Access
- All data filtered by authenticated user
- Organizations only accessible by owner
- Property assignments validated for ownership
- File access restricted to owner

### Validation
- State codes normalized to uppercase
- Formation dates validated (not future)
- EIN format validation
- Required field validation
- Unique constraints on organization names per user

## Management Commands

### 1. Create Entity Types
```bash
python manage.py create_entity_types
```
Populates database with default entity types.

### 2. Process Deadline Alerts
```bash
python manage.py process_deadline_alerts
python manage.py process_deadline_alerts --alerts-only
python manage.py process_deadline_alerts --cleanup-only
```
Creates deadline alerts and cleans up old alerts. Can be run as cron job.

## Signals & Automation

### Automatic Alert Creation
- New deadlines automatically generate 30-day and 7-day alerts
- Overdue deadlines trigger overdue alerts
- Batch processing for existing deadlines

### Logging
- Organization creation logging
- Scan result processing logging
- Error logging for debugging

### File Processing
- Automatic scan result creation for organization documents
- File cleanup on deletion
- Document type categorization

## Admin Interface

### Comprehensive Admin Views
- Organization management with inline deadlines and files
- Deadline management with overdue highlighting
- Alert management with bulk actions
- Scan result approval workflow
- Entity type management

### Admin Actions
- Bulk deadline completion/incompletion
- Alert read/dismiss actions
- Scan result approval/rejection
- File size display and management

## Integration Points

### FileSystem Integration
- Added 'organization' object type
- Scan result processing for organization documents
- File relationship management

### Property Integration
- Property-organization assignment tracking
- Validation of property ownership
- Assignment history

## Performance Optimizations

### Database Indexes
- User + status indexes for fast filtering
- Legal name index for search
- State formation index for geographic filtering
- Alert date indexes for dashboard queries

### Query Optimization
- Select/prefetch related for list views
- Bulk operations for assignments and alerts
- Efficient counting queries for statistics

## Future Enhancements (Phase 2)

### Automated Compliance
- State-specific deadline templates
- Automatic deadline generation based on entity type
- Integration with state filing systems

### Advanced Features
- Multi-user organization access
- Role-based permissions
- Document templates
- E-signature integration
- Compliance reporting

## Installation & Setup

1. **Add to Django Settings**:
```python
INSTALLED_APPS = [
    # ... other apps
    'organizations',
]
```

2. **Include URLs**:
```python
# urls.py
urlpatterns = [
    # ... other patterns
    path('organizations/', include('organizations.urls')),
]
```

3. **Run Migrations**:
```bash
python manage.py makemigrations organizations
python manage.py migrate
```

4. **Create Entity Types**:
```bash
python manage.py create_entity_types
```

5. **Setup Cron Job** (optional):
```bash
# Add to crontab for daily alert processing
0 9 * * * /path/to/python /path/to/manage.py process_deadline_alerts
```

## API Usage Examples

### Create Organization
```python
POST /api/organizations/
{
    "entity_type": "uuid-of-entity-type",
    "legal_name": "ABC Properties LLC",
    "state_of_formation": "AR",
    "formation_date": "2023-01-15",
    "business_address_line1": "123 Main St",
    "business_city": "Little Rock",
    "business_state": "AR",
    "business_zip": "72201"
}
```

### Assign Properties
```python
POST /api/organizations/bulk-property-assignment/
{
    "organization_id": "uuid-of-organization",
    "property_ids": [1, 2, 3],
    "assigned_date": "2024-01-01",
    "notes": "Initial property assignment"
}
```

### Create Deadline
```python
POST /api/deadlines/
{
    "organization": "uuid-of-organization",
    "deadline_name": "Annual Report Filing",
    "deadline_type": "annual_report",
    "due_date": "2024-05-01",
    "priority": "high",
    "estimated_cost": 150.00
}
```

This comprehensive backend implementation provides a solid foundation for the Organizations Management System Phase 1 MVP, with room for future enhancements and integrations. 