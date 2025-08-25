from django.urls import path, include
from rest_framework.routers import DefaultRouter
from .views import EventViewSet

# Create router and register the EventViewSet
router = DefaultRouter()
router.register(r'', EventViewSet, basename='event')

urlpatterns = [
    path('', include(router.urls)),
]

# Available endpoints:
# GET /api/events/ - List all events for the user
# POST /api/events/ - Create a custom event  
# GET /api/events/{id}/ - Get specific event details
# PUT/PATCH /api/events/{id}/ - Update an event
# DELETE /api/events/{id}/ - Delete a custom event
#
# Custom endpoints:
# GET /api/events/calendar/ - Calendar view with filtering
# GET /api/events/upcoming/ - Upcoming events for dashboard
# GET /api/events/overdue/ - Overdue events
# GET /api/events/summary/ - Events summary for widgets
# POST /api/events/{id}/mark_completed/ - Mark event as completed
# POST /api/events/{id}/mark_incomplete/ - Mark event as incomplete 