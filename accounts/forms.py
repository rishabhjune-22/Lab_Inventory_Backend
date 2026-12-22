from django import forms
from django.contrib.auth import get_user_model, password_validation
from django.contrib.auth.forms import AuthenticationForm
from django.core.exceptions import ValidationError
from django.db.models import Q
from inventory.models import Department
from inventory.forms import ActionForm, ActionModelForm
from .models import AcademicBranch, Course, Specialization, StaffProfile


class StaffSignupForm(forms.Form):
    full_name = forms.CharField(label='Full name', max_length=150, widget=forms.TextInput(attrs={'autocomplete': 'name', 'autofocus': True}))
    email = forms.EmailField(max_length=150, widget=forms.EmailInput(attrs={'autocomplete': 'email'}))
    department = forms.ModelChoiceField(queryset=Department.objects.filter(is_active=True, is_deleted=False), empty_label='Select department')
    designation = forms.CharField(max_length=120, help_text='For example: Junior Technical Assistant')
    password1 = forms.CharField(label='Password', strip=False, widget=forms.PasswordInput(attrs={'autocomplete': 'new-password'}), help_text=password_validation.password_validators_help_text_html())
    password2 = forms.CharField(label='Confirm password', strip=False, widget=forms.PasswordInput(attrs={'autocomplete': 'new-password'}))

    def clean_email(self):
        email = self.cleaned_data['email'].lower()
        User = get_user_model()
        if User.objects.filter(Q(email__iexact=email) | Q(username__iexact=email)).exists() or StaffProfile.objects.filter(email__iexact=email).exists():
            raise ValidationError('An account or application already exists for this email. Sign in or contact the superadmin.')
        return email

    def clean(self):
        data = super().clean()
        password = data.get('password1')
        if password and data.get('password2') and password != data['password2']:
            self.add_error('password2', 'The passwords do not match.')
        if password:
            candidate = get_user_model()(username=data.get('email', ''), email=data.get('email', ''), first_name=data.get('full_name', ''))
            try:
                password_validation.validate_password(password, candidate)
            except ValidationError as error:
                self.add_error('password1', error)
        return data


class StaffAuthenticationForm(AuthenticationForm):
    username = forms.CharField(label='Email or username', max_length=254, widget=forms.TextInput(attrs={'autofocus': True, 'autocomplete': 'username'}))
    error_messages = {
        'invalid_login': 'Unable to sign in. Check your email / username and password.',
        'inactive': 'This account is not active.',
    }

    def get_invalid_login_error(self):
        # The backend correctly refuses pending/inactive users. Explain that
        # refusal only after verifying credentials, without authenticating them.
        identifier = self.cleaned_data.get('username', '').strip()
        password = self.cleaned_data.get('password')
        if identifier and password:
            matches = list(get_user_model().objects.filter(
                Q(username__iexact=identifier) | Q(email__iexact=identifier),
            ).select_related('staff_profile')[:2])
            if len(matches) == 1:
                user = matches[0]
                profile = getattr(user, 'staff_profile', None)
                if profile and profile.status != StaffProfile.Status.APPROVED and user.check_password(password):
                    if profile.status == StaffProfile.Status.REJECTED:
                        return ValidationError(
                            'Your staff account is not approved. Your application was rejected. Please contact the superadmin.',
                            code='staff_rejected',
                        )
                    return ValidationError(
                        'Your staff account is not approved yet. It must be approved first by a superadmin before you can sign in.',
                        code='staff_not_approved',
                    )
                if profile and profile.status == StaffProfile.Status.APPROVED and not user.is_active and user.check_password(password):
                    return ValidationError('Your staff account has been deactivated. Please contact the superadmin.', code='staff_deactivated')
        return super().get_invalid_login_error()

    def confirm_login_allowed(self, user):
        super().confirm_login_allowed(user)
        if getattr(user, 'requester_profile', None) and not user.is_staff and not user.is_superuser:
            return
        if not user.is_staff and not user.is_superuser:
            raise ValidationError('This workspace requires an approved staff account.', code='not_staff')


class StaffReviewForm(forms.Form):
    decision = forms.ChoiceField(choices=[('approve', 'Approve'), ('reject', 'Reject')])
    notes = forms.CharField(max_length=500, required=False, label='Review notes', widget=forms.Textarea(attrs={'rows': 2}))


class StaffAccountActionForm(ActionForm):
    action = forms.ChoiceField(choices=[('reapprove', 'Approve rejected staff'), ('activate', 'Activate account'), ('deactivate', 'Deactivate account'), ('delete', 'Delete account')])
    notes = forms.CharField(max_length=500, required=False)


