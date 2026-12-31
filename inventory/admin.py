from django.contrib import admin
from inventory.admin_mixins import ReadOnlyAdminMixin, SoftDeleteAdminMixin

from .models import (
    AuditLog,
    Borrowing,
    Category,
    Component,
    Department,
    EmailLog,
    Event,
    ItemType,
    ItemTypeImage,
    Operation,
    Recipient,
    SubCategory,
)


@admin.register(Department)
class DepartmentAdmin(SoftDeleteAdminMixin, admin.ModelAdmin):
    list_display = ('code', 'name', 'is_active', 'is_deleted', 'deleted_at')
    list_filter = ('is_active', 'is_deleted')
    search_fields = ('code', 'name', 'description')
    list_select_related = ('deleted_by',)
    readonly_fields = ('deleted_at', 'deleted_by')


@admin.register(Category)
class CategoryAdmin(SoftDeleteAdminMixin, admin.ModelAdmin):
    list_display = ('code', 'name', 'department')
    list_filter = ('department',)
    search_fields = ('code', 'name', 'description')
    list_select_related = ('department',)
    autocomplete_fields = ('department',)


@admin.register(Recipient)
class RecipientAdmin(SoftDeleteAdminMixin, admin.ModelAdmin):
    list_display = ('identifier', 'full_name', 'email', 'department')
    list_filter = ('department',)
    search_fields = ('identifier', 'full_name', 'email')
    list_select_related = ('department',)
    autocomplete_fields = ('department',)


@admin.register(ItemType)
class ItemTypeAdmin(SoftDeleteAdminMixin, admin.ModelAdmin):
    list_display = ('barcode_display', 'name', 'key', 'stock_type', 'is_active', 'is_deleted', 'deleted_at')
    list_filter = ('stock_type', 'is_active', 'is_deleted')
    search_fields = ('name', 'key')
    list_select_related = ('deleted_by',)
    readonly_fields = ('barcode_display', 'deleted_at', 'deleted_by')

    @admin.display(description='Barcode')
    def barcode_display(self, obj):
        return obj.barcode if obj.pk is not None else '—'


@admin.register(Component)
class ComponentAdmin(SoftDeleteAdminMixin, admin.ModelAdmin):
    list_display = (
        'name',
        'barcode',
        'department',
        'category',
        'sub_category',
        'stock_type',
        'available',
        'blocked',
        'unit',
        'minimum_stock_level',
        'location',
    )
    list_filter = ('stock_type', 'department', 'category', 'sub_category')
    search_fields = ('name', 'location', 'description', 'item_type__name', 'item_type__key')
    list_select_related = ('item_type', 'department', 'category', 'sub_category')
    readonly_fields = ('barcode',)
    autocomplete_fields = ('item_type', 'department', 'category', 'sub_category')


@admin.register(Borrowing)
class BorrowingAdmin(SoftDeleteAdminMixin, admin.ModelAdmin):
    list_display = (
        'id',
        'component',
        'student_roll',
        'quantity',
        'returned',
        'damaged',
        'missing',
        'outstanding_display',
        'issued_by',
        'issued_at',
        'due_date',
        'closed_at',
    )
    list_filter = ('issued_at', 'closed_at', 'component__department')
    search_fields = ('student_roll', 'component__name', 'recipient__full_name', 'recipient__identifier', 'remarks')
    list_select_related = ('component', 'component__department', 'recipient', 'issued_by', 'closed_by')
    raw_id_fields = ('component', 'recipient', 'issued_by', 'closed_by')
    readonly_fields = ('outstanding_display',)

    @admin.display(description='Outstanding')
    def outstanding_display(self, obj):
        if obj.pk is None or obj.quantity is None:
            return '—'
        return obj.outstanding


@admin.register(Operation)
class OperationAdmin(ReadOnlyAdminMixin, admin.ModelAdmin):
    list_display = ('token', 'created_at')
    list_filter = ('created_at',)
    search_fields = ('token',)
    readonly_fields = ('token', 'created_at')


@admin.register(Event)
class EventAdmin(ReadOnlyAdminMixin, admin.ModelAdmin):
    list_display = ('created_at', 'action', 'component', 'quantity', 'missing', 'student_roll', 'staff', 'borrowing')
    list_filter = ('action', 'created_at', 'component__department')
    search_fields = ('component__name', 'student_roll', 'staff__username', 'details')
    list_select_related = ('component', 'component__department', 'borrowing', 'recipient', 'staff')
    readonly_fields = (
        'action',
        'component',
        'borrowing',
        'recipient',
        'student_roll',
        'staff',
        'quantity',
        'missing',
        'details',
        'created_at',
    )


@admin.register(AuditLog)
class AuditLogAdmin(ReadOnlyAdminMixin, admin.ModelAdmin):
    list_display = (
        'created_at',
        'category',
        'action',
        'actor_name',
        'actor_role',
        'department_code',
        'target_type',
        'target_label',
        'ip_address',
    )
    list_filter = ('category', 'action', 'actor_role', 'target_type', 'department_code', 'created_at')
    search_fields = ('actor_name', 'action', 'target_type', 'target_id', 'target_label', 'department_code', 'details')
    list_select_related = ('actor', 'department')
    readonly_fields = (
        'created_at',
        'actor',
        'actor_name',
        'actor_role',
        'category',
        'action',
        'target_type',
        'target_id',
        'target_label',
        'department',
        'department_code',
        'details',
        'ip_address',
    )


@admin.register(EmailLog)
class EmailLogAdmin(ReadOnlyAdminMixin, admin.ModelAdmin):
    list_display = ('created_at', 'event_type', 'status', 'recipient_email', 'recipient_name', 'subject', 'borrowing')
    list_filter = ('event_type', 'status', 'created_at')
    search_fields = ('recipient_email', 'recipient_name', 'subject', 'body', 'error', 'dedupe_key')
    list_select_related = ('borrowing', 'requester')
    readonly_fields = (
        'created_at',
        'event_type',
        'status',
        'recipient_email',
        'recipient_name',
        'subject',
        'body',
        'error',
        'borrowing',
        'requester',
        'dedupe_key',
    )


@admin.register(ItemTypeImage)
class ItemTypeImageAdmin(SoftDeleteAdminMixin, admin.ModelAdmin):
    list_display = ('id', 'item_type', 'label', 'image', 'sort_order', 'uploaded_by', 'created_at', 'is_deleted')
    list_filter = ('is_deleted', 'created_at')
    search_fields = ('item_type__name', 'label', 'image')
    list_select_related = ('item_type', 'uploaded_by', 'deleted_by')
    readonly_fields = ('created_at', 'updated_at', 'deleted_at', 'deleted_by')
    raw_id_fields = ('item_type', 'uploaded_by')


@admin.register(SubCategory)
class SubCategoryAdmin(SoftDeleteAdminMixin, admin.ModelAdmin):
    list_display = ('code', 'name', 'category', 'is_deleted')
    list_filter = ('category', 'is_deleted')
    search_fields = ('code', 'name', 'description', 'category__name', 'category__code')
    list_select_related = ('category', 'deleted_by')
    readonly_fields = ('deleted_at', 'deleted_by')
    autocomplete_fields = ('category',)
