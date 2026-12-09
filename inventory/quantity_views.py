from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.core.paginator import Paginator
from django.db.models import Q, Sum, F
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from generate_barcode import barcode_svg
from . import quantity as stock
from . import quantity_forms as forms
from .models import Component, Borrowing, Event
from .permissions import components_for, departments_for, events_for, scope_department_field
from .views import staff_only, apply_action, form_screen


def scoped_components(user):
    return components_for(user).select_related('item_type', 'department', 'category').order_by('name', 'department_id')


@login_required
def inventory(request):
    if not request.user.is_staff and not request.user.is_superuser:
        return redirect('requester_stock')
    stocks = scoped_components(request.user)
    totals = stocks.aggregate(available=Sum('available'), blocked=Sum('blocked'))
    borrowings = Borrowing.objects.filter(component__in=stocks)
    totals['issued'] = borrowings.filter(closed_at__isnull=True).aggregate(n=Sum(F('quantity') - F('returned') - F('damaged') - F('missing')))['n'] or 0
    totals['missing'] = borrowings.aggregate(n=Sum('missing'))['n'] or 0
    q = request.GET.get('q', '').strip()
    department = request.GET.get('department', '')
    if q:
        query = Q(name__icontains=q) | Q(category__name__icontains=q) | Q(department__name__icontains=q)
        if q.upper().startswith('TYP-') and q[4:].isdigit():
            query |= Q(item_type_id=int(q[4:]))
        stocks = stocks.filter(query)
    if department.isdigit():
        stocks = stocks.filter(department_id=department)
    return render(request, 'inventory/quantity_list.html', {'page': Paginator(stocks, 30).get_page(request.GET.get('page')), 'totals': totals, 'q': q, 'departments': departments_for(request.user), 'department': department})


@staff_only
def register(request, **kwargs):
    form = scope_department_field(forms.ReceiptForm(request.POST if request.method == 'POST' else None), request.user)
    def save(data):
        component = stock.receive(request.user, **data)
        messages.success(request, f'Received {data["quantity"]} individual units. The item type keeps its shared barcode.')
        return redirect(reverse('labels') + f'?ids={component.pk}')
    return apply_action(request, form, save) or form_screen(request, form, 'Receive stock', 'Enter the count of individual pieces or units. Every receipt of the same item type uses the same barcode.', 'Receive stock & print label')


@staff_only
def issue(request):
    form = scope_department_field(forms.IssueForm(request.POST if request.method == 'POST' else None), request.user)
    def save(data):
        selections = {}
        for code, amount in stock.scanned_quantities(data['codes']).items():
            component = stock.lookup(code, request.user, data['department'])
            selections[component.pk] = selections.get(component.pk, 0) + amount
        stock.issue(request.user, data['token'], selections, data['roll'], data['expected_return_date'], data['remarks'])
        messages.success(request, 'Issue confirmed. Quantities are recorded against the borrower.')
        return redirect('inventory')
    return apply_action(request, form, save) or form_screen(request, form, 'Issue items', 'Scan the shared barcode once per piece or unit. Three scans of Keyboard issue three keyboards. Review quantities before confirming.', 'Confirm issue', scanner=True)


@staff_only
def return_stock(request):
    code, roll = request.GET.get('code', '').strip(), request.GET.get('roll', '').strip()
    loans = Borrowing.objects.filter(component__in=scoped_components(request.user), closed_at__isnull=True).select_related('component__item_type', 'component__department')
    error = ''
    if code:
        if code.upper().startswith('TYP-') and code[4:].isdigit():
            loans = loans.filter(component__item_type_id=int(code[4:]))
        else:
            loans = loans.none()
            error = 'Scan a shared TYP barcode.'
    if roll:
        loans = loans.filter(student_roll__iexact=roll)
    selected = request.POST.get('borrowing_id') if request.method == 'POST' else request.GET.get('borrowing_id')
    borrowing, form = None, None
    if selected and str(selected).isdigit():
        borrowing = get_object_or_404(Borrowing.objects.select_related('component__item_type', 'component__department'), pk=selected, component__in=scoped_components(request.user))
        form = forms.ReturnForm(request.POST if request.method == 'POST' else None, initial={'borrowing_id': borrowing.pk, 'received': borrowing.outstanding})
        form.fields['received'].widget.attrs['max'] = borrowing.outstanding
        def save(data):
            record = stock.accept_return(request.user, data['token'], data['borrowing_id'], data['received'], data['damaged'], data['close_issue'], data['remarks'])
            messages.success(request, 'Return recorded. Usable units are available immediately; shortages remain in history.')
            return redirect('detail', pk=record.component_id)
        result = apply_action(request, form, save)
        if result:
            return result
    return render(request, 'inventory/quantity_return.html', {'page': Paginator(loans, 30).get_page(request.GET.get('page')), 'code': code, 'roll': roll, 'error': error, 'borrowing': borrowing, 'form': form})


@staff_only
def repair(request):
    form = scope_department_field(forms.RepairForm(request.POST if request.method == 'POST' else None), request.user)
    def save(data):
        component = stock.lookup(data['code'], request.user, data['department'])
        stock.release_blocked(request.user, data['token'], component, data['quantity'], data['remarks'])
        messages.success(request, 'Repaired units are available again.')
        return redirect('detail', pk=component.pk)
    return apply_action(request, form, save) or form_screen(request, form, 'Release repaired stock', 'Move a recorded quantity from unavailable stock back into available stock.', 'Confirm repaired quantity')


@staff_only
def detail(request, pk):
    component = get_object_or_404(scoped_components(request.user), pk=pk)
    return render(request, 'inventory/quantity_detail.html', {'component': component, 'borrowings': component.borrowings.select_related('issued_by', 'closed_by'), 'events': component.event_set.select_related('staff', 'component__item_type', 'recipient', 'borrowing')[:100]})


@staff_only
def history(request):
    q = request.GET.get('q', '').strip()
    events = events_for(request.user).select_related('component__item_type', 'component__department', 'staff', 'recipient', 'borrowing')
    if q:
        query = Q(student_roll__icontains=q) | Q(borrowing__student_roll__icontains=q) | Q(component__name__icontains=q) | Q(recipient__full_name__icontains=q)
        if q.upper().startswith('TYP-') and q[4:].isdigit():
            query |= Q(component__item_type_id=int(q[4:]))
        events = events.filter(query)
    return render(request, 'inventory/history.html', {'q': q, 'page': Paginator(events, 50).get_page(request.GET.get('page'))})


@staff_only
def labels(request):
    ids = request.GET.get('ids', '').split(',')
    if len(ids) > 1000 or not all(value.isdigit() for value in ids):
        return HttpResponse('Supply stock IDs to print.', status=400)
    stocks = scoped_components(request.user).filter(pk__in=ids)
    seen, items = set(), []
    for component in stocks:
        if component.item_type_id not in seen:
            items.append(component)
            seen.add(component.item_type_id)
    return render(request, 'inventory/quantity_labels.html', {'items': items})


@staff_only
def barcode(request, pk):
    component = get_object_or_404(scoped_components(request.user), pk=pk)
    return HttpResponse(barcode_svg(component.barcode), content_type='image/svg+xml')
