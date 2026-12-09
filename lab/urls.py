from django.urls import include, path

urlpatterns = [
    path('api/v1/', include('scanner.urls')),
    path('accounts/', include('accounts.urls')),
    path('', include('requisitions.urls')),
    path('', include('inventory.urls')),
]
