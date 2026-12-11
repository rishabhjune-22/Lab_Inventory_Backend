from django.urls import include, path
from django.contrib import admin
urlpatterns = [
    path('api/v1/', include('scanner.urls')),
    path('accounts/', include('accounts.urls')),
    path('', include('requisitions.urls')),
    path('', include('inventory.urls')),
    path('admin/', admin.site.urls),
]
