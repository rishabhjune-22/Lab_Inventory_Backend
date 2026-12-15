from contextvars import ContextVar
import ipaddress
from ..models import AuditLog, Event

_audit_ip = ContextVar('audit_ip', default=None)


def extract_client_ip(request):
    if request is None:
        return None
    forwarded = request.META.get('HTTP_X_FORWARDED_FOR', '')
    candidate = forwarded.split(',')[0].strip() if forwarded else request.META.get('REMOTE_ADDR', '').strip()
    if not candidate:
        return None
    try:
        ipaddress.ip_address(candidate)
    except ValueError:
        return None
    return candidate


def set_audit_ip(ip_address):
    return _audit_ip.set(ip_address)


def reset_audit_ip(token):
    _audit_ip.reset(token)


def actor_role_label(user):
    if not user or not getattr(user, 'is_authenticated', False):
        return 'anonymous'
    if user.is_superuser:
        return 'superadmin'
    if user.is_staff:
        return 'staff'
    return 'requester'


def record_audit(
    user,
    category,
    action,
    target_type='',
    target_id='',
    target_label='',
    department=None,
    details='',
    ip_address=None,
    actor_name='',
):
    actor = user if (user is not None and getattr(user, 'is_authenticated', False)) else None
    resolved_name = actor_name or (actor.username if actor else 'anonymous')
    resolved_ip = ip_address if ip_address is not None else _audit_ip.get()
    return AuditLog.objects.create(
        actor=actor,
        actor_name=resolved_name[:150],
        actor_role=actor_role_label(actor),
        category=category,
        action=action[:64],
        target_type=target_type[:50],
        target_id=str(target_id)[:64],
        target_label=str(target_label)[:200],
        department=department if getattr(department, 'pk', None) else None,
        department_code=department.code[:20] if getattr(department, 'pk', None) else '',
        details=details,
        ip_address=resolved_ip,
    )


def log(action, user, component, quantity, missing=0, details='', student_roll='', recipient=None):
    return Event.objects.create(
        action=action, staff=user, component=component, quantity=quantity,
        missing=missing, details=details,
        student_roll=student_roll, recipient=recipient,
    )
