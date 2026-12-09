from functools import wraps
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.paginator import Paginator
from django.db import IntegrityError, OperationalError
from django.db.models import Q
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from . import forms, services
from .models import Category, Component, Department, Recipient
from .permissions import components_for, departments_for, scope_department_field, staff_department_id


def staff_only(view):
    @login_required
    @wraps(view)
    def wrapped(request, *args, **kwargs):
        staff_department_id(request.user)
        return view(request, *args, **kwargs)
    return wrapped


def apply_action(request, form, callback):
    if request.method == 'POST' and form.is_valid():
        try:
            return callback(form.cleaned_data)
        except ValidationError as error:
            form.add_error(None, error)
        except IntegrityError:
            form.add_error(None, 'This submission was already processed, or a unique identifier is already registered. Refresh and check existing records before trying again.')
        except OperationalError:
            form.add_error(None, 'Stock is busy. Please retry this same submission in a moment.')


def form_screen(request, form, title, description, button, scanner=False):
    return render(request, 'inventory/form.html', {
        'form': form, 'title': title, 'description': description, 'button': button, 'scanner': scanner,
    })


@staff_only
def catalog(request):
    q = request.GET.get('q', '').strip()
    recipients = Recipient.objects.select_related('department')
    if q:
        recipients = recipients.filter(Q(identifier__icontains=q) | Q(full_name__icontains=q) | Q(email__icontains=q))
    return render(request, 'inventory/catalog.html', {
        'departments': departments_for(request.user), 'categories': Category.objects.all(),
        'recipients': Paginator(recipients, 30).get_page(request.GET.get('page')),
        'summary': services.inventory_summary(request.user), 'q': q,
    })


@staff_only
def catalog_edit(request, kind, pk=None):
    config = {
        'department': (Department, forms.DepartmentForm, 'department'),
        'category': (Category, forms.CategoryForm, 'category'),
        'recipient': (Recipient, forms.RecipientForm, 'recipient'),
        'component': (Component, forms.ComponentForm, 'component'),
    }
    if kind not in config:
        raise Http404
    if kind == 'department' and not request.user.is_superuser:
        raise PermissionDenied('Only a superadmin can create or edit departments.')
    model, form_class, label = config[kind]
    queryset = components_for(request.user) if model is Component else model.objects.all()
    instance = get_object_or_404(queryset, pk=pk) if pk else None
    form = form_class(request.POST if request.method == 'POST' else None, instance=instance)
    if model is Component:
        scope_department_field(form, request.user)

    def save(data):
        services.save_catalog(request.user, data['token'], form.save(commit=False))
        messages.success(request, f'{label.capitalize()} saved.')
        return redirect('catalog')

    return apply_action(request, form, save) or form_screen(
        request, form, f'{"Edit" if pk else "Add"} {label}',
        'Catalog records organize stock and link recipients to their loans. Stock type and name stay fixed once a component is created.', 'Save record',
    )

