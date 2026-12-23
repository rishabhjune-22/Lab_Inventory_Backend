"""Shared Django Admin mixins that enforce soft delete across all project models."""
from django.contrib import admin, messages
from django.utils import timezone


def _soft_delete_instance(obj, user):
    now = timezone.now()
    fields = []
    if hasattr(obj, 'is_deleted'):
        obj.is_deleted = True
        fields.append('is_deleted')
    if hasattr(obj, 'deleted_at'):
        obj.deleted_at = now
        fields.append('deleted_at')
    if hasattr(obj, 'deleted_by'):
        obj.deleted_by = user if (user and user.is_authenticated) else None
        fields.append('deleted_by')
    if hasattr(obj, 'is_active'):
        obj.is_active = False
        fields.append('is_active')
    if hasattr(obj, 'active'):
        obj.active = False
        fields.append('active')
    if fields:
        obj.save(update_fields=fields)


class SoftDeleteAdminMixin:
    """Ensures Django Admin deletions mark is_deleted=True instead of hard-deleting rows."""

    def get_list_display(self, request):
        cols = list(super().get_list_display(request))
        if 'is_deleted' not in cols:
            cols.append('is_deleted')
        return tuple(cols)

    def get_list_filter(self, request):
        filters = list(super().get_list_filter(request))
        if 'is_deleted' not in filters:
            filters.append('is_deleted')
        return tuple(filters)

    def get_readonly_fields(self, request, obj=None):
        ro = list(super().get_readonly_fields(request, obj))
        for fname in ('is_deleted', 'deleted_at', 'deleted_by'):
            if fname not in ro and fname in {f.name for f in self.model._meta.fields}:
                ro.append(fname)
        return tuple(ro)

    def delete_model(self, request, obj):
        from inventory.services.common import record_audit
        _soft_delete_instance(obj, request.user)
        record_audit(
            request.user, 'admin', f'{obj._meta.model_name}_admin_soft_delete',
            target_type=obj._meta.model_name, target_id=obj.pk,
            target_label=str(obj)[:200],
            details=f'Soft-deleted {obj._meta.verbose_name} via Django Admin (is_deleted=True)',
        )

    def delete_queryset(self, request, queryset):
        from inventory.services.common import record_audit
        now = timezone.now()
        updates = {'is_deleted': True, 'deleted_at': now}
        field_names = {f.name for f in self.model._meta.fields}
        if 'deleted_by' in field_names:
            updates['deleted_by'] = request.user if request.user.is_authenticated else None
        if 'is_active' in field_names:
            updates['is_active'] = False
        if 'active' in field_names:
            updates['active'] = False
        count = queryset.update(**updates)
        record_audit(
            request.user, 'admin', f'{self.model._meta.model_name}_admin_bulk_soft_delete',
            target_type=self.model._meta.model_name,
            target_label=f'{count} row(s)',
            details=f'Bulk soft-deleted {count} {self.model._meta.verbose_name_plural} via Django Admin (is_deleted=True)',
        )
        self.message_user(
            request,
            f'Soft-deleted {count} {self.model._meta.verbose_name_plural} (is_deleted=True).',
            messages.SUCCESS,
        )

    @admin.action(description='Restore selected soft-deleted records')
    def restore_selected(self, request, queryset):
        field_names = {f.name for f in self.model._meta.fields}
        updates = {'is_deleted': False, 'deleted_at': None}
        if 'deleted_by' in field_names:
            updates['deleted_by'] = None
        if 'is_active' in field_names:
            updates['is_active'] = True
        if 'active' in field_names:
            updates['active'] = True
        count = queryset.update(**updates)
        self.message_user(request, f'Restored {count} record(s) (is_deleted=False).', messages.SUCCESS)


class ReadOnlyAdminMixin(SoftDeleteAdminMixin):
    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False
