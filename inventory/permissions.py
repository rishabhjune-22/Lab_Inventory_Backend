"""Department ownership for every staff-facing inventory read and write."""
from django.core.exceptions import PermissionDenied, ValidationError
from django.db.models import Q
from .models import Component, Department, Event


def staff_department_id(user):
    if not user.is_authenticated or not user.is_active or not (user.is_staff or user.is_superuser):
        raise PermissionDenied('A staff account is required.')
    if user.is_superuser:
        return None  # Superadmins have access to all departments, including unassigned stock.
    from accounts.models import StaffProfile
    department_id = StaffProfile.objects.filter(user_id=user.pk, status='approved').values_list('department_id', flat=True).first()
    if department_id is None:
        raise PermissionDenied('A department assignment is required. Ask the superadmin to assign your staff account to a department.')
    return department_id


def scoped(user, queryset, department_field='department_id'):
    department_id = staff_department_id(user)
    return queryset if user.is_superuser else queryset.filter(**{department_field: department_id})


def components_for(user):
    active_components = Component.objects.filter(
        Q(department__isnull=True) | Q(department__is_active=True, department__is_deleted=False),
        Q(item_type__isnull=True) | Q(item_type__is_active=True, item_type__is_deleted=False),
        is_deleted=False,
    )
    return scoped(user, active_components)


def events_for(user):
    return scoped(user, Event.objects.all(), 'component__department_id')


def departments_for(user):
    department_id = staff_department_id(user)
    active_departments = Department.objects.filter(is_active=True, is_deleted=False)
    return active_departments if user.is_superuser else active_departments.filter(pk=department_id)


def require_component_access(user, component):
    if not scoped(user, Component.objects.all()).filter(pk=component.pk).exists():
        raise PermissionDenied('This component is not in your assigned department.')


def receipt_department(user, requested_department):
    department_id = staff_department_id(user)
    if requested_department is not None and not requested_department.is_active:
        raise ValidationError('This department is deleted or inactive.')
    if user.is_superuser:
        return requested_department
    if requested_department is not None and requested_department.pk != department_id:
        raise PermissionDenied('Stock must belong to your assigned department.')
    dept = Department.objects.get(pk=department_id)
    if not dept.is_active:
        raise ValidationError('Your assigned department is inactive.')
    return dept


def scope_department_field(form, user):
    if not user.is_superuser:
        field = form.fields['department']
        field.queryset = departments_for(user)
        field.initial = staff_department_id(user)
        field.disabled = True
        field.help_text = 'Stock is restricted to your assigned department.'
    return form
