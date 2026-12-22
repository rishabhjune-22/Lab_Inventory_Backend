from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.db.models import Q
from django.utils import timezone
from inventory.services.common import record_audit
from .models import StaffAccountAction, StaffProfile


def require_superadmin(user):
    if not user.is_authenticated or not user.is_active or not user.is_superuser:
        raise PermissionDenied('Only a superadmin can manage staff approvals and departments.')


@transaction.atomic
def submit_signup(full_name, email, department, designation, password):
    User = get_user_model()
    email = email.strip().lower()
    if User.objects.filter(Q(email__iexact=email) | Q(username__iexact=email)).exists() or StaffProfile.objects.filter(email__iexact=email).exists():
        raise ValidationError('An account or application already exists for this email.')
    user = User.objects.create_user(
        username=email, email=email, first_name=full_name,
        password=password, is_active=False, is_staff=False, is_superuser=False,
    )
    profile = StaffProfile.objects.create(
        user=user, full_name=full_name, email=email, department=department, designation=designation,
    )
    record_audit(
        user, 'auth', 'staff_signup',
        target_type='staff_profile', target_id=profile.pk,
        target_label=f'{full_name} ({email})', department=department,
        details=f'Designation: {designation}', actor_name=email,
    )
    return profile


@transaction.atomic
def review_signup(admin, profile_id, decision, notes=''):
    require_superadmin(admin)
    if decision not in ['approve', 'reject']:
        raise ValidationError('Choose approve or reject.')
    profile = StaffProfile.objects.select_for_update().select_related('user').get(pk=profile_id)
    if profile.is_deleted:
        raise ValidationError('This staff record has been deleted.')
    if profile.status != StaffProfile.Status.PENDING:
        raise ValidationError('This application has already been reviewed. No account changes were made.')
    user = profile.user
    if user.is_superuser:
        raise ValidationError('Superadmin accounts cannot be changed through staff approval.')
    approved = decision == 'approve'
    user.is_active = approved
    user.is_staff = approved
    user.save(update_fields=['is_active', 'is_staff'])
    profile.status = StaffProfile.Status.APPROVED if approved else StaffProfile.Status.REJECTED
    profile.reviewed_by = admin
    profile.reviewed_at = timezone.now()
    profile.review_notes = notes
    profile.save(update_fields=['status', 'reviewed_by', 'reviewed_at', 'review_notes'])
    StaffAccountAction.objects.create(profile=profile, actor=admin, action=decision, notes=notes, created_at=profile.reviewed_at)
    record_audit(
        admin, 'admin', f'staff_{decision}',
        target_type='staff_profile', target_id=profile.pk,
        target_label=f'{profile.full_name} ({profile.email})', department=profile.department,
        details=notes or f'Staff application {decision}d',
    )
    return profile


@transaction.atomic
def manage_staff_account(admin, profile_id, action, token, notes=''):
    require_superadmin(admin)
    profile = StaffProfile.objects.select_for_update().get(pk=profile_id)
    user = get_user_model().objects.select_for_update().get(pk=profile.user_id)
    if user.is_superuser or user.pk == admin.pk:
        raise ValidationError('Superadmin accounts cannot be changed through staff management.')
    if profile.is_deleted:
        raise ValidationError('This staff record has been deleted.')
    if not token or StaffAccountAction.objects.filter(token=token).exists():
        raise ValidationError('This action was already submitted. Refresh the staff list.')
    if action == 'reapprove':
        if profile.status != StaffProfile.Status.REJECTED:
            raise ValidationError('Only a rejected staff application can be approved again.')
        profile.status = StaffProfile.Status.APPROVED
        profile.reviewed_by = admin
        profile.reviewed_at = timezone.now()
        profile.review_notes = notes
        profile.save(update_fields=['status', 'reviewed_by', 'reviewed_at', 'review_notes'])
        user.is_active = user.is_staff = True
    elif action in ('activate', 'deactivate'):
        if profile.status != StaffProfile.Status.APPROVED or not user.is_staff:
            raise ValidationError('Only an approved staff account can be activated or deactivated.')
        desired = action == 'activate'
        if user.is_active == desired:
            raise ValidationError('The account is already in that state. Refresh the staff list.')
        user.is_active = desired
    else:
        raise ValidationError('Choose a valid staff account action.')
    user.save(update_fields=['is_active', 'is_staff'])
    StaffAccountAction.objects.create(profile=profile, actor=admin, action=action, token=token, notes=notes)
    record_audit(
        admin, 'admin', f'staff_{action}',
        target_type='staff_profile', target_id=profile.pk,
        target_label=f'{profile.full_name} ({profile.email})', department=profile.department,
        details=notes or f'Staff account {action}',
    )
    if action == 'deactivate':
        revoke_user_sessions(user)
    return profile


