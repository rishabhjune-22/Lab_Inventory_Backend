from django.conf import settings
from django.http import HttpResponse, HttpResponseRedirect
from django.views.decorators.http import require_safe


@require_safe
def index(request):
    if settings.PORTAL_FRONTEND_URL:
        response = HttpResponseRedirect(settings.PORTAL_FRONTEND_URL + request.get_full_path())
        response["Cache-Control"] = "no-store"
        return response
    path = settings.PORTAL_FRONTEND_DIST / 'index.html'
    if not path.exists():
        return HttpResponse('Build the React portal with: corepack pnpm --dir frontend install && corepack pnpm --dir frontend build', status=503, content_type='text/plain')
    response = HttpResponse(path.read_text(), content_type='text/html')
    response['Cache-Control'] = 'no-cache'
    return response
