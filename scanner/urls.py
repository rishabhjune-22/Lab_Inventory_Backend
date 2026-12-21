from django.urls import path
from .views import api
urlpatterns = [
    path('scanner/ping/', api, {'operation': 'ping'}),
    path('auth/login/', api, {'operation': 'login'}),
    path('auth/refresh/', api, {'operation': 'refresh'}),
    path('auth/logout/', api, {'operation': 'logout'}),
    path('devices/register/', api, {'operation': 'device'}),
    path('departments/', api, {'operation': 'departments'}),
    path('inventory/components/lookup/', api, {'operation': 'lookup'}),
    path('directory/recipients/', api, {'operation': 'recipients'}),
    path('transactions/issue/', api, {'operation': 'issue'}),
    path('transactions/return/', api, {'operation': 'return'}),
    path('transactions/active-issues/', api, {'operation': 'active'}),
    path('transactions/status/<uuid:key>/', api, {'operation': 'status'}),
    path('web-scan/active/', api, {'operation': 'web_active'}),
    path('web-scan/pair/', api, {'operation': 'web_pair'}),
    path('web-scan/push/', api, {'operation': 'web_push'}),
]
