from rest_framework import viewsets, status
from rest_framework.decorators import action
from rest_framework.response import Response
from rest_framework.permissions import IsAuthenticated
from django.shortcuts import get_object_or_404
from django.utils import timezone
from .models import Package, PackageProperty, PackageObject, PackageAccess, DocumentView, PackageStatus
from .serializers import (
    PackageSerializer,
    PackagePropertySerializer,
    PackageObjectSerializer,
    PackageAccessSerializer,
    DocumentViewSerializer
)
from django.core.mail import send_mail
from django.conf import settings
from django.db import models
from django.utils.translation import gettext_lazy as _
from django.core.mail import get_connection
from django.core.mail import EmailMessage
import smtplib
from django.core.exceptions import ValidationError


class PackageViewSet(viewsets.ModelViewSet):
    queryset = Package.objects.all()
    serializer_class = PackageSerializer
    permission_classes = [IsAuthenticated]

    def get_queryset(self):
        return Package.objects.filter(owner=self.request.user).annotate(
            properties_count=models.Count('properties', distinct=True),
            partners_count=models.Count('access_grants', distinct=True)
        ).select_related('owner').order_by('-created_at')

    def list(self, request, *args, **kwargs):
        try:
            queryset = self.get_queryset()
            serializer = self.get_serializer(queryset, many=True)
            
            packages = []
            for package_data in serializer.data:
                properties = PackageProperty.objects.filter(package_id=package_data['id']).select_related('property')
                property_details = []
                for prop in properties:
                    property_details.append({
                        'address': prop.property.address1,
                        'date_range': f"{prop.date_range_start} - {prop.date_range_end}"
                    })

                shared_objects = PackageObject.objects.filter(package_id=package_data['id'])
                shared_content = []
                for obj in shared_objects:
                    shared_content.append({
                        'type': obj.object_type,
                        'date_range': f"{obj.date_range_start} - {obj.date_range_end}"
                    })

                shared_with = PackageAccess.objects.filter(package_id=package_data['id'])
                shared_with_details = []
                for access in shared_with:
                    shared_with_details.append({
                        'email': access.email,
                        'status': access.status,
                        'date_range': f"{package_data['start_date']} - {package_data['end_date']}",
                        'invite_sent_at': access.invite_sent_at.strftime('%Y-%m-%d %H:%M:%S') if access.invite_sent_at else None,
                        'last_accessed': access.last_accessed.strftime('%Y-%m-%d %H:%M:%S') if access.last_accessed else None
                    })

                package = {
                    'id': package_data['id'],
                    'name': package_data['name'],
                    'description': package_data.get('description', ''),
                    'status': package_data['status'],
                    'start_date': package_data['start_date'],
                    'end_date': package_data['end_date'],
                    'properties': package_data['properties_count'],
                    'partners': package_data['partners_count'],
                    'details': {
                        'properties': property_details,
                        'shared_content': shared_content,
                        'shared_with': shared_with_details
                    }
                }
                packages.append(package)
            
            return Response(packages, status=status.HTTP_200_OK)
            
        except Exception as e:
            return Response(
                {'error': str(e)},
                status=status.HTTP_500_INTERNAL_SERVER_ERROR
            )

    def create(self, request, *args, **kwargs):
        try:
            data = request.data
            
            package = Package(
                owner=request.user,
                name=data['name'],
                description=data.get('description', ''),
                status='draft',
                start_date=data.get('start_date'),
                end_date=data.get('end_date')
            )
            
            package.save()
            
            properties = data.get('properties', [])
            if isinstance(properties, list):
                for prop in properties:
                    if isinstance(prop, dict) and 'property_id' in prop:
                        PackageProperty.objects.create(
                            package=package,
                            property_id=prop['property_id'],
                            date_range_start=prop.get('date_range_start', package.start_date),
                            date_range_end=prop.get('date_range_end', package.end_date)
                        )
            
            objects = data.get('objects', [])
            if isinstance(objects, list):
                for obj in objects:
                    if isinstance(obj, dict) and 'object_type' in obj:
                        PackageObject.objects.create(
                            package=package,
                            object_type=obj['object_type'],
                            date_range_start=obj.get('date_range_start', package.start_date),
                            date_range_end=obj.get('date_range_end', package.end_date)
                        )
            
            serializer = self.get_serializer(package)
            return Response(serializer.data, status=status.HTTP_201_CREATED)
            
        except ValidationError as e:
            return Response({
                'error': str(e)
            }, status=status.HTTP_400_BAD_REQUEST)
        except Exception as e:
            return Response({
                'error': str(e)
            }, status=status.HTTP_400_BAD_REQUEST)

    def update(self, request, *args, **kwargs):
        try:
            package = self.get_object()
            data = request.data
            
            package.name = data.get('name', package.name)
            package.description = data.get('description', package.description)
            package.start_date = data.get('start_date', package.start_date)
            package.end_date = data.get('end_date', package.end_date)
            package.save()
            
            PackageProperty.objects.filter(package=package).delete()
            PackageObject.objects.filter(package=package).delete()
            
            for prop_data in data.get('properties', []):
                PackageProperty.objects.create(
                    package=package,
                    property_id=prop_data['property_id'],
                    date_range_start=prop_data['date_range_start'],
                    date_range_end=prop_data['date_range_end']
                )
            
            for obj_data in data.get('objects', []):
                PackageObject.objects.create(
                    package=package,
                    object_type=obj_data['object_type'],
                    date_range_start=obj_data['date_range_start'],
                    date_range_end=obj_data['date_range_end']
                )
            
            serializer = self.get_serializer(package)
            return Response({
                'success': True,
                'data': serializer.data
            }, status=status.HTTP_200_OK)
            
        except Exception as e:
            return Response({
                'success': False,
                'error': str(e)
            }, status=status.HTTP_400_BAD_REQUEST)

    @action(detail=True, methods=['post'])
    def revoke(self, request, pk=None):
        package = self.get_object()
        package.status = 'archived'
        package.save()
        return Response({'status': 'package revoked'})

    @action(detail=True, methods=['get'])
    def details(self, request, pk=None):
        package = self.get_object()
        serializer = self.get_serializer(package)
        return Response(serializer.data)

