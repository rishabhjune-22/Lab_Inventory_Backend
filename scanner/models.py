from uuid import uuid4
from django.conf import settings
from django.db import models
from django.utils import timezone


class ScannerDevice(models.Model):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    device_id = models.CharField(max_length=64)
    label = models.CharField(max_length=128)
    public_key_pem = models.TextField(blank=True)
    last_seen_at = models.DateTimeField(default=timezone.now)
    is_deleted = models.BooleanField(default=False, db_default=False, db_index=True)
    deleted_at = models.DateTimeField(null=True, blank=True)
    deleted_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name='deleted_scanner_scannerdevices')

    class Meta:
        constraints = [models.UniqueConstraint(fields=['user', 'device_id'], name='scanner_user_device_unique')]


class ScannerSession(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid4, editable=False)
    device = models.ForeignKey(ScannerDevice, on_delete=models.CASCADE)
    auth_hash = models.CharField(max_length=128)
    active = models.BooleanField(default=True)
    expires_at = models.DateTimeField()
    created_at = models.DateTimeField(default=timezone.now)
    is_deleted = models.BooleanField(default=False, db_default=False, db_index=True)
    deleted_at = models.DateTimeField(null=True, blank=True)
    deleted_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name='deleted_scanner_scannersessions')


class ScannerTransaction(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid4, editable=False)
    key = models.UUIDField(unique=True)
    client_tx_id = models.UUIDField(unique=True)
    device = models.ForeignKey(ScannerDevice, on_delete=models.PROTECT)
    kind = models.CharField(max_length=10)
    payload_hash = models.CharField(max_length=64)
    receipt = models.JSONField(default=dict)
    created_at = models.DateTimeField(default=timezone.now)
    is_deleted = models.BooleanField(default=False, db_default=False, db_index=True)
    deleted_at = models.DateTimeField(null=True, blank=True)
    deleted_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name='deleted_scanner_scannertransactions')


class WebScanSession(models.Model):
    class Mode(models.TextChoices):
        ISSUE = 'issue', 'Web issue'
        RETURN = 'return', 'Web return'
    is_deleted = models.BooleanField(default=False, db_default=False, db_index=True)
    deleted_at = models.DateTimeField(null=True, blank=True)
    deleted_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name='deleted_scanner_webscansessions')

    id = models.UUIDField(primary_key=True, default=uuid4, editable=False)
    pairing_code = models.CharField(max_length=6, db_index=True)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='web_scan_sessions')
    department = models.ForeignKey('inventory.Department', null=True, blank=True, on_delete=models.SET_NULL)
    mode = models.CharField(max_length=10, choices=Mode.choices, db_index=True)
    active = models.BooleanField(default=True, db_index=True)
    paired_device = models.ForeignKey(ScannerDevice, null=True, blank=True, on_delete=models.SET_NULL, related_name='paired_web_sessions')
    paired_at = models.DateTimeField(null=True, blank=True)
    expires_at = models.DateTimeField(db_index=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-updated_at', '-created_at']


class WebScanEvent(models.Model):
    session = models.ForeignKey(WebScanSession, on_delete=models.CASCADE, related_name='events')
    barcode = models.CharField(max_length=30)
    component_name = models.CharField(max_length=120, blank=True)
    device = models.ForeignKey(ScannerDevice, null=True, blank=True, on_delete=models.SET_NULL)
    pushed_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL)
    created_at = models.DateTimeField(auto_now_add=True)
    is_deleted = models.BooleanField(default=False, db_default=False, db_index=True)
    deleted_at = models.DateTimeField(null=True, blank=True)
    deleted_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name='deleted_scanner_webscanevents')

    class Meta:
        ordering = ['pk']
