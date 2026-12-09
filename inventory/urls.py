from django.urls import path
from . import views, quantity_views as quantities

urlpatterns = [
    path('stock/receive/', quantities.register, name='register_stock'),
    path('', quantities.inventory, name='inventory'),
    path('issue/', quantities.issue, name='issue'),
    path('return/', quantities.return_stock, name='return'),
    path('maintenance/', quantities.repair, name='repair'),
    path('history/', quantities.history, name='history'),
    path('catalog/', views.catalog, name='catalog'),
    path('catalog/<str:kind>/new/', views.catalog_edit, name='catalog_add'),
    path('catalog/<str:kind>/<int:pk>/', views.catalog_edit, name='catalog_edit'),
    path('stock/<int:pk>/', quantities.detail, name='detail'),
    path('labels/', quantities.labels, name='labels'),
    path('barcode/<int:pk>.svg', quantities.barcode, name='barcode'),
]
