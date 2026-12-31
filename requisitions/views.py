from functools import wraps
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.core.paginator import Paginator
from django.db import IntegrityError, OperationalError
from django.db.models import Q
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST
from inventory.models import Component
from inventory.views import staff_only
from .forms import CancelUnitsForm, HandleRequestForm, ItemQuantityForm, RequestLineFormSet, StockRequestForm
from .models import StockRequest
from .stock_display import annotate_stock
from .services import create_request, handle_request, requester_profile, requests_for, submitted_references


def requester_only(view):
    @login_required
    @wraps(view)
    def wrapped(request, *args, **kwargs):
        requester_profile(request.user)
        return view(request, *args, **kwargs)
    return wrapped


@requester_only
def available_stock(request):
    q = request.GET.get('q', '').strip()
    items = Component.objects.select_related('item_type', 'department', 'category').order_by('name', 'pk')
    if q:
        query = Q(name__icontains=q) | Q(category__name__icontains=q) | Q(department__code__icontains=q)
        if q.upper().startswith('TYP-') and q[4:].isdigit():
            query |= Q(item_type_id=int(q[4:]))
        items = items.filter(query)
    page = Paginator(items, 30).get_page(request.GET.get('page'))
    annotate_stock(page)
    for item in page:
        item.action_form = ItemQuantityForm(auto_id=f'item-{item.pk}-%s')
        item.action_form.fields['quantity'].widget.attrs['max'] = item.available
        item.action_form.fields['quantity'].disabled = not item.requestable
    return render(request, 'requisitions/available.html', {'page': page, 'q': q})


@requester_only
def new_request(request):
    data = request.POST if request.method == 'POST' else None
    form = StockRequestForm(data)
    lines = RequestLineFormSet(data, prefix='lines')
    if request.method == 'GET' and request.GET.get('item', '').isdigit():
        lines.forms[0].fields['item'].initial = request.GET['item']
    if request.method == 'POST':
        form_valid = form.is_valid()
        lines_valid = lines.is_valid()
        if form_valid and lines_valid:
            selected = [(line.cleaned_data['item'].pk, line.cleaned_data['quantity']) for line in lines.forms if line.cleaned_data]
            try:
                created = create_request(request.user, form.cleaned_data['token'], selected, form.cleaned_data['notes'], expected_return_date=form.cleaned_data.get('expected_return_date'))
            except ValidationError as error:
                form.add_error(None, error)
            except IntegrityError:
                form.add_error(None, 'This request was already submitted. Check My requests before submitting again.')
            except OperationalError:
                form.add_error(None, 'Stock is busy. Please retry in a moment.')
            else:
                messages.success(request, f'{submitted_references(created)} submitted to lab staff.')
                return redirect('my_requests')
    return render(request, 'requisitions/new.html', {'form': form, 'lines': lines})


@requester_only
def my_requests(request):
    requests = StockRequest.objects.filter(requester=request.user.requester_profile).select_related('handled_by', 'department').prefetch_related('lines__component__department', 'cancellations__user', 'cancellations__lines__line__component')
    page = Paginator(requests, 20).get_page(request.GET.get('page'))
    for requisition in page:
        requisition.visible_lines = [line for line in requisition.lines.all() if line.remaining_quantity > 0]
        if requisition.status == StockRequest.Status.PENDING:
            requisition.cancel_units_form = CancelUnitsForm(requisition=requisition, auto_id=f'cancel-{requisition.pk}-%s')
    return render(request, 'requisitions/my_requests.html', {
        'page': page,
        'pending_count': requests.filter(status=StockRequest.Status.PENDING).count(),
    })


@staff_only
def staff_requests(request):
    status = request.GET.get('status', 'pending')
    if status not in [*StockRequest.Status.values, 'all']:
        status = 'pending'
    requests = requests_for(request.user).select_related('requester', 'requester__specialization', 'handled_by', 'department').prefetch_related('lines__component__department', 'cancellations__user', 'cancellations__lines__line__component')
    if status != 'all':
        requests = requests.filter(status=status)
    q = request.GET.get('q', '').strip()
    if q:
        requests = requests.filter(Q(requester__roll_number__icontains=q) | Q(requester__full_name__icontains=q) | Q(requester__email__icontains=q))
    page = Paginator(requests, 20).get_page(request.GET.get('page'))
    for requisition in page:
        requisition.visible_lines = [line for line in requisition.lines.all() if line.remaining_quantity > 0]
    return render(request, 'requisitions/staff_requests.html', {'page': page, 'q': q, 'status': status, 'statuses': StockRequest.Status.choices})


@staff_only
@require_POST
def staff_handle_request(request, pk):
    get_object_or_404(requests_for(request.user), pk=pk)
    form = HandleRequestForm(request.POST)
    if form.is_valid():
        data = form.cleaned_data
        try:
            handled = handle_request(request.user, pk, data['decision'], data['staff_notes'], data['expected_return_date'])
        except ValidationError as error:
            messages.error(request, ' '.join(error.messages))
        except OperationalError:
            messages.error(request, 'Stock is busy. Please retry in a moment.')
        else:
            messages.success(request, f'{handled.reference}: {handled.get_status_display().lower()}.')
    else:
        messages.error(request, 'Check the action, date, and notes (up to 400 characters).')
    return redirect('staff_requests')


def action_error(request, error):
    if isinstance(error, ValidationError):
        messages.error(request, ' '.join(error.messages))
    elif isinstance(error, IntegrityError):
        messages.error(request, 'This action was already submitted. Check your cart and My requests.')
    else:
        messages.error(request, 'The system is busy. Please retry in a moment.')


