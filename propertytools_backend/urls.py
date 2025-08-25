from django.contrib import admin
from django.urls import path, include
from django.views.generic import RedirectView
from .views import health_check

urlpatterns = [
    path('', health_check, name='health-check'),  # Health check endpoint
    path('admin/', admin.site.urls),
    path('auth/', include('auth_app.urls')),
    path('finance/', include('finance.urls')),
    path('insurance/', include('insurance.urls')),
    path('property/', include('property.urls')),
    path('lease/', include('lease.urls')),
    path('loans/', include('loans.urls')),
    path('association/', include('association.urls')),
    path('services/', include('services.urls')),
    path('property_taxes/', include('property_taxes.urls')),
    path('packages/', include('package.urls')),
    path('documents/', include('documents.urls')),
    path('reports/', include('reports.urls')),
    path('api/forecast/', include('forecast.urls')),
    path('dashboard/', include('dashboard.urls')),
    path('organizations/', include('organizations.urls')),
    path('api/events/', include('events.urls')),  # Events/Calendar API endpoints
    path('assets/', include('assets.urls')),  # Asset Management API endpoints
    path('payment-schedule/', include('payment_schedule.urls')),  # Payment Schedule API endpoints
    # path('api/', include('transactions.urls')),
]
