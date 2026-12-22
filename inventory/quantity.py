"""The active stock ledger: quantities per department, a barcode shared by item type."""
import re
from collections import Counter
from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import F
from django.utils import timezone
from .models import Borrowing, Component, Event, Operation, Recipient, ItemType
from .permissions import components_for, receipt_department, require_component_access, staff_department_id
from .services.common import record_audit
from .validators import validate_positive_int, validate_recipient_id, validate_non_empty


def lookup(code, user, department=None):
    code = code.strip().upper()
    if not re.fullmatch(r'TYP-\d{6,12}', code):
        raise ValidationError('Scan the shared item-type barcode, e.g. TYP-000001.')
    stocks = components_for(user).select_related('item_type', 'department', 'category').filter(item_type_id=int(code[4:]))
    if department == 'unassigned':
        stocks = stocks.filter(department__isnull=True)
    elif department is not None:
        stocks = stocks.filter(department_id=getattr(department, 'pk', department))
    matches = list(stocks[:2])
    if not matches:
        raise ValidationError('This item type was not found in the selected department.')
    if len(matches) > 1:
        raise ValidationError('Choose a department before scanning this shared barcode.')
    return matches[0]


def validate_stock(component, quantity):
    validate_positive_int(quantity)
    if quantity > component.available:
        raise ValidationError(f'{component.name}: only {component.available} {component.unit} available.')


def event(action, user, component, quantity, **kwargs):
    return Event.objects.create(action=action, staff=user, component=component, quantity=quantity, **kwargs)


@transaction.atomic
def receive(user, token, name, quantity, department=None, category=None, stock_type='reusable', unit='pcs', location='Lab store', condition='Good', reference=''):
    staff_department_id(user)
    validate_positive_int(quantity)
    if quantity > 1000000:
        raise ValidationError('Receive at most 1,000,000 units per transaction.')
    if stock_type not in Component.StockType.values or condition not in ['Good', 'Damaged']:
        raise ValidationError('Choose a valid stock type and condition.')
    department = receipt_department(user, department)
    Operation.objects.create(token=token)
    name = ' '.join(validate_non_empty(name, 'Item type').split())
    item_type, _ = ItemType.objects.get_or_create(key=name.casefold(), defaults={'name': name, 'stock_type': stock_type})
    if not item_type.is_active or item_type.is_deleted:
        item_type.is_active = True
        item_type.is_deleted = False
        item_type.deleted_at = None
        item_type.deleted_by = None
        item_type.name = name
        item_type.save(update_fields=['is_active', 'is_deleted', 'deleted_at', 'deleted_by', 'name'])
    component, created = Component.objects.get_or_create(
        item_type=item_type, department=department,
        defaults={'name': name, 'category': category, 'stock_type': stock_type, 'unit': unit, 'location': location},
    )
    require_component_access(user, component)
    if component.stock_type != stock_type or component.unit != unit:
        raise ValidationError('Stock type and unit must match this department’s existing catalogue record.')
    field = 'available' if condition == 'Good' else 'blocked'
    Component.objects.filter(pk=component.pk).update(**{field: F(field) + quantity}, location=location)
    event('register', user, component, quantity, details=f'{condition}; {location}; receipt: {reference or "—"}; individual units')
    record_audit(
        user, 'stock', 'stock_receive',
        target_type='component', target_id=component.pk,
        target_label=f'{component.name} ({component.barcode})',
        department=component.department,
        details=f'Received {quantity} {component.unit} ({condition}) at {location}; ref: {reference or "—"}',
    )
    component.refresh_from_db()
    return component


def scanned_quantities(codes):
    quantities = Counter()
    for raw in codes.splitlines():
        raw = raw.strip().upper()
        if not raw:
            continue
        match = re.fullmatch(r'(TYP-\d{6,12})(?:\s*[X×*]\s*(\d+))?', raw)
        if not match:
            raise ValidationError('Use one barcode per line, or TYP-000001 x 3. Repeated scans add one each.')
        amount = int(match.group(2) or 1)
        if not 1 <= amount <= 1000000:
            raise ValidationError('Enter quantities between 1 and 1,000,000.')
        quantities[match.group(1)] += amount
    if not quantities or len(quantities) > 100 or any(qty > 1000000 for qty in quantities.values()):
        raise ValidationError('Select 1–100 item types, with up to 1,000,000 units each.')
    return quantities


