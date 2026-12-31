from uuid import uuid4
from django import forms
from django.contrib.auth import get_user_model, login, logout
from django.core.exceptions import PermissionDenied, ValidationError as DjangoValidationError
from django.core.paginator import Paginator
from django.db import IntegrityError, OperationalError, transaction
from django.db.models import Exists, F, OuterRef, Prefetch, Q, Sum
from django.forms.models import model_to_dict
from django.http import HttpResponse
from django.middleware.csrf import get_token
from django.shortcuts import get_object_or_404
from django.utils.decorators import method_decorator
from django.views.decorators.csrf import csrf_protect
from rest_framework.exceptions import ValidationError, NotAuthenticated, NotFound
from rest_framework.parsers import FormParser, JSONParser, MultiPartParser
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView
from accounts import forms as af, services as account
from accounts.models import StaffProfile, RequesterProfile, AcademicBranch, Course, Specialization, UserSession
from inventory import forms as cf, quantity_forms as qf, quantity as stock
from inventory.models import AuditLog, Component, Department, Category, SubCategory, Recipient, Borrowing, Operation, ItemType, ItemTypeImage
from inventory.permissions import components_for, departments_for, events_for, scope_department_field, scoped, staff_department_id
from inventory.services import inventory_summary, restore_catalog, save_catalog, soft_delete_catalog
from inventory.services.common import extract_client_ip, record_audit, reset_audit_ip, set_audit_ip
from inventory.services.images import active_images_for, replace_item_image, save_uploaded_image, serialize_item_image, soft_delete_item_image
from requisitions import forms as rf, services as requests, cart as carts
from requisitions.models import Cart, StockRequest
import secrets
from datetime import timedelta
from django.utils import timezone
from generate_barcode import barcode_svg
from generate_qr import qr_svg
from scanner.models import WebScanEvent, WebScanSession
from .serializers import FormSerializer, RequestSerializer, CheckoutSerializer


def user_data(user, session=None):
    if not user.is_authenticated:
        return None
    profile = getattr(user, 'staff_profile', None)
    if profile is not None and (profile.is_deleted or profile.status != 'approved'):
        profile = None
    requester = getattr(user, 'requester_profile', None)
    if requester is not None and requester.is_deleted:
        requester = None
    roles = account.available_roles(user)
    active_role = account.effective_role(user, session)
    return {'id': user.pk, 'name': user.get_full_name() or user.username, 'email': user.email,
            'role': active_role,
            'available_roles': roles,
            'dual_role': len(roles) > 1,
            'has_staff': any(r in ('staff', 'dept_admin', 'superadmin') for r in roles),
            'has_requester': 'requester' in roles,
            'is_dept_admin': account.is_department_admin(user),
            'department': profile.department_id if profile else None,
            'username': user.username, 'department_code': profile.department.code if profile else '',
            'designation': profile.designation if profile else '', 'roll': requester.roll_number if requester else '',
            'can_reports': account.can_view_reports(user),
            'must_change_password': account.must_change_password(user)}


def component_data(c):
    return {'id': c.pk, 'name': c.name, 'barcode': c.barcode, 'department': c.department_id,
            'department_name': str(c.department) if c.department_id else 'Unassigned',
            'department_code': c.department.code if c.department_id else 'Unassigned',
            'department_title': c.department.name if c.department_id else 'Unassigned',
            'stock_type_display': c.get_stock_type_display(), 'category': str(c.category) if c.category_id else '',
            'sub_category': c.sub_category.name if c.sub_category_id else '', 'sub_category_id': c.sub_category_id,
            'available': c.available, 'blocked': c.blocked, 'unit': c.unit, 'location': c.location,
            'stock_type': c.stock_type, 'minimum_stock_level': c.minimum_stock_level, 'description': c.description,
            'stock_label': 'In stock' if c.available >= 10 else 'Few stocks' if c.available else 'Out of stock',
            'item_type_id': c.item_type_id,
            'primary_image': (active_images_for(c.item_type)[0].image.url if (c.item_type_id and active_images_for(c.item_type)) else ''),
            'image_count': len(active_images_for(c.item_type)) if c.item_type_id else 0}


def borrowing_data(b):
    return {'id': b.pk, 'component': b.component_id, 'item': b.component.name, 'barcode': b.component.barcode,
            'department': str(b.component.department) if b.component.department_id else 'Unassigned',
            'department_code': b.component.department.code if b.component.department_id else '', 'unit': b.component.unit,
            'roll': b.student_roll, 'quantity': b.quantity, 'returned': b.returned, 'damaged': b.damaged,
            'missing': b.missing, 'outstanding': b.outstanding, 'issued_at': b.issued_at, 'closed_at': b.closed_at,
            'due_date': b.due_date, 'remarks': b.remarks, 'staff': b.issued_by.username}


def event_data(e):
    return {'id': e.pk, 'date': e.created_at, 'staff': e.staff.username, 'action': e.get_action_display(),
            'component': e.component_id, 'item': e.component.name, 'barcode': e.component.barcode,
            'roll': e.borrower, 'recipient_name': e.recipient.full_name if e.recipient_id else '', 'quantity': e.quantity, 'missing': e.missing, 'details': e.details}


def request_data(r):
    return {'id': r.pk, 'reference': r.reference, 'department': r.department_label, 'status': r.status, 'status_display': r.get_status_display(), 'cancelled_at':r.cancelled_at,
            'created_at': r.created_at, 'notes': r.notes, 'expected_return_date': r.expected_return_date.isoformat() if r.expected_return_date else None,
            'has_returnable': any(l.component.stock_type == 'reusable' for l in r.lines.all() if l.remaining_quantity > 0),
            'staff_notes': r.staff_notes, 'handled_at': r.handled_at,
            'handled_by': (r.handled_by.get_full_name() or r.handled_by.username) if r.handled_by_id else '',
            'requester': {'name': r.requester.full_name, 'roll': r.requester.roll_number, 'email': r.requester.email,
                          'contact_number': r.requester.contact_number,
                          'course': r.requester.course, 'branch': r.requester.branch,
                          'specialization': str(r.requester.specialization) if r.requester.specialization_id else ''},
            'lines': [{'id': l.pk, 'component': l.component_id, 'item': l.component.name, 'barcode': l.component.barcode,
                       'department': str(l.component.department) if l.component.department_id else 'Unassigned', 'department_code': l.component.department.code if l.component.department_id else '',
                       'quantity': l.quantity, 'cancelled': l.cancelled_quantity, 'remaining': l.remaining_quantity,
                       'stock_type': l.component.stock_type,
                       'available': l.component.available, 'unit': l.unit} for l in r.lines.all()],
            'cancellations': [{'id': c.pk, 'date': c.created_at, 'user': c.user.get_full_name() or c.user.username,
                              'lines': [{'item': x.line.component.name, 'quantity': x.quantity, 'unit': x.line.unit} for x in c.lines.all()]} for c in r.cancellations.all()]}


def request_query(qs):
    return qs.select_related('requester__specialization', 'department', 'handled_by').prefetch_related('lines__component__item_type', 'lines__component__department', 'cancellations__user', 'cancellations__lines__line__component')


ALLOWED_PAGE_SIZES = (10, 20, 50, 100)


def resolve_page_size(request, default=10):
    raw = str(request.query_params.get('page_size', '')).strip()
    if raw.isdigit():
        val = int(raw)
        if val in ALLOWED_PAGE_SIZES:
            return val
    return default


def apply_sort(request, qs, allowed, default_key, default_order='asc', tiebreak='pk'):
    key = (request.query_params.get('sort') or default_key).strip()
    if key not in allowed:
        key = default_key
    order = (request.query_params.get('order') or default_order).strip().lower()
    if order not in ('asc', 'desc'):
        order = default_order
    field = allowed[key]
    prefix = '-' if order == 'desc' else ''
    return qs.order_by(f'{prefix}{field}', f'{prefix}{tiebreak}')


def page(request, qs, encode, size=10):
    actual_size = resolve_page_size(request, default=size)
    p = Paginator(qs, actual_size).get_page(request.query_params.get('page'))
    return {'results': [encode(x) for x in p], 'count': p.paginator.count, 'pages': p.paginator.num_pages, 'page': p.number, 'page_size': actual_size}


def validate(factory, data):
    s = FormSerializer(data=data, context={'factory': factory})
    s.is_valid(raise_exception=True)
    return s.validated_data


CATALOG = {'component': (Component, cf.ComponentForm), 'department': (Department, cf.DepartmentForm),
           'category': (Category, cf.CategoryForm), 'sub-category': (SubCategory, cf.SubCategoryForm), 'recipient': (Recipient, cf.RecipientForm),
           'item-type': (ItemType, cf.ItemTypeForm), 'course': (Course, af.CourseForm), 'branch': (AcademicBranch, af.AcademicBranchForm),
           'specialization': (Specialization, af.SpecializationForm)}
ACADEMIC = {'course', 'branch', 'specialization'}


def catalog_form(kind, user, data=None, pk=None):
    if kind not in CATALOG:
        raise ValidationError('Unknown catalog resource.')
    admin_dept = None
    if kind == 'department':
        account.require_superadmin(user)
    elif kind in ACADEMIC:
        admin_dept = account.require_admin_or_dept_admin(user)
    else:
        staff_department_id(user)
        admin_dept = account.dept_admin_department_id(user)
    model, cls = CATALOG[kind]
    if kind == 'component':
        qs = components_for(user)
    elif kind in ('department', 'item-type', 'category', 'sub-category', 'recipient', 'course', 'branch', 'specialization'):
        qs = model.objects.filter(is_deleted=False)
        if admin_dept is not None:
            if kind == 'category':
                qs = qs.filter(department_id=admin_dept)
            elif kind == 'sub-category':
                qs = qs.filter(category__department_id=admin_dept)
            elif kind == 'branch':
                qs = qs.filter(department_id=admin_dept)
            elif kind == 'specialization':
                qs = qs.filter(academic_branch__department_id=admin_dept)
            elif kind == 'course':
                qs = qs.filter(branches__department_id=admin_dept).distinct()
    else:
        qs = model.objects.all()
    instance = get_object_or_404(qs, pk=pk) if pk else None
    if kind == 'department':
        form = cls(data, instance=instance, is_create=(pk is None))
    else:
        form = cls(data, instance=instance)
    if kind == 'component':
        return scope_department_field(form, user)
    if admin_dept is not None:
        if kind in ('category', 'branch') and 'department' in form.fields:
            form.fields['department'].queryset = Department.objects.filter(pk=admin_dept)
            form.fields['department'].initial = admin_dept
            form.fields['department'].disabled = True
            form.fields['department'].required = False
        elif kind == 'sub-category' and 'category' in form.fields:
            form.fields['category'].queryset = Category.objects.filter(is_deleted=False, department_id=admin_dept)
        elif kind == 'specialization' and 'academic_branch' in form.fields:
            form.fields['academic_branch'].queryset = AcademicBranch.objects.filter(active=True, is_deleted=False, department_id=admin_dept)
        elif kind == 'course' and 'branches' in form.fields:
            form.fields['branches'].queryset = AcademicBranch.objects.filter(active=True, is_deleted=False, department_id=admin_dept)
    return form


