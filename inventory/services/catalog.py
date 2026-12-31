from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction, models
from django.db.models import Sum
from django.shortcuts import get_object_or_404
from django.utils import timezone
from ..models import Category, Component, Department, ItemType, Operation, Recipient, SubCategory
from .common import log, record_audit
from ..permissions import components_for, receipt_department, require_component_access, staff_department_id


@transaction.atomic
def save_catalog(user, token, instance):
    staff_department_id(user)
    if isinstance(instance, Component):
        if instance.pk:
            require_component_access(user, Component.objects.get(pk=instance.pk))
        instance.department = receipt_department(user, instance.department)
    from accounts.services import dept_admin_department_id
    if isinstance(instance, Department) and not user.is_superuser:
        raise PermissionDenied('Only a superadmin can create or edit departments.')
    da_dept = dept_admin_department_id(user)
    if da_dept is not None:
        if isinstance(instance, Category):
            if instance.pk and instance.department_id != da_dept:
                raise PermissionDenied('You can only edit categories belonging to your own department.')
            instance.department_id = da_dept
        elif isinstance(instance, SubCategory):
            if instance.category_id and instance.category.department_id != da_dept:
                raise PermissionDenied('You can only manage sub categories under your own department categories.')
    Operation.objects.create(token=token)
    model = type(instance)
    is_new = instance.pk is None
    if isinstance(instance, ItemType):
        normalized = ' '.join(instance.name.split())
        if not normalized:
            raise ValidationError('Enter an item type name.')
        key = normalized.casefold()
        existing = ItemType.objects.filter(key=key).exclude(pk=instance.pk).first()
        if existing is not None:
            if not is_new or existing.is_active:
                raise ValidationError('An item type with this name already exists (ignoring case).')
            existing.is_active = True
            existing.is_deleted = False
            existing.deleted_at = None
            existing.deleted_by = None
            existing.name = normalized
            existing.stock_type = instance.stock_type
            existing.save(update_fields=['is_active', 'is_deleted', 'deleted_at', 'deleted_by', 'name', 'stock_type'])
            Component.objects.filter(item_type=existing).update(name=normalized, stock_type=instance.stock_type)
            record_audit(
                user, 'catalog', 'item_type_restore',
                target_type='item_type', target_id=existing.pk,
                target_label=f'{existing.name} ({existing.barcode})',
                details=f'Restored item type {existing.name} ({existing.barcode})',
            )
            return existing
        previous = ItemType.objects.filter(pk=instance.pk).values('name', 'stock_type').first() if not is_new else None
        instance.name = normalized
        instance.key = key
        instance.full_clean()
        instance.save()
        if not is_new:
            Component.objects.filter(item_type=instance).update(name=normalized, stock_type=instance.stock_type)
            changes = []
            if previous and previous['name'] != instance.name:
                changes.append(f'name: "{previous["name"]}" -> "{instance.name}"')
            if previous and previous['stock_type'] != instance.stock_type:
                changes.append(f'stock_type: "{previous["stock_type"]}" -> "{instance.stock_type}"')
            detail_text = '; '.join(changes) if changes else f'Updated {instance.name} ({instance.barcode})'
        else:
            detail_text = f'Created item type {instance.name} ({instance.barcode}, {instance.stock_type})'
        record_audit(
            user, 'catalog', 'item_type_create' if is_new else 'item_type_update',
            target_type='item_type', target_id=instance.pk,
            target_label=f'{instance.name} ({instance.barcode})',
            details=detail_text,
        )
        return instance

    duplicates = model.objects.filter(name__iexact=instance.name).exclude(pk=instance.pk) if hasattr(instance, 'name') else model.objects.none()
    if isinstance(instance, Component):
        duplicates = duplicates.filter(department_id=instance.department_id)
    if duplicates.exists():
        raise ValidationError('A record with this name already exists (ignoring case).')
    previous_stock_type = None
    if isinstance(instance, Component) and instance.pk:
        original = Component.objects.get(pk=instance.pk)
        if original.name != instance.name:
            raise ValidationError('Component name cannot be changed here. Edit the shared item type instead.')
        previous_stock_type = original.stock_type
    if isinstance(instance, Component) and not instance.item_type_id:
        normalized = ' '.join(instance.name.split())
        instance.item_type, _ = ItemType.objects.get_or_create(key=normalized.casefold(), defaults={'name': normalized, 'stock_type': instance.stock_type})
        if not instance.item_type.is_active or instance.item_type.is_deleted:
            instance.item_type.is_active = True
            instance.item_type.is_deleted = False
            instance.item_type.deleted_at = None
            instance.item_type.deleted_by = None
            instance.item_type.name = normalized
            instance.item_type.save(update_fields=['is_active', 'is_deleted', 'deleted_at', 'deleted_by', 'name'])
    instance.full_clean()
    instance.save()
    if isinstance(instance, Department) and is_new:
        from accounts.models import AcademicBranch
        AcademicBranch.objects.get_or_create(name__iexact=instance.name, defaults={'name': instance.name, 'department': instance})
    if isinstance(instance, Component):
        if not is_new and previous_stock_type != instance.stock_type and not Component.objects.filter(item_type_id=instance.item_type_id).exclude(pk=instance.pk).exists():
            ItemType.objects.filter(pk=instance.item_type_id).update(stock_type=instance.stock_type)
        stock_type_note = f'; stock_type: {previous_stock_type} -> {instance.stock_type}' if (not is_new and previous_stock_type != instance.stock_type) else f'; stock_type: {instance.stock_type}'
        log('catalog', user, instance, 0, details=f'Department: {instance.department or "—"}; category: {instance.category or "—"}{stock_type_note}; minimum: {instance.minimum_stock_level}; unit: {instance.unit}; description: {instance.description}')
        record_audit(
            user, 'catalog', 'component_create' if is_new else 'component_update',
            target_type='component', target_id=instance.pk,
            target_label=f'{instance.name} ({instance.barcode})',
            department=instance.department,
            details=f'Category: {instance.category or "—"}{stock_type_note}; min: {instance.minimum_stock_level}; unit: {instance.unit}',
        )
    elif isinstance(instance, Department):
        record_audit(
            user, 'admin', 'department_create' if is_new else 'department_update',
            target_type='department', target_id=instance.pk,
            target_label=str(instance), department=instance,
            details=f'Code: {instance.code}; name: {instance.name}',
        )
    else:
        kind_key = model.__name__.lower()
        dept = getattr(instance, 'department', None)
        record_audit(
            user, 'catalog', f'{kind_key}_create' if is_new else f'{kind_key}_update',
            target_type=kind_key, target_id=instance.pk,
            target_label=str(instance), department=dept,
            details=str(instance),
        )
    return instance


