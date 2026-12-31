from django.conf import settings
from django.db import models
from django.db.models.functions import Lower
from django.utils import timezone
from inventory.models import Department


class StaffProfile(models.Model):
    class Status(models.TextChoices):
        PENDING = 'pending', 'Pending approval'
        APPROVED = 'approved', 'Approved'
        REJECTED = 'rejected', 'Rejected'

    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='staff_profile')
    full_name = models.CharField(max_length=150)
    email = models.EmailField(max_length=150, unique=True)
    department = models.ForeignKey(Department, on_delete=models.PROTECT, related_name='staff_profiles')
    designation = models.CharField(max_length=120)
    is_department_admin = models.BooleanField(default=False, db_default=False, db_index=True)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.PENDING)
    requested_at = models.DateTimeField(auto_now_add=True)
    reviewed_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name='reviewed_staff_profiles')
    reviewed_at = models.DateTimeField(null=True, blank=True)
    review_notes = models.CharField(max_length=500, blank=True)
    is_deleted = models.BooleanField(default=False, db_default=False, db_index=True)
    deleted_at = models.DateTimeField(null=True, blank=True)
    deleted_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name='deleted_staff_profiles')

    class Meta:
        ordering = ['-requested_at', '-pk']
        constraints = [models.UniqueConstraint(Lower('email'), name='unique_staff_email_case_insensitive')]

    def __str__(self):
        return f'{self.full_name} ({self.get_status_display()})'


class StaffAccountAction(models.Model):
    class Action(models.TextChoices):
        APPROVE = 'approve', 'Approved application'
        REJECT = 'reject', 'Rejected application'
        REAPPROVE = 'reapprove', 'Approved previously rejected application'
        ACTIVATE = 'activate', 'Activated account'
        DEACTIVATE = 'deactivate', 'Deactivated account'
        DELETE = 'delete', 'Deleted account'
    is_deleted = models.BooleanField(default=False, db_default=False, db_index=True)
    deleted_at = models.DateTimeField(null=True, blank=True)
    deleted_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name='deleted_accounts_staffaccountactions')

    profile = models.ForeignKey(StaffProfile, on_delete=models.PROTECT, related_name='account_actions')
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name='staff_account_actions')
    action = models.CharField(max_length=12, choices=Action.choices)
    token = models.UUIDField(null=True, blank=True, unique=True)
    notes = models.CharField(max_length=500, blank=True)
    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        ordering = ['-created_at', '-pk']


class RequesterProfile(models.Model):
    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='requester_profile')
    recipient = models.OneToOneField('inventory.Recipient', on_delete=models.PROTECT, related_name='requester_profile')
    full_name = models.CharField(max_length=150)
    roll_number = models.CharField(max_length=50, unique=True)
    contact_number = models.CharField(max_length=20, blank=True, db_default='')
    branch = models.CharField(max_length=120)
    branch_option = models.ForeignKey('AcademicBranch', null=True, blank=True, on_delete=models.PROTECT, related_name='requesters')
    email = models.EmailField(max_length=150, unique=True)
    course = models.CharField(max_length=100)
    course_option = models.ForeignKey('Course', null=True, blank=True, on_delete=models.PROTECT, related_name='requesters')
    specialization = models.ForeignKey('Specialization', null=True, blank=True, on_delete=models.PROTECT, related_name='requesters')
    created_at = models.DateTimeField(auto_now_add=True)
    is_deleted = models.BooleanField(default=False, db_default=False, db_index=True)
    deleted_at = models.DateTimeField(null=True, blank=True)
    deleted_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name='deleted_requester_profiles')

    class Meta:
        ordering = ['full_name']
        constraints = [
            models.UniqueConstraint(Lower('email'), name='unique_requester_email_case_insensitive'),
            models.UniqueConstraint(Lower('roll_number'), name='unique_requester_roll_case_insensitive'),
        ]

    def __str__(self):
        return f'{self.full_name} ({self.roll_number})'


