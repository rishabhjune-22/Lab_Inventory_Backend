"""Adapted from ims_barcode_system/utils/validators.py for Django forms/services."""
import re
from django.core.exceptions import ValidationError


def validate_positive_int(value, field_name='Quantity'):
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
        raise ValidationError(f'{field_name} must be a positive integer.')
    return value


def validate_code(code, field_name='Code'):
    cleaned = code.strip().upper()
    if not re.fullmatch(r'[A-Z0-9_-]{2,15}', cleaned):
        raise ValidationError(f'{field_name} must be 2–15 alphanumeric characters (hyphens/underscores allowed).')
    return cleaned


def validate_non_empty(text, field_name):
    cleaned = text.strip()
    if not cleaned:
        raise ValidationError(f'{field_name} cannot be empty.')
    return cleaned


def validate_recipient_id(value):
    cleaned = validate_non_empty(value, 'Student roll / employee ID').upper()
    if len(cleaned) > 50 or not re.fullmatch(r'[A-Z0-9._/-]+', cleaned):
        raise ValidationError('Enter a valid student roll / employee ID (up to 50 characters).')
    return cleaned


INSTITUTE_EMAIL_DOMAIN = 'iitbhilai.ac.in'


def validate_institute_email(value, *, allow_any=False):
    email = (value or '').strip().lower()
    if not email:
        raise ValidationError('Enter an email address.')
    if allow_any:
        return email
    parts = email.split('@')
    if len(parts) != 2 or not parts[0] or parts[1] != INSTITUTE_EMAIL_DOMAIN:
        raise ValidationError(f'Email address must end with @{INSTITUTE_EMAIL_DOMAIN}.')
    return email
