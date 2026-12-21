from django.urls import path
from . import views as v
urlpatterns = [
    path('session/',v.SessionView.as_view()), path('auth/login/',v.LoginView.as_view()), path('auth/logout/',v.LogoutView.as_view()),
    path('auth/signup/<str:role>/',v.SignupView.as_view()), path('options/',v.OptionsView.as_view()),
    path('schemas/<str:kind>/',v.SchemaView.as_view()), path('schemas/<str:kind>/<int:pk>/',v.SchemaView.as_view()),
    path('inventory/',v.InventoryView.as_view()),path('inventory/<int:pk>/',v.InventoryView.as_view()),
    path('stock/<str:action>/',v.StockActionView.as_view()),path('borrowings/',v.BorrowingsView.as_view()),
    path('borrowings/<int:pk>/',v.BorrowingsView.as_view()),
    path('history/',v.HistoryView.as_view()), path('labels/',v.LabelsView.as_view()),path('barcodes/<int:pk>.svg',v.BarcodeView.as_view()),
    path('catalog-overview/',v.CatalogOverviewView.as_view()),
    path('catalog/<str:kind>/',v.CatalogView.as_view()),path('catalog/<str:kind>/<int:pk>/',v.CatalogView.as_view()),path('catalog/<str:kind>/<int:pk>/restore/',v.CatalogRestoreView.as_view()),
    path('cart/',v.CartView.as_view()),path('cart/<int:pk>/',v.CartView.as_view()),path('cart/checkout/',v.CheckoutView.as_view()),
    path('requests/',v.RequestsView.as_view()),path('requests/cancel-all/',v.RequestActionView.as_view(),{'action':'cancel-all'}),
    path('requests/<int:pk>/<str:action>/',v.RequestActionView.as_view()),
    path('staff/',v.StaffView.as_view()),path('staff/<int:pk>/<str:action>/',v.StaffActionView.as_view()),
    path('assignments/<int:pk>/',v.AssignmentView.as_view()),
    path('audit-logs/',v.AuditLogView.as_view()),
    path('web-scan/sessions/',v.WebScanSessionCreateView.as_view()),
    path('web-scan/sessions/<uuid:session_id>/',v.WebScanSessionDetailView.as_view()),
    path('web-scan/sessions/<uuid:session_id>/qr.svg',v.WebScanSessionQrView.as_view()),
    path('web-scan/sessions/<uuid:session_id>/events/',v.WebScanSessionEventsView.as_view()),
    path('<path:unknown>',v.UnknownView.as_view()),
]