def form_for(kind, user, data=None, pk=None):
    if kind == 'staff-signup':
        return af.StaffSignupForm(data)
    if kind == 'requester-signup':
        return af.RequesterSignupForm(data)
    if kind == 'requester-create':
        admin_dept = account.require_admin_or_dept_admin(user)
        form = af.RequesterAdminCreateForm(data)
        if admin_dept is not None and 'branch' in form.fields:
            form.fields['branch'].queryset = AcademicBranch.objects.filter(active=True, is_deleted=False, department_id=admin_dept)
        return form
    if kind == 'requester-edit':
        admin_dept = account.require_admin_or_dept_admin(user)
        rqs = RequesterProfile.objects.filter(is_deleted=False)
        if admin_dept is not None:
            rqs = rqs.filter(branch_option__department_id=admin_dept)
        profile = get_object_or_404(rqs, pk=pk)
        form = af.RequesterAdminEditForm(data, profile=profile)
        if admin_dept is not None and 'branch' in form.fields:
            form.fields['branch'].queryset = AcademicBranch.objects.filter(Q(active=True, is_deleted=False, department_id=admin_dept) | Q(pk=profile.branch_option_id))
        return form
    if kind == 'login':
        return af.StaffAuthenticationForm(data=data)
    if kind == 'request-line':
        requests.requester_profile(user)
        return rf.RequestLineForm(data)
    if kind == 'assignment':
        account.require_superadmin(user)
        u = get_object_or_404(get_user_model(), pk=pk, is_staff=True, is_active=True, is_superuser=False)
        p = getattr(u, 'staff_profile', None)
        return af.StaffAssignmentForm(data, target_user=u, initial={'full_name': p.full_name if p else u.get_full_name(), 'email': u.email, 'department': p.department_id if p else None, 'designation': p.designation if p else ''})
    if kind in ('receive', 'issue', 'repair', 'return'):
        staff_department_id(user)
        if kind in ('issue', 'return') and account.is_department_admin(user):
            raise PermissionDenied('Department Admin accounts cannot issue or return items.')
        cls = {'receive': qf.ReceiptForm, 'issue': qf.IssueForm, 'repair': qf.RepairForm, 'return': qf.ReturnForm}[kind]
        form = cls(data)
        return scope_department_field(form, user) if kind != 'return' else form
    return catalog_form(kind, user, data, pk)


def schema(form):
    result = []
    for name, field in form.fields.items():
        if name == 'token':
            continue
        value = form[name].value()
        if isinstance(value, (tuple, list)):
            value = [str(x) for x in value]
        elif value is not None and not isinstance(value, (str, int, float, bool)):
            value = str(value)
        kind = 'text'
        if isinstance(field.widget, forms.HiddenInput): kind = 'hidden'
        elif isinstance(field, forms.BooleanField): kind = 'checkbox'
        elif isinstance(field, forms.ModelMultipleChoiceField): kind = 'multiselect'
        elif isinstance(field, (forms.ChoiceField, forms.ModelChoiceField)): kind = 'select'
        elif isinstance(field, forms.IntegerField): kind = 'number'
        elif isinstance(field, forms.EmailField): kind = 'email'
        elif field.widget.attrs.get('type') == 'tel': kind = 'tel'
        elif isinstance(field.widget, forms.PasswordInput): kind = 'password'
        elif isinstance(field.widget, forms.Textarea): kind = 'textarea'
        elif isinstance(field, forms.DateField): kind = 'date'
        result.append({'name': name, 'label': field.label or name.replace('_', ' ').capitalize(), 'type': kind,
                       'required': field.required, 'disabled': field.disabled, 'initial': value,
                       'help': str(field.help_text), 'min': getattr(field, 'min_value', None),
                       'max': getattr(field, 'max_value', None), 'rows': field.widget.attrs.get('rows'), 'autocomplete': field.widget.attrs.get('autocomplete'), 'autofocus': bool(field.widget.attrs.get('autofocus')), 'maxLength': getattr(field, 'max_length', None),
                       'choices': [[str(k), str(v)] for k,v in field.choices] if hasattr(field, 'choices') else []})
    return result


class PortalView(APIView):
    permission_classes = [IsAuthenticated]

    def dispatch(self, request, *args, **kwargs):
        ip_token = set_audit_ip(extract_client_ip(request))
        try:
            return super().dispatch(request, *args, **kwargs)
        finally:
            reset_audit_ip(ip_token)

    def initial(self, request, *args, **kwargs):
        super().initial(request, *args, **kwargs)
        if request.user.is_authenticated:
            account.touch_active_session(request._request)
            allowed_pw_views = ('SessionView', 'LogoutView', 'ChangePasswordView', 'SelectRoleView', 'SwitchRoleView')
            if self.__class__.__name__ not in allowed_pw_views and account.must_change_password(request.user):
                raise PermissionDenied({'detail': 'You must change your temporary password before continuing.', 'code': 'password_change_required'})
        if request.method in ('POST','PATCH','PUT','DELETE') and not isinstance(request.data, dict):
            raise ValidationError('Submit a JSON object.')

    def handle_exception(self, exc):
        if isinstance(exc, NotAuthenticated):
            return Response({'detail': 'Sign in to continue.', 'code': 'not_authenticated'}, status=403)
        if isinstance(exc, DjangoValidationError):
            return Response({'errors': exc.message_dict if hasattr(exc, 'message_dict') else {'__all__': exc.messages}}, status=400)
        if isinstance(exc, IntegrityError):
            return Response({'detail': 'This action was already submitted or conflicts with an existing record. Refresh before retrying.'}, status=409)
        if isinstance(exc, OperationalError):
            return Response({'detail': 'The system is busy. Retry the same action token after checking its outcome.'}, status=503)
        return super().handle_exception(exc)


class SessionView(PortalView):
    permission_classes = [AllowAny]
    def get(self, request):
        return Response({'user': user_data(request.user, request.session), 'csrf': get_token(request)})


@method_decorator(csrf_protect, name='dispatch')
class LoginView(PortalView):
    permission_classes = [AllowAny]
    def post(self, request):
        form = af.StaffAuthenticationForm(request=request._request, data=request.data)
        if not form.is_valid():
            return Response({'errors': form.errors.get_json_data()}, status=400)
        user = form.get_user()
        roles = account.available_roles(user)
        if not roles:
            return Response({'detail': 'No active workspace role is assigned to this account.'}, status=403)
        chosen = (request.data.get('role') or '').strip().lower()
        if len(roles) > 1 and not chosen:
            request.session['pending_role_user_id'] = user.pk
            request.session['pending_role_at'] = timezone.now().isoformat()
            return Response({
                'requires_role_selection': True,
                'available_roles': roles,
                'user_name': user.get_full_name() or user.username,
                'csrf': get_token(request),
            })
        if chosen == 'staff' and 'superadmin' in roles:
            active_role = 'superadmin'
        elif chosen == 'staff' and 'dept_admin' in roles:
            active_role = 'dept_admin'
        elif chosen in roles:
            active_role = chosen
        elif chosen:
            return Response({'detail': 'You do not have access to the selected role.'}, status=403)
        else:
            active_role = roles[0]
        login(request._request, user, backend='accounts.backends.EmailOrUsernameBackend')
        request.session['active_role'] = active_role
        request.session.pop('pending_role_user_id', None)
        request.session.pop('pending_role_at', None)
        account.register_single_session(user, request._request, active_role)
        record_audit(user, 'auth', 'login', target_type='user', target_id=user.pk, target_label=user.username, details=f'Portal sign-in as {active_role}')
        return Response({'user': user_data(user, request.session), 'csrf': get_token(request)})


class LogoutView(PortalView):
    def post(self, request):
        account.end_current_session(request._request, reason='logout')
        record_audit(request.user, 'auth', 'logout', target_type='user', target_id=request.user.pk, target_label=request.user.username, details='Portal sign-out')
        logout(request._request)
        return Response({'detail': 'Signed out.'})


@method_decorator(csrf_protect, name='dispatch')
class SignupView(PortalView):
    permission_classes = [AllowAny]
    def post(self, request, role):
        if request.user.is_authenticated:
            raise ValidationError('Sign out before creating another account.')
        if role not in ('staff', 'requester'):
            raise ValidationError('Choose staff or requester.')
        data = validate(lambda d: form_for(role+'-signup', request.user, d), request.data)
        if role == 'staff':
            account.submit_signup(data['full_name'], data['email'], data['department'], data['designation'], data['password1'])
            return Response({'detail': 'Staff application submitted. Your account must be approved by the superadmin.'}, status=201)
        profile = account.submit_requester_signup(data['full_name'], data['roll_number'], data['branch'], data['email'], data['course'], data['password1'], data['specialization'], contact_number=data['contact_number'])
        login(request._request, profile.user, backend='accounts.backends.EmailOrUsernameBackend')
        request.session['active_role'] = 'requester'
        account.register_single_session(profile.user, request._request, 'requester')
        return Response({'user': user_data(profile.user, request.session), 'csrf': get_token(request)}, status=201)


class OptionsView(PortalView):
    permission_classes = [AllowAny]
    def get(self, request):
        departments = Department.objects.filter(is_active=True, is_deleted=False)
        if request.user.is_authenticated and request.user.is_staff:
            departments = departments_for(request.user)
        cat_qs = Category.objects.filter(is_deleted=False)
        sub_qs = SubCategory.objects.filter(is_deleted=False, category__is_deleted=False)
        if request.user.is_authenticated:
            da_dept = account.dept_admin_department_id(request.user)
            if da_dept is not None:
                cat_qs = cat_qs.filter(Q(department__isnull=True) | Q(department_id=da_dept))
                sub_qs = sub_qs.filter(Q(category__department__isnull=True) | Q(category__department_id=da_dept))
        return Response({'departments': list(departments.values('id','name','code')),
                         'categories': list(cat_qs.order_by('name').values('id','name','code')),
                         'courses': [{'id': c.pk, 'name': c.name, 'branches': list(c.branches.filter(active=True, is_deleted=False).values_list('pk',flat=True))} for c in Course.objects.filter(active=True, is_deleted=False)],
                         'branches': list(AcademicBranch.objects.filter(active=True, is_deleted=False).values('id','name','department_id')),
                         'specializations': list(Specialization.objects.filter(active=True, is_deleted=False, course__active=True, course__is_deleted=False, academic_branch__active=True, academic_branch__is_deleted=False).values('id','name','course_id','academic_branch_id')),
                         'sub_categories': list(sub_qs.order_by('name').values('id','category_id','name','code'))})


