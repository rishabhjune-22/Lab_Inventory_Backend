from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.db.models import Q
from django.utils import timezone
from inventory.services.common import record_audit
from inventory.validators import validate_institute_email
from .models import StaffAccountAction, StaffProfile


def require_superadmin(user):
    if not user.is_authenticated or not user.is_active or not user.is_superuser:
        raise PermissionDenied('Only a superadmin can manage staff approvals and departments.')


def is_department_admin(user):
    if not user or not getattr(user, 'is_authenticated', False) or not user.is_active or not user.is_staff or user.is_superuser:
        return False
    return StaffProfile.objects.filter(user=user, status=StaffProfile.Status.APPROVED, is_deleted=False, is_department_admin=True).exists()


def dept_admin_department_id(user):
    if not is_department_admin(user):
        return None
    return StaffProfile.objects.filter(user=user, status=StaffProfile.Status.APPROVED, is_deleted=False, is_department_admin=True).values_list('department_id', flat=True).first()


def require_admin_or_dept_admin(user):
    if not user or not getattr(user, 'is_authenticated', False) or not user.is_active:
        raise PermissionDenied('Administrator access is required.')
    if user.is_superuser:
        return None
    dept_id = dept_admin_department_id(user)
    if dept_id is not None:
        return dept_id
    raise PermissionDenied('Superadmin or Department Admin access is required.')


def user_belongs_to_department(user, dept_id):
    from .models import RequesterProfile
    if dept_id is None:
        return True
    if StaffProfile.objects.filter(user=user, department_id=dept_id, is_deleted=False).exists():
        return True
    return RequesterProfile.objects.filter(user=user, branch_option__department_id=dept_id, is_deleted=False).exists()


def require_can_manage_user(admin, target_user):
    admin_dept = require_admin_or_dept_admin(admin)
    if admin_dept is None:
        return None
    if target_user.is_superuser or is_department_admin(target_user):
        raise PermissionDenied('Department Admins cannot manage superadmin or department admin accounts.')
    if not user_belongs_to_department(target_user, admin_dept):
        raise PermissionDenied('This user does not belong to your department.')
    return admin_dept


@transaction.atomic
def submit_signup(full_name, email, department, designation, password):
    User = get_user_model()
    email = validate_institute_email(email)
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
    admin_dept = require_admin_or_dept_admin(admin)
    if decision not in ['approve', 'reject']:
        raise ValidationError('Choose approve or reject.')
    profile = StaffProfile.objects.select_for_update().select_related('user').get(pk=profile_id)
    if admin_dept is not None and profile.department_id != admin_dept:
        raise PermissionDenied('You can only review staff applications for your own department.')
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
    admin_dept = require_admin_or_dept_admin(admin)
    profile = StaffProfile.objects.select_for_update().get(pk=profile_id)
    user = get_user_model().objects.select_for_update().get(pk=profile.user_id)
    if admin_dept is not None:
        if profile.department_id != admin_dept:
            raise PermissionDenied('You can only manage staff accounts in your own department.')
        if profile.is_department_admin or user.is_superuser:
            raise PermissionDenied('Department Admins cannot manage superadmin or department admin accounts.')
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


def revoke_user_sessions(user, reason='revoked'):
    from django.contrib.sessions.models import Session
    from scanner.models import ScannerSession
    from .models import UserSession
    now = timezone.now()
    ScannerSession.objects.filter(device__user=user, active=True).update(active=False)
    for session in Session.objects.filter(expire_date__gt=now).iterator():
        if str(session.get_decoded().get('_auth_user_id')) == str(user.pk):
            session.delete()
    UserSession.objects.filter(user=user, ended_at__isnull=True, is_deleted=False).update(ended_at=now, ended_reason=reason)


@transaction.atomic
def soft_delete_staff(admin, profile_id, token, notes=''):
    admin_dept = require_admin_or_dept_admin(admin)
    profile = StaffProfile.objects.select_for_update().get(pk=profile_id)
    user = get_user_model().objects.select_for_update().get(pk=profile.user_id)
    if admin_dept is not None:
        if profile.department_id != admin_dept:
            raise PermissionDenied('You can only delete staff accounts in your own department.')
        if profile.is_department_admin or user.is_superuser:
            raise PermissionDenied('Department Admins cannot delete superadmin or department admin accounts.')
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
def submit_requester_signup(full_name, roll_number, branch, email, course, password, specialization=None, contact_number='', created_by=None):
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
    email = validate_institute_email(email)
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
    contact_number = (contact_number or '').strip()
    profile = RequesterProfile.objects.create(
        user=user, recipient=recipient, full_name=full_name, roll_number=roll_number,
        contact_number=contact_number,
        branch=branch, branch_option=branch_option, email=email, course=course, course_option=course_option, specialization=specialization,
    )
    actor = created_by if created_by is not None else user
    record_audit(
        actor, 'admin' if created_by is not None else 'auth',
        'requester_create' if created_by is not None else 'requester_signup',
        target_type='requester_profile', target_id=profile.pk,
        target_label=f'{full_name} ({roll_number})',
        department=branch_option.department if branch_option else None,
        details=f'Contact: {contact_number or "—"}; course: {course}; branch: {branch}',
    )
    from inventory.services.emails import send_account_created_email
    profile_pk = profile.pk
    by_admin = created_by is not None
    transaction.on_commit(lambda: _safe_send_account_created(profile_pk, by_admin))
    return profile


