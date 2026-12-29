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
    require_superadmin(admin)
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
    require_superadmin(admin)
    Operation.objects.create(token=token)
    profile = RequesterProfile.objects.select_for_update().select_related('user', 'recipient').get(pk=profile_id)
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
    require_superadmin(admin)
    Operation.objects.create(token=token)
    profile = RequesterProfile.objects.select_for_update().get(pk=profile_id)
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
    require_superadmin(admin)
    Operation.objects.create(token=token)
    profile = RequesterProfile.objects.select_for_update().get(pk=profile_id)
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
    return bool(user.is_staff and user.groups.filter(name=REPORTS_GROUP_NAME).exists())


def require_reports_access(user):
    if not can_view_reports(user):
        raise PermissionDenied('Reports/Analytics access is required. Ask a superadmin to assign the Reports/Analytics group.')


@transaction.atomic
def set_staff_reports_access(admin, profile_id, token, enabled):
    from inventory.models import Operation
    require_superadmin(admin)
    Operation.objects.create(token=token)
    profile = StaffProfile.objects.select_for_update().select_related('user', 'department').get(pk=profile_id)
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
        roles.append('superadmin' if user.is_superuser else 'staff')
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
    if chosen in roles:
        return chosen
    return roles[0]


@transaction.atomic
def grant_requester_to_user(admin, token, user_id, roll_number, course, branch, contact_number='', specialization=None):
    from inventory.models import Operation, Recipient
    from inventory.validators import validate_recipient_id
    from .models import AcademicBranch, Course, RequesterProfile, Specialization
    require_superadmin(admin)
    Operation.objects.create(token=token)
    User = get_user_model()
    user = User.objects.select_for_update().get(pk=user_id)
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
    require_superadmin(admin)
    Operation.objects.create(token=token)
    user = get_user_model().objects.select_for_update().get(pk=user_id)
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
    require_superadmin(admin)
    Operation.objects.create(token=token)
    user = get_user_model().objects.select_for_update().get(pk=user_id)
    if not user.is_active:
        raise ValidationError('Activate this user account before granting staff access.')
    dept = department if isinstance(department, Department) else Department.objects.filter(pk=department, is_active=True, is_deleted=False).first()
    if dept is None or dept.is_deleted or not dept.is_active:
        raise ValidationError('Select an active department.')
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
    require_superadmin(admin)
    Operation.objects.create(token=token)
    user = get_user_model().objects.select_for_update().get(pk=user_id)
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
