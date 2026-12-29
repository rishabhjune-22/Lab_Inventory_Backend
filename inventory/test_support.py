"""Fixtures for ordinary staff with an explicit department assignment."""
from django.contrib.auth import get_user_model
from accounts.models import StaffProfile
from .models import Department


def make_staff(username, password=None, department=None):
    if department is None:
        department, _ = Department.objects.get_or_create(code='LAB', defaults={'name': 'Pilot laboratory'})
    email = f'{username}@iitbhilai.ac.in'
    user = get_user_model().objects.create_user(username, email=email, password=password, is_staff=True)
    StaffProfile.objects.create(
        user=user, full_name=username, email=email, department=department,
        designation='Lab staff', status='approved',
    )
    return user