class SchemaView(PortalView):
    permission_classes = [AllowAny]
    def get(self, request, kind, pk=None):
        result={'fields': schema(form_for(kind, request.user, pk=pk))}
        if kind == 'assignment':
            result['subject']=get_object_or_404(get_user_model(),pk=pk).username
        elif kind == 'request-line':
            result['items'] = [
                {
                    'id': c.pk,
                    'name': c.name,
                    'barcode': c.barcode,
                    'stock_type': c.stock_type,
                    'stock_type_display': c.get_stock_type_display(),
                    'department_code': c.department.code if c.department_id else 'Lab store',
                }
                for c in Component.objects.filter(available__gt=0, is_deleted=False).select_related('department', 'item_type').order_by('name', 'pk')
            ]
        elif kind == 'receive':
            result['item_types'] = [
                {'id': item_type.pk, 'name': item_type.name, 'barcode': item_type.barcode, 'stock_type': item_type.stock_type}
                for item_type in ItemType.objects.filter(is_active=True, is_deleted=False).order_by('name', 'pk')
            ]
            result['existing_components'] = [
                {
                    'item_type_id': component.item_type_id,
                    'name': component.name,
                    'department': '' if component.department_id is None else str(component.department_id),
                    'category': '' if component.category_id is None else str(component.category_id),
                    'sub_category': '' if component.sub_category_id is None else str(component.sub_category_id),
                    'stock_type': component.stock_type,
                    'unit': component.unit,
                    'location': component.location,
                }
                for component in components_for(request.user).order_by('pk')
            ]
        elif kind == 'issue':
            result['requesters'] = [
                {
                    'id': p.pk,
                    'roll_number': p.roll_number,
                    'name': p.full_name,
                    'course': p.course,
                    'branch': p.branch,
                    'specialization': p.specialization.name if p.specialization_id else '',
                    'email': p.email,
                    'contact_number': p.contact_number,
                    'active': p.user.is_active,
                    'label': f'{p.roll_number}-{p.full_name}-{p.course}',
                }
                for p in RequesterProfile.objects.filter(is_deleted=False, user__is_active=True)
                .select_related('user', 'specialization')
                .order_by('roll_number', 'full_name')
            ]
            result['items'] = [
                {
                    'id': c.pk,
                    'name': c.name,
                    'barcode': c.barcode,
                    'department': c.department_id,
                    'department_code': c.department.code if c.department_id else 'Unassigned',
                    'available': c.available,
                    'unit': c.unit,
                    'stock_type': c.stock_type,
                    'stock_type_display': c.item_type.get_stock_type_display() if c.item_type_id else c.get_stock_type_display(),
                }
                for c in components_for(request.user).select_related('department', 'item_type').order_by('name', 'pk')
            ]
        return Response(result)


class InventoryView(PortalView):
    def get(self, request, pk=None):
        requester = account.effective_role(request.user, request.session) == 'requester'
        if requester:
            requests.requester_profile(request.user)
        qs = (Component.objects.filter(Q(department__isnull=True) | Q(department__is_active=True, department__is_deleted=False), Q(item_type__isnull=True) | Q(item_type__is_active=True, item_type__is_deleted=False)) if requester else components_for(request.user)).select_related('department','category','sub_category','item_type').prefetch_related(Prefetch('item_type__images', queryset=ItemTypeImage.objects.filter(is_deleted=False).select_related('uploaded_by').order_by('sort_order','pk'), to_attr='active_images')).order_by('name','pk')
        if pk:
            if requester: raise PermissionDenied('Item details are available to staff.')
            c = get_object_or_404(qs, pk=pk)
            return Response({**component_data(c),
                             'images': [serialize_item_image(img) for img in active_images_for(c.item_type)] if c.item_type_id else [],
                             'borrowings': [borrowing_data(x) for x in c.borrowings.select_related('component__item_type','component__department','issued_by').all()] if not requester else [],
                             'events': [event_data(x) for x in c.event_set.select_related('staff','component__item_type','borrowing')[:100]] if not requester else []})
        totals = qs.aggregate(available=Sum('available'), blocked=Sum('blocked'))
        loans = Borrowing.objects.filter(component__in=qs)
        totals['issued'] = loans.filter(closed_at__isnull=True).aggregate(n=Sum(F('quantity')-F('returned')-F('damaged')-F('missing')))['n'] or 0
        totals['missing'] = loans.aggregate(n=Sum('missing'))['n'] or 0
        q = request.query_params.get('q','').strip()
        if q:
            cond = Q(name__icontains=q)|Q(category__name__icontains=q)|Q(sub_category__name__icontains=q)|Q(department__name__icontains=q)|Q(department__code__icontains=q)
            if q.upper().startswith('TYP-') and q[4:].isdigit(): cond |= Q(item_type_id=int(q[4:]))
            qs = qs.filter(cond)
        if request.query_params.get('department','').isdigit(): qs = qs.filter(department_id=int(request.query_params['department']))
        if request.query_params.get('category','').isdigit(): qs = qs.filter(category_id=int(request.query_params['category']))
        if request.query_params.get('sub_category','').isdigit(): qs = qs.filter(sub_category_id=int(request.query_params['sub_category']))
        has_image = request.query_params.get('has_image', '').strip().lower()
        if has_image in ('0', 'false', 'without', 'no', '1', 'true', 'with', 'yes'):
            img_exists = ItemTypeImage.objects.filter(item_type_id=OuterRef('item_type_id'), is_deleted=False)
            if has_image in ('0', 'false', 'without', 'no'):
                qs = qs.filter(Q(item_type__isnull=True) | ~Exists(img_exists))
            else:
                qs = qs.filter(item_type__isnull=False).filter(Exists(img_exists))
        qs = apply_sort(request, qs, {
            'name': 'name', 'barcode': 'item_type_id', 'department': 'department__code',
            'category': 'category__name', 'sub_category': 'sub_category__name',
            'available': 'available', 'location': 'location', 'stock_type': 'stock_type',
        }, 'name', 'asc')
        return Response({**page(request,qs,component_data,10), 'totals': totals})


class StockActionView(PortalView):
    def post(self, request, action):
        if action not in ('receive','issue','repair','return'): raise ValidationError('Unknown stock action.')
        if action in ('issue', 'return') and account.is_department_admin(request.user):
            raise PermissionDenied('Department Admin accounts cannot issue or return items.')
        d = validate(lambda v: form_for(action,request.user,v),request.data)
        if action == 'receive':
            c = stock.receive(request.user, **d)
            return Response(component_data(c), status=201)
        if action == 'issue':
            selections = {}
            for code, amount in stock.scanned_quantities(d['codes']).items():
                c = stock.lookup(code, request.user, d['department'])
                selections[c.pk] = selections.get(c.pk,0) + amount
            stock.issue(request.user,d['token'],selections,d['roll'],d['expected_return_date'],d['remarks'])
        elif action == 'repair':
            c = stock.lookup(d['code'],request.user,d['department'])
            stock.release_blocked(request.user,d['token'],c,d['quantity'],d['remarks'])
        else:
            b = stock.accept_return(request.user,d['token'],d['borrowing_id'],d['received'],d['damaged'],d['close_issue'],d['remarks'])
            return Response(borrowing_data(b))
        return Response({'detail': 'Stock transaction recorded.'})


class BorrowingsView(PortalView):
    def get(self, request, pk=None):
        qs = scoped(request.user, Borrowing.objects.all(), 'component__department_id').select_related('component__item_type','component__department','issued_by').order_by('-issued_at','-pk')
        if pk: return Response(borrowing_data(get_object_or_404(qs,pk=pk)))
        if request.query_params.get('all') != '1': qs = qs.filter(closed_at__isnull=True)
        if request.query_params.get('roll'): qs = qs.filter(student_roll__iexact=request.query_params['roll'])
        code = request.query_params.get('code','').strip().upper()
        if code:
            if not code.startswith('TYP-') or not code[4:].isdigit(): raise ValidationError('Scan a shared TYP barcode.')
            qs = qs.filter(component__item_type_id=int(code[4:]))
        qs = apply_sort(request, qs, {
            'issued_at': 'issued_at', 'due_date': 'due_date',
            'component': 'component__name', 'roll': 'student_roll',
            'quantity': 'quantity', 'department': 'component__department__code',
        }, 'issued_at', 'desc')
        return Response(page(request,qs,borrowing_data,10))


class HistoryView(PortalView):
    def get(self, request):
        qs = events_for(request.user).select_related('staff','component__item_type','borrowing','recipient')
        q = request.query_params.get('q','').strip()
        if q:
            cond=Q(student_roll__icontains=q)|Q(borrowing__student_roll__icontains=q)|Q(component__name__icontains=q)|Q(recipient__full_name__icontains=q)
            if q.upper().startswith('TYP-') and q[4:].isdigit(): cond |= Q(component__item_type_id=int(q[4:]))
            qs=qs.filter(cond)
        qs = apply_sort(request, qs, {
            'date': 'created_at', 'component': 'component__name',
            'action': 'action', 'roll': 'student_roll',
            'quantity': 'quantity', 'staff': 'staff__username',
        }, 'date', 'desc')
        return Response(page(request,qs,event_data,10))


class LabelsView(PortalView):
    def get(self, request):
        ids=request.query_params.get('ids','').split(',')
        if len(ids)>1000 or not all(x.isdigit() for x in ids): raise ValidationError('Supply stock IDs to print.')
        rows=components_for(request.user).select_related('item_type','department','category').filter(pk__in=ids).order_by('pk')
        seen=set(); result=[]
        for c in rows:
            if c.item_type_id not in seen: result.append(component_data(c)); seen.add(c.item_type_id)
        return Response(result)


class BarcodeView(PortalView):
    def get(self, request, pk):
        c=get_object_or_404(components_for(request.user).select_related('item_type'),pk=pk)
        return HttpResponse(barcode_svg(c.barcode),content_type='image/svg+xml')


