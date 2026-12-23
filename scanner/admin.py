from django.contrib import admin
from inventory.admin_mixins import ReadOnlyAdminMixin, SoftDeleteAdminMixin

from .models import (
    ScannerDevice,
    ScannerSession,
    ScannerTransaction,
    WebScanEvent,
    WebScanSession,
)


class WebScanEventInline(admin.TabularInline):
    model = WebScanEvent
    extra = 0
    readonly_fields = ('barcode', 'component_name', 'device', 'pushed_by', 'created_at')
    can_delete = False


@admin.register(ScannerDevice)
class ScannerDeviceAdmin(SoftDeleteAdminMixin, admin.ModelAdmin):
    list_display = ('id', 'label', 'device_id', 'user', 'last_seen_at')
    list_filter = ('last_seen_at',)
    search_fields = ('label', 'device_id', 'user__username')
    list_select_related = ('user',)
    raw_id_fields = ('user',)


@admin.register(ScannerSession)
class ScannerSessionAdmin(SoftDeleteAdminMixin, admin.ModelAdmin):
    list_display = ('id', 'device', 'active', 'expires_at', 'created_at')
    list_filter = ('active', 'expires_at', 'created_at')
    search_fields = ('id', 'device__label', 'device__device_id', 'device__user__username')
    list_select_related = ('device', 'device__user')
    readonly_fields = ('id', 'auth_hash', 'created_at')
    raw_id_fields = ('device',)


@admin.register(ScannerTransaction)
class ScannerTransactionAdmin(ReadOnlyAdminMixin, admin.ModelAdmin):
    list_display = ('id', 'kind', 'device', 'key', 'client_tx_id', 'created_at')
    list_filter = ('kind', 'created_at')
    search_fields = ('id', 'key', 'client_tx_id', 'device__label', 'device__device_id')
    list_select_related = ('device',)
    readonly_fields = ('id', 'key', 'client_tx_id', 'device', 'kind', 'payload_hash', 'receipt', 'created_at')


@admin.register(WebScanSession)
class WebScanSessionAdmin(SoftDeleteAdminMixin, admin.ModelAdmin):
    list_display = (
        'id',
        'mode',
        'pairing_code',
        'user',
        'department',
        'active',
        'paired_device',
        'paired_at',
        'expires_at',
        'updated_at',
    )
    list_filter = ('mode', 'active', 'department', 'created_at')
    search_fields = ('id', 'pairing_code', 'user__username', 'paired_device__label')
    list_select_related = ('user', 'department', 'paired_device')
    readonly_fields = ('id', 'created_at', 'updated_at', 'paired_at')
    raw_id_fields = ('user', 'department', 'paired_device')
    inlines = [WebScanEventInline]


@admin.register(WebScanEvent)
class WebScanEventAdmin(ReadOnlyAdminMixin, admin.ModelAdmin):
    list_display = ('id', 'session', 'barcode', 'component_name', 'device', 'pushed_by', 'created_at')
    list_filter = ('created_at', 'session__mode')
    search_fields = ('barcode', 'component_name', 'session__pairing_code', 'pushed_by__username')
    list_select_related = ('session', 'device', 'pushed_by')
    readonly_fields = ('session', 'barcode', 'component_name', 'device', 'pushed_by', 'created_at')
