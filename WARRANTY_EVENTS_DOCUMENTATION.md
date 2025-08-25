# Warranty Event Registration System

## Overview
This document outlines the implementation of automatic event creation for warranty lifecycle management in the property management system. The system will create, update, and delete events when warranties are created, modified, or removed.

## Current System Analysis

### Event System Structure
- **Event Type**: `property` (events related to specific properties)
- **Event SubType**: Similar to existing `insurance_expiry` → `warranty_expiry`
- **Event Model**: Uses polymorphic relationships with `source_table` + `source_id` to link back to originating objects
- **Current Event Types**: `insurance_expiry`, `lease_expiry`, `loan_payment`, etc.

### Warranty Model Structure
```python
class Warranty(models.Model):
    id = models.UUIDField(primary_key=True)  # UUID field
    asset = models.ForeignKey(Asset)         # Links to Asset
    start_date = models.DateField()          # Warranty start
    end_date = models.DateField()            # Warranty end (KEY for events)
    warranty_type = models.CharField()       # manufacturer, extended, labor, parts
    vendor_name = models.CharField()         # Warranty provider
    # ... other fields
```

### Asset → Property Relationship
```
Warranty → Asset → Property → User
```

## Requirements

### 1. Event Creation Triggers
- **CREATE**: When a new warranty is created → Create warranty expiry event
- **UPDATE**: When warranty dates change → Update/recreate event
- **DELETE**: When warranty is deleted → Remove associated event

### 2. Event Details
- **Event Type**: `warranty_expiry` (to be added to EVENT_TYPES)
- **Event Date**: `warranty.end_date`
- **Related Property**: `warranty.asset.property_obj`
- **Source Tracking**: 
  - `source_table`: `assets_warranty`
  - `source_id`: `warranty.id` (UUID as string)
- **Created By**: `warranty.asset.property_obj.user`

### 3. Event Titles and Descriptions
- **Title**: `"Warranty Expiry - {asset_name} ({warranty_type})"`
- **Description**: `"Warranty expires for {asset_name} at {property_address}"`

### Examples
```
Title: "Warranty Expiry - HVAC Central Unit (Manufacturer)"
Description: "Warranty expires for HVAC Central Unit at 123 Main St"
Event Date: 2025-12-15
Event Type: warranty_expiry
```

## Implementation Plan

### Step 1: Update Event Model
1. Add `warranty_expiry` to `EVENT_TYPES` in `events/models.py`
2. Update `source_object` property to handle `assets_warranty` table
3. Create migration for the new event type

### Step 2: Implement EventGeneratorMixin in Warranty Model
1. Add `EventGeneratorMixin` to `Warranty` model inheritance
2. Implement `generate_events()` method
3. Handle UUID to string conversion for `source_id`

### Step 3: Create Django Signals
1. Create `assets/signals.py` with warranty event handlers:
   - `post_save` signal for CREATE/UPDATE
   - `pre_delete` signal for DELETE
2. Register signals in `assets/apps.py`

### Step 4: Event Management Methods
1. **Create Event**: When warranty is saved
2. **Update Event**: When warranty dates change
3. **Delete Event**: When warranty is deleted
4. **Sync Events**: Bulk sync for existing warranties

### Step 5: Testing and Integration
1. Test event creation, updating, and deletion
2. Verify property ownership and user permissions
3. Test with different warranty types
4. Validate event calendar integration

## Technical Implementation Details

### Event Type Addition
```python
# events/models.py - Add to EVENT_TYPES
('warranty_expiry', 'Warranty Expiry'),
```

### Warranty Model Enhancement
```python
# assets/models.py
from events.models import EventGeneratorMixin

class Warranty(EventGeneratorMixin, models.Model):
    # ... existing fields ...
    
    def generate_events(self):
        """Generate warranty expiry event"""
        if not self.end_date:
            return
            
        Event.objects.create(
            title=f'Warranty Expiry - {self.asset.name} ({self.get_warranty_type_display()})',
            description=f'Warranty expires for {self.asset.name} at {self.asset.property_obj.address1}',
            event_date=self.end_date,
            event_type='warranty_expiry',
            related_property=self.asset.property_obj,
            source_table='assets_warranty',
            source_id=str(self.id),  # UUID to string
            created_by=self.asset.property_obj.user,
        )
```

### Signal Handlers
```python
# assets/signals.py
from django.db.models.signals import post_save, pre_delete
from django.dispatch import receiver
from .models import Warranty

@receiver(post_save, sender=Warranty)
def handle_warranty_events(sender, instance, created, **kwargs):
    """Handle warranty event creation/updates"""
    # Remove existing events
    instance.remove_events()
    # Create new event
    instance.generate_events()

@receiver(pre_delete, sender=Warranty)
def cleanup_warranty_events(sender, instance, **kwargs):
    """Remove events when warranty is deleted"""
    instance.remove_events()
```

## Business Logic

### Event Timing
- **Created**: Immediately when warranty is saved
- **Updated**: When `end_date` changes (removes old, creates new)
- **Deleted**: When warranty is deleted

### User Permissions
- Events inherit property ownership
- Only property owners see their warranty events
- Events appear in property-specific calendars

### Event Status
- **Active**: Until warranty expires
- **Overdue**: If warranty has expired and not marked complete
- **Completed**: User can mark warranty renewal/replacement as complete

## Integration Points

### Calendar API
- Warranty events appear in `/api/events/calendar/` endpoint
- Filtered by property ownership
- Grouped with other property events

### Alert System
- Leverage existing asset Alert model for warranty expiry notifications
- 30-day, 90-day expiry warnings
- Integration with email notifications

### Reporting
- Warranty expiry reports
- Property-level warranty status
- Portfolio-wide warranty tracking

## Migration Strategy

### For Existing Warranties
1. Create management command: `create_warranty_events`
2. Iterate through existing warranties
3. Generate events for active warranties
4. Handle edge cases (expired warranties, missing data)

### Deployment
1. Run migration to add event type
2. Deploy code changes
3. Run warranty event creation command
4. Monitor for any issues

## Testing Checklist

- [ ] Create warranty → Event created
- [ ] Update warranty dates → Event updated
- [ ] Delete warranty → Event removed
- [ ] Multiple warranties per asset
- [ ] Warranty expiry calendar display
- [ ] Property ownership filtering
- [ ] Event completion workflow
- [ ] Performance with large warranty datasets

## Future Enhancements

### Recurring Events
- Annual warranty reviews
- Maintenance schedule alignment
- Warranty renewal reminders

### Advanced Features
- Warranty cost tracking integration
- Service record correlation
- Automated vendor notifications
- Document attachment support

---

This system will provide comprehensive warranty lifecycle tracking integrated with the existing property management calendar and alert systems. 