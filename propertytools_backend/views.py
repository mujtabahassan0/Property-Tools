from django.http import JsonResponse
from django.utils import timezone

def health_check(request):
    """
    Health check endpoint that returns server status information.
    """
    return JsonResponse({
        'status': '✅ healthy',
        'timestamp': timezone.now().isoformat(),
        'version': '1.0.0',  # You can update this with your actual version
        'message': 'PropertyToolsAI server is running 🚀'
    }) 