class CatalogView(PortalView):
    def get(self, request, kind, pk=None):
        form=catalog_form(kind,request.user,pk=pk)
        qs=components_for(request.user) if kind=='component' else form._meta.model.objects.filter(is_deleted=False)
        admin_dept = account.dept_admin_department_id(request.user)
        if admin_dept is not None:
            if kind == 'category': qs = qs.filter(department_id=admin_dept)
            elif kind == 'sub-category': qs = qs.filter(category__department_id=admin_dept)
            elif kind == 'branch': qs = qs.filter(department_id=admin_dept)
            elif kind == 'specialization': qs = qs.filter(academic_branch__department_id=admin_dept)
            elif kind == 'course': qs = qs.filter(branches__department_id=admin_dept).distinct()
        def encode(x):
            data=model_to_dict(x)
            return {'id': x.pk, 'label': str(x), 'fields': {k: [v.pk for v in value] if isinstance(value,list) and value and hasattr(value[0],'pk') else value for k,value in data.items()}}
        if pk: return Response(encode(form.instance))
        field_names = {f.name for f in qs.model._meta.fields}
        sort_map = {k: k for k in ('name', 'code', 'barcode', 'identifier', 'full_name', 'email', 'created_at', 'pk') if k in field_names}
        sort_map.setdefault('id', 'pk')
        default_k = 'name' if 'name' in sort_map else ('full_name' if 'full_name' in sort_map else 'id')
        qs = apply_sort(request, qs, sort_map, default_k, 'asc')
        return Response(page(request,qs,encode,10))
    def post(self, request, kind, pk=None, payload=None):
        factory=lambda v: catalog_form(kind,request.user,v,pk)
        s=FormSerializer(data=request.data if payload is None else payload,context={'factory':factory}); s.is_valid(raise_exception=True)
        d=s.validated_data; obj=s.form.save(commit=False)
        if kind in ACADEMIC: account.save_education_option(request.user,d['token'],obj,branches=d.get('branches'))
        else: save_catalog(request.user,d['token'],obj)
        resp = {'id': obj.pk, 'label': str(obj)}
        if kind == 'department' and pk is None and d.get('create_dept_admin', True):
            creds = account.create_department_admin_account(
                request.user, obj,
                admin_email=d.get('admin_email', ''),
                admin_password=d.get('admin_password', ''),
            )
            resp['dept_admin'] = creds
        return Response(resp, status=200 if pk else 201)
    def put(self, request, kind, pk):
        return self.post(request,kind,pk)
    def patch(self, request, kind, pk):
        form=catalog_form(kind,request.user,pk=pk)
        initial={name:form[name].value() for name in form.fields if name!='token'}
        return self.post(request,kind,pk,payload={**initial,**request.data})
    def delete(self, request, kind, pk):
        d=validate(cf.ActionForm,request.data)
        obj=soft_delete_catalog(request.user,d['token'],kind,pk)
        return Response({'id':obj.pk,'label':str(obj),'is_deleted':obj.is_deleted})


class CatalogRestoreView(PortalView):
    def post(self, request, kind, pk):
        d=validate(cf.ActionForm,request.data)
        obj=restore_catalog(request.user,d['token'],kind,pk)
        return Response({'id':obj.pk,'label':str(obj),'is_deleted':obj.is_deleted})


class CartView(PortalView):
    def get(self, request):
        profile=requests.requester_profile(request.user)
        cart=Cart.objects.filter(requester=profile).first()
        lines=[] if cart is None else [{'id':l.pk,'quantity':l.quantity,'item':component_data(l.component)} for l in cart.lines.select_related('component__department','component__category','component__item_type')]
        return Response({'revision':str(cart.revision) if cart else None,'lines':lines,'total':sum(l['quantity'] for l in lines)})
    def post(self, request):
        d=validate(rf.ItemQuantityForm,request.data)
        component=validate(ComponentInput,request.data)['component']
        line=carts.add_item(request.user,d['token'],component,d['quantity'])
        return Response({'id':line.pk},status=201)
    def patch(self, request, pk):
        d=validate(rf.ItemQuantityForm,request.data)
        line=carts.update_item(request.user,d['token'],pk,d['quantity'])
        return Response({'detail':'Quantity saved.','revision':str(line.cart.revision)})
    def delete(self, request, pk):
        d=validate(cf.ActionForm,request.data)
        carts.remove_item(request.user,d['token'],pk)
        return Response(status=204)


class ComponentInput(forms.Form):
    component=forms.IntegerField(min_value=1)


class CheckoutView(PortalView):
    def post(self, request):
        s=CheckoutSerializer(data=request.data); s.is_valid(raise_exception=True)
        r=carts.checkout(request.user,**s.validated_data)
        return Response({'requests':[request_data(x) for x in getattr(r,'created_requests',[r])]},status=201)


class RequestsView(PortalView):
    def get(self, request):
        is_req_mode = account.effective_role(request.user, request.session) == 'requester'
        if not is_req_mode and (request.user.is_staff or request.user.is_superuser): qs=requests.requests_for(request.user)
        else: qs=StockRequest.objects.filter(requester=requests.requester_profile(request.user))
        status=request.query_params.get('status','all' if is_req_mode else 'pending')
        if status!='all': qs=qs.filter(status=status)
        q=request.query_params.get('q','').strip()
        if q: qs=qs.filter(Q(requester__roll_number__icontains=q)|Q(requester__full_name__icontains=q)|Q(requester__email__icontains=q))
        qs = apply_sort(request, request_query(qs), {
            'date': 'created_at', 'status': 'status',
            'requester': 'requester__full_name', 'roll': 'requester__roll_number',
            'department': 'department__code',
        }, 'date', 'desc')
        result=page(request,qs,request_data,10)
        if is_req_mode:
            result['pending_count']=StockRequest.objects.filter(requester=requests.requester_profile(request.user),status='pending').count()
        return Response(result)
    def post(self, request):
        s=RequestSerializer(data=request.data); s.is_valid(raise_exception=True); d=s.validated_data
        r=requests.create_request(request.user,d['token'],[(l['component'],l['quantity']) for l in d['lines']],d['notes'],expected_return_date=d.get('expected_return_date'))
        return Response({'requests':[request_data(x) for x in getattr(r,'created_requests',[r])]},status=201)


class RequestActionView(PortalView):
    def post(self, request, action, pk=None):
        if action=='handle':
            d=validate(rf.HandleRequestForm,request.data)
            r=requests.handle_request(request.user,pk,**d)
            return Response(request_data(r))
        d=validate(cf.ActionForm,request.data)
        with transaction.atomic():
            if action=='cancel-units':
                profile=requests.requester_profile(request.user)
                r=get_object_or_404(StockRequest,pk=pk,requester=profile)
                cleaned=validate(lambda values: rf.CancelUnitsForm(values,requisition=r),request.data)
                quantities={int(k[5:]):v for k,v in cleaned.items() if k.startswith('line_') and v}
                requests.cancel_units(request.user,pk,d['token'],quantities)
            else:
                requests.requester_profile(request.user)
                Operation.objects.create(token=d['token'])
                if action=='cancel': requests.cancel_request(request.user,pk)
                elif action=='cancel-all': requests.cancel_all_requests(request.user)
                else: raise ValidationError('Unknown request action.')
        return Response({'detail':'Cancellation recorded.'})


class StaffView(PortalView):
    def get(self, request):
        admin_dept = account.require_admin_or_dept_admin(request.user)
        base_qs=StaffProfile.objects.filter(is_deleted=False)
        if admin_dept is not None:
            base_qs=base_qs.filter(department_id=admin_dept)
        qs=base_qs.select_related('user','department','reviewed_by').prefetch_related('account_actions__actor','user__groups')
        status=request.query_params.get('status','pending')
        if status=='inactive': qs=qs.filter(status='approved',user__is_active=False)
        elif status!='all': qs=qs.filter(status=status)
        q=request.query_params.get('q','').strip()
        if q: qs=qs.filter(Q(full_name__icontains=q)|Q(email__icontains=q)|Q(designation__icontains=q)|Q(department__name__icontains=q))
        def encode(p):
            return {'id':p.pk,'user_id':p.user_id,'name':p.full_name,'email':p.email,'department':str(p.department),'designation':p.designation,'department_title':p.department.name,
                    'requested_at':p.requested_at,'status':p.status,'active':p.user.is_active,'superuser':p.user.is_superuser,'is_dept_admin':p.is_department_admin,
                    'has_reports':p.user.is_superuser or any(g.name==account.REPORTS_GROUP_NAME for g in p.user.groups.all()),
                    'has_requester':RequesterProfile.objects.filter(user_id=p.user_id, is_deleted=False).exists(),
                    'review_notes':p.review_notes,'reviewed_at':p.reviewed_at,'reviewed_by':(p.reviewed_by.get_full_name() or p.reviewed_by.username) if p.reviewed_by_id else '',
                    'history':[{'action':a.get_action_display(),'date':a.created_at,'notes':a.notes,'actor':(a.actor.get_full_name() or a.actor.username) if a.actor_id else 'Historical review'} for a in p.account_actions.all()]}
        unassigned=get_user_model().objects.none() if admin_dept is not None else get_user_model().objects.filter(is_staff=True,staff_profile__isnull=True,is_active=True)
        qs = apply_sort(request, qs, {
            'requested_at': 'requested_at', 'name': 'full_name', 'email': 'email',
            'department': 'department__code', 'designation': 'designation', 'status': 'status',
        }, 'requested_at', 'desc')
        dept_count = 1 if admin_dept is not None else Department.objects.filter(is_deleted=False).count()
        return Response({**page(request,qs,encode,10),'counts':{**{v:base_qs.filter(status=v).count() for v in StaffProfile.Status.values},'departments':dept_count},
                         'active_count':base_qs.filter(status='approved',user__is_active=True).count(),
                         'inactive_count':base_qs.filter(status='approved',user__is_active=False).count(),
                         'unassigned':[{'id':u.pk,'name':u.get_full_name() or u.username,'username':u.username,'email':u.email,'active':u.is_active,'superuser':u.is_superuser} for u in unassigned]})


class StaffActionView(PortalView):
    def post(self, request, pk, action):
        admin_dept = account.require_admin_or_dept_admin(request.user)
        profile = get_object_or_404(StaffProfile,pk=pk)
        if admin_dept is not None and profile.department_id != admin_dept:
            raise PermissionDenied('You can only manage staff accounts in your own department.')
        if action=='review':
            d=validate(af.StaffReviewForm,request.data)
            account.review_signup(request.user,pk,d['decision'],d['notes'])
        elif action=='delete':
            d=validate(af.StaffAccountActionForm,{**request.data,'action':'delete'})
            account.soft_delete_staff(request.user,pk,d['token'],d['notes'])
            return Response({'detail':'Staff account deleted.','is_deleted':True})
        elif action=='reports':
            token_raw=request.data.get('token')
            if not token_raw:
                raise ValidationError('Missing action token.')
            enabled=bool(request.data.get('enabled'))
            account.set_staff_reports_access(request.user,pk,token_raw,enabled)
            return Response({'detail':'Reports/Analytics access updated.','has_reports':enabled})
        else:
            d=validate(af.StaffAccountActionForm,{**request.data,'action':action})
            account.manage_staff_account(request.user,pk,action,d['token'],d['notes'])
        return Response({'detail':'Staff account updated.'})


class AssignmentView(PortalView):
    def post(self, request, pk):
        d=validate(lambda v: form_for('assignment',request.user,v,pk),request.data)
        account.assign_staff_department(request.user,d['token'],pk,d['full_name'],d['email'],d['department'],d['designation'])
        return Response({'detail':'Department assigned.'})


