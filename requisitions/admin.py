from django.contrib import admin
from inventory.admin_mixins import ReadOnlyAdminMixin, SoftDeleteAdminMixin

from .models import (
    CancelledUnits,
    Cart,
    CartLine,
    RequestCancellation,
    RequestLine,
    StockRequest,
)


class RequestLineInline(admin.TabularInline):
    model = RequestLine
    extra = 0
    raw_id_fields = ('component', 'borrowing', 'event')


class CartLineInline(admin.TabularInline):
    model = CartLine
    extra = 0
    raw_id_fields = ('component',)


class CancelledUnitsInline(admin.TabularInline):
    model = CancelledUnits
    extra = 0
    raw_id_fields = ('line',)


@admin.register(StockRequest)
class StockRequestAdmin(SoftDeleteAdminMixin, admin.ModelAdmin):
    list_display = ('id', 'requester', 'department', 'status', 'created_at', 'handled_by', 'handled_at', 'cancelled_at')
    list_filter = ('status', 'department', 'created_at')
    search_fields = ('requester__full_name', 'requester__roll_number', 'notes', 'staff_notes', 'token', 'submission_group')
    list_select_related = ('requester', 'department', 'handled_by')
    readonly_fields = ('token', 'submission_group', 'created_at', 'handled_at', 'cancelled_at')
    raw_id_fields = ('requester', 'department', 'handled_by')
    inlines = [RequestLineInline]


@admin.register(RequestLine)
class RequestLineAdmin(SoftDeleteAdminMixin, admin.ModelAdmin):
    list_display = ('id', 'request', 'component', 'quantity', 'cancelled_quantity', 'remaining_quantity_display', 'borrowing', 'event')
    list_filter = ('request__status', 'request__department')
    search_fields = ('request__requester__roll_number', 'request__requester__full_name', 'component__name')
    list_select_related = ('request', 'component', 'borrowing', 'event')
    raw_id_fields = ('request', 'component', 'borrowing', 'event')
    readonly_fields = ('remaining_quantity_display',)

    @admin.display(description='Remaining quantity')
    def remaining_quantity_display(self, obj):
        if obj.pk is None or obj.quantity is None:
            return '—'
        return obj.remaining_quantity


@admin.register(Cart)
class CartAdmin(SoftDeleteAdminMixin, admin.ModelAdmin):
    list_display = ('id', 'requester', 'revision', 'updated_at')
    search_fields = ('requester__full_name', 'requester__roll_number', 'revision')
    list_select_related = ('requester',)
    readonly_fields = ('revision', 'updated_at')
    raw_id_fields = ('requester',)
    inlines = [CartLineInline]


@admin.register(CartLine)
class CartLineAdmin(SoftDeleteAdminMixin, admin.ModelAdmin):
    list_display = ('id', 'cart', 'component', 'quantity')
    search_fields = ('cart__requester__roll_number', 'cart__requester__full_name', 'component__name')
    list_select_related = ('cart', 'cart__requester', 'component')
    raw_id_fields = ('cart', 'component')


@admin.register(RequestCancellation)
class RequestCancellationAdmin(ReadOnlyAdminMixin, admin.ModelAdmin):
    list_display = ('id', 'request', 'user', 'token', 'created_at')
    list_filter = ('created_at',)
    search_fields = ('request__requester__roll_number', 'user__username', 'token')
    list_select_related = ('request', 'user')
    readonly_fields = ('request', 'token', 'user', 'created_at')
    inlines = [CancelledUnitsInline]


@admin.register(CancelledUnits)
class CancelledUnitsAdmin(ReadOnlyAdminMixin, admin.ModelAdmin):
    list_display = ('id', 'cancellation', 'line', 'quantity')
    search_fields = ('cancellation__request__requester__roll_number', 'line__component__name')
    list_select_related = ('cancellation', 'line', 'line__component')
    readonly_fields = ('cancellation', 'line', 'quantity')
