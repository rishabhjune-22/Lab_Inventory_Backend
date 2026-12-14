from django.http import JsonResponse
from django.views.csrf import csrf_failure


def failure(request, reason=''):
    if request.path.startswith('/api/portal/v1/'):
        return JsonResponse({'detail': 'CSRF verification failed. Refresh the page and try again.'}, status=403)
    return csrf_failure(request, reason=reason)