def _safe_send_account_created(profile_pk, created_by_admin):
    from .models import RequesterProfile
    from inventory.services.emails import send_account_created_email
    p = RequesterProfile.objects.select_related('specialization').filter(pk=profile_pk).first()
    if p is not None:
        send_account_created_email(p, created_by_admin=created_by_admin)


@transaction.atomic
def create_requester_by_admin(admin, token, full_name, roll_number, branch, email, course, password, specialization=None, contact_number=''):
    from inventory.models import Operation
    admin_dept = require_admin_or_dept_admin(admin)
    if admin_dept is not None and getattr(branch, 'department_id', None) != admin_dept:
        raise PermissionDenied('Department Admins can only create requesters under their own department branches.')
    Operation.objects.create(token=token)
    return submit_requester_signup(
        full_name, roll_number, branch, email, course, password,
        specialization=specialization, contact_number=contact_number, created_by=admin,
    )


@transaction.atomic
def update_requester(admin, profile_id, token, full_name, roll_number, branch, email, course, specialization=None, contact_number=''):
    from inventory.models import Operation, Recipient
    from inventory.validators import validate_recipient_id
    from .models import AcademicBranch, Course, RequesterProfile, Specialization
    admin_dept = require_admin_or_dept_admin(admin)
    Operation.objects.create(token=token)
    profile = RequesterProfile.objects.select_for_update().select_related('user', 'recipient', 'branch_option').get(pk=profile_id)
    if admin_dept is not None:
        if (profile.branch_option.department_id if profile.branch_option_id else None) != admin_dept:
            raise PermissionDenied('You can only edit requesters in your own department.')
        if getattr(branch, 'department_id', None) != admin_dept:
            raise PermissionDenied('Department Admins can only assign branches belonging to their own department.')
    if profile.is_deleted:
        raise ValidationError('This requester record has been deleted.')
    User = get_user_model()
    user = User.objects.select_for_update().get(pk=profile.user_id)
    recipient = Recipient.objects.select_for_update().get(pk=profile.recipient_id)

    branch_option = AcademicBranch.objects.filter(pk=branch.pk).first() if isinstance(branch, AcademicBranch) else AcademicBranch.objects.filter(name__iexact=branch).first()
    if branch_option is None or branch_option.is_deleted:
        raise ValidationError('Select an available branch.')
    course_option = Course.objects.filter(pk=course.pk).first() if isinstance(course, Course) else Course.objects.filter(name__iexact=course).first()
    if course_option is None or course_option.is_deleted:
        raise ValidationError('Select an available course.')
    if not course_option.branches.filter(pk=branch_option.pk).exists():
        raise ValidationError('Select a branch offered by the selected course.')
    if specialization is not None:
        if specialization.is_deleted or specialization.course_id != course_option.pk or (specialization.academic_branch_id and specialization.academic_branch_id != branch_option.pk):
            raise ValidationError('Select a specialization belonging to the selected course and branch.')

    email = validate_institute_email(email, allow_any=bool(user.is_superuser))
    roll_number = validate_recipient_id(roll_number)
    contact_number = (contact_number or '').strip()

    if User.objects.exclude(pk=user.pk).filter(Q(email__iexact=email) | Q(username__iexact=email)).exists():
        raise ValidationError('An account already exists for this email.')
    if RequesterProfile.objects.exclude(pk=profile.pk).filter(roll_number__iexact=roll_number).exists():
        raise ValidationError('An account already exists for this roll number.')
    if Recipient.objects.exclude(pk=recipient.pk).filter(Q(identifier__iexact=roll_number) | Q(email__iexact=email)).exists():
        raise ValidationError('This roll number or email is already used by another recipient record.')

    old_roll = profile.roll_number
    recipient.identifier = roll_number
    recipient.full_name = full_name
    recipient.email = email
    recipient.save(update_fields=['identifier', 'full_name', 'email'])

    user.username = email
    user.email = email
    user.first_name = full_name
    user.save(update_fields=['username', 'email', 'first_name'])

    profile.full_name = full_name
    profile.roll_number = roll_number
    profile.contact_number = contact_number
    profile.email = email
    profile.course = course_option.name
    profile.course_option = course_option
    profile.branch = branch_option.name
    profile.branch_option = branch_option
    profile.specialization = specialization
    profile.full_clean()
    profile.save()

    record_audit(
        admin, 'admin', 'requester_update',
        target_type='requester_profile', target_id=profile.pk,
        target_label=f'{full_name} ({roll_number})',
        department=branch_option.department,
        details=f'Contact: {contact_number or "—"}; course: {course_option.name}; branch: {branch_option.name}' + (f'; roll changed from {old_roll}' if old_roll != roll_number else ''),
    )
    return profile