class UnknownView(PortalView):
    permission_classes = [AllowAny]
    def get(self, request, unknown=''):
        raise NotFound('API resource not found.')
    post = get
    put = get
    patch = get
    delete = get


class CatalogOverviewView(PortalView):
    def get(self, request):
        summary=inventory_summary(request.user)
        recipients=Recipient.objects.filter(is_deleted=False).select_related('department')
        q=request.query_params.get('q','').strip()
        if q: recipients=recipients.filter(Q(identifier__icontains=q)|Q(full_name__icontains=q)|Q(email__icontains=q))
        admin_dept = account.dept_admin_department_id(request.user)
        result={
            'summary':[{**component_data(c),'issued':c.issued_quantity,'low_stock':c.low_stock} for c in summary],
            'departments':list(departments_for(request.user).values('id','code','name','description')),
            'item_types':[{'id':t.pk,'name':t.name,'barcode':t.barcode,'stock_type':t.stock_type,'stock_type_display':t.get_stock_type_display(),'primary_image':(t.active_images[0].image.url if t.active_images else ''),'image_count':len(t.active_images)} for t in ItemType.objects.filter(is_active=True,is_deleted=False).prefetch_related(Prefetch('images', queryset=ItemTypeImage.objects.filter(is_deleted=False).order_by('sort_order','pk'), to_attr='active_images')).order_by('name','pk')],
            'archived_item_types':[{'id':t.pk,'name':t.name,'barcode':t.barcode,'deleted_at':t.deleted_at} for t in ItemType.objects.filter(is_deleted=True).order_by('-deleted_at','name')],
            'categories':[
                {'id':c.pk,'name':c.name,'code':c.code,'description':c.description,'department_id':c.department_id,'department_code':c.department.code if c.department_id else ''}
                for c in (Category.objects.filter(is_deleted=False).filter(Q(department__isnull=True)|Q(department_id=admin_dept)) if admin_dept is not None else Category.objects.filter(is_deleted=False)).select_related('department')
            ],
            'sub_categories':[
                {'id':s.pk,'category_id':s.category_id,'category_name':s.category.name,'category_department_id':s.category.department_id,'name':s.name,'code':s.code,'description':s.description}
                for s in (SubCategory.objects.filter(is_deleted=False,category__is_deleted=False).filter(Q(category__department__isnull=True)|Q(category__department_id=admin_dept)) if admin_dept is not None else SubCategory.objects.filter(is_deleted=False,category__is_deleted=False)).select_related('category')
            ],
            'recipients':page(request,apply_sort(request,recipients,{'identifier':'identifier','name':'full_name','email':'email','department':'department__code'},'identifier','asc'),lambda r:{'id':r.pk,'identifier':r.identifier,'name':r.full_name,'email':r.email,'department':r.department.code if r.department_id else '—'},10),
        }
        if request.user.is_superuser:
            result.update(
                archived_departments=[{'id':d.pk,'code':d.code,'name':d.name,'description':d.description,'deleted_at':d.deleted_at} for d in Department.objects.filter(is_deleted=True).order_by('-deleted_at','code')],
                courses=list(Course.objects.filter(is_deleted=False).values('id','name','active')),
                branches=[{'id':b.pk,'name':b.name,'active':b.active,'department':b.department.name if b.department_id else 'Programme-specific / not assigned'} for b in AcademicBranch.objects.filter(is_deleted=False).select_related('department')],
                specializations=[{'id':s.pk,'name':s.name,'course':s.course.name,'active':s.active and s.course.active and not s.course.is_deleted} for s in Specialization.objects.filter(is_deleted=False).select_related('course')],
            )
        elif admin_dept is not None:
            result.update(
                courses=list(Course.objects.filter(is_deleted=False,branches__department_id=admin_dept).distinct().values('id','name','active')),
                branches=[{'id':b.pk,'name':b.name,'active':b.active,'department':b.department.name if b.department_id else 'Programme-specific / not assigned'} for b in AcademicBranch.objects.filter(is_deleted=False,department_id=admin_dept).select_related('department')],
                specializations=[{'id':s.pk,'name':s.name,'course':s.course.name,'active':s.active and s.course.active and not s.course.is_deleted} for s in Specialization.objects.filter(is_deleted=False,academic_branch__department_id=admin_dept).select_related('course')],
            )
        return Response(result)


class AuditLogView(PortalView):
    def get(self, request):
        admin_dept = account.require_admin_or_dept_admin(request.user)
        base = AuditLog.objects.filter(department_id=admin_dept) if admin_dept is not None else AuditLog.objects.all()
        qs = base
        category = request.query_params.get('category', 'all').strip()
        if category and category != 'all':
            qs = qs.filter(category=category)
        department = request.query_params.get('department', '').strip()
        if department.isdigit():
            qs = qs.filter(department_id=int(department))
        action = request.query_params.get('action', '').strip()
        if action:
            qs = qs.filter(action=action)
        q = request.query_params.get('q', '').strip()
        if q:
            qs = qs.filter(
                Q(actor_name__icontains=q)
                | Q(action__icontains=q)
                | Q(target_type__icontains=q)
                | Q(target_label__icontains=q)
                | Q(department_code__icontains=q)
                | Q(details__icontains=q)
                | Q(ip_address__icontains=q)
            )
        counts = {c: base.filter(category=c).count() for c in AuditLog.Category.values}
        counts['all'] = base.count()
        def encode(entry):
            return {
                'id': entry.pk,
                'created_at': entry.created_at,
                'actor_name': entry.actor_name,
                'actor_role': entry.actor_role,
                'category': entry.category,
                'category_display': entry.get_category_display(),
                'action': entry.action,
                'target_type': entry.target_type,
                'target_id': entry.target_id,
                'target_label': entry.target_label,
                'department_code': entry.department_code,
                'details': entry.details,
                'ip_address': entry.ip_address or '',
            }
        qs = apply_sort(request, qs, {
            'date': 'created_at', 'actor': 'actor_name', 'category': 'category',
            'action': 'action', 'department': 'department_code', 'target': 'target_label',
        }, 'date', 'desc')
        return Response({**page(request, qs, encode, 10), 'counts': counts})


def _portal_web_scan_payload(ws):
    return {
        'id': str(ws.pk),
        'pairing_code': ws.pairing_code,
        'qr_payload': f'LABSCAN:WEB:{ws.pairing_code}',
        'mode': ws.mode,
        'department': ws.department_id,
        'department_code': ws.department.code if ws.department_id else '',
        'paired_device_label': ws.paired_device.label if ws.paired_device_id else '',
        'paired_at': ws.paired_at,
        'expires_at': ws.expires_at,
    }


def _new_pairing_code():
    for _ in range(25):
        code = f'{secrets.randbelow(900000) + 100000:06d}'
        if not WebScanSession.objects.filter(active=True, pairing_code=code, expires_at__gt=timezone.now()).exists():
            return code
    raise ValidationError('Unable to allocate a pairing code. Try again.')


def _own_web_session(user, session_id):
    ws = get_object_or_404(WebScanSession.objects.select_related('department', 'paired_device'), pk=session_id)
    if ws.user_id != user.pk and not user.is_superuser:
        raise PermissionDenied('You do not have access to this scan session.')
    return ws


class WebScanSessionCreateView(PortalView):
    def post(self, request):
        dept_id = staff_department_id(request.user)
        mode = str(request.data.get('mode', 'issue')).strip().lower()
        if mode not in ('issue', 'return'):
            raise ValidationError('Choose issue or return mode.')
        renew = bool(request.data.get('renew', False))
        department = None
        if dept_id is not None:
            department = Department.objects.filter(pk=dept_id, is_active=True).first()
        else:
            raw_dept = str(request.data.get('department', '') or '').strip()
            if raw_dept.isdigit():
                department = Department.objects.filter(pk=int(raw_dept), is_active=True).first()
        now = timezone.now()
        WebScanSession.objects.filter(active=True, expires_at__lte=now).update(active=False)
        existing = None
        if not renew:
            existing = (
                WebScanSession.objects.select_related('department', 'paired_device')
                .filter(user=request.user, mode=mode, active=True, expires_at__gt=now)
                .order_by('-updated_at', '-created_at')
                .first()
            )
            if existing and existing.department_id != (department.pk if department else None):
                existing.department = department
                existing.expires_at = now + timedelta(hours=2)
                existing.save(update_fields=['department', 'expires_at', 'updated_at'])
        if existing:
            existing.expires_at = now + timedelta(hours=2)
            existing.save(update_fields=['expires_at', 'updated_at'])
            return Response(_portal_web_scan_payload(existing))
        WebScanSession.objects.filter(user=request.user, mode=mode, active=True).update(active=False)
        ws = WebScanSession.objects.create(
            pairing_code=_new_pairing_code(),
            user=request.user,
            department=department,
            mode=mode,
            expires_at=now + timedelta(hours=2),
        )
        record_audit(
            request.user, 'scanner', 'web_scan_session_create',
            target_type='web_scan_session', target_id=ws.pk,
            target_label=f'{ws.mode}:{ws.pairing_code}',
            department=department,
            details=f'Started web {ws.mode} mobile scanner session',
        )
        return Response(_portal_web_scan_payload(ws), status=201)


class WebScanSessionDetailView(PortalView):
    def delete(self, request, session_id):
        staff_department_id(request.user)
        ws = _own_web_session(request.user, session_id)
        ws.active = False
        ws.save(update_fields=['active', 'updated_at'])
        record_audit(
            request.user, 'scanner', 'web_scan_session_close',
            target_type='web_scan_session', target_id=ws.pk,
            target_label=f'{ws.mode}:{ws.pairing_code}',
            department=ws.department,
            details=f'Closed web {ws.mode} mobile scanner session',
        )
        return Response({'active': False})


class WebScanSessionQrView(PortalView):
    def get(self, request, session_id):
        staff_department_id(request.user)
        ws = _own_web_session(request.user, session_id)
        return HttpResponse(qr_svg(f'LABSCAN:WEB:{ws.pairing_code}'), content_type='image/svg+xml')


class WebScanSessionEventsView(PortalView):
    def get(self, request, session_id):
        staff_department_id(request.user)
        ws = _own_web_session(request.user, session_id)
        now = timezone.now()
        expired = ws.expires_at <= now
        if expired and ws.active:
            ws.active = False
            ws.save(update_fields=['active', 'updated_at'])
        raw_after = request.query_params.get('after', '0').strip()
        after_id = int(raw_after) if raw_after.isdigit() else 0
        rows = list(ws.events.select_related('pushed_by').filter(pk__gt=after_id).order_by('pk')[:100])
        events = [
            {
                'id': ev.pk,
                'barcode': ev.barcode,
                'component_name': ev.component_name,
                'pushed_by': ev.pushed_by.username if ev.pushed_by_id else '',
                'created_at': ev.created_at,
            }
            for ev in rows
        ]
        last_id = rows[-1].pk if rows else after_id
        return Response({
            'active': ws.active and not expired,
            'expired': expired,
            'pairing_code': ws.pairing_code,
            'paired_device_label': ws.paired_device.label if ws.paired_device_id else '',
            'paired_at': ws.paired_at,
            'events': events,
            'last_id': last_id,
        })


