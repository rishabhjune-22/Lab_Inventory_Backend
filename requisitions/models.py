from uuid import uuid4
from django.conf import settings
from django.db import models
from django.db.models import Q
from django.utils import timezone


class StockRequest(models.Model):
    class Status(models.TextChoices):
        PENDING = 'pending', 'Pending'
        FULFILLED = 'fulfilled', 'Issued'
        REJECTED = 'rejected', 'Rejected'
        CANCELLED = 'cancelled', 'Cancelled'
    is_deleted = models.BooleanField(default=False, db_default=False, db_index=True)
    deleted_at = models.DateTimeField(null=True, blank=True)
    deleted_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name='deleted_requisitions_stockrequests')

    requester = models.ForeignKey('accounts.RequesterProfile', on_delete=models.PROTECT, related_name='stock_requests')
    token = models.UUIDField(unique=True)
    submission_group = models.UUIDField(null=True, blank=True, db_index=True)
    department = models.ForeignKey('inventory.Department', null=True, blank=True, on_delete=models.PROTECT)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.PENDING)
    notes = models.CharField(max_length=400, blank=True)
    expected_return_date = models.DateField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    handled_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT)
    handled_at = models.DateTimeField(null=True, blank=True)
    cancelled_at = models.DateTimeField(null=True, blank=True)
    staff_notes = models.CharField(max_length=400, blank=True)

    class Meta:
        ordering = ['-created_at', '-pk']

    @property
    def reference(self):
        if self.department_id:
            code = self.department.code
        else:
            code = 'MIXED' if any(line.component.department_id for line in self.lines.all()) else 'UNASSIGNED'
        return f'REQ-{code}-{self.pk:06d}'

    @property
    def department_label(self):
        if self.department_id:
            return self.department.name
        if any(line.component.department_id for line in self.lines.all()):
            return 'Multiple departments (historical)'
        return 'Unassigned stock'



class RequestLine(models.Model):
    request = models.ForeignKey(StockRequest, on_delete=models.CASCADE, related_name='lines')
    component = models.ForeignKey('inventory.Component', null=True, blank=True, on_delete=models.PROTECT)
    quantity = models.PositiveIntegerField()
    cancelled_quantity = models.PositiveIntegerField(default=0)
    borrowing = models.ForeignKey('inventory.Borrowing', null=True, blank=True, on_delete=models.PROTECT)
    event = models.ForeignKey('inventory.Event', null=True, blank=True, on_delete=models.PROTECT)
    is_deleted = models.BooleanField(default=False, db_default=False, db_index=True)
    deleted_at = models.DateTimeField(null=True, blank=True)
    deleted_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name='deleted_requisitions_requestlines')

    class Meta:
        ordering = ['pk']
        constraints = [
            models.CheckConstraint(condition=Q(quantity__gt=0), name='positive_request_quantity'),
            models.CheckConstraint(condition=Q(cancelled_quantity__lte=models.F('quantity')), name='cancelled_request_quantity_limit'),
            models.CheckConstraint(condition=Q(component__isnull=False), name='request_component_required'),
        ]

    @property
    def remaining_quantity(self):
        return self.quantity - self.cancelled_quantity

    @property
    def unit(self):
        return self.component.unit


class Cart(models.Model):
    requester = models.OneToOneField('accounts.RequesterProfile', on_delete=models.CASCADE, related_name='cart')
    revision = models.UUIDField(default=uuid4, editable=False)
    updated_at = models.DateTimeField(auto_now=True)
    is_deleted = models.BooleanField(default=False, db_default=False, db_index=True)
    deleted_at = models.DateTimeField(null=True, blank=True)
    deleted_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name='deleted_requisitions_carts')


class CartLine(models.Model):
    cart = models.ForeignKey(Cart, on_delete=models.CASCADE, related_name='lines')
    component = models.ForeignKey('inventory.Component', null=True, blank=True, on_delete=models.PROTECT)
    quantity = models.PositiveIntegerField()
    is_deleted = models.BooleanField(default=False, db_default=False, db_index=True)
    deleted_at = models.DateTimeField(null=True, blank=True)
    deleted_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name='deleted_requisitions_cartlines')

    class Meta:
        ordering = ['pk']
        constraints = [
            models.CheckConstraint(condition=Q(quantity__gt=0), name='positive_cart_quantity'),
            models.CheckConstraint(condition=Q(component__isnull=False), name='cart_component_required'),
            models.UniqueConstraint(fields=['cart', 'component'], name='unique_component_per_cart'),
        ]

    @property
    def unit(self):
        return self.component.unit


class RequestCancellation(models.Model):
    request = models.ForeignKey(StockRequest, on_delete=models.PROTECT, related_name='cancellations')
    token = models.UUIDField(unique=True)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    created_at = models.DateTimeField(default=timezone.now)
    is_deleted = models.BooleanField(default=False, db_default=False, db_index=True)
    deleted_at = models.DateTimeField(null=True, blank=True)
    deleted_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name='deleted_requisitions_requestcancellations')

    class Meta:
        ordering = ['-created_at', '-pk']


class CancelledUnits(models.Model):
    cancellation = models.ForeignKey(RequestCancellation, on_delete=models.CASCADE, related_name='lines')
    line = models.ForeignKey(RequestLine, on_delete=models.PROTECT, related_name='cancellation_entries')
    quantity = models.PositiveIntegerField()
    is_deleted = models.BooleanField(default=False, db_default=False, db_index=True)
    deleted_at = models.DateTimeField(null=True, blank=True)
    deleted_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name='deleted_requisitions_cancelledunitss')

    class Meta:
        constraints = [
            models.CheckConstraint(condition=Q(quantity__gt=0), name='positive_cancelled_units'),
            models.UniqueConstraint(fields=['cancellation', 'line'], name='unique_line_per_cancellation'),
        ]