@transaction.atomic
def set_requester_active(admin, profile_id, token, active):
    from inventory.models import Operation
    from .models import RequesterProfile
    admin_dept = require_admin_or_dept_admin(admin)
    Operation.objects.create(token=token)
    profile = RequesterProfile.objects.select_for_update().select_related('branch_option').get(pk=profile_id)
    if admin_dept is not None and (profile.branch_option.department_id if profile.branch_option_id else None) != admin_dept:
        raise PermissionDenied('You can only manage requesters in your own department.')
    if profile.is_deleted:
        raise ValidationError('This requester record has been deleted.')
    user = get_user_model().objects.select_for_update().get(pk=profile.user_id)
    if user.is_superuser or user.is_staff:
        raise ValidationError('Staff or superadmin accounts cannot be changed here.')
    if user.is_active == active:
        raise ValidationError('The account is already in that state. Refresh the list.')
    user.is_active = active
    user.save(update_fields=['is_active'])
    if not active:
        revoke_user_sessions(user)
    action = 'requester_activate' if active else 'requester_deactivate'
    record_audit(
        admin, 'admin', action,
        target_type='requester_profile', target_id=profile.pk,
        target_label=f'{profile.full_name} ({profile.roll_number})',
        details='Activated requester account' if active else 'Deactivated requester account and revoked active sessions',
    )
    return profile