def requester_data(p):
    return {
        'id': p.pk,
        'user_id': p.user_id,
        'name': p.full_name,
        'roll_number': p.roll_number,
        'email': p.email,
        'contact_number': p.contact_number,
        'course': p.course,
        'course_id': p.course_option_id,
        'branch': p.branch,
        'branch_id': p.branch_option_id,
        'specialization': p.specialization.name if p.specialization_id else '',
        'specialization_id': p.specialization_id,
        'active': p.user.is_active,
        'has_staff': bool(p.user.is_staff or p.user.is_superuser),
        'created_at': p.created_at,
    }


class RequestersView(PortalView):
    def get(self, request, pk=None):
        admin_dept = account.require_admin_or_dept_admin(request.user)
        base = RequesterProfile.objects.filter(is_deleted=False)
        if admin_dept is not None:
            base = base.filter(branch_option__department_id=admin_dept)
        qs = base.select_related('user', 'course_option', 'branch_option', 'specialization').order_by('-created_at', '-pk')
        if pk is not None:
            return Response(requester_data(get_object_or_404(qs, pk=pk)))
        status_filter = request.query_params.get('status', 'all')
        if status_filter == 'active':
            qs = qs.filter(user__is_active=True)
        elif status_filter == 'inactive':
            qs = qs.filter(user__is_active=False)
        q = request.query_params.get('q', '').strip()
        if q:
            qs = qs.filter(
                Q(full_name__icontains=q)
                | Q(roll_number__icontains=q)
                | Q(email__icontains=q)
                | Q(contact_number__icontains=q)
                | Q(course__icontains=q)
                | Q(branch__icontains=q)
            )
        counts = {
            'all': base.count(),
            'active': base.filter(user__is_active=True).count(),
            'inactive': base.filter(user__is_active=False).count(),
        }
        qs = apply_sort(request, qs, {
            'created_at': 'created_at', 'name': 'full_name', 'roll_number': 'roll_number',
            'email': 'email', 'course': 'course', 'branch': 'branch',
        }, 'created_at', 'desc')
        return Response({**page(request, qs, requester_data, 10), 'counts': counts})

    def post(self, request):
        account.require_admin_or_dept_admin(request.user)
        d = validate(lambda data: form_for('requester-create', request.user, data), request.data)
        profile = account.create_requester_by_admin(
            request.user, d['token'], d['full_name'], d['roll_number'], d['branch'],
            d['email'], d['course'], d['password1'],
            specialization=d['specialization'], contact_number=d['contact_number'],
        )
        return Response(requester_data(profile), status=201)

    def patch(self, request, pk):
        account.require_admin_or_dept_admin(request.user)
        d = validate(lambda data: form_for('requester-edit', request.user, data, pk), request.data)
        profile = account.update_requester(
            request.user, pk, d['token'], d['full_name'], d['roll_number'], d['branch'],
            d['email'], d['course'],
            specialization=d['specialization'], contact_number=d['contact_number'],
        )
        return Response(requester_data(profile))


class RequesterActionView(PortalView):
    def post(self, request, pk, action):
        account.require_admin_or_dept_admin(request.user)
        if action not in ('activate', 'deactivate', 'delete'):
            raise ValidationError('Choose activate, deactivate, or delete.')
        token_raw = request.data.get('token')
        if not token_raw:
            raise ValidationError('Missing action token.')
        notes = str(request.data.get('notes', '') or '')[:500]
        if action == 'delete':
            profile = account.soft_delete_requester(request.user, pk, token_raw, notes=notes)
        else:
            profile = account.set_requester_active(request.user, pk, token_raw, active=(action == 'activate'))
        return Response({'detail': 'Requester account updated.', 'active': profile.user.is_active, 'is_deleted': profile.is_deleted})


class RequesterLookupView(PortalView):
    """Read-only requester profile view accessible to staff and superadmin."""
    def get(self, request, pk):
        staff_department_id(request.user)
        p = get_object_or_404(
            RequesterProfile.objects.filter(is_deleted=False).select_related('user', 'course_option', 'branch_option', 'specialization'),
            pk=pk,
        )
        bqs = scoped(request.user, Borrowing.objects.all(), 'component__department_id').filter(
            student_roll__iexact=p.roll_number,
        ).select_related('component__item_type', 'component__department', 'issued_by').order_by('-issued_at', '-pk')[:50]
        return Response({
            **requester_data(p),
            'can_edit': bool(request.user.is_superuser or (account.dept_admin_department_id(request.user) is not None and p.branch_option_id and p.branch_option.department_id == account.dept_admin_department_id(request.user))),
            'borrowings': [borrowing_data(b) for b in bqs],
        })


class ReportsView(PortalView):
    def get(self, request):
        from inventory.services.reports import build_reports_data
        rows, summary, meta = build_reports_data(request.user, request.query_params)
        sort_key = (request.query_params.get('sort') or 'issued_at').strip()
        sort_order = (request.query_params.get('order') or 'desc').strip().lower()
        sort_fields = {
            'issued_at': lambda r: str(r.get('issued_at') or ''),
            'component_name': lambda r: str(r.get('component_name') or '').lower(),
            'department_code': lambda r: str(r.get('department_code') or '').lower(),
            'category': lambda r: str(r.get('category') or '').lower(),
            'sub_category': lambda r: str(r.get('sub_category') or '').lower(),
            'roll': lambda r: str(r.get('roll') or '').lower(),
            'name': lambda r: str(r.get('name') or '').lower(),
            'quantity': lambda r: r.get('quantity') or 0,
            'returned': lambda r: r.get('returned') or 0,
            'outstanding': lambda r: r.get('outstanding') or 0,
            'due_date': lambda r: str(r.get('due_date') or ''),
            'status': lambda r: str(r.get('status') or '').lower(),
        }
        if sort_key in sort_fields:
            rows = sorted(rows, key=sort_fields[sort_key], reverse=(sort_order == 'desc'))
        raw_page = str(request.query_params.get('page', '1'))
        page_num = max(1, int(raw_page)) if raw_page.isdigit() else 1
        size = resolve_page_size(request, default=10)
        paginator = Paginator(rows, size)
        cur = paginator.get_page(page_num)
        return Response({
            'results': list(cur.object_list),
            'count': paginator.count,
            'pages': paginator.num_pages,
            'page': cur.number,
            'page_size': size,
            'summary': summary,
            'meta': meta,
        })


class ReportsExportView(PortalView):
    def get(self, request):
        from inventory.services.reports import REPORT_HEADERS, build_csv_bytes, build_reports_data, build_xlsx_bytes
        rows, _, meta = build_reports_data(request.user, request.query_params)
        fmt = (request.query_params.get('export_format') or 'csv').strip().lower()
        stamp = timezone.localtime(timezone.now()).strftime('%Y%m%d_%H%M')
        dept_tag = meta['selected_department'] or 'all'
        if fmt in ('xlsx', 'excel'):
            payload = build_xlsx_bytes('Reports', REPORT_HEADERS, rows)
            content_type = 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
            filename = f'lab_inventory_report_{dept_tag}_{stamp}.xlsx'
        else:
            payload = build_csv_bytes(rows)
            content_type = 'text/csv; charset=utf-8'
            filename = f'lab_inventory_report_{dept_tag}_{stamp}.csv'
        record_audit(
            request.user, 'admin' if request.user.is_superuser else 'stock', 'report_export',
            target_type='report', target_label=filename,
            details=f'Exported {len(rows)} row(s) as {fmt.upper()} (dept={dept_tag})',
        )
        resp = HttpResponse(payload, content_type=content_type)
        resp['Content-Disposition'] = f'attachment; filename="{filename}"'
        return resp


class ItemTypeImagesView(PortalView):
    parser_classes = [MultiPartParser, FormParser, JSONParser]

    def get(self, request, item_type_id):
        item_type = get_object_or_404(ItemType.objects.filter(is_deleted=False), pk=item_type_id)
        imgs = ItemTypeImage.objects.filter(item_type=item_type, is_deleted=False).select_related('uploaded_by').order_by('sort_order', 'pk')
        return Response({
            'item_type': {'id': item_type.pk, 'name': item_type.name, 'barcode': item_type.barcode},
            'results': [serialize_item_image(i) for i in imgs],
        })

    def post(self, request, item_type_id):
        staff_department_id(request.user)
        item_type = get_object_or_404(ItemType.objects.filter(is_deleted=False), pk=item_type_id)
        files = request.FILES.getlist('images') or request.FILES.getlist('image')
        if not files:
            raise ValidationError('Select at least one PNG, JPG, GIF, or WebP image file.')
        if len(files) > 20:
            raise ValidationError('Upload at most 20 images at a time.')
        labels = request.data.getlist('labels') if hasattr(request.data, 'getlist') else []
        default_label = str(request.data.get('label', '') or '')
        created = []
        for idx, f in enumerate(files):
            lbl = labels[idx] if idx < len(labels) else default_label
            created.append(serialize_item_image(save_uploaded_image(request.user, item_type, f, label=lbl)))
        return Response({'results': created}, status=201)


class ItemTypeImageDetailView(PortalView):
    parser_classes = [MultiPartParser, FormParser, JSONParser]

    def patch(self, request, item_type_id, image_id):
        staff_department_id(request.user)
        img = get_object_or_404(
            ItemTypeImage.objects.filter(item_type_id=item_type_id, is_deleted=False).select_related('item_type', 'uploaded_by'),
            pk=image_id,
        )
        uploaded = request.FILES.get('image')
        label = request.data.get('label') if 'label' in request.data else None
        if uploaded is None and label is None:
            raise ValidationError('Provide a replacement image file or a new label.')
        updated = replace_item_image(request.user, img, uploaded_file=uploaded, label=label)
        return Response(serialize_item_image(updated))

    def delete(self, request, item_type_id, image_id):
        staff_department_id(request.user)
        img = get_object_or_404(
            ItemTypeImage.objects.filter(item_type_id=item_type_id, is_deleted=False).select_related('item_type'),
            pk=image_id,
        )
        soft_delete_item_image(request.user, img)
        return Response({'detail': 'Image deleted.', 'is_deleted': True})


