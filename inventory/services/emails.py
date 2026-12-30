"""Automated and manual transactional emails for requester lifecycle, borrowing, and auth.

All messages share a single institutional IIT Bhilai HTML + plain-text template
rendered via render_email_bundle(). Plaintext temporary passwords are NEVER
persisted in EmailLog.body or AuditLog.
"""
import logging
from django.conf import settings
from django.core.mail import EmailMultiAlternatives
from django.utils import timezone
from django.utils.html import escape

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


def render_email_bundle(
    *,
    title,
    greeting,
    intro_lines,
    detail_rows=None,
    badge='',
    badge_tone='green',
    highlight_label='',
    highlight_value='',
    action_url='',
    action_label='Open Lab Inventory Portal',
    footer_note='',
):
    """Build both plain-text and clean institutional HTML using one shared template."""
    detail_rows = [(str(k), str(v)) for k, v in (detail_rows or [])]
    intro_lines = [str(x) for x in (intro_lines or []) if str(x).strip()]

    # Plain-text version
    text_lines = [greeting, '']
    for line in intro_lines:
        text_lines.append(line)
    if highlight_value:
        text_lines += ['', f'{highlight_label or "Value"}: {highlight_value}']
    if detail_rows:
        text_lines.append('')
        for k, v in detail_rows:
            text_lines.append(f'{k}: {v}')
    if action_url:
        text_lines += ['', f'{action_label}: {action_url}']
    if footer_note:
        text_lines += ['', footer_note]
    text_lines += [
        '',
        'Regards,',
        'IIT Bhilai Lab Inventory',
        '',
        '---',
        'This is an automated outgoing message. DO NOT REPLY to this email.',
    ]
    text_body = '\n'.join(text_lines)

    # HTML version
    tones = {
        'green': ('#e8f5ee', '#165a3e', '#b9dfc8'),
        'amber': ('#fef4e5', '#92400e', '#f6d5a3'),
        'red': ('#feeceb', '#a11a1a', '#f5c2c0'),
        'blue': ('#e8f1fb', '#1d4ed8', '#bdd6f5'),
    }
    bg_t, fg_t, bd_t = tones.get(badge_tone, tones['green'])
    badge_html = (
        f'<span style="display:inline-block;padding:4px 10px;border-radius:999px;'
        f'background:{bg_t};color:{fg_t};border:1px solid {bd_t};'
        f'font-size:11px;font-weight:700;letter-spacing:0.05em;text-transform:uppercase;margin-bottom:12px;">'
        f'{escape(badge)}</span>'
        if badge else ''
    )
    intro_html = ''.join(
        f'<p style="margin:0 0 12px;color:#273830;font-size:14px;line-height:1.55;">{escape(line)}</p>'
        for line in intro_lines
    )
    highlight_html = (
        f'<div style="margin:18px 0;padding:16px 18px;border-radius:10px;'
        f'background:#f2f8f4;border:1.5px dashed #1b6b4a;text-align:center;">'
        f'<div style="font-size:11px;font-weight:700;text-transform:uppercase;letter-spacing:0.06em;'
        f'color:#466451;margin-bottom:6px;">{escape(highlight_label or "Important")}</div>'
        f'<div style="font-family:ui-monospace,SFMono-Regular,Menlo,monospace;font-size:20px;'
        f'font-weight:700;letter-spacing:0.08em;color:#124a33;word-break:break-all;">{escape(highlight_value)}</div>'
        f'</div>'
        if highlight_value else ''
    )
    rows_html = ''
    if detail_rows:
        tr_items = []
        for idx, (k, v) in enumerate(detail_rows):
            border_top = '' if idx == 0 else 'border-top:1px solid #e4ece6;'
            tr_items.append(
                f'<tr>'
                f'<td style="padding:10px 12px;{border_top}font-size:13px;font-weight:600;color:#466451;width:38%;vertical-align:top;">{escape(k)}</td>'
                f'<td style="padding:10px 12px;{border_top}font-size:13px;color:#14211a;vertical-align:top;">{escape(v)}</td>'
                f'</tr>'
            )
        rows_html = (
            '<table role="presentation" cellpadding="0" cellspacing="0" width="100%" '
            'style="margin:16px 0;border:1px solid #dce6df;border-radius:8px;border-collapse:separate;overflow:hidden;background:#fbfdfb;">'
            + ''.join(tr_items)
            + '</table>'
        )
    cta_html = (
        f'<div style="margin:22px 0 8px;">'
        f'<a href="{escape(action_url)}" style="display:inline-block;padding:11px 20px;border-radius:8px;'
        f'background:#1b6b4a;color:#ffffff;text-decoration:none;font-size:14px;font-weight:600;">'
        f'{escape(action_label)}</a></div>'
        if action_url else ''
    )
    note_html = (
        f'<p style="margin:14px 0 0;font-size:12px;line-height:1.5;color:#5a6e63;">{escape(footer_note)}</p>'
        if footer_note else ''
    )
    html_body = f'''<!doctype html>
<html lang="en">
<head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"></head>
<body style="margin:0;padding:0;background:#eef3f0;font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,Helvetica,Arial,sans-serif;">
  <table role="presentation" cellpadding="0" cellspacing="0" width="100%" style="background:#eef3f0;padding:24px 12px;">
    <tr>
      <td align="center">
        <table role="presentation" cellpadding="0" cellspacing="0" width="600" style="max-width:600px;width:100%;background:#ffffff;border-radius:12px;overflow:hidden;border:1px solid #dce6df;box-shadow:0 4px 16px rgba(15,38,28,0.06);">
          <tr>
            <td style="background:#1b6b4a;padding:20px 24px;color:#ffffff;">
              <div style="font-size:11px;letter-spacing:0.12em;text-transform:uppercase;opacity:0.86;margin-bottom:4px;">Indian Institute of Technology Bhilai</div>
              <div style="font-size:19px;font-weight:700;line-height:1.25;">{escape(title)}</div>
            </td>
          </tr>
          <tr>
            <td style="padding:24px;">
              {badge_html}
              <p style="margin:0 0 12px;font-size:15px;font-weight:600;color:#14211a;">{escape(greeting)}</p>
              {intro_html}
              {highlight_html}
              {rows_html}
              {cta_html}
              {note_html}
              <p style="margin:22px 0 0;padding-top:14px;border-top:1px solid #e4ece6;font-size:12px;color:#5a6e63;">
                Regards,<br><strong style="color:#165a3e;">IIT Bhilai Lab Inventory</strong>
              </p>
            </td>
          </tr>
          <tr>
            <td style="background:#f5f9f6;padding:12px 24px;font-size:11px;color:#667a6f;text-align:center;">
              <strong>DO NOT REPLY</strong> — This is an automated outgoing message from the IIT Bhilai Lab Inventory Management System.<br>
              Please do not reply to this mailbox. Contact the lab store directly for any queries.
            </td>
          </tr>
        </table>
      </td>
    </tr>
  </table>
</body>
</html>'''
    return text_body, html_body


