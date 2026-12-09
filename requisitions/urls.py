from django.urls import path
from . import views

urlpatterns = [
    path('requester/', views.available_stock, name='requester_stock'),
    path('requester/request/new/', views.new_request, name='new_request'),
    path('requester/cart/', views.view_cart, name='view_cart'),
    path('requester/stock/cart/add/<int:pk>/', views.cart_add, name='cart_add'),
    path('requester/cart/quantity/<int:pk>/update/', views.cart_update, name='cart_update'),
    path('requester/cart/quantity/<int:pk>/remove/', views.cart_remove, name='cart_remove'),
    path('requester/cart/checkout/', views.cart_checkout, name='cart_checkout'),
    path('requester/stock/request-now/<int:pk>/', views.request_now, name='request_now'),
    path('requester/requests/', views.my_requests, name='my_requests'),
    path('requester/requests/cancel-all/', views.requester_cancel_all, name='requester_cancel_all'),
    path('requester/requests/<int:pk>/cancel-units/', views.requester_cancel_units, name='requester_cancel_units'),
    path('requester/requests/<int:pk>/cancel/', views.requester_cancel, name='requester_cancel'),
    path('requests/', views.staff_requests, name='staff_requests'),
    path('requests/<int:pk>/handle/', views.staff_handle_request, name='staff_handle_request'),
]
