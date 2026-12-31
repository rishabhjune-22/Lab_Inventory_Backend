from uuid import uuid4
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.utils import timezone
from django.db.models import Q
from inventory.services.common import record_audit
from .models import CancelledUnits, RequestCancellation, RequestLine, StockRequest


def requester_profile(user):
    profile = getattr(user, 'requester_profile', None)
    if not user.is_authenticated or not user.is_active or profile is None or profile.is_deleted:
        raise PermissionDenied('A requester account is required.')
    return profile


def validate_stock(component, quantity):
    from inventory.quantity import validate_stock as check
    return check(component, quantity)


@transaction.atomic
def create_request(user, token, lines, notes='', expected_return_date=None):
    from inventory.models import Component
    profile = requester_profile(user)
    if not 1 <= len(lines) <= 100:
        raise ValidationError('Select between 1 and 100 item types.')
    ids = [pk for pk, _ in lines]
    if len(ids) != len(set(ids)):
        raise ValidationError('Select each department’s item type only once.')
    components = {
        component.pk: component
        for component in Component.objects.select_related('department').filter(
            Q(department__isnull=True) | Q(department__is_active=True),
            Q(item_type__isnull=True) | Q(item_type__is_active=True),
            pk__in=ids,
        )
    }
    for pk, quantity in lines:
        if pk not in components:
            raise ValidationError('One of the selected item types no longer exists.')
        validate_stock(components[pk], quantity)
    if any(components[pk].stock_type == 'reusable' for pk, _ in lines) and not expected_return_date:
        raise ValidationError('Expected return date is required for returnable items.')
    groups = {}
    for pk, quantity in lines:
        groups.setdefault(components[pk].department_id, []).append((pk, quantity))
    requests = []
    for department_id, selected in groups.items():
        request = StockRequest.objects.create(
            requester=profile, token=token if not requests else uuid4(), notes=notes,
            expected_return_date=expected_return_date if any(components[pk].stock_type == 'reusable' for pk, _ in selected) else None,
            submission_group=token, department=components[selected[0][0]].department,
        )
        for pk, quantity in selected:
            RequestLine.objects.create(request=request, component=components[pk], quantity=quantity)
        requests.append(request)
    for req in requests:
        record_audit(
            user, 'request', 'request_create',
            target_type='stock_request', target_id=req.pk,
            target_label=req.reference, department=req.department,
            details=f'{req.lines.count()} line(s); notes: {notes or "—"}',
        )
    # Preserve the existing service return type; callers can display every reference.
    requests[0].created_requests = requests
    return requests[0]


@transaction.atomic
def handle_request(user, request_id, decision, staff_notes='', expected_return_date=None):
    from collections import Counter
    from inventory.quantity import issue
    from accounts.services import is_department_admin
    if not user.is_authenticated or not user.is_active or not (user.is_staff or user.is_superuser):
        raise PermissionDenied('Only staff can issue or reject requests.')
    if is_department_admin(user):
        raise PermissionDenied('Department Admin accounts can view requests only and cannot issue or reject requests.')
    request = requests_for(user).select_for_update().select_related('requester').filter(pk=request_id).first()
    if request is None:
        raise PermissionDenied('This request contains inventory outside your assigned department.')
    if request.status != 'pending':
        raise ValidationError('This request has already been handled. No stock changes were made.')
    if decision not in ['fulfill', 'reject']:
        raise ValidationError('Choose issue or reject.')
    if decision == 'fulfill':
        lines = list(request.lines.select_related('component'))
        selections = Counter()
        for line in lines:
            if line.remaining_quantity:
                selections[line.component_id] += line.remaining_quantity
        due = expected_return_date or request.expected_return_date
        results = issue(user, uuid4(), selections, request.requester.roll_number, due, f'{request.reference}; {staff_notes}'[:400])
        for line in lines:
            if not line.remaining_quantity:
                continue
            line.borrowing, line.event = results[line.component_id]
            line.save(update_fields=['borrowing', 'event'])
        request.status = 'fulfilled'
    else:
        request.status = 'rejected'
    request.handled_by, request.handled_at, request.staff_notes = user, timezone.now(), staff_notes
    request.save(update_fields=['status', 'handled_by', 'handled_at', 'staff_notes'])
    record_audit(
        user, 'request', f'request_{decision}',
        target_type='stock_request', target_id=request.pk,
        target_label=request.reference, department=request.department,
        details=staff_notes or f'Request {request.get_status_display()}',
    )
    return request