def revoke_user_sessions(user):
    from django.contrib.sessions.models import Session
    from scanner.models import ScannerSession
    ScannerSession.objects.filter(device__user=user, active=True).update(active=False)
    for session in Session.objects.filter(expire_date__gt=timezone.now()).iterator():
        if str(session.get_decoded().get('_auth_user_id')) == str(user.pk):
            session.delete()


@transaction.atomic
def soft_delete_staff(admin, profile_id, token, notes=''):
    require_superadmin(admin)
    profile = StaffProfile.objects.select_for_update().get(pk=profile_id)
    user = get_user_model().objects.select_for_update().get(pk=profile.user_id)
    if user.is_superuser or user.pk == admin.pk:
        raise ValidationError('Superadmin accounts cannot be deleted through staff management.')
    if not token or StaffAccountAction.objects.filter(token=token).exists():
        raise ValidationError('This action was already submitted. Refresh the staff list.')
    if profile.is_deleted:
        raise ValidationError('This staff account is already deleted.')
    profile.is_deleted = True
    profile.deleted_at = timezone.now()
    profile.deleted_by = admin
    profile.save(update_fields=['is_deleted', 'deleted_at', 'deleted_by'])
    user.is_active = False
    user.save(update_fields=['is_active'])
    StaffAccountAction.objects.create(profile=profile, actor=admin, action='delete', token=token, notes=notes)
    revoke_user_sessions(user)
    record_audit(
        admin, 'admin', 'staff_soft_delete',
        target_type='staff_profile', target_id=profile.pk,
        target_label=f'{profile.full_name} ({profile.email})', department=profile.department,
        details=notes or 'Soft-deleted staff account (is_deleted=True)',
    )
    return profile


def home_url_name(user):
    if user.is_superuser:
        return 'superadmin'
    if user.is_staff:
        return 'inventory'
    if getattr(user, 'requester_profile', None):
        return 'requester_stock'
    return 'login'


@transaction.atomic
def submit_requester_signup(full_name, roll_number, branch, email, course, password, specialization=None):
    from inventory.models import Recipient
    from inventory.validators import validate_recipient_id
    from .models import AcademicBranch, Course, RequesterProfile, Specialization
    branch_option = None
    if isinstance(branch, AcademicBranch):
        branch_option = AcademicBranch.objects.filter(pk=branch.pk, active=True, is_deleted=False).first()
        if branch_option is None:
            raise ValidationError('Select an available branch.')
        branch = branch_option.name
    course_option = None
    if isinstance(course, Course):
        course_option = Course.objects.filter(pk=course.pk, active=True, is_deleted=False).first()
        if course_option is None:
            raise ValidationError('Select an available course.')
        course = course_option.name
    else:
        # Compatibility for existing internal callers and imported profile snapshots.
        course_option = Course.objects.filter(name__iexact=course, active=True, is_deleted=False).first()
    if course_option is not None and branch_option is not None and not course_option.branches.filter(pk=branch_option.pk, active=True, is_deleted=False).exists():
        raise ValidationError('Select a branch offered by the selected course.')
    if specialization is not None:
        specialization = Specialization.objects.filter(pk=specialization.pk, active=True, course__active=True).filter(Q(academic_branch__isnull=True) | Q(academic_branch__active=True)).first()
        if specialization is None or course_option is None or specialization.course_id != course_option.pk or (branch_option is not None and specialization.academic_branch_id != branch_option.pk):
            raise ValidationError('Select a specialization belonging to the selected course and branch.')
    email = email.strip().lower()
    roll_number = validate_recipient_id(roll_number)
    User = get_user_model()
    if User.objects.filter(Q(email__iexact=email) | Q(username__iexact=email)).exists():
        raise ValidationError('An account already exists for this email.')
    if RequesterProfile.objects.filter(roll_number__iexact=roll_number).exists():
        raise ValidationError('An account already exists for this roll number.')
    existing = list(Recipient.objects.filter(Q(identifier__iexact=roll_number) | Q(email__iexact=email)))
    if existing:
        if len(existing) != 1 or existing[0].identifier.upper() != roll_number or existing[0].email.lower() != email:
            raise ValidationError('This roll number or email is already registered with different recipient details. Contact lab staff.')
        recipient = existing[0]
    else:
        recipient = Recipient.objects.create(identifier=roll_number, full_name=full_name, email=email)
    user = User.objects.create_user(
        username=email, email=email, first_name=full_name, password=password,
        is_active=True, is_staff=False, is_superuser=False,
    )
    profile = RequesterProfile.objects.create(
        user=user, recipient=recipient, full_name=full_name, roll_number=roll_number,
        branch=branch, branch_option=branch_option, email=email, course=course, course_option=course_option, specialization=specialization,
    )
    record_audit(
        user, 'auth', 'requester_signup',
        target_type='requester_profile', target_id=profile.pk,
        target_label=f'{full_name} ({roll_number})',
        department=branch_option.department if branch_option else None,
        details=f'Course: {course}; branch: {branch}',
    )
    return profile


