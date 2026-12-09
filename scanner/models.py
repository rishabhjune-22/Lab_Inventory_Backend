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

    class Meta:
        constraints = [models.UniqueConstraint(fields=['user', 'device_id'], name='scanner_user_device_unique')]


class ScannerSession(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid4, editable=False)
    device = models.ForeignKey(ScannerDevice, on_delete=models.CASCADE)
    auth_hash = models.CharField(max_length=128)
    active = models.BooleanField(default=True)
    expires_at = models.DateTimeField()
    created_at = models.DateTimeField(default=timezone.now)


class ScannerTransaction(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid4, editable=False)
    key = models.UUIDField(unique=True)
    client_tx_id = models.UUIDField(unique=True)
    device = models.ForeignKey(ScannerDevice, on_delete=models.PROTECT)
    kind = models.CharField(max_length=10)
    payload_hash = models.CharField(max_length=64)
    receipt = models.JSONField(default=dict)
    created_at = models.DateTimeField(default=timezone.now)
