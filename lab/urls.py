from django.contrib import admin
from django.urls import include, path, re_path
from portal.spa import index

urlpatterns = [
    path('admin/', admin.site.urls),
    path('api/portal/v1/', include('portal.urls')),
    path('api/v1/', include('scanner.urls')),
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