@transaction.atomic
def assign_staff_department(admin, token, user_id, full_name, email, department, designation):
    from inventory.models import Operation
    require_superadmin(admin)
    User = get_user_model()
    user = User.objects.select_for_update().get(pk=user_id)
    if not user.is_staff or not user.is_active or user.is_superuser:
        raise PermissionDenied('Choose an active staff account. Superadmins already have access to all departments.')
    Operation.objects.create(token=token)
    email = email.strip().lower()
    if User.objects.exclude(pk=user.pk).filter(Q(email__iexact=email) | Q(username__iexact=email)).exists():
        raise ValidationError('This email is already used by another account.')
    profile = StaffProfile.objects.filter(user=user).first()
    if profile and profile.status != 'approved':
        raise ValidationError('Review this staff application before changing its department.')
    if profile is None:
        profile = StaffProfile(user=user, status='approved', reviewed_by=admin, reviewed_at=timezone.now(), review_notes='Department assigned to an existing staff account')
    profile.full_name, profile.email = full_name, email
    profile.department, profile.designation = department, designation
    profile.full_clean()
    profile.save()
    user.first_name, user.last_name, user.email = full_name, '', email
    user.save(update_fields=['first_name', 'last_name', 'email'])
    record_audit(
        admin, 'admin', 'staff_assign_department',
        target_type='user', target_id=user.pk,
        target_label=f'{full_name} ({email})', department=department,
        details=f'Designation: {designation}',
    )
    return profile


@transaction.atomic
def save_education_option(admin, token, instance, branches=None):
    from inventory.models import Operation
    from .models import AcademicBranch, Course, Specialization
    require_superadmin(admin)
    if not isinstance(instance, (AcademicBranch, Course, Specialization)):
        raise ValidationError('Choose a branch, course, or specialization.')
    Operation.objects.create(token=token)
    if isinstance(instance, Specialization) and instance.pk:
        if Specialization.objects.get(pk=instance.pk).course_id != instance.course_id:
            raise ValidationError('A specialization cannot be moved to another course. Create a new option instead.')
    instance.full_clean()
    instance.save()
    if isinstance(instance, Course) and branches is not None:
        instance.branches.set(branches)
    if isinstance(instance, Specialization) and instance.academic_branch_id:
        instance.course.branches.add(instance.academic_branch)
    record_audit(
        admin, 'admin', f'{type(instance).__name__.lower()}_save',
        target_type=type(instance).__name__.lower(), target_id=instance.pk,
        target_label=str(instance),
        department=getattr(instance, 'department', None),
        details=f'Active: {instance.active}',
    )
    return instance
