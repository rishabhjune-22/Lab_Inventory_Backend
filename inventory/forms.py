import uuid
from django import forms
from django.db.models import Q
from .models import Category, Component, Department, ItemType, Recipient, SubCategory
from .validators import validate_code, validate_institute_email, validate_recipient_id

CONDITIONS = [('Good', 'Good'), ('Worn', 'Worn / usable'), ('Damaged', 'Damaged / unavailable'), ('Needs maintenance', 'Needs maintenance / unavailable')]
USABLE_CONDITIONS = CONDITIONS[:2]


class ActionForm(forms.Form):
    token = forms.UUIDField(widget=forms.HiddenInput, initial=uuid.uuid4)


class ActionModelForm(forms.ModelForm):
    token = forms.UUIDField(widget=forms.HiddenInput, initial=uuid.uuid4)


class ClassificationForm(ActionModelForm):
    def clean_code(self):
        return validate_code(self.cleaned_data['code'])


CODE_HELP = 'Unique short code: 2–15 letters, digits, hyphens, or underscores (for example: SENS or LAB-EQ).'


class DepartmentForm(ClassificationForm):
    class Meta:
        model = Department
        fields = ['name', 'code', 'description']
        help_texts = {'code': CODE_HELP}

    def __init__(self, *args, is_create=False, **kwargs):
        super().__init__(*args, **kwargs)
        self.is_create = is_create
        if is_create and not self.instance.pk:
            self.fields['create_dept_admin'] = forms.BooleanField(
                required=False, initial=True,
                label='Create Department Admin account',
                help_text='Automatically creates a login account for this department (e.g. dept_ee@iitbhilai.ac.in).',
            )
            self.fields['admin_email'] = forms.EmailField(
                required=False, max_length=150,
                label='Department Admin email (optional)',
                help_text='Leave blank to auto-use dept_<code>@iitbhilai.ac.in.',
            )
            self.fields['admin_password'] = forms.CharField(
                required=False, strip=False,
                label='Department Admin password (optional)',
                widget=forms.PasswordInput(attrs={'autocomplete': 'new-password'}),
                help_text='Leave blank to generate a secure temporary password.',
            )

    def clean_admin_email(self):
        raw = (self.cleaned_data.get('admin_email') or '').strip()
        if not raw:
            return ''
        return validate_institute_email(raw)


class CategoryForm(ClassificationForm):
    class Meta:
        model = Category
        fields = ['name', 'code', 'department', 'description']
        help_texts = {'code': CODE_HELP, 'department': 'Optional. Scopes this category to a department.'}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['department'].required = False
        self.fields['department'].queryset = Department.objects.filter(is_active=True, is_deleted=False)


class SubCategoryForm(ClassificationForm):
    class Meta:
        model = SubCategory
        fields = ['category', 'name', 'code', 'description']
        help_texts = {'code': CODE_HELP}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        cat_filter = Q(is_deleted=False)
        if self.instance.pk and self.instance.category_id:
            cat_filter |= Q(pk=self.instance.category_id)
        self.fields['category'].queryset = Category.objects.filter(cat_filter)


class ItemTypeForm(ActionModelForm):
    class Meta:
        model = ItemType
        fields = ['name', 'stock_type']
        labels = {
            'name': 'Item type / component name',
            'stock_type': 'Item category (returnable / consumable)',
        }
        help_texts = {
            'name': 'Renaming updates the shared item type and linked department stock records while preserving its shared TYP barcode.',
            'stock_type': 'Choose whether units of this item type must be returned or are consumed on issue.',
        }


class RecipientForm(ActionModelForm):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        dept_filter = Q(is_active=True)
        if self.instance.pk and self.instance.department_id:
            dept_filter |= Q(pk=self.instance.department_id)
        self.fields['department'].queryset = Department.objects.filter(dept_filter)
        if self.instance.pk:
            self.fields['identifier'].disabled = True

    def clean_identifier(self):
        return validate_recipient_id(self.cleaned_data['identifier'])

    def clean_email(self):
        return validate_institute_email(self.cleaned_data['email'])

    class Meta:
        model = Recipient
        fields = ['identifier', 'full_name', 'department', 'email']
        labels = {'identifier': 'Student roll / employee ID'}


class ComponentForm(ActionModelForm):
    class Meta:
        model = Component
        fields = ['name', 'stock_type', 'department', 'category', 'sub_category', 'description', 'unit', 'minimum_stock_level']
        help_texts = {'minimum_stock_level': 'Alert below this many available individual units.'}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['department'].queryset = Department.objects.filter(is_active=True)
        self.fields['category'].queryset = Category.objects.filter(
            Q(is_deleted=False) | (Q(pk=self.instance.category_id) if self.instance.pk and self.instance.category_id else Q(pk__in=[]))
        )
        self.fields['sub_category'].queryset = SubCategory.objects.filter(
            Q(is_deleted=False) | (Q(pk=self.instance.sub_category_id) if self.instance.pk and self.instance.sub_category_id else Q(pk__in=[]))
        ).select_related('category')
        self.fields['sub_category'].required = False
        if self.instance.pk:
            self.fields['name'].disabled = True

    def clean(self):
        data = super().clean()
        cat = data.get('category')
        sub = data.get('sub_category')
        if sub is not None:
            if cat is None:
                data['category'] = sub.category
            elif sub.category_id != cat.pk:
                self.add_error('sub_category', 'Selected sub category does not belong to the chosen category.')
        return data
