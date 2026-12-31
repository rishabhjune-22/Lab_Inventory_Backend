from django.conf import settings
from django.core.validators import RegexValidator
from django.db import models
from django.db.models import Q
from django.db.models.functions import Lower
from django.utils import timezone


code_validator = RegexValidator(r'^[A-Z0-9_-]{2,15}$', 'Use 2–15 uppercase letters, digits, hyphens, or underscores.')


class Department(models.Model):
    name = models.CharField(max_length=120, unique=True)
    code = models.CharField(max_length=15, unique=True, validators=[code_validator])
    description = models.TextField(blank=True)
    is_active = models.BooleanField(default=True, db_default=True, db_index=True)
    is_deleted = models.BooleanField(default=False, db_default=False, db_index=True)
    deleted_at = models.DateTimeField(null=True, blank=True)
    deleted_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name='deleted_departments',
    )

    class Meta:
        ordering = ['code']

    def __str__(self):
        return f'{self.code} — {self.name}'


class Category(models.Model):
    name = models.CharField(max_length=120, unique=True)
    code = models.CharField(max_length=15, unique=True, validators=[code_validator])
    description = models.TextField(blank=True)
    department = models.ForeignKey('Department', null=True, blank=True, on_delete=models.PROTECT, related_name='categories')
    is_deleted = models.BooleanField(default=False, db_default=False, db_index=True)
    deleted_at = models.DateTimeField(null=True, blank=True)
    deleted_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name='deleted_inventory_categorys')

    class Meta:
        ordering = ['name']

    def __str__(self):
        return self.name


class SubCategory(models.Model):
    category = models.ForeignKey(Category, on_delete=models.PROTECT, related_name='subcategories')
    name = models.CharField(max_length=120)
    code = models.CharField(max_length=15, validators=[code_validator])
    description = models.TextField(blank=True)
    is_deleted = models.BooleanField(default=False, db_default=False, db_index=True)
    deleted_at = models.DateTimeField(null=True, blank=True)
    deleted_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name='deleted_inventory_subcategories',
    )

    class Meta:
        ordering = ['category__name', 'name']
        verbose_name_plural = 'sub categories'
        constraints = [
            models.UniqueConstraint(Lower('name'), 'category', name='unique_subcategory_name_per_category'),
            models.UniqueConstraint(Lower('code'), 'category', name='unique_subcategory_code_per_category'),
        ]

    def __str__(self):
        return f'{self.category.name} → {self.name}'


class Recipient(models.Model):
    identifier = models.CharField(max_length=50, unique=True)
    full_name = models.CharField(max_length=150)
    email = models.EmailField(unique=True)
    department = models.ForeignKey(Department, null=True, blank=True, on_delete=models.PROTECT)
    is_deleted = models.BooleanField(default=False, db_default=False, db_index=True)
    deleted_at = models.DateTimeField(null=True, blank=True)
    deleted_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name='deleted_inventory_recipients')

    class Meta:
        ordering = ['full_name']

    def __str__(self):
        return f'{self.identifier} — {self.full_name}'


class StockType(models.TextChoices):
    REUSABLE = 'reusable', 'Returnable units'
    CONSUMABLE = 'consumable', 'Consumable (used up on issue)'


class ItemType(models.Model):
    name = models.CharField(max_length=120)
    key = models.CharField(max_length=150, unique=True)
    stock_type = models.CharField(max_length=10, choices=StockType.choices, default=StockType.REUSABLE, db_default=StockType.REUSABLE)
    is_active = models.BooleanField(default=True, db_default=True, db_index=True)
    is_deleted = models.BooleanField(default=False, db_default=False, db_index=True)
    deleted_at = models.DateTimeField(null=True, blank=True)
    deleted_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name='deleted_item_types',
    )

    @property
    def barcode(self):
        return f'TYP-{self.pk:06d}'

    def __str__(self):
        return self.name