class RequesterSignupForm(StaffSignupForm):
    # Reuse email and password validation; requesters do not need staff approval.
    department = None
    designation = None
    roll_number = forms.CharField(label='Roll number', max_length=50)
    branch = forms.ModelChoiceField(
        queryset=AcademicBranch.objects.filter(active=True, is_deleted=False), label='Branch / discipline', empty_label='Select branch / discipline',
        help_text='Select your course first, then choose one of its branches.',
    )
    course = forms.ModelChoiceField(queryset=Course.objects.filter(active=True, is_deleted=False), empty_label='Select course')
    specialization = forms.ModelChoiceField(
        queryset=Specialization.objects.filter(active=True, is_deleted=False, course__active=True, course__is_deleted=False).filter(Q(academic_branch__isnull=True) | Q(academic_branch__active=True)).select_related('course'),
        required=False, empty_label='No specialization / not applicable',
        help_text='Optional. Options follow your selected course and branch.',
    )
    field_order = ['full_name', 'roll_number', 'email', 'course', 'branch', 'specialization', 'password1', 'password2']

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['branch'].queryset = AcademicBranch.objects.none()
        self.fields['specialization'].queryset = Specialization.objects.none()
        if self.is_bound:
            course_id = self.data.get('course', '')
            branch_id = self.data.get('branch', '')
            if self.valid_id(course_id):
                self.fields['branch'].queryset = AcademicBranch.objects.filter(active=True, is_deleted=False, courses__pk=course_id, courses__active=True, courses__is_deleted=False).distinct()
                if self.valid_id(branch_id):
                    self.fields['specialization'].queryset = Specialization.objects.filter(
                        active=True, is_deleted=False, course_id=course_id, course__active=True, course__is_deleted=False,
                        academic_branch_id=branch_id, academic_branch__active=True, academic_branch__is_deleted=False,
                        academic_branch__courses__pk=course_id,
                    ).select_related('course').distinct()

    @staticmethod
    def valid_id(value):
        return str(value).isascii() and str(value).isdigit() and len(str(value)) <= 12

    def clean_roll_number(self):
        from inventory.validators import validate_recipient_id
        from .models import RequesterProfile
        roll = validate_recipient_id(self.cleaned_data['roll_number'])
        if RequesterProfile.objects.filter(roll_number__iexact=roll).exists():
            raise ValidationError('An account already exists for this roll number.')
        return roll

    def clean(self):
        from inventory.models import Recipient
        data = super().clean()
        roll, email = data.get('roll_number'), data.get('email')
        if roll and email:
            existing = Recipient.objects.filter(Q(identifier__iexact=roll) | Q(email__iexact=email))
            if existing.exclude(identifier__iexact=roll, email__iexact=email).exists():
                self.add_error(None, 'This roll number or email is already registered with different details. Contact lab staff to correct the recipient record.')
        return data


class StaffAssignmentForm(ActionForm):
    full_name = forms.CharField(max_length=150)
    email = forms.EmailField(max_length=150)
    department = forms.ModelChoiceField(queryset=Department.objects.filter(is_active=True, is_deleted=False))
    designation = forms.CharField(max_length=120)


class CourseForm(ActionModelForm):
    class Meta:
        model = Course
        fields = ['name', 'branches', 'active']
        help_texts = {'branches': 'Branches available after students choose this course. Select multiple as needed.', 'active': 'Available for new requester signups when enabled.'}


class SpecializationForm(ActionModelForm):
    class Meta:
        model = Specialization
        fields = ['course', 'name', 'academic_branch', 'active']
        help_texts = {'active': 'Available for new requester signups when its course is also active.'}

    def clean(self):
        data = super().clean()
        if data.get('active') and not data.get('academic_branch'):
            self.add_error('academic_branch', 'Choose the branch this specialization belongs to.')
        return data

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if self.instance.pk:
            self.fields['course'].disabled = True


class AcademicBranchForm(ActionModelForm):
    class Meta:
        model = AcademicBranch
        fields = ['name', 'department', 'active']
        help_texts = {'department': 'Offering department, where applicable.', 'active': 'Available in requester branch selection when enabled.'}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        dept_filter = Q(is_active=True)
        if self.instance.pk and self.instance.department_id:
            dept_filter |= Q(pk=self.instance.department_id)
        self.fields['department'].queryset = Department.objects.filter(dept_filter)
