from functools import wraps
from django.contrib import messages
from django.contrib.auth import get_user_model, login
from django.contrib.auth.decorators import login_required
from django.contrib.auth.views import LoginView
from django.core.exceptions import ValidationError
from django.core.paginator import Paginator
from django.db import IntegrityError, OperationalError
from django.db.models import Q
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.http import require_POST
from inventory.forms import DepartmentForm
from inventory.models import Department
from inventory.services import save_catalog
from inventory.views import apply_action
from .forms import RequesterSignupForm, StaffAccountActionForm, StaffAuthenticationForm, StaffReviewForm, StaffSignupForm
from .models import AcademicBranch, Course, Specialization, StaffProfile
from .services import home_url_name, manage_staff_account, require_superadmin, review_signup, submit_requester_signup, submit_signup


class StaffLoginView(LoginView):
    authentication_form = StaffAuthenticationForm

    def get_default_redirect_url(self):
        return reverse(home_url_name(self.request.user))


def superadmin_only(view):
    @login_required
    @wraps(view)
    def wrapped(request, *args, **kwargs):
        require_superadmin(request.user)
        return view(request, *args, **kwargs)
    return wrapped


def signup(request):
    if request.user.is_authenticated:
        return redirect(home_url_name(request.user))
    form = StaffSignupForm(request.POST if request.method == 'POST' else None)
    if request.method == 'POST' and form.is_valid():
        data = form.cleaned_data
        try:
            submit_signup(data['full_name'], data['email'], data['department'], data['designation'], data['password1'])
        except ValidationError as error:
            form.add_error(None, error)
        except IntegrityError:
            form.add_error(None, 'An account or application already exists for this email.')
        except OperationalError:
            form.add_error(None, 'The system is busy. Please retry in a moment.')
        else:
            return redirect('signup_done')
    return render(request, 'accounts/signup.html', {'form': form, 'has_departments': Department.objects.exists()})


def signup_done(request):
    return render(request, 'accounts/signup_done.html')


@superadmin_only
def superadmin(request):
    status = request.GET.get('status', StaffProfile.Status.PENDING)
    if status not in [*StaffProfile.Status.values, 'all', 'inactive']:
        status = StaffProfile.Status.PENDING
    profiles = StaffProfile.objects.select_related('user', 'department', 'reviewed_by').prefetch_related('account_actions__actor')
    if status == 'inactive':
        profiles = profiles.filter(status=StaffProfile.Status.APPROVED, user__is_active=False)
    elif status != 'all':
        profiles = profiles.filter(status=status)
    q = request.GET.get('q', '').strip()
    if q:
        profiles = profiles.filter(Q(full_name__icontains=q) | Q(email__icontains=q) | Q(designation__icontains=q) | Q(department__name__icontains=q))
    page = Paginator(profiles, 25).get_page(request.GET.get('page'))
    for profile in page:
        profile.access_form = StaffAccountActionForm()
    return render(request, 'accounts/superadmin.html', {
        'page': page, 'q': q, 'status': status,
        'counts': {value: StaffProfile.objects.filter(status=value).count() for value in StaffProfile.Status.values},
        'statuses': [*StaffProfile.Status.choices, ('inactive', 'Deactivated staff')], 'departments': Department.objects.all(),
        'active_staff_count': StaffProfile.objects.filter(status='approved', user__is_active=True).count(),
        'inactive_staff_count': StaffProfile.objects.filter(status='approved', user__is_active=False).count(),
        'academic_branches': AcademicBranch.objects.select_related('department'), 'courses': Course.objects.all(), 'specializations': Specialization.objects.select_related('course'),
        'unassigned_staff': get_user_model().objects.filter(is_staff=True, staff_profile__isnull=True).order_by('username'),
    })


@superadmin_only
@require_POST
def superadmin_review(request, pk):
    profile = get_object_or_404(StaffProfile, pk=pk)
    form = StaffReviewForm(request.POST)
    if form.is_valid():
        data = form.cleaned_data
        try:
            reviewed = review_signup(request.user, profile.pk, data['decision'], data['notes'])
        except ValidationError as error:
            messages.error(request, ' '.join(error.messages))
        except OperationalError:
            messages.error(request, 'The system is busy. Please retry in a moment.')
        else:
            messages.success(request, f'{reviewed.full_name}: {reviewed.get_status_display().lower()}.')
    else:
        messages.error(request, 'Choose approve or reject and keep review notes within 500 characters.')
    return redirect('superadmin')