@transaction.atomic
def issue(user, token, selections, roll, due_date=None, remarks=''):
    staff_department_id(user)
    roll = validate_recipient_id(roll)
    if not selections or len(selections) > 100:
        raise ValidationError('Select between 1 and 100 item types.')
    Operation.objects.create(token=token)
    recipient = Recipient.objects.filter(identifier__iexact=roll).first()
    results = {}
    # Stable order limits lock contention for concurrent multi-item issues.
    for component_id, quantity in sorted(selections.items()):
        # PostgreSQL must lock the stock row, not the nullable item-type join.
        component = Component.objects.select_for_update(of=('self',)).select_related('item_type').get(pk=component_id)
        require_component_access(user, component)
        validate_stock(component, quantity)
        changed = Component.objects.filter(pk=component.pk, available__gte=quantity).update(available=F('available') - quantity)
        if changed != 1:
            raise ValidationError('Stock changed. Review availability before issuing.')
        borrowing = None
        if component.stock_type == 'reusable':
            borrowing = Borrowing.objects.create(component=component, student_roll=roll, recipient=recipient, quantity=quantity, issued_by=user, due_date=due_date, remarks=remarks)
        recorded = event('issue' if borrowing else 'consume', user, component, quantity, borrowing=borrowing, student_roll=roll, recipient=recipient, details=remarks)
        record_audit(
            user, 'stock', 'stock_issue' if borrowing else 'stock_consume',
            target_type='component', target_id=component.pk,
            target_label=f'{component.name} ({component.barcode})',
            department=component.department,
            details=f'Issued {quantity} {component.unit} to {roll}; {remarks}'.strip('; '),
        )
        results[component.pk] = (borrowing, recorded)
    return results


@transaction.atomic
def accept_return(user, token, borrowing_id, received, damaged=0, close_issue=True, remarks=''):
    staff_department_id(user)
    borrowing = Borrowing.objects.select_for_update().select_related('component').get(pk=borrowing_id)
    require_component_access(user, borrowing.component)
    if borrowing.closed_at:
        raise ValidationError('This issue is already closed. A second return is not allowed.')
    if any(isinstance(value, bool) or not isinstance(value, int) for value in [received, damaged]) or not 0 <= damaged <= received <= borrowing.outstanding:
        raise ValidationError('Received quantity must not exceed the outstanding quantity; damaged must not exceed received.')
    if not close_issue and received == 0:
        raise ValidationError('Receive at least one unit, or close the issue and record the missing quantity.')
    Operation.objects.create(token=token)
    missing = borrowing.outstanding - received if close_issue else 0
    borrowing.returned += received - damaged
    borrowing.damaged += damaged
    borrowing.missing += missing
    if close_issue or borrowing.outstanding == 0:
        borrowing.closed_at = timezone.now()
        borrowing.closed_by = user
    borrowing.save()
    Component.objects.filter(pk=borrowing.component_id).update(available=F('available') + received - damaged, blocked=F('blocked') + damaged)
    event('return', user, borrowing.component, received, borrowing=borrowing, missing=missing, student_roll=borrowing.student_roll, recipient=borrowing.recipient, details=f'{damaged} damaged; {borrowing.outstanding} outstanding; {remarks}')
    record_audit(
        user, 'stock', 'stock_return',
        target_type='borrowing', target_id=borrowing.pk,
        target_label=f'{borrowing.component.name} ({borrowing.component.barcode})',
        department=borrowing.component.department,
        details=f'Borrower {borrowing.student_roll}: received {received}, damaged {damaged}, missing {missing}; {remarks}'.strip('; '),
    )
    return borrowing


@transaction.atomic
def release_blocked(user, token, component, quantity, remarks=''):
    require_component_access(user, component)
    validate_positive_int(quantity)
    Operation.objects.create(token=token)
    if not Component.objects.filter(pk=component.pk, blocked__gte=quantity).update(blocked=F('blocked') - quantity, available=F('available') + quantity):
        raise ValidationError('The quantity exceeds recorded damaged/unavailable stock.')
    event('repair', user, component, quantity, details=remarks)
    record_audit(
        user, 'stock', 'stock_repair',
        target_type='component', target_id=component.pk,
        target_label=f'{component.name} ({component.barcode})',
        department=component.department,
        details=f'Released {quantity} repaired {component.unit}; {remarks}'.strip('; '),
    )