class Component(models.Model):
    StockType = StockType

    name = models.CharField(max_length=120)
    item_type = models.ForeignKey(ItemType, null=True, blank=True, on_delete=models.PROTECT, related_name='department_stocks')
    available = models.PositiveIntegerField(default=0)
    blocked = models.PositiveIntegerField(default=0)
    location = models.CharField(max_length=120, default='Lab store')
    department = models.ForeignKey(Department, null=True, blank=True, on_delete=models.PROTECT)
    category = models.ForeignKey(Category, null=True, blank=True, on_delete=models.PROTECT)
    sub_category = models.ForeignKey(SubCategory, null=True, blank=True, on_delete=models.PROTECT, related_name='components')
    description = models.TextField(blank=True)
    stock_type = models.CharField(max_length=10, choices=StockType.choices, default=StockType.REUSABLE)
    unit = models.CharField(max_length=30, default='pcs')
    minimum_stock_level = models.PositiveIntegerField(default=0)
    is_deleted = models.BooleanField(default=False, db_default=False, db_index=True)
    deleted_at = models.DateTimeField(null=True, blank=True)
    deleted_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name='deleted_inventory_components')

    class Meta:
        constraints = [
            models.UniqueConstraint(Lower('name'), 'department', condition=Q(department__isnull=False), name='component_name_per_department', violation_error_message='A component with this name already exists in this department (ignoring case).'),
            models.UniqueConstraint(Lower('name'), condition=Q(department__isnull=True), name='unique_unassigned_component_name', violation_error_message='An unassigned component with this name already exists (ignoring case).'),
            models.CheckConstraint(condition=Q(item_type__isnull=False), name='component_shared_barcode_required'),
            models.UniqueConstraint(fields=['item_type', 'department'], condition=Q(department__isnull=False), name='one_type_balance_per_department'),
            models.UniqueConstraint(fields=['item_type'], condition=Q(department__isnull=True), name='one_unassigned_type_balance'),
        ]

    @property
    def barcode(self):
        return self.item_type.barcode if self.item_type_id else ''

    def save(self, *args, **kwargs):
        if not self.item_type_id:
            normalized = ' '.join(self.name.split())
            self.item_type, _ = ItemType.objects.get_or_create(key=normalized.casefold(), defaults={'name': normalized, 'stock_type': self.stock_type})
            if not self.item_type.is_active or self.item_type.is_deleted:
                self.item_type.is_active = True
                self.item_type.is_deleted = False
                self.item_type.deleted_at = None
                self.item_type.deleted_by = None
                self.item_type.name = normalized
                self.item_type.save(update_fields=['is_active', 'is_deleted', 'deleted_at', 'deleted_by', 'name'])
        super().save(*args, **kwargs)

    def __str__(self):
        return f'{self.name} ({self.department.code})' if self.department_id else self.name


class Borrowing(models.Model):
    component = models.ForeignKey(Component, on_delete=models.PROTECT, related_name='borrowings')
    student_roll = models.CharField(max_length=50, db_index=True)
    recipient = models.ForeignKey(Recipient, null=True, blank=True, on_delete=models.PROTECT)
    quantity = models.PositiveIntegerField()
    returned = models.PositiveIntegerField(default=0)
    damaged = models.PositiveIntegerField(default=0)
    missing = models.PositiveIntegerField(default=0)
    issued_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name='quantity_issues')
    issued_at = models.DateTimeField(default=timezone.now)
    due_date = models.DateField(null=True, blank=True)
    closed_at = models.DateTimeField(null=True, blank=True)
    closed_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name='quantity_returns')
    remarks = models.CharField(max_length=400, blank=True)
    is_deleted = models.BooleanField(default=False, db_default=False, db_index=True)
    deleted_at = models.DateTimeField(null=True, blank=True)
    deleted_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name='deleted_inventory_borrowings')

    @property
    def outstanding(self):
        return self.quantity - self.returned - self.damaged - self.missing

    class Meta:
        ordering = ['-issued_at', '-pk']
        constraints = [
            models.CheckConstraint(condition=Q(quantity__gt=0), name='positive_borrowing_quantity'),
            models.CheckConstraint(condition=Q(quantity__gte=models.F('returned') + models.F('damaged') + models.F('missing')), name='borrowing_accounted_limit'),
            models.CheckConstraint(condition=Q(closed_at__isnull=True) | Q(quantity=models.F('returned') + models.F('damaged') + models.F('missing')), name='closed_borrowing_fully_accounted'),
        ]


class Operation(models.Model):
    token = models.UUIDField(primary_key=True)
    created_at = models.DateTimeField(auto_now_add=True)
    is_deleted = models.BooleanField(default=False, db_default=False, db_index=True)
    deleted_at = models.DateTimeField(null=True, blank=True)
    deleted_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name='deleted_inventory_operations')


class Event(models.Model):
    ACTIONS = [
        ('register', 'Registered'), ('issue', 'Issued'), ('return', 'Returned'),
        ('consume', 'Consumable issued'), ('repair', 'Maintenance completed'), ('catalog', 'Catalog updated'),
    ]
    action = models.CharField(max_length=10, choices=ACTIONS)
    component = models.ForeignKey(Component, on_delete=models.PROTECT)
    borrowing = models.ForeignKey(Borrowing, null=True, blank=True, on_delete=models.PROTECT)
    recipient = models.ForeignKey(Recipient, null=True, blank=True, on_delete=models.PROTECT)
    student_roll = models.CharField(max_length=50, blank=True, db_index=True)
    staff = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    quantity = models.PositiveIntegerField()
    missing = models.PositiveIntegerField(default=0)
    details = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    is_deleted = models.BooleanField(default=False, db_default=False, db_index=True)
    deleted_at = models.DateTimeField(null=True, blank=True)
    deleted_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name='deleted_inventory_events')

    @property
    def borrower(self):
        return self.student_roll or (self.borrowing.student_roll if self.borrowing_id else '')

    class Meta:
        ordering = ['-created_at', '-pk']