@superadmin_only
@require_POST
def superadmin_staff_access(request, pk):
    profile = get_object_or_404(StaffProfile, pk=pk)
    form = StaffAccountActionForm(request.POST)
    if form.is_valid():
        data = form.cleaned_data
        try:
            changed = manage_staff_account(request.user, profile.pk, data['action'], data['token'], data['notes'])
        except (ValidationError, IntegrityError) as error:
            messages.error(request, ' '.join(error.messages) if isinstance(error, ValidationError) else 'This action was already submitted. Refresh the staff list.')
        except OperationalError:
            messages.error(request, 'The system is busy. Please retry in a moment.')
        else:
            label = {'reapprove': 'approved', 'activate': 'activated', 'deactivate': 'deactivated'}[data['action']]
            messages.success(request, f'{changed.full_name}: account {label}.')
    else:
        messages.error(request, 'Invalid account action. Refresh the staff list and try again.')
    return redirect(reverse('superadmin') + '?status=all')


@superadmin_only
def superadmin_department(request):
    form = DepartmentForm(request.POST if request.method == 'POST' else None)

    def save(data):
        save_catalog(request.user, data['token'], form.save(commit=False))
        messages.success(request, 'Department created. It is now available for staff signup and department assignment.')
        return redirect('superadmin')

    return apply_action(request, form, save) or render(request, 'accounts/department.html', {'form': form})


def requester_signup(request):
    if request.user.is_authenticated:
        return redirect(home_url_name(request.user))
    form = RequesterSignupForm(request.POST if request.method == 'POST' else None)
    if request.method == 'POST' and form.is_valid():
        data = form.cleaned_data
        try:
            profile = submit_requester_signup(
                data['full_name'], data['roll_number'], data['branch'], data['email'], data['course'], data['password1'], data['specialization'],
                contact_number=data.get('contact_number', ''),
            )
        except ValidationError as error:
            form.add_error(None, error)
        except IntegrityError:
            form.add_error(None, 'An account already exists for this email or roll number.')
        except OperationalError:
            form.add_error(None, 'The system is busy. Please retry in a moment.')
        else:
            login(request, profile.user, backend='accounts.backends.EmailOrUsernameBackend')
            messages.success(request, 'Your requester account is ready. You can request available items immediately.')
            return redirect('requester_stock')
    return render(request, 'accounts/requester_signup.html', {
        'form': form, 'has_departments': AcademicBranch.objects.filter(active=True).exists(), 'has_courses': Course.objects.filter(active=True).exists(),
        'branch_options': [
            {'id': branch.pk, 'name': branch.name, 'course_ids': [course.pk for course in branch.courses.all() if course.active]}
            for branch in AcademicBranch.objects.filter(active=True).prefetch_related('courses')
        ],
        'specialization_options': list(Specialization.objects.filter(active=True, course__active=True).filter(Q(academic_branch__isnull=True) | Q(academic_branch__active=True)).values('id', 'name', 'course_id', 'academic_branch_id')),
    })


@superadmin_only
def staff_assignment(request, pk):
    from .forms import StaffAssignmentForm
    from .services import assign_staff_department
    user = get_object_or_404(get_user_model(), pk=pk, is_staff=True, is_active=True, is_superuser=False)
    profile = getattr(user, 'staff_profile', None)
    initial = {
        'full_name': profile.full_name if profile else user.get_full_name() or user.username,
        'email': user.email, 'department': profile.department_id if profile else None,
        'designation': profile.designation if profile else '',
    }
    form = StaffAssignmentForm(request.POST if request.method == 'POST' else None, initial=initial)

    def save(data):
        assign_staff_department(request.user, data['token'], user.pk, data['full_name'], data['email'], data['department'], data['designation'])
        messages.success(request, 'Staff department assigned. Inventory access now follows this department.')
        return redirect('superadmin')

    return apply_action(request, form, save) or render(request, 'accounts/staff_assignment.html', {'form': form, 'staff_user': user})


@superadmin_only
def education_option(request, kind, pk=None):
    from django.http import Http404
    from .forms import AcademicBranchForm, CourseForm, SpecializationForm
    from .services import save_education_option
    choices = {'branch': (AcademicBranch, AcademicBranchForm), 'course': (Course, CourseForm), 'specialization': (Specialization, SpecializationForm)}
    if kind not in choices:
        raise Http404
    model, form_class = choices[kind]
    instance = get_object_or_404(model, pk=pk) if pk else None
    form = form_class(request.POST if request.method == 'POST' else None, instance=instance)

    def save(data):
        save_education_option(request.user, data['token'], form.save(commit=False), branches=data.get('branches'))
        messages.success(request, f'{kind.capitalize()} saved. Active options are available in requester signup.')
        return redirect('superadmin')

    return apply_action(request, form, save) or render(request, 'accounts/education_option.html', {
        'form': form, 'title': f'{"Edit" if pk else "Add"} {kind}',
    })
