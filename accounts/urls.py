from django.contrib.auth.views import LogoutView
from django.urls import path
from . import views

urlpatterns = [
    path('login/', views.StaffLoginView.as_view(), name='login'),
    path('logout/', LogoutView.as_view(), name='logout'),
    path('requester/signup/', views.requester_signup, name='requester_signup'),
    path('signup/', views.signup, name='signup'),
    path('signup/submitted/', views.signup_done, name='signup_done'),
    path('superadmin/', views.superadmin, name='superadmin'),
    path('superadmin/staff/<int:pk>/review/', views.superadmin_review, name='superadmin_review'),
    path('superadmin/staff/<int:pk>/access/', views.superadmin_staff_access, name='superadmin_staff_access'),
    path('superadmin/staff/<int:pk>/department/', views.staff_assignment, name='staff_assignment'),
    path('superadmin/education/<str:kind>/new/', views.education_option, name='education_add'),
    path('superadmin/education/<str:kind>/<int:pk>/', views.education_option, name='education_edit'),
    path('superadmin/departments/new/', views.superadmin_department, name='superadmin_department'),
]