def requests_for(user):
    from django.db.models import Exists, OuterRef
    from inventory.permissions import staff_department_id
    department_id = staff_department_id(user)
    queryset = StockRequest.objects.all()
    if user.is_superuser:
        return queryset
    own_lines = RequestLine.objects.filter(request_id=OuterRef('pk'), component__department_id=department_id)
    foreign_lines = RequestLine.objects.filter(request_id=OuterRef('pk')).exclude(component__department_id=department_id)
    return queryset.filter(Exists(own_lines), ~Exists(foreign_lines))


def record_unit_cancellation(user, request, token, quantities):
    """Caller holds the request lock; validate every selected line before writing any."""
    from inventory.validators import validate_positive_int
    if request.status != StockRequest.Status.PENDING:
        raise ValidationError('Only pending requests can be cancelled. This request is already closed.')
    if not quantities:
        raise ValidationError('Enter at least one unit to cancel.')
    lines = {line.pk: line for line in request.lines.all()}
    for pk, amount in quantities.items():
        validate_positive_int(amount)
        if pk not in lines:
            raise ValidationError('An item does not belong to this request.')
        if amount > lines[pk].remaining_quantity:
            raise ValidationError(f'{lines[pk].component.name}: only {lines[pk].remaining_quantity} requested units remain to cancel.')
    cancellation = RequestCancellation.objects.create(request=request, user=user, token=token)
    for pk, amount in quantities.items():
        line = lines[pk]
        line.cancelled_quantity += amount
        line.save(update_fields=['cancelled_quantity'])
        CancelledUnits.objects.create(cancellation=cancellation, line=line, quantity=amount)
    if all(line.remaining_quantity == 0 for line in lines.values()):
        request.status = StockRequest.Status.CANCELLED
        request.cancelled_at = cancellation.created_at
        request.save(update_fields=['status', 'cancelled_at'])
    record_audit(
        user, 'request', 'request_cancel',
        target_type='stock_request', target_id=request.pk,
        target_label=request.reference, department=request.department,
        details=f'Cancelled {sum(quantities.values())} unit(s); status: {request.status}',
    )
    return cancellation


@transaction.atomic
def cancel_units(user, request_id, token, quantities):
    from django.shortcuts import get_object_or_404
    profile = requester_profile(user)
    request = get_object_or_404(StockRequest.objects.select_for_update(), pk=request_id, requester=profile)
    return record_unit_cancellation(user, request, token, quantities)


@transaction.atomic
def cancel_request(user, request_id):
    from django.shortcuts import get_object_or_404
    profile = requester_profile(user)
    request = get_object_or_404(StockRequest.objects.select_for_update(), pk=request_id, requester=profile)
    quantities = {line.pk: line.remaining_quantity for line in request.lines.all() if line.remaining_quantity}
    record_unit_cancellation(user, request, uuid4(), quantities)
    return request


@transaction.atomic
def cancel_all_requests(user):
    profile = requester_profile(user)
    requests = list(StockRequest.objects.select_for_update().filter(requester=profile, status=StockRequest.Status.PENDING).order_by('pk'))
    for request in requests:
        quantities = {line.pk: line.remaining_quantity for line in request.lines.all() if line.remaining_quantity}
        record_unit_cancellation(user, request, uuid4(), quantities)
    return len(requests)


def submitted_references(request):
    requests = getattr(request, 'created_requests', [request])
    if len(requests) == 1:
        return request.reference
    return ', '.join(f'{part.reference} ({part.department.code if part.department_id else "Unassigned"})' for part in requests)