class SearchSuggestionsView(PortalView):
    """Role- and department-scoped search suggestions triggered after 3+ characters."""

    def get(self, request):
        q = (request.query_params.get('q') or '').strip()
        if len(q) < 3:
            return Response({'results': []})
        scope = (request.query_params.get('scope') or 'all').strip().lower()
        user = request.user
        active_role = account.effective_role(user, request.session)
        is_super = active_role == 'superadmin' and bool(user.is_superuser)
        is_da = active_role == 'dept_admin' and account.is_department_admin(user)
        da_dept = account.dept_admin_department_id(user) if is_da else None
        is_staff = active_role in ('staff', 'dept_admin', 'superadmin') and bool(user.is_staff or user.is_superuser)
        results = []
        seen = set()

        def push(kind, kind_label, value, label, sub='', href='', barcode='', available=None):
            key = (kind, barcode or value.casefold(), href)
            if key in seen or len(results) >= 12:
                return
            seen.add(key)
            row = {
                'kind': kind,
                'kind_label': kind_label,
                'value': value,
                'label': label,
                'sub': sub,
                'href': href,
            }
            if barcode:
                row['barcode'] = barcode
            if available is not None:
                row['available'] = available
            results.append(row)

        def want(*scopes):
            return scope == 'all' or scope in scopes

        # 1. Items / Components
        if want('inventory', 'issue', 'history', 'requests', 'catalog', 'reports', 'audit'):
            if is_staff:
                cqs = components_for(user)
            else:
                requests.requester_profile(user)
                cqs = Component.objects.filter(
                    Q(department__isnull=True) | Q(department__is_active=True, department__is_deleted=False),
                    Q(item_type__isnull=True) | Q(item_type__is_active=True, item_type__is_deleted=False),
                    is_deleted=False,
                )
            cond = Q(name__icontains=q) | Q(category__name__icontains=q) | Q(department__name__icontains=q) | Q(department__code__icontains=q)
            if q.upper().startswith('TYP-') and q[4:].isdigit():
                cond |= Q(item_type_id=int(q[4:]))
            dept_filter = (request.query_params.get('department') or '').strip()
            if scope == 'issue' and dept_filter.isdigit():
                cqs = cqs.filter(department_id=int(dept_filter))
            limit = 10 if scope == 'issue' else 5
            for c in cqs.filter(cond).select_related('item_type', 'department', 'category').order_by('name')[:limit]:
                dept = c.department.code if c.department_id else 'Unassigned'
                push(
                    'item', 'Item', c.name, c.name,
                    f'{c.barcode} · {dept} · {c.available} {c.unit}',
                    f'/stock/{c.pk}/' if is_staff else '',
                    barcode=c.barcode,
                    available=c.available,
                )

        # 2. Item types
        if want('inventory', 'issue', 'history', 'catalog', 'reports', 'audit'):
            tcond = Q(name__icontains=q) | Q(key__icontains=q)
            if q.upper().startswith('TYP-') and q[4:].isdigit():
                tcond |= Q(pk=int(q[4:]))
            for t in ItemType.objects.filter(is_active=True, is_deleted=False).filter(tcond).order_by('name')[:4]:
                push(
                    'item_type', 'Item type', t.name, t.name,
                    f'{t.barcode} · {t.get_stock_type_display()}',
                    f'/catalog/item-type/{t.pk}/' if is_staff else '',
                    barcode=t.barcode,
                )

        # 3. Categories & Sub categories
        if want('inventory', 'catalog', 'reports'):
            for cat in Category.objects.filter(is_deleted=False).filter(Q(name__icontains=q) | Q(code__icontains=q)).order_by('name')[:3]:
                push('category', 'Category', cat.name, cat.name, cat.code, f'/catalog/category/{cat.pk}/' if is_staff else '')
            for sub in SubCategory.objects.filter(is_deleted=False, category__is_deleted=False).select_related('category').filter(Q(name__icontains=q) | Q(code__icontains=q)).order_by('name')[:3]:
                push('sub_category', 'Sub category', sub.name, sub.name, f'{sub.category.name} · {sub.code}', f'/catalog/sub-category/{sub.pk}/' if is_staff else '')

        # 4. Departments (staff sees own; superadmin sees all)
        if want('inventory', 'catalog', 'staff', 'reports', 'audit'):
            dqs = departments_for(user) if is_staff else Department.objects.filter(is_active=True, is_deleted=False)
            for d in dqs.filter(Q(name__icontains=q) | Q(code__icontains=q)).order_by('code')[:3]:
                push('department', 'Department', d.code if scope == 'staff' else d.name, f'{d.code} — {d.name}', d.description[:60], f'/catalog/department/{d.pk}/' if is_super else '')

        # 5. Requesters (staff & superadmin only)
        if is_staff and want('history', 'requests', 'requesters', 'reports', 'audit'):
            rqs = RequesterProfile.objects.filter(is_deleted=False)
            if is_da and da_dept is not None:
                rqs = rqs.filter(branch_option__department_id=da_dept)
            rqs = rqs.filter(
                Q(full_name__icontains=q)
                | Q(roll_number__icontains=q)
                | Q(email__icontains=q)
                | Q(contact_number__icontains=q)
                | Q(course__icontains=q)
                | Q(branch__icontains=q)
            ).order_by('full_name')[:5]
            for r in rqs:
                push(
                    'requester', 'Requester', r.roll_number if scope in ('history', 'requests', 'reports') else r.full_name,
                    f'{r.roll_number} — {r.full_name}',
                    f'{r.course} · {r.branch}' + (f' · {r.contact_number}' if r.contact_number else ''),
                    f'/accounts/superadmin/requesters/{r.pk}/' if (is_super or is_da) else f'/requesters/{r.pk}/',
                )

        # 6. Recipients (staff & superadmin only)
        if is_staff and want('catalog', 'history'):
            for rec in Recipient.objects.filter(is_deleted=False).filter(
                Q(identifier__icontains=q) | Q(full_name__icontains=q) | Q(email__icontains=q)
            ).order_by('full_name')[:4]:
                push('recipient', 'Recipient', rec.identifier, f'{rec.identifier} — {rec.full_name}', rec.email, f'/catalog/recipient/{rec.pk}/')

        # 7. Staff (superadmin & dept admin)
        if (is_super or is_da) and want('staff', 'audit'):
            sqs = StaffProfile.objects.filter(is_deleted=False)
            if is_da and da_dept is not None:
                sqs = sqs.filter(department_id=da_dept)
            sqs = sqs.select_related('department').filter(
                Q(full_name__icontains=q) | Q(email__icontains=q) | Q(designation__icontains=q) | Q(department__name__icontains=q)
            ).order_by('full_name')[:5]
            for s in sqs:
                push('staff', 'Staff', s.full_name, s.full_name, f'{s.designation} · {s.department.code} · {s.email}', f'/accounts/superadmin/staff/{s.user_id}/department/')

        # 8. Courses / Branches (superadmin & dept admin)
        if (is_super or is_da) and want('requesters', 'reports', 'catalog'):
            co_qs = Course.objects.filter(is_deleted=False, branches__department_id=da_dept).distinct() if (is_da and da_dept is not None) else Course.objects.filter(is_deleted=False)
            br_qs = AcademicBranch.objects.filter(is_deleted=False, department_id=da_dept) if (is_da and da_dept is not None) else AcademicBranch.objects.filter(is_deleted=False)
            for co in co_qs.filter(name__icontains=q).order_by('name')[:3]:
                push('course', 'Course', co.name, co.name, 'Active' if co.active else 'Inactive', f'/accounts/superadmin/education/course/{co.pk}/')
            for br in br_qs.filter(name__icontains=q).order_by('name')[:3]:
                push('branch', 'Branch', br.name, br.name, 'Active' if br.active else 'Inactive', f'/accounts/superadmin/education/branch/{br.pk}/')

        # 9. Audit targets/actions (superadmin & dept admin)
        if (is_super or is_da) and want('audit'):
            aqs = AuditLog.objects.filter(department_id=da_dept) if (is_da and da_dept is not None) else AuditLog.objects.all()
            aqs = aqs.filter(
                Q(actor_name__icontains=q) | Q(action__icontains=q) | Q(target_label__icontains=q)
            ).order_by('-created_at')[:4]
            for a in aqs:
                push('audit', 'Audit', a.target_label or a.action, f'{a.action} — {a.target_label or a.actor_name}', f'{a.get_category_display()} · {a.actor_name}', '')

        return Response({'results': results})


@method_decorator(csrf_protect, name='dispatch')
class SelectRoleView(PortalView):
    permission_classes = [AllowAny]

    def post(self, request):
        from datetime import datetime
        uid = request.session.get('pending_role_user_id')
        at_raw = request.session.get('pending_role_at')
        if not uid or not at_raw:
            return Response({'detail': 'Role selection session expired. Please sign in again.'}, status=400)
        try:
            at = datetime.fromisoformat(at_raw)
            if (timezone.now() - at).total_seconds() > 300:
                request.session.pop('pending_role_user_id', None)
                request.session.pop('pending_role_at', None)
                return Response({'detail': 'Role selection timed out. Please sign in again.'}, status=400)
        except Exception:
            return Response({'detail': 'Invalid role selection state. Please sign in again.'}, status=400)
        user = get_user_model().objects.filter(pk=uid, is_active=True).first()
        if user is None:
            return Response({'detail': 'Account is no longer active.'}, status=403)
        roles = account.available_roles(user)
        chosen = (request.data.get('role') or '').strip().lower()
        if chosen == 'staff' and 'superadmin' in roles:
            active_role = 'superadmin'
        elif chosen == 'staff' and 'dept_admin' in roles:
            active_role = 'dept_admin'
        elif chosen in roles:
            active_role = chosen
        else:
            return Response({'detail': 'Choose an available role for your account.'}, status=400)
        login(request._request, user, backend='accounts.backends.EmailOrUsernameBackend')
        request.session['active_role'] = active_role
        request.session.pop('pending_role_user_id', None)
        request.session.pop('pending_role_at', None)
        account.register_single_session(user, request._request, active_role)
        record_audit(user, 'auth', 'login', target_type='user', target_id=user.pk, target_label=user.username, details=f'Portal sign-in as {active_role}')
        return Response({'user': user_data(user, request.session), 'csrf': get_token(request)})


class SwitchRoleView(PortalView):
    def post(self, request):
        roles = account.available_roles(request.user)
        chosen = (request.data.get('role') or '').strip().lower()
        if chosen == 'staff' and 'superadmin' in roles:
            active_role = 'superadmin'
        elif chosen == 'staff' and 'dept_admin' in roles:
            active_role = 'dept_admin'
        elif chosen in roles:
            active_role = chosen
        else:
            return Response({'detail': 'You do not have access to the selected workspace role.'}, status=403)
        request.session['active_role'] = active_role
        if request.session.session_key:
            UserSession.objects.filter(session_key=request.session.session_key, ended_at__isnull=True).update(active_role=active_role, last_seen_at=timezone.now())
        record_audit(request.user, 'auth', 'role_switch', target_type='user', target_id=request.user.pk, target_label=request.user.username, details=f'Switched workspace to {active_role}')
        return Response({'user': user_data(request.user, request.session)})