class Course(models.Model):
    branches = models.ManyToManyField('AcademicBranch', blank=True, related_name='courses')
    name = models.CharField(max_length=100, unique=True)
    active = models.BooleanField(default=True)
    is_deleted = models.BooleanField(default=False, db_default=False, db_index=True)
    deleted_at = models.DateTimeField(null=True, blank=True)
    deleted_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name='deleted_courses')

    class Meta:
        ordering = ['name']
        constraints = [models.UniqueConstraint(Lower('name'), name='unique_course_name_case_insensitive', violation_error_message='A course with this name already exists.')]

    def __str__(self):
        return self.name


class Specialization(models.Model):
    academic_branch = models.ForeignKey('AcademicBranch', null=True, blank=True, on_delete=models.PROTECT, related_name='specializations')
    course = models.ForeignKey(Course, on_delete=models.PROTECT, related_name='specializations')
    name = models.CharField(max_length=120)
    active = models.BooleanField(default=True)
    is_deleted = models.BooleanField(default=False, db_default=False, db_index=True)
    deleted_at = models.DateTimeField(null=True, blank=True)
    deleted_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name='deleted_specializations')

    class Meta:
        ordering = ['course__name', 'name']
        constraints = [models.UniqueConstraint(Lower('name'), 'course', name='unique_specialization_per_course', violation_error_message='This specialization already exists for the selected course.')]

    def __str__(self):
        return f'{self.course.name} — {self.name}'


class AcademicBranch(models.Model):
    name = models.CharField(max_length=120, unique=True)
    department = models.ForeignKey(Department, null=True, blank=True, on_delete=models.PROTECT, related_name='academic_branches')
    active = models.BooleanField(default=True)
    is_deleted = models.BooleanField(default=False, db_default=False, db_index=True)
    deleted_at = models.DateTimeField(null=True, blank=True)
    deleted_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name='deleted_branches')

    class Meta:
        ordering = ['name']
        constraints = [models.UniqueConstraint(Lower('name'), name='unique_academic_branch_name', violation_error_message='A branch with this name already exists.')]

    def __str__(self):
        return self.name


class UserSession(models.Model):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='tracked_sessions')
    session_key = models.CharField(max_length=40, unique=True, db_index=True)
    active_role = models.CharField(max_length=20, blank=True, default='')
    ip_address = models.CharField(max_length=64, blank=True, default='')
    user_agent = models.CharField(max_length=300, blank=True, default='')
    device_label = models.CharField(max_length=120, blank=True, default='')
    logged_in_at = models.DateTimeField(default=timezone.now, db_index=True)
    last_seen_at = models.DateTimeField(default=timezone.now, db_index=True)
    ended_at = models.DateTimeField(null=True, blank=True, db_index=True)
    ended_reason = models.CharField(max_length=40, blank=True, default='')
    is_deleted = models.BooleanField(default=False, db_default=False, db_index=True)
    deleted_at = models.DateTimeField(null=True, blank=True)
    deleted_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name='deleted_user_sessions')

    class Meta:
        ordering = ['-last_seen_at', '-pk']

    def __str__(self):
        state = 'Active' if self.ended_at is None else f'Ended ({self.ended_reason or "closed"})'
        return f'{self.user} [{self.active_role or "user"}] · {state}'


class PasswordSecurity(models.Model):
    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='password_security')
    must_change_password = models.BooleanField(default=False, db_default=False, db_index=True)
    temp_password_set_at = models.DateTimeField(null=True, blank=True)
    temp_password_set_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name='issued_temp_passwords',
    )
    password_changed_at = models.DateTimeField(null=True, blank=True)
    is_deleted = models.BooleanField(default=False, db_default=False, db_index=True)
    deleted_at = models.DateTimeField(null=True, blank=True)
    deleted_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name='deleted_password_securities',
    )

    class Meta:
        verbose_name_plural = 'Password security states'

    def __str__(self):
        return f'{self.user} · {"Temp password (must change)" if self.must_change_password else "Normal"}'