def _soft_delete_target(user, kind, pk):
    if kind == 'department':
        if not user.is_superuser:
            raise PermissionDenied('Only a superadmin can delete or restore departments.')
        return Department, 'admin', 'department'
    if kind == 'item-type':
        staff_department_id(user)
        return ItemType, 'catalog', 'item_type'
    if kind == 'category':
        staff_department_id(user)
        return Category, 'catalog', 'category'
    if kind == 'sub-category':
        staff_department_id(user)
        return SubCategory, 'catalog', 'sub_category'
    if kind == 'recipient':
        staff_department_id(user)
        return Recipient, 'catalog', 'recipient'
    if kind == 'component':
        staff_department_id(user)
        return Component, 'catalog', 'component'
    if kind in ('course', 'branch', 'specialization'):
        from accounts.services import require_admin_or_dept_admin
        require_admin_or_dept_admin(user)
        from accounts.models import AcademicBranch, Course, Specialization
        mapping = {
            'course': (Course, 'course'),
            'branch': (AcademicBranch, 'branch'),
            'specialization': (Specialization, 'specialization'),
        }
        model, target_type = mapping[kind]
        return model, 'admin', target_type
    raise ValidationError('Soft delete is only supported for item types, departments, courses, branches, and specializations.')


def _check_dept_admin_catalog_access(user, obj):
    from accounts.services import dept_admin_department_id
    from accounts.models import AcademicBranch, Course, Specialization
    da_dept = dept_admin_department_id(user)
    if da_dept is None:
        return
    if isinstance(obj, Category) and obj.department_id != da_dept:
        raise PermissionDenied('You can only modify categories belonging to your own department.')
    if isinstance(obj, SubCategory) and obj.category.department_id != da_dept:
        raise PermissionDenied('You can only modify sub categories under your own department.')
    if isinstance(obj, AcademicBranch) and obj.department_id != da_dept:
        raise PermissionDenied('You can only modify branches belonging to your own department.')
    if isinstance(obj, Specialization) and (not obj.academic_branch_id or obj.academic_branch.department_id != da_dept):
        raise PermissionDenied('You can only modify specializations belonging to your own department.')
    if isinstance(obj, Course):
        branch_depts = set(obj.branches.values_list('department_id', flat=True))
        if not branch_depts or branch_depts != {da_dept}:
            raise PermissionDenied('Department Admins can only delete or restore courses exclusive to their own department.')