class UserRoleAccessView(PortalView):
    def post(self, request, user_id, action):
        account.require_admin_or_dept_admin(request.user)
        token_raw = request.data.get('token')
        if not token_raw:
            raise ValidationError('Missing action token.')
        if action == 'grant-requester':
            profile = account.grant_requester_to_user(
                request.user, token_raw, user_id,
                roll_number=request.data.get('roll_number', ''),
                contact_number=request.data.get('contact_number', ''),
                course=request.data.get('course'),
                branch=request.data.get('branch'),
                specialization=request.data.get('specialization') or None,
            )
            return Response({'detail': 'Requester access granted.', 'requester_id': profile.pk}, status=201)
        if action == 'revoke-requester':
            account.revoke_requester_from_user(request.user, token_raw, user_id)
            return Response({'detail': 'Requester access revoked.'})
        if action == 'grant-staff':
            profile = account.grant_staff_to_user(
                request.user, token_raw, user_id,
                department=request.data.get('department'),
                designation=request.data.get('designation', ''),
            )
            return Response({'detail': 'Staff access granted.', 'staff_id': profile.pk}, status=201)
        if action == 'revoke-staff':
            account.revoke_staff_from_user(request.user, token_raw, user_id)
            return Response({'detail': 'Staff access revoked.'})
        raise ValidationError('Unknown role action.')


class ActiveSessionsView(PortalView):
    def get(self, request):
        admin_dept = account.require_admin_or_dept_admin(request.user)
        account.sync_expired_sessions()
        base = UserSession.objects.filter(ended_at__isnull=True, is_deleted=False).select_related('user')
        if admin_dept is not None:
            base = base.filter(
                Q(user__staff_profile__department_id=admin_dept, user__staff_profile__is_deleted=False, user__staff_profile__is_department_admin=False)
                | Q(user__requester_profile__branch_option__department_id=admin_dept, user__requester_profile__is_deleted=False)
            ).filter(user__is_superuser=False).distinct()
        counts = {
            'all': base.count(),
            'superadmin': base.filter(active_role='superadmin').count(),
            'dept_admin': base.filter(active_role='dept_admin').count(),
            'staff': base.filter(active_role='staff').count(),
            'requester': base.filter(active_role='requester').count(),
        }
        qs = base
        role = (request.query_params.get('role') or 'all').strip().lower()
        if role in ('superadmin', 'dept_admin', 'staff', 'requester'):
            qs = qs.filter(active_role=role)
        q = (request.query_params.get('q') or '').strip()
        if q:
            qs = qs.filter(
                Q(user__username__icontains=q)
                | Q(user__first_name__icontains=q)
                | Q(user__last_name__icontains=q)
                | Q(user__email__icontains=q)
                | Q(ip_address__icontains=q)
                | Q(device_label__icontains=q)
            )
        qs = apply_sort(request, qs, {
            'last_seen_at': 'last_seen_at',
            'logged_in_at': 'logged_in_at',
            'name': 'user__first_name',
            'username': 'user__username',
            'role': 'active_role',
            'ip': 'ip_address',
        }, 'last_seen_at', 'desc')
        current_key = request.session.session_key or ''
        def encode(s):
            return {
                'id': s.pk,
                'user_id': s.user_id,
                'name': s.user.get_full_name() or s.user.username,
                'username': s.user.username,
                'email': s.user.email or '',
                'active_role': s.active_role or ('superadmin' if s.user.is_superuser else 'staff' if s.user.is_staff else 'requester'),
                'ip_address': s.ip_address or '—',
                'device_label': s.device_label or 'Unknown device',
                'logged_in_at': s.logged_in_at,
                'last_seen_at': s.last_seen_at,
                'is_current': bool(current_key and s.session_key == current_key),
            }
        return Response({**page(request, qs, encode, 10), 'counts': counts})


class ForceLogoutSessionView(PortalView):
    def post(self, request, pk):
        account.require_admin_or_dept_admin(request.user)
        d = validate(cf.ActionForm, request.data)
        us = account.force_logout_session(request.user, d['token'], pk, current_session_key=request.session.session_key or '')
        return Response({'detail': f'{us.user.get_full_name() or us.user.username} has been signed out.'})


class AdminResetPasswordView(PortalView):
    def post(self, request, user_id):
        account.require_admin_or_dept_admin(request.user)
        token_raw = request.data.get('token')
        if not token_raw:
            raise ValidationError('Missing action token.')
        mode = (request.data.get('mode') or 'random').strip().lower()
        new_pw = request.data.get('new_password') or ''
        must_change = request.data.get('must_change', True)
        res = account.admin_reset_password(
            request.user, token_raw, user_id,
            mode=mode, new_password=new_pw, must_change=must_change,
        )
        u = res['user']
        msg = (
            f'Temporary password generated for {u.get_full_name() or u.username}.'
            if mode == 'random'
            else f'Password updated for {u.get_full_name() or u.username}.'
        )
        return Response({
            'detail': msg,
            'mode': res['mode'],
            'temporary_password': res['temporary_password'],
            'must_change_password': res['must_change_password'],
            'user_name': u.get_full_name() or u.username,
            'email': u.email or u.username,
        })


class ChangePasswordView(PortalView):
    def post(self, request):
        from django.contrib.auth import update_session_auth_hash
        is_forced = account.must_change_password(request.user)
        account.complete_password_change(
            request.user,
            request.data.get('new_password1', ''),
            request.data.get('new_password2', ''),
            current_password=request.data.get('current_password'),
            require_current=not is_forced,
        )
        update_session_auth_hash(request._request, request.user)
        return Response({
            'detail': 'Password updated successfully.',
            'user': user_data(request.user, request.session),
        })


class SendBorrowingReminderView(PortalView):
    def post(self, request, pk):
        from inventory.services.emails import send_manual_return_reminder_email
        from inventory.models import EmailLog
        if not (request.user.is_staff or request.user.is_superuser):
            raise PermissionDenied('Only staff or superadmins can send return reminders.')
        d = validate(cf.ActionForm, request.data)
        qs = scoped(request.user, Borrowing.objects.select_related('component', 'component__item_type', 'component__department', 'recipient'), 'component__department_id')
        borrowing = get_object_or_404(qs, pk=pk)
        if borrowing.closed_at is not None or borrowing.outstanding <= 0:
            raise ValidationError('This borrowing is already closed.')
        Operation.objects.create(token=d['token'])
        log = send_manual_return_reminder_email(borrowing, sent_by=request.user)
        if log is None:
            return Response({'detail': 'No email address is linked to this borrower.'}, status=400)
        record_audit(
            request.user, 'stock', 'manual_return_reminder',
            target_type='borrowing', target_id=borrowing.pk,
            target_label=f'{borrowing.component.name} ({borrowing.student_roll})',
            department=borrowing.component.department,
            details=f'Status: {log.status} -> {log.recipient_email}' + (f' ({log.error[:120]})' if log.error else ''),
        )
        if log.status == EmailLog.Status.SENT:
            return Response({'status': 'sent', 'email': log.recipient_email, 'detail': f'Return reminder sent to {log.recipient_email}.'})
        if log.status == EmailLog.Status.SKIPPED:
            return Response({'status': 'skipped', 'email': log.recipient_email, 'detail': log.error or 'Email credentials are not configured.'}, status=502)
        return Response({'status': 'failed', 'email': log.recipient_email, 'detail': f'Email failed: {log.error}'}, status=502)


class SendTempPasswordEmailView(PortalView):
    def post(self, request, user_id):
        from inventory.services.emails import send_temp_password_email
        from inventory.models import EmailLog
        account.require_admin_or_dept_admin(request.user)
        token_raw = request.data.get('token')
        temp_pw = request.data.get('temporary_password') or ''
        if not token_raw:
            raise ValidationError('Missing action token.')
        if not temp_pw:
            raise ValidationError('Missing temporary password.')
        target = get_object_or_404(get_user_model(), pk=user_id)
        account.require_can_manage_user(request.user, target)
        if not target.email:
            return Response({'detail': 'This user account has no email address.'}, status=400)
        if not account.must_change_password(target) or not target.check_password(temp_pw):
            raise ValidationError('This temporary password is no longer active for the user. Generate a new one first.')
        Operation.objects.create(token=token_raw)
        log = send_temp_password_email(target, temp_pw, sent_by=request.user)
        if log is None:
            return Response({'detail': 'This user account has no email address.'}, status=400)
        record_audit(
            request.user, 'admin', 'temp_password_emailed',
            target_type='user', target_id=target.pk,
            target_label=f'{target.get_full_name() or target.username} ({target.email})',
            details=f'Status: {log.status}' + (f' ({log.error[:120]})' if log.error else ''),
        )
        if log.status == EmailLog.Status.SENT:
            return Response({'status': 'sent', 'email': log.recipient_email, 'detail': f'Temporary password emailed to {log.recipient_email}.'})
        if log.status == EmailLog.Status.SKIPPED:
            return Response({'status': 'skipped', 'email': log.recipient_email, 'detail': log.error or 'Email credentials are not configured.'}, status=502)
        return Response({'status': 'failed', 'email': log.recipient_email, 'detail': f'Email failed: {log.error}'}, status=502)


class PendingRequestsNotificationView(PortalView):
    def get(self, request):
        active_role = account.effective_role(request.user, request.session)
        if active_role == 'requester' or not (request.user.is_staff or request.user.is_superuser):
            raise PermissionDenied('Notifications are available to staff and admins.')
        qs = requests.requests_for(request.user).filter(status='pending')
        count = qs.count()
        latest_qs = (
            qs.select_related('requester', 'department')
            .prefetch_related('lines__component')
            .order_by('-created_at', '-pk')[:5]
        )
        latest = []
        for req in latest_qs:
            lines = [l for l in req.lines.all() if l.remaining_quantity > 0]
            if not lines:
                summary = 'No remaining items'
            elif len(lines) == 1:
                summary = f'{lines[0].component.name} × {lines[0].remaining_quantity}'
            else:
                summary = f'{lines[0].component.name} × {lines[0].remaining_quantity} (+{len(lines) - 1} more)'
            latest.append({
                'id': req.pk,
                'reference': req.reference,
                'department': req.department_label,
                'department_code': req.department.code if req.department_id else '',
                'requester_name': req.requester.full_name,
                'requester_roll': req.requester.roll_number,
                'created_at': req.created_at,
                'expected_return_date': req.expected_return_date.isoformat() if req.expected_return_date else None,
                'item_summary': summary,
            })
        return Response({'count': count, 'latest': latest})