class PackagePropertyViewSet(viewsets.ModelViewSet):
    queryset = PackageProperty.objects.all()
    serializer_class = PackagePropertySerializer
    permission_classes = [IsAuthenticated]

    def get_queryset(self):
        return PackageProperty.objects.filter(package__owner=self.request.user)

    def perform_create(self, serializer):
        package = serializer.validated_data['package']
        if package.owner != self.request.user:
            return Response(
                {'error': 'You do not own this package'},
                status=status.HTTP_403_FORBIDDEN
            )
        serializer.save()

class PackageObjectViewSet(viewsets.ModelViewSet):
    queryset = PackageObject.objects.all()
    serializer_class = PackageObjectSerializer
    permission_classes = [IsAuthenticated]

    def get_queryset(self):
        return PackageObject.objects.filter(package__owner=self.request.user)

    def perform_create(self, serializer):
        package = serializer.validated_data['package']
        if package.owner != self.request.user:
            return Response(
                {'error': 'You do not own this package'},
                status=status.HTTP_403_FORBIDDEN
            )
        serializer.save()

class PackageAccessViewSet(viewsets.ModelViewSet):
    queryset = PackageAccess.objects.all()
    serializer_class = PackageAccessSerializer
    permission_classes = [IsAuthenticated]

    def get_queryset(self):
        return PackageAccess.objects.filter(package__owner=self.request.user)

    @action(detail=False, methods=['post'])
    def share(self, request):
        try:
            package_id = request.data.get('package_id')
            emails = request.data.get('emails', [])
            message = request.data.get('message', '')

            if not isinstance(emails, list):
                return Response(
                    {'error': 'emails must be a list'},
                    status=status.HTTP_400_BAD_REQUEST
                )

            package = get_object_or_404(Package, id=package_id, owner=request.user)
            
            created_accesses = []
            failed_emails = []

            for email in emails:
                try:
                    if PackageAccess.objects.filter(package=package, email=email).exists():
                        continue

                    access = PackageAccess.objects.create(
                        package=package,
                        email=email,
                        status='upcoming'
                    )
                    
                    access.generate_invite_token()
                    access.invite_sent_at = timezone.now()
                    access.save()
                    
                    created_accesses.append({
                        'email': email,
                        'invite_token': access.invite_token
                    })

                    try:
                        self._send_invite_email(email, package, message, access.invite_token)
                    except Exception as e:
                        print(f"Failed to send email to {email}: {str(e)}")
                        failed_emails.append({'email': email, 'error': str(e)})

                except Exception as e:
                    failed_emails.append({'email': email, 'error': str(e)})

            response_data = {
                'status': 'package shared successfully',
                'shared_with': created_accesses,
            }
            
            if failed_emails:
                response_data['failed_emails'] = failed_emails

            return Response(response_data)

        except Exception as e:
            return Response(
                {'error': str(e)},
                status=status.HTTP_400_BAD_REQUEST
            )

    def _send_invite_email(self, email, package, message, invite_token):
        subject = f'Invitation to access package: {package.name}'
        body = f"""
        You have been invited to access the package: {package.name}
        
        {message}
        
        To access the package, use the following invite token:
        {invite_token}
        """
        
        try:
            connection = get_connection()
            try:
                connection.open()
                print("SMTP Connection successful!")
            except Exception as e:
                print(f"SMTP Connection failed: {str(e)}")
                raise e
            finally:
                connection.close()

            email_message = EmailMessage(
                subject=subject,
                body=body,
                from_email=settings.EMAIL_HOST_USER,
                to=[email],
                connection=connection,
            )
            
            print(f"Attempting to send email to: {email}")
            print(f"From: {settings.EMAIL_HOST_USER}")
            print(f"SMTP Settings: {settings.EMAIL_HOST}:{settings.EMAIL_PORT}")
            
            email_message.send(fail_silently=False)
            print("Email sent successfully!")
            
        except smtplib.SMTPAuthenticationError as e:
            print(f"SMTP Authentication Error: {str(e)}")
            print("Please check your email and app password")
            raise e
        except Exception as e:
            print(f"Email sending failed with error: {str(e)}")
            raise e



class DocumentViewViewSet(viewsets.ModelViewSet):
    queryset = DocumentView.objects.all()
    serializer_class = DocumentViewSerializer
    permission_classes = [IsAuthenticated]

    def get_queryset(self):
        return DocumentView.objects.filter(
            models.Q(package__owner=self.request.user) |
            models.Q(package__package_accesses__user=self.request.user)
        ).distinct()

    def perform_create(self, serializer):
        serializer.save(
            user=self.request.user,
            ip_address=self.request.META.get('REMOTE_ADDR'),
            user_agent=self.request.META.get('HTTP_USER_AGENT')
        )