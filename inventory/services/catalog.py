from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction, models
from django.db.models import Count, Q, Sum
from ..models import Component, Department, ItemType, Operation
from .common import log
from ..permissions import components_for, receipt_department, require_component_access, staff_department_id


@transaction.atomic
def save_catalog(user, token, instance):
    staff_department_id(user)
    if isinstance(instance, Component):
        if instance.pk:
            require_component_access(user, Component.objects.get(pk=instance.pk))
        instance.department = receipt_department(user, instance.department)
    if isinstance(instance, Department) and not user.is_superuser:
        raise PermissionDenied('Only a superadmin can create or edit departments.')
    Operation.objects.create(token=token)
    model = type(instance)
    duplicates = model.objects.filter(name__iexact=instance.name).exclude(pk=instance.pk) if hasattr(instance, 'name') else model.objects.none()
    if isinstance(instance, Component):
        duplicates = duplicates.filter(department_id=instance.department_id)
    if duplicates.exists():
        raise ValidationError('A record with this name already exists (ignoring case).')
    if isinstance(instance, Component) and instance.pk:
        original = Component.objects.get(pk=instance.pk)
        if original.name != instance.name or original.stock_type != instance.stock_type:
            raise ValidationError('Component name and stock type cannot be changed. Register a distinct component instead.')
    is_new = instance.pk is None
    if isinstance(instance, Component) and not instance.item_type_id:
        instance.item_type, _ = ItemType.objects.get_or_create(key=' '.join(instance.name.split()).casefold(), defaults={'name': instance.name})
    instance.full_clean()
    instance.save()
    if isinstance(instance, Department) and is_new:
        from accounts.models import AcademicBranch
        AcademicBranch.objects.get_or_create(name__iexact=instance.name, defaults={'name': instance.name, 'department': instance})
    if isinstance(instance, Component):
        log('catalog', user, instance, 0, details=f'Department: {instance.department or "—"}; category: {instance.category or "—"}; minimum: {instance.minimum_stock_level}; unit: {instance.unit}; description: {instance.description}')
    return instance


def inventory_summary(user):
    components = components_for(user).select_related('item_type', 'department', 'category').order_by('name')
    for component in components:
        component.available_quantity = component.available
        component.issued_quantity = component.borrowings.filter(closed_at__isnull=True).aggregate(n=Sum(models.F('quantity') - models.F('returned') - models.F('damaged') - models.F('missing')))['n'] or 0
        component.low_stock = component.available < component.minimum_stock_level
    return components
