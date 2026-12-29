from django.contrib import admin
from django.urls import include, path, re_path
from django.conf import settings
from django.http import FileResponse, Http404
from portal.spa import index


def serve_media(request, path):
    from pathlib import Path
    root_dir = Path(settings.MEDIA_ROOT).resolve()
    full = (root_dir / path).resolve()
    if not str(full).startswith(str(root_dir) + '/') or not full.is_file():
        raise Http404()
    resp = FileResponse(open(full, 'rb'))
    resp['X-Content-Type-Options'] = 'nosniff'
    resp['Content-Security-Policy'] = "default-src 'none'; sandbox"
    return resp

urlpatterns = [
    path('admin/', admin.site.urls),
    path('api/portal/v1/', include('portal.urls')),
    path('api/v1/', include('scanner.urls')),
    re_path(r'^media/(?P<path>item-types/\d+/[a-f0-9]+\.(?:png|jpg|jpeg|webp|gif))$', serve_media),
    # Compatibility pages remain available for rollback and parity checks.
    path('legacy/accounts/', include('accounts.urls')),
    path('legacy/', include('requisitions.urls')),
    path('legacy/', include('inventory.urls')),
    path('', index, name='react_portal'),
]

for route in (
    'accounts/login/', 'accounts/signup/', 'accounts/signup/submitted/', 'accounts/requester/signup/',
    'accounts/superadmin/', 'accounts/superadmin/academics/', 'accounts/superadmin/departments/new/', 'accounts/superadmin/audit-logs/',
    'accounts/superadmin/requesters/', 'accounts/superadmin/requesters/new/',
    'requester/', 'requester/cart/', 'requester/requests/', 'requester/request/new/',
    'stock/receive/', 'issue/', 'return/', 'maintenance/', 'history/', 'labels/', 'requests/', 'catalog/', 'reports/',
):
    urlpatterns.append(path(route, index))
urlpatterns += [
    re_path(r'^stock/\d+/$', index),
    re_path(r'^requesters/\d+/$', index),
    re_path(r'^catalog/[^/]+/(?:new|\d+)/$', index),
    re_path(r'^accounts/superadmin/(?:assignment/\d+/|staff/\d+/department/|requesters/\d+/|education/(?:branch|course|specialization)/(?:new|\d+)/)$', index),
]
