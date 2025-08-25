from rest_framework import serializers
from .models import Document
from property.serializers import PropertySerializer
from filesystem.models import FileSystem

class FileSystemSerializer(serializers.ModelSerializer):
    file_url = serializers.SerializerMethodField()
    document_type = serializers.CharField(source='object_type')
    upload_date = serializers.DateTimeField(source='created_at')
    property_name = serializers.SerializerMethodField()

    class Meta:
        model = FileSystem
        fields = [
            'id',
            'file_name',
            'file_type',
            'file_size',
            'file_url',
            'document_type',
            'document_subtype',
            'upload_date',
            'property_name'
        ]

    def get_file_url(self, obj):
        return obj.file_url

    def get_property_name(self, obj):
        if obj.property_id:
            return f"{obj.property_id.address1}, {obj.property_id.city}"
        return None

class DocumentListSerializer(serializers.ModelSerializer):
    document_type_display = serializers.CharField(source='get_document_type_display', read_only=True)
    property_name = serializers.CharField(source='property.property_name', read_only=True)

    class Meta:
        model = Document
        fields = [
            'id',
            'file_name',
            'file',
            'document_type',
            'document_sub_type',
            'document_type_display',
            'property',
            'property_name',
            'upload_date'
        ]
        read_only_fields = ['upload_date']

class DocumentDetailSerializer(serializers.ModelSerializer):
    document_type_display = serializers.CharField(source='get_document_type_display', read_only=True)
    property = PropertySerializer(read_only=True)

    class Meta:
        model = Document
        fields = [
            'id',
            'file_name',
            'file',
            'document_type',
            'document_sub_type',
            'document_type_display',
            'property',
            'upload_date',
            'user'
        ]
        read_only_fields = ['upload_date', 'user']

    def create(self, validated_data):
        validated_data['user'] = self.context['request'].user
        return super().create(validated_data)

class DocumentCreateSerializer(serializers.ModelSerializer):
    class Meta:
        model = Document
        fields = [
            'file_name',
            'file',
            'document_type',
            'document_sub_type',
            'property'
        ]

    def create(self, validated_data):
        validated_data['user'] = self.context['request'].user
        return super().create(validated_data)

from rest_framework import serializers
from .models import Document
from filesystem.models import FileSystem

class CombinedFileSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    file_name = serializers.CharField()
    file_url = serializers.URLField(allow_null=True)
    document_type = serializers.CharField()
    upload_date = serializers.DateTimeField()
    source_model = serializers.CharField()
    property_name = serializers.CharField(allow_null=True)
    
    def get_file_url(self, obj):
        if obj.get('source_model') == 'Document':
            return obj.get('file_url')
        elif obj.get('source_model') == 'FileSystem':
            return obj.get('file_url')
        return None