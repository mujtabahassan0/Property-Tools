from rest_framework import serializers
from .models import FileSystem
class FileSystemSerializer(serializers.ModelSerializer):
    file_url = serializers.SerializerMethodField()

    class Meta:
        model = FileSystem
        fields = ['id', 'file_name', 'file_type', 'file_size', 'file_path', 'file_url', 'created_at']

    def get_file_url(self, obj):
        if obj.file_path:
            return obj.file_path.url
        return None