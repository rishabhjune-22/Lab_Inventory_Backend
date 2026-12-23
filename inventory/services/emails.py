"""Automated transactional emails for requester lifecycle and stock borrowing.

All SMTP settings stay blank by default. When email credentials are not
configured, messages are safely skipped and logged to EmailLog without ever
blocking account creation, issuing, or return transactions.
"""
import logging
from django.conf import settings
from django.core.mail import send_mail
from django.utils import timezone

logger = logging.getLogger(__name__)


def is_email_configured():
    backend = getattr(settings, 'EMAIL_BACKEND', '') or ''
    if backend and backend != 'django.core.mail.backends.smtp.EmailBackend':
        return True
    host = (getattr(settings, 'EMAIL_HOST', '') or '').strip()
    sender = (getattr(settings, 'DEFAULT_FROM_EMAIL', '') or '').strip()
    return bool(host and sender)


def _portal_link(path=''):
    base = (getattr(settings, 'PORTAL_FRONTEND_URL', '') or '').rstrip('/')
    if not base:
        return ''
    if not path:
        return base
    return f'{base}/{path.lstrip("/")}'


def _resolve_recipient_for_borrowing(borrowing):
    from accounts.models import RequesterProfile
    requester = None
    email = ''
    name = borrowing.student_roll
    if borrowing.recipient_id:
        email = (borrowing.recipient.email or '').strip()
        name = borrowing.recipient.full_name or name
        requester = getattr(borrowing.recipient, 'requester_profile', None)
    if not requester:
        requester = RequesterProfile.objects.filter(roll_number__iexact=borrowing.student_roll).first()
    if requester:
        email = email or (requester.email or '').strip()
        name = requester.full_name or name
    return email, name, requester


def _dispatch_email(
    event_type,
    recipient_email,
    recipient_name,
    subject,
    body,
    *,
    borrowing=None,
    requester=None,
    dedupe_key=None,
):
    from inventory.models import EmailLog

    recipient_email = (recipient_email or '').strip()
    if not recipient_email:
        return None

    existing = None
    if dedupe_key:
        existing = EmailLog.objects.filter(dedupe_key=dedupe_key).first()
        if existing and existing.status == EmailLog.Status.SENT:
            return existing

    configured = is_email_configured()
    sender = (getattr(settings, 'DEFAULT_FROM_EMAIL', '') or '').strip() or 'noreply@localhost'

    if not configured:
        status = EmailLog.Status.SKIPPED
        error = 'Email credentials not configured (set EMAIL_HOST and DEFAULT_FROM_EMAIL in .env).'
        logger.info('Email skipped [%s] to %s: %s', event_type, recipient_email, subject)
    else:
        try:
            send_mail(
                subject=subject,
                message=body,
                from_email=sender,
                recipient_list=[recipient_email],
                fail_silently=False,
            )
            status = EmailLog.Status.SENT
            error = ''
        except Exception as exc:
            status = EmailLog.Status.FAILED
            error = str(exc)[:1000]
            logger.exception('Email failed [%s] to %s: %s', event_type, recipient_email, exc)

    defaults = {
        'event_type': event_type,
        'recipient_email': recipient_email,
        'recipient_name': (recipient_name or '')[:150],
        'subject': subject[:255],
        'body': body,
        'status': status,
        'error': error,
        'borrowing': borrowing,
        'requester': requester,
    }
    if existing is not None:
        for k, v in defaults.items():
            setattr(existing, k, v)
        existing.save()
        return existing
    return EmailLog.objects.create(dedupe_key=dedupe_key, **defaults)


def send_account_created_email(profile, created_by_admin=False):
    from inventory.models import EmailLog
    portal_url = _portal_link('/accounts/login/')
    subject = 'IIT Bhilai Lab Inventory — Your requester account is ready'
    created_note = (
        'An administrator has created your requester account.'
        if created_by_admin
        else 'Your requester account has been created successfully.'
    )
    lines = [
        f'Hello {profile.full_name},',
        '',
        created_note,
        '',
        f'Roll number: {profile.roll_number}',
        f'Email / username: {profile.email}',
        f'Contact number: {profile.contact_number or "—"}',
        f'Course: {profile.course}',
        f'Branch: {profile.branch}',
    ]
    if profile.specialization_id:
        lines.append(f'Specialization: {profile.specialization}')
    if portal_url:
        lines += ['', f'Sign in here: {portal_url}']
    lines += ['', 'Regards,', 'IIT Bhilai Lab Inventory']
    return _dispatch_email(
        EmailLog.EventType.ACCOUNT_CREATED,
        profile.email,
        profile.full_name,
        subject,
        '\n'.join(lines),
        requester=profile,
        dedupe_key=f'account_created:{profile.pk}',
    )


def send_items_issued_email(recipient_email, recipient_name, items, *, due_date=None, remarks='', requester=None):
    """Send an issue confirmation summarizing every item issued in a transaction."""
    from inventory.models import EmailLog
    if not recipient_email or not items:
        return None
    item_lines = []
    for item in items:
        due_part = f' | Due: {item["due_date"]}' if item.get('due_date') else ''
        item_lines.append(
            f'- {item["name"]} ({item["barcode"]}) — {item["quantity"]} {item["unit"]} '
            f'[{item["department"]}] ({item["stock_type"]}){due_part}'
        )
    subject = 'IIT Bhilai Lab Inventory — Items issued to your account'
    lines = [
        f'Hello {recipient_name},',
        '',
        'The following lab item(s) have been issued to your account:',
        '',
        *item_lines,
    ]
    if due_date:
        lines += ['', f'Return due date: {due_date}']
    if remarks:
        lines += ['', f'Remarks: {remarks}']
    portal_url = _portal_link('/requester/requests/')
    if portal_url:
        lines += ['', f'View your portal: {portal_url}']
    lines += ['', 'Please keep returnable items safe and return them on or before the due date.', '', 'Regards,', 'IIT Bhilai Lab Inventory']
    first_borrowing = next((it.get('borrowing') for it in items if it.get('borrowing') is not None), None)
    return _dispatch_email(
        EmailLog.EventType.ITEM_ISSUED,
        recipient_email,
        recipient_name,
        subject,
        '\n'.join(lines),
        borrowing=first_borrowing,
        requester=requester,
    )


