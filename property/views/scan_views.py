from rest_framework import viewsets, status
from rest_framework.decorators import action
from rest_framework.permissions import IsAuthenticated
from rest_framework.parsers import MultiPartParser, FormParser, JSONParser
from auth_app.authentication import JWTAuthentication
from django.conf import settings
from anthropic import Anthropic
from werkzeug.utils import secure_filename
import pandas as pd
import json
import io
import logging
from datetime import datetime
from filesystem.models import FileSystem
from property.services import FileService
from property.models import Property, PropertyScanResult
from property.serializers import PropertyScanResultSerializer, PropertySerializer
from .base import handle_property_error, create_success_response, PropertyError
from decimal import Decimal
import decimal

logger = logging.getLogger(__name__)

class PropertyScanViewSet(viewsets.ModelViewSet):
    """ViewSet for managing property scan operations."""
    
    authentication_classes = [JWTAuthentication]
    permission_classes = [IsAuthenticated]
    parser_classes = (MultiPartParser, FormParser, JSONParser)
    serializer_class = PropertyScanResultSerializer

    def get_queryset(self):
        return PropertyScanResult.objects.filter(user=self.request.user)

    @handle_property_error
    @action(detail=False, methods=['get'], url_path='scan-results')
    def scan_results(self, request):
        """Get pending scan results for the current user."""
        results = PropertyScanResult.objects.filter(user=request.user, status='pending')
        serializer = self.get_serializer(results, many=True)
        return create_success_response({'results': serializer.data})

    @action(detail=False, methods=['post'])
    def scan_properties(self, request):
        try:
            file = request.FILES.get('property_file')
            if not file:
                return create_success_response(
                    {"message": "No file provided"},
                    status.HTTP_400_BAD_REQUEST
                )

            # Validate file type
            filename = secure_filename(file.name)
            if not (filename.endswith('.xlsx') or filename.endswith('.xls')):
                return create_success_response(
                    {"message": "Currently we are only working with Excel files. Please upload an Excel file (.xlsx or .xls)"},
                    status.HTTP_400_BAD_REQUEST
                )

            # Read Excel file
            try:
                file_content = file.read()
                file_buffer = io.BytesIO(file_content)
                file.seek(0)  # Reset file pointer
                df = pd.read_excel(file_buffer)
                
                if df.empty:
                    return create_success_response(
                        {"message": "The Excel file is empty"},
                        status.HTTP_400_BAD_REQUEST
                    )
            except Exception as e:
                return create_success_response(
                    {"message": f"Invalid Excel file format: {str(e)}"},
                    status.HTTP_400_BAD_REQUEST
                )

            # Process with Claude
            data_str = df.to_string()
            prompt = self._generate_scan_prompt(data_str)
            properties_data = self._process_with_claude(prompt)

            if not properties_data:
                return create_success_response(
                    {"message": "No valid property data found"},
                    status.HTTP_400_BAD_REQUEST
                )

            # Create file record
            file_record = FileService.create_file_record(
                user=request.user,
                file=file,
                object_type='property_scan',
                document_subtype='scan'
            )

            # Create scan results
            scan_results = []
            for prop_data in properties_data:
                try:
                    scan_result = PropertyScanResult(
                        user=request.user,
                        file=file_record,
                        **self._prepare_scan_data(prop_data)
                    )
                    scan_results.append(scan_result)
                except (KeyError, ValueError) as e:
                    file_record.delete()
                    return create_success_response(
                        {"message": f"Invalid property data: {str(e)}"},
                        status.HTTP_400_BAD_REQUEST
                    )

            PropertyScanResult.objects.bulk_create(scan_results)

            return create_success_response({
                "message": "File processed successfully",
                "scan_results": PropertyScanResultSerializer(scan_results, many=True).data,
                "file": self._format_file_data(file_record)
            }, status.HTTP_201_CREATED)

        except Exception as e:
            logger.error(f"Error scanning properties: {str(e)}")
            return create_success_response(
                {"message": f"Error processing file: {str(e)}"},
                status.HTTP_500_INTERNAL_SERVER_ERROR
            )

    @action(detail=False, methods=['post'])
    def approve_scan(self, request):
        try:
            result_id = request.data.get('result_id')
            scan_result = self._get_pending_scan_result(result_id)
            
            property_data = self._prepare_property_data(request.data, scan_result)
            
            # Create the property with the calculated zestimate
            property = Property.objects.create(
                user=request.user,
                source_scan_file=scan_result.file,
                **property_data
            )

            scan_result.status = 'approved'
            scan_result.save()

            return create_success_response({
                "message": "Property created successfully",
                "property": PropertySerializer(property).data
            }, status.HTTP_201_CREATED)

        except PropertyScanResult.DoesNotExist:
            return create_success_response(
                {"message": "Scan result not found"},
                status.HTTP_404_NOT_FOUND
            )
        except Exception as e:
            logger.error(f"Error approving scan: {str(e)}")
            return create_success_response(
                {"message": f"Error approving scan: {str(e)}"},
                status.HTTP_500_INTERNAL_SERVER_ERROR
            )

    @action(detail=False, methods=['post'])
    def reject_scan(self, request):
        try:
            result_id = request.data.get('result_id')
            scan_result = self._get_pending_scan_result(result_id)
            
            scan_result.status = 'rejected'
            scan_result.save()

            return create_success_response({"message": "Scan result rejected successfully"})

        except PropertyScanResult.DoesNotExist:
            return create_success_response(
                {"message": "Scan result not found"},
                status.HTTP_404_NOT_FOUND
            )

    def _get_pending_scan_result(self, result_id):
        return PropertyScanResult.objects.get(
            id=result_id,
            user=self.request.user,
            status='pending'
        )

    def _generate_scan_prompt(self, data_str):
        return f"""Please analyze this property data and extract the following information for each property:
            - Address (primary and secondary if available)
            - City, State, and ZIP code
            - Purchase price (as a numeric value)
            - Purchase date (convert to YYYY-MM-DD format)
            - Number of bedrooms (as integer)
            - Number of bathrooms (as decimal if needed)
            - Square footage (as integer)

            Here's the data:
            {data_str}

            Please respond with a valid JSON array of property objects. Each object should have these exact field names:
            {{
                "address1": string,
                "address2": string or null,
                "city": string,
                "state": string (2 letters),
                "zip_code": string or null,
                "purchase_price": float,
                "purchase_date": "YYYY-MM-DD",
                "bedrooms": integer,
                "bathrooms": float,
                "square_feet": integer
            }}
        """

    def _process_with_claude(self, prompt):
        client = Anthropic(api_key=settings.ANTHROPIC_API_KEY)
        response = client.messages.create(
            model="claude-3-sonnet-20240229",
            messages=[{"role": "user", "content": prompt}],
            temperature=0,
            max_tokens=1500
        )

        response_text = response.content[0].text
        start_idx = response_text.find('[')
        end_idx = response_text.rfind(']') + 1

        if start_idx == -1 or end_idx == 0:
            return None

        try:
            json_str = response_text[start_idx:end_idx]
            return json.loads(json_str)
        except json.JSONDecodeError:
            return None

    def _prepare_scan_data(self, prop_data):
        return {
            'address1': prop_data['address1'],
            'address2': prop_data.get('address2'),
            'city': prop_data['city'],
            'state': prop_data['state'],
            'zip_code': prop_data.get('zip_code'),
            'purchase_price': float(prop_data['purchase_price']),
            'purchase_date': datetime.strptime(prop_data['purchase_date'], '%Y-%m-%d').date(),
            'bedrooms': int(prop_data['bedrooms']),
            'bathrooms': float(prop_data['bathrooms']),
            'square_feet': int(prop_data['square_feet'])
        }

    def _prepare_property_data(self, request_data, scan_result):
        # Get the base property data
        property_data = {
            'address1': request_data.get('address1', scan_result.address1),
            'address2': request_data.get('address2', scan_result.address2),
            'city': request_data.get('city', scan_result.city),
            'state': request_data.get('state', scan_result.state),
            'zip_code': request_data.get('zip_code', scan_result.zip_code),
            'purchase_price': Decimal(str(request_data.get('purchase_price', scan_result.purchase_price))),
            'purchase_date': datetime.strptime(
                request_data.get('purchase_date', scan_result.purchase_date.strftime('%Y-%m-%d')),
                '%Y-%m-%d'
            ).date(),
            'bedrooms': int(request_data.get('bedrooms', scan_result.bedrooms)),
            'bathrooms': float(request_data.get('bathrooms', scan_result.bathrooms)),
            'square_feet': int(request_data.get('square_feet', scan_result.square_feet)),
        }

        # Handle zestimate separately to allow null values
        zestimate = request_data.get('zestimate')
        if zestimate is not None:
            property_data['zestimate'] = Decimal(str(zestimate))
        else:
            property_data['zestimate'] = None

        return property_data

    def _format_file_data(self, file_record):
        return {
            "id": file_record.id,
            "file_name": file_record.file_name,
            "file_type": file_record.file_type,
            "file_size": file_record.file_size,
            "file_url": file_record.file_url,
            "created_at": file_record.created_at.isoformat()
        } 