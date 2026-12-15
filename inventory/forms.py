import uuid
from django import forms
from django.db.models import Q
from .models import Category, Component, Department, ItemType, Recipient
from .validators import validate_code, validate_recipient_id

CONDITIONS = [('Good', 'Good'), ('Worn', 'Worn / usable'), ('Damaged', 'Damaged / unavailable'), ('Needs maintenance', 'Needs maintenance / unavailable')]
USABLE_CONDITIONS = CONDITIONS[:2]


class ActionForm(forms.Form):
    token = forms.UUIDField(widget=forms.HiddenInput, initial=uuid.uuid4)


class ActionModelForm(forms.ModelForm):
    token = forms.UUIDField(widget=forms.HiddenInput, initial=uuid.uuid4)


class ClassificationForm(ActionModelForm):
    def clean_code(self):
        return validate_code(self.cleaned_data['code'])


class DepartmentForm(ClassificationForm):
    class Meta:
        model = Department
        fields = ['name', 'code', 'description']


class CategoryForm(ClassificationForm):
    class Meta:
        model = Category
        fields = ['name', 'code', 'description']


class ItemTypeForm(ActionModelForm):
    class Meta:
        model = ItemType
        fields = ['name']
        labels = {'name': 'Item type / component name'}
        help_texts = {'name': 'Renaming updates the shared item type and linked department stock records while preserving its shared TYP barcode.'}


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
        return self.cleaned_data['email'].lower()

    class Meta:
        model = Recipient
        fields = ['identifier', 'full_name', 'department', 'email']
        labels = {'identifier': 'Student roll / employee ID'}


class ComponentForm(ActionModelForm):
    class Meta:
        model = Component
        fields = ['name', 'stock_type', 'department', 'category', 'description', 'unit', 'minimum_stock_level']
        help_texts = {'minimum_stock_level': 'Alert below this many available individual units.'}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['department'].queryset = Department.objects.filter(is_active=True)
        if self.instance.pk:
            self.fields['name'].disabled = True
            self.fields['stock_type'].disabled = True