def _dispatch_email(
    event_type,
    recipient_email,
    recipient_name,
    subject,
    body,
    *,
    html_body='',
    redacted_body=None,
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
    host = (getattr(settings, 'EMAIL_HOST', '') or '').strip()

    if not configured:
        status = EmailLog.Status.SKIPPED
        error = 'Email credentials not configured (set EMAIL_HOST and DEFAULT_FROM_EMAIL in .env).'
        logger.info('Email skipped [%s] to %s: %s', event_type, recipient_email, subject)
    elif host.startswith('http://') or host.startswith('https://'):
        status = EmailLog.Status.FAILED
        error = f'Invalid EMAIL_HOST "{host}". Use an SMTP hostname such as smtp.gmail.com (without https://).'
        logger.error('Email failed [%s]: %s', event_type, error)
    else:
        try:
            msg = EmailMultiAlternatives(
                subject=subject,
                body=body,
                from_email=sender,
                to=[recipient_email],
                headers={
                    'Auto-Submitted': 'auto-generated',
                    'X-Auto-Response-Suppress': 'All',
                },
            )
            if html_body:
                msg.attach_alternative(html_body, 'text/html')
            msg.send(fail_silently=False)
            status = EmailLog.Status.SENT
            error = ''
        except Exception as exc:
            status = EmailLog.Status.FAILED
            error = str(exc)[:1000]
            logger.exception('Email failed [%s] to %s: %s', event_type, recipient_email, exc)

    logged_body = redacted_body if redacted_body is not None else body
    defaults = {
        'event_type': event_type,
        'recipient_email': recipient_email,
        'recipient_name': (recipient_name or '')[:150],
        'subject': subject[:255],
        'body': logged_body,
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
    rows = [
        ('Roll number', profile.roll_number),
        ('Email / username', profile.email),
        ('Contact number', profile.contact_number or '—'),
        ('Course', profile.course),
        ('Branch', profile.branch),
    ]
    if profile.specialization_id:
        rows.append(('Specialization', profile.specialization))
    body, html = render_email_bundle(
        title='Requester Account Created',
        badge='Account Ready',
        badge_tone='green',
        greeting=f'Hello {profile.full_name},',
        intro_lines=[
            'An administrator has created your requester account.'
            if created_by_admin
            else 'Your requester account has been created successfully.',
            'You can now browse available lab items and submit requests online.',
        ],
        detail_rows=rows,
        action_url=portal_url,
        action_label='Sign in to Lab Inventory',
    )
    return _dispatch_email(
        EmailLog.EventType.ACCOUNT_CREATED,
        profile.email,
        profile.full_name,
        subject,
        body,
        html_body=html,
        requester=profile,
    )


def send_items_issued_email(recipient_email, recipient_name, items, *, due_date=None, remarks='', requester=None):
    from inventory.models import EmailLog
    if not recipient_email or not items:
        return None
    subject = f'IIT Bhilai Lab Inventory — {len(items)} item(s) issued'
    rows = []
    for idx, item in enumerate(items, 1):
        due_part = f' (Due: {item["due_date"]})' if item.get('due_date') else ''
        rows.append((
            f'Item {idx}',
            f'{item["name"]} ({item["barcode"]}) · {item["quantity"]} {item["unit"]} · {item["department"]}{due_part}',
        ))
    if due_date:
        rows.append(('Expected return date', str(due_date)))
    if remarks:
        rows.append(('Remarks', remarks))
    rows.append(('Issued at', timezone.localtime(timezone.now()).strftime('%d %b %Y, %H:%M IST')))
    first_b = items[0].get('borrowing')
    body, html = render_email_bundle(
        title='Lab Items Issued',
        badge='Issued',
        badge_tone='blue',
        greeting=f'Hello {recipient_name},',
        intro_lines=[
            'The following lab item(s) have been issued to your account.',
            'Please keep returnable items safe and return them on or before the due date.',
        ],
        detail_rows=rows,
        action_url=_portal_link('/accounts/login/'),
        action_label='View in Lab Inventory',
    )
    return _dispatch_email(
        EmailLog.EventType.ITEM_ISSUED,
        recipient_email,
        recipient_name,
        subject,
        body,
        html_body=html,
        borrowing=first_b,
        requester=requester,
    )


def send_due_date_notice_email(borrowing):
    from inventory.models import EmailLog
    if not borrowing.due_date:
        return None
    email, name, requester = _resolve_recipient_for_borrowing(borrowing)
    if not email:
        return None
    dept = borrowing.component.department.name if borrowing.component.department_id else 'Unassigned'
    subject = f'IIT Bhilai Lab Inventory — Return due date set ({borrowing.component.name})'
    rows = [
        ('Item', f'{borrowing.component.name} ({borrowing.component.barcode})'),
        ('Department', dept),
        ('Quantity issued', f'{borrowing.quantity} {borrowing.component.unit}'),
        ('Expected return date', borrowing.due_date.strftime('%d %b %Y')),
    ]
    body, html = render_email_bundle(
        title='Return Due Date Notice',
        badge='Due Date Set',
        badge_tone='blue',
        greeting=f'Hello {name},',
        intro_lines=[
            'A return due date has been assigned to your issued lab item.',
            'Please return it on or before the due date to avoid overdue notices.',
        ],
        detail_rows=rows,
        action_url=_portal_link('/accounts/login/'),
        action_label='View Borrowed Items',
    )
    return _dispatch_email(
        EmailLog.EventType.DUE_DATE_NOTICE,
        email,
        name,
        subject,
        body,
        html_body=html,
        borrowing=borrowing,
        requester=requester,
        dedupe_key=f'due_date_notice:{borrowing.pk}:{borrowing.due_date.isoformat()}',
    )


def send_due_reminder_email(borrowing, kind):
    from inventory.models import EmailLog
    if not borrowing.due_date or borrowing.closed_at:
        return None
    email, name, requester = _resolve_recipient_for_borrowing(borrowing)
    if not email:
        return None
    dept = borrowing.component.department.name if borrowing.component.department_id else 'Unassigned'
    is_today = kind == EmailLog.EventType.DUE_REMINDER_TODAY
    subject = (
        f'IIT Bhilai Lab Inventory — Return due today: {borrowing.component.name}'
        if is_today
        else f'IIT Bhilai Lab Inventory — 5-day return reminder: {borrowing.component.name}'
    )
    rows = [
        ('Item', f'{borrowing.component.name} ({borrowing.component.barcode})'),
        ('Department', dept),
        ('Outstanding quantity', f'{borrowing.outstanding} {borrowing.component.unit}'),
        ('Due date', borrowing.due_date.strftime('%d %b %Y')),
    ]
    body, html = render_email_bundle(
        title='Return Reminder',
        badge='Due Today' if is_today else '5 Days Left',
        badge_tone='red' if is_today else 'amber',
        greeting=f'Hello {name},',
        intro_lines=[
            'This is a reminder that the following issued lab item is due back today.'
            if is_today
            else 'This is a friendly reminder that the following issued lab item is due back in 5 days.',
            'Please visit the lab store to complete the return.',
        ],
        detail_rows=rows,
        action_url=_portal_link('/accounts/login/'),
        action_label='Open Lab Inventory',
    )
    return _dispatch_email(
        kind,
        email,
        name,
        subject,
        body,
        html_body=html,
        borrowing=borrowing,
        requester=requester,
        dedupe_key=f'{kind}:{borrowing.pk}:{borrowing.due_date.isoformat()}',
    )


def send_manual_return_reminder_email(borrowing, sent_by=None):
    from inventory.models import EmailLog
    email, name, requester = _resolve_recipient_for_borrowing(borrowing)
    if not email:
        return None
    dept = borrowing.component.department.name if borrowing.component.department_id else 'Unassigned'
    today = timezone.localdate()
    if borrowing.due_date and borrowing.due_date < today:
        badge, tone = 'Overdue', 'red'
        lead = f'The following issued lab item is overdue (due {borrowing.due_date.strftime("%d %b %Y")}). Please return it as soon as possible.'
    elif borrowing.due_date and borrowing.due_date == today:
        badge, tone = 'Due Today', 'red'
        lead = 'The following issued lab item is due back today. Please visit the lab store to complete the return.'
    else:
        badge, tone = 'Return Reminder', 'amber'
        lead = 'This is a reminder from lab staff to return the following issued lab item.'
    rows = [
        ('Item', f'{borrowing.component.name} ({borrowing.component.barcode})'),
        ('Department', dept),
        ('Borrower ID', borrowing.student_roll),
        ('Outstanding quantity', f'{borrowing.outstanding} {borrowing.component.unit}'),
        ('Due date', borrowing.due_date.strftime('%d %b %Y') if borrowing.due_date else 'Not specified'),
        ('Issued at', timezone.localtime(borrowing.issued_at).strftime('%d %b %Y, %H:%M IST')),
    ]
    if sent_by is not None:
        rows.append(('Reminder sent by', sent_by.get_full_name() or sent_by.username))
    subject = f'IIT Bhilai Lab Inventory — Return reminder: {borrowing.component.name}'
    body, html = render_email_bundle(
        title='Return Reminder',
        badge=badge,
        badge_tone=tone,
        greeting=f'Hello {name},',
        intro_lines=[lead],
        detail_rows=rows,
        action_url=_portal_link('/accounts/login/'),
        action_label='Open Lab Inventory',
    )
    return _dispatch_email(
        EmailLog.EventType.MANUAL_REMINDER,
        email,
        name,
        subject,
        body,
        html_body=html,
        borrowing=borrowing,
        requester=requester,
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
    rows = [
        ('Item', f'{borrowing.component.name} ({borrowing.component.barcode})'),
        ('Department', dept),
        ('Received in this return', f'{received} {borrowing.component.unit}'),
        ('Damaged', str(damaged)),
        ('Missing', str(missing)),
        ('Status', 'Closed' if closed else f'Open ({borrowing.outstanding} {borrowing.component.unit} remaining)'),
    ]
    if remarks:
        rows.append(('Remarks', remarks))
    rows.append(('Recorded at', timezone.localtime(timezone.now()).strftime('%d %b %Y, %H:%M IST')))
    body, html = render_email_bundle(
        title='Return Recorded',
        badge='Returned' if closed else 'Partial Return',
        badge_tone='green' if closed else 'amber',
        greeting=f'Hello {name},',
        intro_lines=[
            'Your return has been recorded successfully. Your borrowing record is now closed.'
            if closed
            else 'A partial return has been recorded for your borrowing.'
        ],
        detail_rows=rows,
        action_url=_portal_link('/accounts/login/'),
        action_label='View History',
    )
    return _dispatch_email(
        EmailLog.EventType.RETURN_SUCCESS,
        email,
        name,
        subject,
        body,
        html_body=html,
        borrowing=borrowing,
        requester=requester,
    )


def send_temp_password_email(user, temp_password, sent_by=None):
    from inventory.models import EmailLog
    email = (user.email or '').strip()
    if not email:
        return None
    name = user.get_full_name() or user.username
    subject = 'IIT Bhilai Lab Inventory — Your temporary password'
    rows = [
        ('Username / Email', user.email or user.username),
        ('Issued at', timezone.localtime(timezone.now()).strftime('%d %b %Y, %H:%M IST')),
    ]
    if sent_by is not None:
        rows.append(('Reset by', sent_by.get_full_name() or sent_by.username))
    intro = [
        'An administrator has reset your password and generated a temporary one-time password for your account.',
        'Use the temporary password below to sign in. You will be asked to choose a new permanent password right after signing in.',
    ]
    footer = 'If you did not request this password reset, please contact the lab superadmin immediately.'
    body, html = render_email_bundle(
        title='Temporary Password Issued',
        badge='Action Required',
        badge_tone='amber',
        greeting=f'Hello {name},',
        intro_lines=intro,
        highlight_label='Temporary Password',
        highlight_value=temp_password,
        detail_rows=rows,
        action_url=_portal_link('/accounts/login/'),
        action_label='Sign in & Set New Password',
        footer_note=footer,
    )
    redacted, _ = render_email_bundle(
        title='Temporary Password Issued',
        badge='Action Required',
        badge_tone='amber',
        greeting=f'Hello {name},',
        intro_lines=intro,
        highlight_label='Temporary Password',
        highlight_value='[REDACTED]',
        detail_rows=rows,
        action_url=_portal_link('/accounts/login/'),
        action_label='Sign in & Set New Password',
        footer_note=footer,
    )
    return _dispatch_email(
        EmailLog.EventType.TEMP_PASSWORD,
        email,
        name,
        subject,
        body,
        html_body=html,
        redacted_body=redacted,
        requester=getattr(user, 'requester_profile', None),
    )