@transaction.atomic
def soft_delete_requester(admin, profile_id, token, notes=''):
    from inventory.models import Operation
    from .models import RequesterProfile
    admin_dept = require_admin_or_dept_admin(admin)
    Operation.objects.create(token=token)
    profile = RequesterProfile.objects.select_for_update().select_related('branch_option').get(pk=profile_id)
    if admin_dept is not None and (profile.branch_option.department_id if profile.branch_option_id else None) != admin_dept:
        raise PermissionDenied('You can only delete requesters in your own department.')
    if profile.is_deleted:
        raise ValidationError('This requester account is already deleted.')
    user = get_user_model().objects.select_for_update().get(pk=profile.user_id)
    if user.is_superuser or user.is_staff:
        raise ValidationError('Staff or superadmin accounts cannot be deleted here.')
    profile.is_deleted = True
    profile.deleted_at = timezone.now()
    profile.deleted_by = admin
    profile.save(update_fields=['is_deleted', 'deleted_at', 'deleted_by'])
    user.is_active = False
    user.save(update_fields=['is_active'])
    revoke_user_sessions(user)
    record_audit(
        admin, 'admin', 'requester_soft_delete',
        target_type='requester_profile', target_id=profile.pk,
        target_label=f'{profile.full_name} ({profile.roll_number})',
        details=notes or 'Soft-deleted requester account (is_deleted=True)',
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
    email = validate_institute_email(email, allow_any=bool(user.is_superuser))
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
    admin_dept = require_admin_or_dept_admin(admin)
    if admin_dept is not None:
        if isinstance(instance, AcademicBranch):
            if instance.pk and instance.department_id != admin_dept:
                raise PermissionDenied('You can only edit branches in your own department.')
            instance.department_id = admin_dept
        elif isinstance(instance, Specialization):
            if not instance.academic_branch_id or instance.academic_branch.department_id != admin_dept:
                raise PermissionDenied('You can only manage specializations for branches in your own department.')
        elif isinstance(instance, Course):
            selected = list(branches) if branches is not None else []
            if any(b.department_id != admin_dept for b in selected):
                raise PermissionDenied('Department Admins can only assign branches from their own department.')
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

REPORTS_GROUP_NAME = 'Reports/Analytics'


def ensure_reports_group():
    from django.contrib.auth.models import Group
    group, _ = Group.objects.get_or_create(name=REPORTS_GROUP_NAME)
    return group


def can_view_reports(user):
    if not user or not user.is_authenticated or not user.is_active:
        return False
    if user.is_superuser:
        return True
    if is_department_admin(user):
        return True
    return bool(user.is_staff and user.groups.filter(name=REPORTS_GROUP_NAME).exists())


def require_reports_access(user):
    if not can_view_reports(user):
        raise PermissionDenied('Reports/Analytics access is required. Ask a superadmin to assign the Reports/Analytics group.')


@transaction.atomic
def set_staff_reports_access(admin, profile_id, token, enabled):
    from inventory.models import Operation
    admin_dept = require_admin_or_dept_admin(admin)
    Operation.objects.create(token=token)
    profile = StaffProfile.objects.select_for_update().select_related('user', 'department').get(pk=profile_id)
    if admin_dept is not None and profile.department_id != admin_dept:
        raise PermissionDenied('You can only manage Reports/Analytics access for staff in your own department.')
    if profile.is_deleted:
        raise ValidationError('This staff record has been deleted.')
    user = profile.user
    if user.is_superuser:
        raise ValidationError('Superadmin accounts already have full Reports/Analytics access.')
    if not user.is_staff or profile.status != StaffProfile.Status.APPROVED:
        raise ValidationError('Approve this staff account before assigning Reports/Analytics access.')
    group = ensure_reports_group()
    if enabled:
        user.groups.add(group)
    else:
        user.groups.remove(group)
    record_audit(
        admin, 'admin', 'staff_reports_grant' if enabled else 'staff_reports_revoke',
        target_type='staff_profile', target_id=profile.pk,
        target_label=f'{profile.full_name} ({profile.email})',
        department=profile.department,
        details=f'{"Granted" if enabled else "Revoked"} {REPORTS_GROUP_NAME} group access',
    )
    return profile


def available_roles(user):
    """Return active workspace roles available to this user (e.g. ['staff', 'requester'])."""
    from .models import RequesterProfile
    if not user or not user.is_authenticated or not user.is_active:
        return []
    roles = []
    staff_prof = StaffProfile.objects.filter(user=user).first()
    has_staff = bool(
        user.is_superuser
        or (user.is_staff and (staff_prof is None or (staff_prof.status == StaffProfile.Status.APPROVED and not staff_prof.is_deleted)))
    )
    has_requester = RequesterProfile.objects.filter(user=user, is_deleted=False).exists()
    if has_staff:
        if user.is_superuser:
            roles.append('superadmin')
        elif staff_prof is not None and staff_prof.is_department_admin and not staff_prof.is_deleted and staff_prof.status == StaffProfile.Status.APPROVED:
            roles.append('dept_admin')
        else:
            roles.append('staff')
    if has_requester:
        roles.append('requester')
    return roles


def effective_role(user, session=None):
    roles = available_roles(user)
    if not roles:
        return 'requester'
    chosen = (session.get('active_role') if session is not None else None) or ''
    if chosen == 'staff' and 'superadmin' in roles:
        return 'superadmin'
    if chosen == 'staff' and 'dept_admin' in roles:
        return 'dept_admin'
    if chosen in roles:
        return chosen
    return roles[0]


@transaction.atomic
def grant_requester_to_user(admin, token, user_id, roll_number, course, branch, contact_number='', specialization=None):
    from inventory.models import Operation, Recipient
    from inventory.validators import validate_recipient_id
    from .models import AcademicBranch, Course, RequesterProfile, Specialization
    admin_dept = require_admin_or_dept_admin(admin)
    Operation.objects.create(token=token)
    User = get_user_model()
    user = User.objects.select_for_update().get(pk=user_id)
    if admin_dept is not None:
        if user.is_superuser or is_department_admin(user) or not user_belongs_to_department(user, admin_dept):
            raise PermissionDenied('Department Admins can only manage accounts in their own department.')
    if not user.is_active:
        raise ValidationError('Activate this user account before granting requester access.')

    branch_option = AcademicBranch.objects.filter(pk=branch.pk if isinstance(branch, AcademicBranch) else branch, active=True, is_deleted=False).first()
    if branch_option is None:
        raise ValidationError('Select an available branch.')
    course_option = Course.objects.filter(pk=course.pk if isinstance(course, Course) else course, active=True, is_deleted=False).first()
    if course_option is None:
        raise ValidationError('Select an available course.')
    if not course_option.branches.filter(pk=branch_option.pk, active=True, is_deleted=False).exists():
        raise ValidationError('Select a branch offered by the selected course.')
    spec_obj = None
    if specialization:
        spec_obj = Specialization.objects.filter(
            pk=specialization.pk if isinstance(specialization, Specialization) else specialization,
            active=True, is_deleted=False, course=course_option, academic_branch=branch_option,
        ).first()
        if spec_obj is None:
            raise ValidationError('Select a specialization belonging to the selected course and branch.')

    roll_number = validate_recipient_id(roll_number)
    contact_number = (contact_number or '').strip()
    email = (user.email or user.username).strip().lower()
    full_name = (user.get_full_name() or user.username).strip()

    existing_profile = RequesterProfile.objects.filter(user=user).first()
    if existing_profile and not existing_profile.is_deleted:
        raise ValidationError('This user already has requester access.')
    if RequesterProfile.objects.exclude(user=user).filter(roll_number__iexact=roll_number).exists():
        raise ValidationError('Another requester account already uses this roll / employee ID.')

    if existing_profile and existing_profile.is_deleted:
        recipient = Recipient.objects.select_for_update().get(pk=existing_profile.recipient_id)
        if Recipient.objects.exclude(pk=recipient.pk).filter(Q(identifier__iexact=roll_number) | Q(email__iexact=email)).exists():
            raise ValidationError('This roll / employee ID or email is used by another recipient record.')
        recipient.identifier = roll_number
        recipient.full_name = full_name
        recipient.email = email
        recipient.is_deleted = False
        recipient.deleted_at = None
        recipient.deleted_by = None
        recipient.save(update_fields=['identifier', 'full_name', 'email', 'is_deleted', 'deleted_at', 'deleted_by'])
        existing_profile.full_name = full_name
        existing_profile.roll_number = roll_number
        existing_profile.contact_number = contact_number
        existing_profile.email = email
        existing_profile.course = course_option.name
        existing_profile.course_option = course_option
        existing_profile.branch = branch_option.name
        existing_profile.branch_option = branch_option
        existing_profile.specialization = spec_obj
        existing_profile.is_deleted = False
        existing_profile.deleted_at = None
        existing_profile.deleted_by = None
        existing_profile.save()
        profile = existing_profile
    else:
        existing_recs = list(Recipient.objects.filter(Q(identifier__iexact=roll_number) | Q(email__iexact=email)))
        if existing_recs:
            if len(existing_recs) != 1 or existing_recs[0].identifier.upper() != roll_number or existing_recs[0].email.lower() != email:
                raise ValidationError('This roll / employee ID or email is already registered with different recipient details.')
            recipient = existing_recs[0]
            if recipient.is_deleted:
                recipient.is_deleted = False
                recipient.deleted_at = None
                recipient.deleted_by = None
                recipient.save(update_fields=['is_deleted', 'deleted_at', 'deleted_by'])
        else:
            recipient = Recipient.objects.create(identifier=roll_number, full_name=full_name, email=email)
        profile = RequesterProfile.objects.create(
            user=user, recipient=recipient, full_name=full_name, roll_number=roll_number,
            contact_number=contact_number, email=email, course=course_option.name,
            course_option=course_option, branch=branch_option.name, branch_option=branch_option,
            specialization=spec_obj,
        )

    record_audit(
        admin, 'admin', 'user_grant_requester',
        target_type='user', target_id=user.pk,
        target_label=f'{full_name} ({roll_number})',
        department=branch_option.department,
        details=f'Granted dual requester access ({course_option.name} · {branch_option.name})',
    )
    return profile


@transaction.atomic
def revoke_requester_from_user(admin, token, user_id):
    from inventory.models import Operation
    from .models import RequesterProfile
    admin_dept = require_admin_or_dept_admin(admin)
    Operation.objects.create(token=token)
    user = get_user_model().objects.select_for_update().get(pk=user_id)
    if admin_dept is not None:
        if user.is_superuser or is_department_admin(user) or not user_belongs_to_department(user, admin_dept):
            raise PermissionDenied('Department Admins can only manage accounts in their own department.')
    profile = RequesterProfile.objects.select_for_update().filter(user=user, is_deleted=False).first()
    if profile is None:
        raise ValidationError('This user does not have active requester access.')
    profile.is_deleted = True
    profile.deleted_at = timezone.now()
    profile.deleted_by = admin
    profile.save(update_fields=['is_deleted', 'deleted_at', 'deleted_by'])
    # Only deactivate user if they have no staff/superadmin access remaining
    if not user.is_staff and not user.is_superuser:
        user.is_active = False
        user.save(update_fields=['is_active'])
        revoke_user_sessions(user)
    record_audit(
        admin, 'admin', 'user_revoke_requester',
        target_type='user', target_id=user.pk,
        target_label=f'{profile.full_name} ({profile.roll_number})',
        details='Revoked requester access (soft-deleted RequesterProfile)',
    )
    return profile


@transaction.atomic
def grant_staff_to_user(admin, token, user_id, department, designation):
    from inventory.models import Department, Operation
    admin_dept = require_admin_or_dept_admin(admin)
    Operation.objects.create(token=token)
    user = get_user_model().objects.select_for_update().get(pk=user_id)
    if admin_dept is not None:
        if user.is_superuser or is_department_admin(user) or not user_belongs_to_department(user, admin_dept):
            raise PermissionDenied('Department Admins can only manage accounts in their own department.')
    if not user.is_active:
        raise ValidationError('Activate this user account before granting staff access.')
    dept = department if isinstance(department, Department) else Department.objects.filter(pk=department, is_active=True, is_deleted=False).first()
    if dept is None or dept.is_deleted or not dept.is_active:
        raise ValidationError('Select an active department.')
    if admin_dept is not None and dept.pk != admin_dept:
        raise PermissionDenied('Department Admins can only grant staff access for their own department.')
    designation = ' '.join((designation or '').split())[:120]
    if not designation:
        raise ValidationError('Enter a staff designation.')
    email = (user.email or user.username).strip().lower()
    full_name = (user.get_full_name() or user.username).strip()

    user.is_staff = True
    user.save(update_fields=['is_staff'])
    profile = StaffProfile.objects.filter(user=user).first()
    if profile is None:
        profile = StaffProfile.objects.create(
            user=user, full_name=full_name, email=email, department=dept,
            designation=designation, status=StaffProfile.Status.APPROVED,
            reviewed_by=admin, reviewed_at=timezone.now(),
            review_notes='Granted dual staff access by superadmin',
        )
    else:
        profile.full_name = full_name
        profile.email = email
        profile.department = dept
        profile.designation = designation
        profile.status = StaffProfile.Status.APPROVED
        profile.reviewed_by = admin
        profile.reviewed_at = timezone.now()
        profile.review_notes = 'Granted dual staff access by superadmin'
        profile.is_deleted = False
        profile.deleted_at = None
        profile.deleted_by = None
        profile.save()
    record_audit(
        admin, 'admin', 'user_grant_staff',
        target_type='user', target_id=user.pk,
        target_label=f'{full_name} ({email})',
        department=dept,
        details=f'Granted dual staff access ({designation} · {dept.code})',
    )
    return profile


@transaction.atomic
def revoke_staff_from_user(admin, token, user_id):
    from inventory.models import Operation
    from .models import RequesterProfile
    admin_dept = require_admin_or_dept_admin(admin)
    Operation.objects.create(token=token)
    user = get_user_model().objects.select_for_update().get(pk=user_id)
    if admin_dept is not None:
        if is_department_admin(user) or not user_belongs_to_department(user, admin_dept):
            raise PermissionDenied('You can only revoke staff access for regular staff in your own department.')
    if user.is_superuser or user.pk == admin.pk:
        raise ValidationError('Superadmin accounts cannot have staff access revoked here.')
    if not user.is_staff:
        raise ValidationError('This user does not have staff access.')
    user.is_staff = False
    user.save(update_fields=['is_staff'])
    profile = StaffProfile.objects.select_for_update().filter(user=user, is_deleted=False).first()
    if profile is not None:
        profile.is_deleted = True
        profile.deleted_at = timezone.now()
        profile.deleted_by = admin
        profile.save(update_fields=['is_deleted', 'deleted_at', 'deleted_by'])
    if not RequesterProfile.objects.filter(user=user, is_deleted=False).exists():
        user.is_active = False
        user.save(update_fields=['is_active'])
        revoke_user_sessions(user)
    record_audit(
        admin, 'admin', 'user_revoke_staff',
        target_type='user', target_id=user.pk,
        target_label=f'{user.get_full_name() or user.username} ({user.email})',
        details='Revoked staff access (preserved requester access if present)',
    )
    return user


def parse_device_label(user_agent):
    ua = (user_agent or '').strip()
    if not ua:
        return 'Unknown device'
    low = ua.lower()
    if 'okhttp' in low or 'labscanner' in low or 'iitbhilai' in low:
        return 'Mobile Scanner App'
    if 'edg/' in low:
        browser = 'Edge'
    elif 'opr/' in low or 'opera' in low:
        browser = 'Opera'
    elif 'chrome/' in low and 'chromium' not in low:
        browser = 'Chrome'
    elif 'firefox/' in low:
        browser = 'Firefox'
    elif 'safari/' in low:
        browser = 'Safari'
    elif 'curl/' in low:
        browser = 'curl'
    else:
        browser = 'Browser'
    if 'android' in low:
        os_name = 'Android'
    elif 'iphone' in low or 'ipad' in low:
        os_name = 'iOS'
    elif 'windows' in low:
        os_name = 'Windows'
    elif 'mac os x' in low or 'macintosh' in low:
        os_name = 'macOS'
    elif 'linux' in low:
        os_name = 'Linux'
    else:
        os_name = ''
    return f'{browser} · {os_name}' if os_name else browser


def register_single_session(user, request, active_role=''):
    # Ensure only one active web session exists per user; terminate any previous sessions.
    from django.contrib.sessions.models import Session
    from inventory.services.common import extract_client_ip
    from .models import UserSession

    if not request.session.session_key:
        request.session.save()
    current_key = request.session.session_key
    now = timezone.now()

    # 1. End any previously tracked sessions for this user
    prev_qs = UserSession.objects.filter(
        user=user, ended_at__isnull=True, is_deleted=False,
    ).exclude(session_key=current_key)
    prev_keys = list(prev_qs.values_list('session_key', flat=True))
    if prev_keys:
        Session.objects.filter(session_key__in=prev_keys).delete()
        prev_qs.update(ended_at=now, ended_reason='new_login')

    # 2. Also remove any untracked/legacy Django sessions belonging to this user
    extra_removed = 0
    for session in Session.objects.filter(expire_date__gt=now).exclude(session_key=current_key).iterator():
        if str(session.get_decoded().get('_auth_user_id')) == str(user.pk):
            session.delete()
            extra_removed += 1

    replaced = len(prev_keys) + extra_removed
    ip_addr = extract_client_ip(request) or ''
    ua = (request.META.get('HTTP_USER_AGENT') or '')[:300]
    device = parse_device_label(ua)
    resolved_role = active_role or effective_role(user, request.session)

    us, _ = UserSession.objects.update_or_create(
        session_key=current_key,
        defaults={
            'user': user,
            'active_role': resolved_role,
            'ip_address': ip_addr,
            'user_agent': ua,
            'device_label': device,
            'logged_in_at': now,
            'last_seen_at': now,
            'ended_at': None,
            'ended_reason': '',
            'is_deleted': False,
            'deleted_at': None,
            'deleted_by': None,
        },
    )
    if replaced:
        record_audit(
            user, 'auth', 'session_replaced',
            target_type='user', target_id=user.pk,
            target_label=f'{user.get_full_name() or user.username} ({user.email or user.username})',
            details=f'Force-logged out {replaced} previous session(s) due to new sign-in from {ip_addr or "unknown IP"} ({device})',
        )
    return us


def end_current_session(request, reason='logout'):
    from .models import UserSession
    key = request.session.session_key
    if key:
        UserSession.objects.filter(session_key=key, ended_at__isnull=True).update(
            ended_at=timezone.now(), ended_reason=reason,
        )


def touch_active_session(request):
    # Throttle last_seen_at updates to once per 60s and auto-track pre-existing sessions.
    from datetime import timedelta
    from inventory.services.common import extract_client_ip
    from .models import UserSession

    user = getattr(request, 'user', None)
    if not user or not user.is_authenticated:
        return
    key = request.session.session_key
    if not key:
        return
    now = timezone.now()
    us = UserSession.objects.filter(session_key=key, is_deleted=False).first()
    if us is None:
        ua = (request.META.get('HTTP_USER_AGENT') or '')[:300]
        UserSession.objects.update_or_create(
            session_key=key,
            defaults={
                'user': user,
                'active_role': effective_role(user, request.session),
                'ip_address': extract_client_ip(request) or '',
                'user_agent': ua,
                'device_label': parse_device_label(ua),
                'logged_in_at': now,
                'last_seen_at': now,
                'ended_at': None,
                'ended_reason': '',
            },
        )
        return
    if us.ended_at is not None:
        return
    if now - us.last_seen_at >= timedelta(seconds=60):
        UserSession.objects.filter(pk=us.pk).update(
            last_seen_at=now,
            active_role=effective_role(user, request.session),
        )


def sync_expired_sessions():
    # Mark tracked sessions whose Django Session row expired or was removed.
    from django.contrib.sessions.models import Session
    from .models import UserSession

    now = timezone.now()
    open_rows = list(
        UserSession.objects.filter(ended_at__isnull=True, is_deleted=False).values_list('pk', 'session_key')
    )
    if not open_rows:
        return
    keys = [k for _, k in open_rows]
    live_keys = set(
        Session.objects.filter(session_key__in=keys, expire_date__gt=now).values_list('session_key', flat=True)
    )
    expired_ids = [pk for pk, k in open_rows if k not in live_keys]
    if expired_ids:
        UserSession.objects.filter(pk__in=expired_ids).update(ended_at=now, ended_reason='expired')


@transaction.atomic
def force_logout_session(admin, token, session_id, current_session_key=''):
    from django.contrib.sessions.models import Session
    from inventory.models import Operation
    from .models import UserSession

    admin_dept = require_admin_or_dept_admin(admin)
    Operation.objects.create(token=token)
    us = UserSession.objects.select_for_update().select_related('user').filter(pk=session_id, is_deleted=False).first()
    if us is not None and admin_dept is not None:
        if us.user.is_superuser or is_department_admin(us.user) or not user_belongs_to_department(us.user, admin_dept):
            raise PermissionDenied('You can only force logout users in your own department.')
    if us is None:
        raise ValidationError('Session record not found.')
    if current_session_key and us.session_key == current_session_key:
        raise ValidationError('Use Sign out to end your own current session.')
    if us.ended_at is not None:
        return us
    Session.objects.filter(session_key=us.session_key).delete()
    us.ended_at = timezone.now()
    us.ended_reason = 'admin_force_logout'
    us.save(update_fields=['ended_at', 'ended_reason'])
    record_audit(
        admin, 'admin', 'session_force_logout',
        target_type='user', target_id=us.user_id,
        target_label=f'{us.user.get_full_name() or us.user.username} ({us.user.email or us.user.username})',
        details=f'Force-logged out {us.active_role or "user"} session from {us.ip_address or "unknown IP"} ({us.device_label})',
    )
    return us


def generate_temp_password(length=12):
    import secrets
    upper = 'ABCDEFGHJKLMNPQRSTUVWXYZ'
    lower = 'abcdefghjkmnpqrstuvwxyz'
    digits = '23456789'
    symbols = '!@#$%&*'
    alphabet = upper + lower + digits + symbols
    length = max(10, int(length))
    chars = [
        secrets.choice(upper),
        secrets.choice(lower),
        secrets.choice(digits),
        secrets.choice(symbols),
    ] + [secrets.choice(alphabet) for _ in range(length - 4)]
    secrets.SystemRandom().shuffle(chars)
    return ''.join(chars)


def must_change_password(user):
    from .models import PasswordSecurity
    if not user or not getattr(user, 'is_authenticated', False):
        return False
    return PasswordSecurity.objects.filter(user=user, must_change_password=True, is_deleted=False).exists()


@transaction.atomic
def admin_reset_password(admin, token, user_id, mode='random', new_password='', must_change=True):
    from django.contrib.auth import password_validation
    from inventory.models import Operation
    from .models import PasswordSecurity

    admin_dept = require_admin_or_dept_admin(admin)
    Operation.objects.create(token=token)
    User = get_user_model()
    target = User.objects.select_for_update().filter(pk=user_id).first()
    if target is not None and admin_dept is not None:
        if target.is_superuser or is_department_admin(target) or not user_belongs_to_department(target, admin_dept):
            raise PermissionDenied('You can only reset passwords for users in your own department.')
    if target is None:
        raise ValidationError('User account not found.')
    if target.pk == admin.pk:
        raise ValidationError('Use your own password change flow to update your current superadmin account.')

    mode = (mode or 'random').strip().lower()
    if mode not in ('random', 'custom'):
        raise ValidationError('Choose either random temporary password or custom password.')

    if mode == 'random':
        chosen_pw = generate_temp_password(12)
        force_change = True
    else:
        chosen_pw = new_password or ''
        if not chosen_pw:
            raise ValidationError('Enter a new password.')
        password_validation.validate_password(chosen_pw, target)
        force_change = bool(must_change)

    target.set_password(chosen_pw)
    target.save(update_fields=['password'])

    now = timezone.now()
    PasswordSecurity.objects.update_or_create(
        user=target,
        defaults={
            'must_change_password': force_change,
            'temp_password_set_at': now if force_change else None,
            'temp_password_set_by': admin if force_change else None,
            'password_changed_at': now,
            'is_deleted': False,
            'deleted_at': None,
            'deleted_by': None,
        },
    )

    # Terminate any active sessions so the user must sign in with the new password
    revoke_user_sessions(target, reason='password_reset')

    record_audit(
        admin, 'admin', 'password_reset',
        target_type='user', target_id=target.pk,
        target_label=f'{target.get_full_name() or target.username} ({target.email or target.username})',
        details=f'Reset password (mode={mode}, must_change={force_change})',
    )
    return {
        'user': target,
        'mode': mode,
        'temporary_password': chosen_pw if mode == 'random' else None,
        'must_change_password': force_change,
    }


@transaction.atomic
def complete_password_change(user, new_password1, new_password2, current_password=None, require_current=False):
    from django.contrib.auth import password_validation
    from .models import PasswordSecurity

    if not user or not user.is_authenticated:
        raise PermissionDenied('Sign in to change your password.')
    if require_current and (not current_password or not user.check_password(current_password)):
        raise ValidationError('Current password is incorrect.')
    if not new_password1 or not new_password2:
        raise ValidationError('Enter and confirm your new password.')
    if new_password1 != new_password2:
        raise ValidationError('The new passwords do not match.')
    if user.check_password(new_password1):
        raise ValidationError('Choose a new password different from your current temporary password.')
    password_validation.validate_password(new_password1, user)

    user.set_password(new_password1)
    user.save(update_fields=['password'])

    now = timezone.now()
    PasswordSecurity.objects.update_or_create(
        user=user,
        defaults={
            'must_change_password': False,
            'temp_password_set_at': None,
            'temp_password_set_by': None,
            'password_changed_at': now,
            'is_deleted': False,
            'deleted_at': None,
            'deleted_by': None,
        },
    )
    record_audit(
        user, 'auth', 'password_changed',
        target_type='user', target_id=user.pk,
        target_label=f'{user.get_full_name() or user.username} ({user.email or user.username})',
        details='User set a new password',
    )
    return user


@transaction.atomic
def create_department_admin_account(admin, department, admin_email='', admin_password=''):
    from .models import PasswordSecurity
    require_superadmin(admin)
    raw_email = (admin_email or '').strip().lower()
    if not raw_email:
        slug = department.code.strip().lower().replace(' ', '_').replace('-', '_')
        raw_email = f'dept_{slug}@iitbhilai.ac.in'
    email = validate_institute_email(raw_email)
    User = get_user_model()
    if User.objects.filter(Q(email__iexact=email) | Q(username__iexact=email)).exists():
        raise ValidationError(f'An account already exists for department admin email {email}.')

    generated_pw = None
    if (admin_password or '').strip():
        chosen_pw = admin_password
        must_change = False
    else:
        chosen_pw = generate_temp_password(12)
        generated_pw = chosen_pw
        must_change = True

    full_name = f'{department.code} Department Admin'
    user = User.objects.create_user(
        username=email, email=email, first_name=full_name,
        password=chosen_pw, is_staff=True, is_active=True,
    )
    profile = StaffProfile.objects.create(
        user=user, full_name=full_name, email=email,
        department=department, designation='Department Admin',
        status=StaffProfile.Status.APPROVED, is_department_admin=True,
        reviewed_by=admin, reviewed_at=timezone.now(),
        review_notes='Auto-created with department',
    )
    if must_change:
        PasswordSecurity.objects.update_or_create(
            user=user,
            defaults={
                'must_change_password': True,
                'temp_password_set_at': timezone.now(),
                'temp_password_set_by': admin,
                'password_changed_at': timezone.now(),
            },
        )
    record_audit(
        admin, 'admin', 'dept_admin_created',
        target_type='user', target_id=user.pk,
        target_label=f'{full_name} ({email})',
        department=department,
        details=f'Created Department Admin account for {department.code}',
    )
    return {
        'user_id': user.pk,
        'profile_id': profile.pk,
        'name': full_name,
        'email': email,
        'temporary_password': generated_pw,
        'must_change_password': must_change,
    }