@requester_only
@require_POST
def cart_add(request, pk):
    from .cart import add_item
    from .forms import ItemQuantityForm
    form = ItemQuantityForm(request.POST)
    if form.is_valid():
        try:
            add_item(request.user, form.cleaned_data['token'], pk, form.cleaned_data['quantity'])
        except (ValidationError, IntegrityError, OperationalError) as error:
            action_error(request, error)
        else:
            messages.success(request, 'Item added to your cart.')
    else:
        messages.error(request, 'Check the quantity, then refresh the page if needed.')
    return redirect('requester_stock')


@requester_only
@require_POST
def request_now(request, pk):
    from .forms import ItemQuantityForm
    form = ItemQuantityForm(request.POST)
    if form.is_valid():
        try:
            created = create_request(request.user, form.cleaned_data['token'], [(pk, form.cleaned_data['quantity'])], expected_return_date=form.cleaned_data.get('expected_return_date'))
        except (ValidationError, IntegrityError, OperationalError) as error:
            action_error(request, error)
        else:
            messages.success(request, f'{submitted_references(created)} submitted for this item. Your cart is unchanged.')
            return redirect('my_requests')
    else:
        messages.error(request, 'Check the quantity, then refresh the page if needed.')
    return redirect('requester_stock')


@requester_only
def view_cart(request):
    from inventory.forms import ActionForm
    from .forms import ItemQuantityForm
    from .models import Cart
    from .services import validate_stock
    cart = Cart.objects.filter(requester=request.user.requester_profile).first()
    lines = list(cart.lines.select_related('component__item_type', 'component__department')) if cart else []
    annotate_stock(line.component for line in lines)
    for line in lines:
        line.update_form = ItemQuantityForm(initial={'quantity': line.quantity}, auto_id=f'cart-{line.pk}-%s')
        line.remove_form = ActionForm(auto_id=f'remove-{line.pk}-%s')
        line.update_form.fields['quantity'].widget.attrs['max'] = line.component.available
        try:
            validate_stock(line.component, line.quantity)
            line.stock_error = ''
        except ValidationError as error:
            line.stock_error = ' '.join(error.messages)
    return render(request, 'requisitions/cart.html', {
        'cart': cart, 'lines': lines, 'ready': bool(lines) and all(not line.stock_error for line in lines),
        'form': StockRequestForm(initial={'token': cart.revision} if cart else None),
    })


@requester_only
@require_POST
def cart_update(request, pk):
    from .cart import update_item
    from .forms import ItemQuantityForm
    form = ItemQuantityForm(request.POST)
    if form.is_valid():
        try:
            update_item(request.user, form.cleaned_data['token'], pk, form.cleaned_data['quantity'])
        except (ValidationError, IntegrityError, OperationalError) as error:
            action_error(request, error)
        else:
            messages.success(request, 'Cart quantity updated.')
    else:
        messages.error(request, 'Enter a valid quantity.')
    return redirect('view_cart')


@requester_only
@require_POST
def cart_remove(request, pk):
    from inventory.forms import ActionForm
    from .cart import remove_item
    form = ActionForm(request.POST)
    if form.is_valid():
        try:
            remove_item(request.user, form.cleaned_data['token'], pk)
        except (ValidationError, IntegrityError, OperationalError) as error:
            action_error(request, error)
        else:
            messages.success(request, 'Item removed from your cart.')
    else:
        messages.error(request, 'Refresh your cart and try removing the item again.')
    return redirect('view_cart')


@requester_only
@require_POST
def cart_checkout(request):
    from .cart import checkout
    form = StockRequestForm(request.POST)
    if form.is_valid():
        try:
            created = checkout(request.user, form.cleaned_data['token'], form.cleaned_data['notes'], expected_return_date=form.cleaned_data.get('expected_return_date'))
        except (ValidationError, IntegrityError, OperationalError) as error:
            action_error(request, error)
        else:
            messages.success(request, f'{submitted_references(created)} submitted. Your cart is now empty.')
            return redirect('my_requests')
    else:
        messages.error(request, 'Check your request notes (up to 400 characters) and refresh your cart if needed.')
    return redirect('view_cart')


@requester_only
@require_POST
def requester_cancel(request, pk):
    from .services import cancel_request
    try:
        cancelled = cancel_request(request.user, pk)
    except (ValidationError, IntegrityError, OperationalError) as error:
        action_error(request, error)
    else:
        messages.success(request, f'{cancelled.reference} cancelled. No stock was changed.')
    return redirect('my_requests')


@requester_only
@require_POST
def requester_cancel_all(request):
    from .services import cancel_all_requests
    try:
        count = cancel_all_requests(request.user)
    except (ValidationError, IntegrityError, OperationalError) as error:
        action_error(request, error)
    else:
        if count:
            messages.success(request, f'{count} pending request{"s" if count != 1 else ""} cancelled. No stock was changed.')
        else:
            messages.info(request, 'You have no pending requests to cancel.')
    return redirect('my_requests')


@requester_only
@require_POST
def requester_cancel_units(request, pk):
    from .services import cancel_units
    requisition = get_object_or_404(StockRequest.objects.prefetch_related('lines__component__department'), pk=pk, requester=request.user.requester_profile)
    form = CancelUnitsForm(request.POST, requisition=requisition)
    if form.is_valid():
        try:
            cancelled = cancel_units(request.user, pk, form.cleaned_data['token'], form.quantities())
        except (ValidationError, IntegrityError, OperationalError) as error:
            action_error(request, error)
        else:
            count = sum(entry.quantity for entry in cancelled.lines.all())
            messages.success(request, f'{count} unit{"s" if count != 1 else ""} cancelled from {requisition.reference}. No stock was changed.')
    else:
        messages.error(request, ' '.join(str(error) for errors in form.errors.values() for error in errors))
    return redirect('my_requests')