class AuditLog(models.Model):
    class Category(models.TextChoices):
        AUTH = 'auth', 'Authentication'
        STOCK = 'stock', 'Stock'
        CATALOG = 'catalog', 'Catalog'
        REQUEST = 'request', 'Requests'
        ADMIN = 'admin', 'Administration'
        SCANNER = 'scanner', 'Scanner'
    is_deleted = models.BooleanField(default=False, db_default=False, db_index=True)
    deleted_at = models.DateTimeField(null=True, blank=True)
    deleted_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name='deleted_inventory_auditlogs')

    created_at = models.DateTimeField(auto_now_add=True, db_index=True)
    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name='audit_logs',
    )
    actor_name = models.CharField(max_length=150, blank=True)
    actor_role = models.CharField(max_length=20, blank=True)
    category = models.CharField(max_length=20, choices=Category.choices, db_index=True)
    action = models.CharField(max_length=64, db_index=True)
    target_type = models.CharField(max_length=50, blank=True, db_index=True)
    target_id = models.CharField(max_length=64, blank=True)
    target_label = models.CharField(max_length=200, blank=True)
    department = models.ForeignKey(
        Department,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name='audit_logs',
    )
    department_code = models.CharField(max_length=20, blank=True)
    details = models.TextField(blank=True)
    ip_address = models.GenericIPAddressField(null=True, blank=True)

    class Meta:
        ordering = ['-created_at', '-pk']


class EmailLog(models.Model):
    class EventType(models.TextChoices):
        ACCOUNT_CREATED = 'account_created', 'Account created'
        ITEM_ISSUED = 'item_issued', 'Item issued'
        DUE_DATE_NOTICE = 'due_date_notice', 'Return due date'
        DUE_REMINDER_5D = 'due_reminder_5d', 'Return reminder (5 days left)'
        DUE_REMINDER_TODAY = 'due_reminder_today', 'Return reminder (due today)'
        RETURN_SUCCESS = 'return_success', 'Return successful'
        MANUAL_REMINDER = 'manual_reminder', 'Return reminder (manual)'
        TEMP_PASSWORD = 'temp_password', 'Temporary password'
    is_deleted = models.BooleanField(default=False, db_default=False, db_index=True)
    deleted_at = models.DateTimeField(null=True, blank=True)
    deleted_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name='deleted_inventory_emaillogs')

    class Status(models.TextChoices):
        SENT = 'sent', 'Sent'
        SKIPPED = 'skipped', 'Skipped (not configured)'
        FAILED = 'failed', 'Failed'

    created_at = models.DateTimeField(auto_now_add=True, db_index=True)
    event_type = models.CharField(max_length=32, choices=EventType.choices, db_index=True)
    recipient_email = models.EmailField(max_length=150)
    recipient_name = models.CharField(max_length=150, blank=True)
    subject = models.CharField(max_length=255)
    body = models.TextField()
    status = models.CharField(max_length=16, choices=Status.choices, db_index=True)
    error = models.TextField(blank=True)
    borrowing = models.ForeignKey(Borrowing, null=True, blank=True, on_delete=models.SET_NULL, related_name='email_logs')
    requester = models.ForeignKey('accounts.RequesterProfile', null=True, blank=True, on_delete=models.SET_NULL, related_name='email_logs')
    dedupe_key = models.CharField(max_length=160, null=True, blank=True, unique=True)

    class Meta:
        ordering = ['-created_at', '-pk']

    def __str__(self):
        return f'{self.get_event_type_display()} -> {self.recipient_email} ({self.status})'


def item_type_image_upload_path(instance, filename):
    import os
    from uuid import uuid4
    ext = os.path.splitext(filename or '')[1].lower()
    if ext not in ('.jpg', '.jpeg', '.png', '.webp', '.gif'):
        ext = '.png'
    return f'item-types/{instance.item_type_id}/{uuid4().hex}{ext}'


class ItemTypeImage(models.Model):
    item_type = models.ForeignKey(ItemType, on_delete=models.CASCADE, related_name='images')
    image = models.FileField(upload_to=item_type_image_upload_path)
    label = models.CharField(max_length=120, blank=True, default='')
    sort_order = models.PositiveIntegerField(default=0)
    uploaded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name='uploaded_item_type_images',
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    is_deleted = models.BooleanField(default=False, db_default=False, db_index=True)
    deleted_at = models.DateTimeField(null=True, blank=True)
    deleted_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name='deleted_inventory_itemtypeimages',
    )

    class Meta:
        ordering = ['sort_order', 'pk']

    def __str__(self):
        tag = f' — {self.label}' if self.label else ''
        return f'{self.item_type.name} image #{self.pk}{tag}'