def _catalog_audit_department(obj):
    from accounts.models import AcademicBranch, Specialization
    if isinstance(obj, Department):
        return obj
    if isinstance(obj, (Component, Category, AcademicBranch)):
        return obj.department
    if isinstance(obj, SubCategory):
        return obj.category.department
    if isinstance(obj, Specialization) and obj.academic_branch_id:
        return obj.academic_branch.department
    return None


@transaction.atomic
def soft_delete_catalog(user, token, kind, pk):
    model, category, target_type = _soft_delete_target(user, kind, pk)
    Operation.objects.create(token=token)
    obj = get_object_or_404(model.objects.select_for_update(), pk=pk)
    if isinstance(obj, Component):
        require_component_access(user, obj)
    _check_dept_admin_catalog_access(user, obj)
    if obj.is_deleted:
        raise ValidationError('This record is already deleted.')
    obj.is_deleted = True
    obj.deleted_at = timezone.now()
    obj.deleted_by = user
    fields = ['is_deleted', 'deleted_at', 'deleted_by']
    if hasattr(obj, 'is_active'):
        obj.is_active = False
        fields.append('is_active')
    if hasattr(obj, 'active'):
        obj.active = False
        fields.append('active')
    obj.save(update_fields=fields)
    label = f'{obj.name} ({obj.barcode})' if isinstance(obj, ItemType) else str(obj)
    record_audit(
        user, category, f'{target_type}_soft_delete',
        target_type=target_type, target_id=obj.pk, target_label=label,
        department=_catalog_audit_department(obj),
        details=f'Soft-deleted {label} (is_deleted=True)',
    )
    return obj


@transaction.atomic
def restore_catalog(user, token, kind, pk):
    model, category, target_type = _soft_delete_target(user, kind, pk)
    Operation.objects.create(token=token)
    obj = get_object_or_404(model.objects.select_for_update(), pk=pk)
    if isinstance(obj, Component):
        require_component_access(user, obj)
    _check_dept_admin_catalog_access(user, obj)
    if not obj.is_deleted:
        raise ValidationError('This record is already active.')
    obj.is_deleted = False
    obj.deleted_at = None
    obj.deleted_by = None
    fields = ['is_deleted', 'deleted_at', 'deleted_by']
    if hasattr(obj, 'is_active'):
        obj.is_active = True
        fields.append('is_active')
    if hasattr(obj, 'active'):
        obj.active = True
        fields.append('active')
    obj.save(update_fields=fields)
    label = f'{obj.name} ({obj.barcode})' if isinstance(obj, ItemType) else str(obj)
    record_audit(
        user, category, f'{target_type}_restore',
        target_type=target_type, target_id=obj.pk, target_label=label,
        department=_catalog_audit_department(obj),
        details=f'Restored {label} (is_deleted=False)',
    )
    return obj


def inventory_summary(user):
    components = components_for(user).select_related('item_type', 'department', 'category').order_by('name')
    for component in components:
        component.available_quantity = component.available
        component.issued_quantity = component.borrowings.filter(closed_at__isnull=True).aggregate(n=Sum(models.F('quantity') - models.F('returned') - models.F('damaged') - models.F('missing')))['n'] or 0
        component.low_stock = component.available < component.minimum_stock_level
    return components