def send_due_date_notice_email(borrowing):
    """Dedicated return due-date notice sent when a returnable item is issued with a due date."""
    from inventory.models import EmailLog
    if not borrowing.due_date:
        return None
    email, name, requester = _resolve_recipient_for_borrowing(borrowing)
    if not email:
        return None
    dept = borrowing.component.department.name if borrowing.component.department_id else 'Unassigned'
    subject = f'IIT Bhilai Lab Inventory — Return due date: {borrowing.due_date} ({borrowing.component.name})'
    lines = [
        f'Hello {name},',
        '',
        'This is a confirmation of the return due date for your issued lab item:',
        '',
        f'Item: {borrowing.component.name} ({borrowing.component.barcode})',
        f'Department: {dept}',
        f'Quantity issued: {borrowing.quantity} {borrowing.component.unit}',
        f'Return due date: {borrowing.due_date}',
        '',
        'You will receive automatic reminders 5 days before the due date and on the due date.',
        '',
        'Regards,',
        'IIT Bhilai Lab Inventory',
    ]
    return _dispatch_email(
        EmailLog.EventType.DUE_DATE_NOTICE,
        email,
        name,
        subject,
        '\n'.join(lines),
        borrowing=borrowing,
        requester=requester,
        dedupe_key=f'due_date_notice:{borrowing.pk}:{borrowing.due_date.isoformat()}',
    )


def send_due_reminder_email(borrowing, kind):
    """Send 5-day-remaining or due-today reminder for an open borrowing."""
    from inventory.models import EmailLog
    if kind not in (EmailLog.EventType.DUE_REMINDER_5D, EmailLog.EventType.DUE_REMINDER_TODAY):
        raise ValueError(f'Unsupported reminder kind: {kind}')
    if not borrowing.due_date or borrowing.closed_at or borrowing.outstanding <= 0:
        return None
    email, name, requester = _resolve_recipient_for_borrowing(borrowing)
    if not email:
        return None
    dept = borrowing.component.department.name if borrowing.component.department_id else 'Unassigned'
    if kind == EmailLog.EventType.DUE_REMINDER_5D:
        subject = f'IIT Bhilai Lab Inventory — Reminder: 5 days left to return {borrowing.component.name}'
        intro = f'This is a friendly reminder that you have 5 days remaining to return the item below (due on {borrowing.due_date}).'
    else:
        subject = f'IIT Bhilai Lab Inventory — Reminder: {borrowing.component.name} is due today'
        intro = f'This is a reminder that the item below is due for return today ({borrowing.due_date}).'
    lines = [
        f'Hello {name},',
        '',
        intro,
        '',
        f'Item: {borrowing.component.name} ({borrowing.component.barcode})',
        f'Department: {dept}',
        f'Outstanding quantity: {borrowing.outstanding} {borrowing.component.unit}',
        f'Return due date: {borrowing.due_date}',
        '',
        'Please visit the lab store to complete your return.',
        '',
        'Regards,',
        'IIT Bhilai Lab Inventory',
    ]
    return _dispatch_email(
        kind,
        email,
        name,
        subject,
        '\n'.join(lines),
        borrowing=borrowing,
        requester=requester,
        dedupe_key=f'{kind}:{borrowing.pk}:{borrowing.due_date.isoformat()}',
    )


def send_return_successful_email(borrowing, received, damaged, missing, remarks=''):
    from inventory.models import EmailLog
    email, name, requester = _resolve_recipient_for_borrowing(borrowing)
    if not email:
        return None
    dept = borrowing.component.department.name if borrowing.component.department_id else 'Unassigned'
    closed = bool(borrowing.closed_at)
    subject = (
        f'IIT Bhilai Lab Inventory — Return successful ({borrowing.component.name})'
        if closed
        else f'IIT Bhilai Lab Inventory — Partial return recorded ({borrowing.component.name})'
    )
    status_line = (
        'Your borrowing record is now closed.'
        if closed
        else f'Remaining outstanding quantity: {borrowing.outstanding} {borrowing.component.unit}.'
    )
    lines = [
        f'Hello {name},',
        '',
        'Your return has been recorded successfully.' if closed else 'A partial return has been recorded for your borrowing.',
        '',
        f'Item: {borrowing.component.name} ({borrowing.component.barcode})',
        f'Department: {dept}',
        f'Received in this return: {received} {borrowing.component.unit}',
        f'Damaged: {damaged}',
        f'Missing: {missing}',
        status_line,
    ]
    if remarks:
        lines += ['', f'Remarks: {remarks}']
    lines += ['', f'Recorded at: {timezone.localtime(timezone.now()).strftime("%d %b %Y, %H:%M IST")}', '', 'Regards,', 'IIT Bhilai Lab Inventory']
    return _dispatch_email(
        EmailLog.EventType.RETURN_SUCCESS,
        email,
        name,
        subject,
        '\n'.join(lines),
        borrowing=borrowing,
        requester=requester,
    )
