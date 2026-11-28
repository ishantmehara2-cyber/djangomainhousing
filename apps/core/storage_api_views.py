import os
import json
import logging
from django.http import JsonResponse, HttpResponse, Http404
from django.views.decorators.csrf import csrf_exempt
from django.conf import settings
from apps.core.services.storage.storage_manager import storage_manager

logger = logging.getLogger(__name__)


@csrf_exempt
def storage_providers_view(request):
    """
    GET /api/storage/providers/
    Returns list of available storage providers and active default provider.
    """
    if request.method != 'GET':
        return JsonResponse({'success': False, 'error': 'Only GET method is allowed.'}, status=405)

    default_provider = getattr(settings, 'DEFAULT_STORAGE_PROVIDER', 's3')
    providers = ['local', 's3', 'google_drive', 'alfresco']

    return JsonResponse({
        'success': True,
        'default_provider': default_provider,
        'available_providers': providers
    })


@csrf_exempt
def storage_upload_view(request):
    """
    POST /api/storage/upload/
    Uploads a file to a specified storage provider and destination path.
    Multipart form-data:
    - file: File object
    - provider: (optional) 's3', 'google_drive', 'alfresco', 'local'
    - destination_path: (optional) path/filename in storage
    """
    if request.method != 'POST':
        return JsonResponse({'success': False, 'error': 'Only POST method is allowed.'}, status=405)

    try:
        uploaded_file = request.FILES.get('file')
        if not uploaded_file:
            return JsonResponse({'success': False, 'error': 'No file provided in request.FILES["file"].'}, status=400)

        provider = request.POST.get('provider', getattr(settings, 'DEFAULT_STORAGE_PROVIDER', 's3'))
        destination_path = request.POST.get('destination_path', f"uploads/{uploaded_file.name}")

        wrapper = storage_manager.get_wrapper(provider)
        saved_path = wrapper.upload_file(uploaded_file, destination_path)
        file_url = wrapper.get_url(saved_path)

        return JsonResponse({
            'success': True,
            'provider': provider,
            'saved_path': saved_path,
            'file_url': file_url,
            'filename': uploaded_file.name,
            'file_size': uploaded_file.size
        })
    except Exception as e:
        logger.exception("Error in storage_upload_view:")
        return JsonResponse({'success': False, 'error': str(e)}, status=500)


@csrf_exempt
def storage_transfer_view(request):
    """
    POST /api/storage/transfer/
    Transfers a file from one storage provider to another via API.
    JSON payload:
    {
        "file_path": "source/path/file.jpg",
        "source_provider": "s3",
        "target_provider": "google_drive",
        "target_destination_path": "optional/target/path.jpg"
    }
    """
    if request.method != 'POST':
        return JsonResponse({'success': False, 'error': 'Only POST method is allowed.'}, status=405)

    try:
        if request.content_type == 'application/json':
            data = json.loads(request.body)
        else:
            data = request.POST

        file_path = data.get('file_path')
        if not file_path:
            return JsonResponse({'success': False, 'error': 'Missing required parameter "file_path".'}, status=400)

        source_provider = data.get('source_provider', 's3')
        target_provider = data.get('target_provider', 'google_drive')
        target_destination_path = data.get('target_destination_path')

        result = storage_manager.transfer_file(
            file_path=file_path,
            source_provider=source_provider,
            target_provider=target_provider,
            target_destination_path=target_destination_path
        )

        status_code = 200 if result.get('success') else 400
        return JsonResponse(result, status=status_code)

    except Exception as e:
        logger.exception("Error in storage_transfer_view:")
        return JsonResponse({'success': False, 'error': str(e)}, status=500)


@csrf_exempt
def storage_download_view(request):
    """
    GET /api/storage/download/?provider=s3&file_path=path/to/file.pdf
    Downloads a file from the specified storage provider.
    """
    if request.method != 'GET':
        return JsonResponse({'success': False, 'error': 'Only GET method is allowed.'}, status=405)

    try:
        provider = request.GET.get('provider', 's3')
        file_path = request.GET.get('file_path')

        if not file_path:
            return JsonResponse({'success': False, 'error': 'Missing required query parameter "file_path".'}, status=400)

        wrapper = storage_manager.get_wrapper(provider)
        if not wrapper.file_exists(file_path):
            raise Http404(f"File '{file_path}' not found in provider '{provider}'.")

        file_bytes = wrapper.download_file(file_path)
        if not file_bytes:
            raise Http404(f"Unable to read file content for '{file_path}' from provider '{provider}'.")

        filename = os.path.basename(file_path)
        response = HttpResponse(file_bytes, content_type='application/octet-stream')
        response['Content-Disposition'] = f'attachment; filename="{filename}"'
        return response

    except Http404 as h404:
        return JsonResponse({'success': False, 'error': str(h404)}, status=404)
    except Exception as e:
        logger.exception("Error in storage_download_view:")
        return JsonResponse({'success': False, 'error': str(e)}, status=500)
