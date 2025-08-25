from django.test import TestCase, Client
from django.urls import reverse
from django.contrib.auth import get_user_model
from decimal import Decimal
from datetime import date

from .models import Property, PropertyScanResult, PropertyImage
from .services import (
    PropertyService,
    PropertyFileService,
    FinancialForecastService,
    PropertyScanService
)

class PropertyModelTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(
            username='testuser',
            email='test@example.com',
            password='testpass123'
        )
        self.property_data = {
            'user': self.user,
            'address1': '123 Test St',
            'city': 'Test City',
            'state': 'TX',
            'purchase_price': Decimal('200000.00'),
            'purchase_date': date.today(),
            'bedrooms': 3,
            'bathrooms': 2.0,
            'square_feet': 1500
        }

    def test_property_creation(self):
        property = Property.objects.create(**self.property_data)
        self.assertEqual(property.address1, '123 Test St')
        self.assertEqual(property.state, 'TX')

    def test_property_validation(self):
        property = Property(**self.property_data)
        property.clean()  # Should not raise ValidationError
        
        # Test invalid state
        property.state = 'Texas'
        with self.assertRaises(ValidationError):
            property.clean()

class PropertyServiceTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(
            username='testuser',
            email='test@example.com',
            password='testpass123'
        )
        self.property = Property.objects.create(
            user=self.user,
            address1='123 Test St',
            city='Test City',
            state='TX',
            purchase_price=Decimal('200000.00'),
            purchase_date=date.today(),
            bedrooms=3,
            bathrooms=2.0,
            square_feet=1500
        )

    def test_property_deletion(self):
        property_id = self.property.id
        PropertyService.delete_property(self.property)
        with self.assertRaises(Property.DoesNotExist):
            Property.objects.get(id=property_id)

class PropertyScanServiceTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(
            username='testuser',
            email='test@example.com',
            password='testpass123'
        )
        self.scan_result = PropertyScanResult.objects.create(
            user=self.user,
            address1='123 Test St',
            city='Test City',
            state='TX',
            purchase_price=Decimal('200000.00'),
            purchase_date=date.today(),
            bedrooms=3,
            bathrooms=2.0,
            square_feet=1500
        )

    def test_scan_approval(self):
        property = PropertyScanService.approve_scan(self.scan_result)
        self.assertEqual(property.address1, self.scan_result.address1)
        self.assertEqual(self.scan_result.status, 'approved')

class PropertyAPITests(TestCase):
    def setUp(self):
        self.client = Client()
        self.user = get_user_model().objects.create_user(
            username='testuser',
            email='test@example.com',
            password='testpass123'
        )
        self.client.login(username='testuser', password='testpass123')
        self.property = Property.objects.create(
            user=self.user,
            address1='123 Test St',
            city='Test City',
            state='TX',
            purchase_price=Decimal('200000.00'),
            purchase_date=date.today(),
            bedrooms=3,
            bathrooms=2.0,
            square_feet=1500
        )

    def test_property_list_view(self):
        response = self.client.get(reverse('property-list'))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, self.property.address1)

    def test_property_detail_view(self):
        response = self.client.get(
            reverse('property-detail', kwargs={'pk': self.property.pk})
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, self.property.address1)
