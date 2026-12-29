from django import forms
from .forms import ActionForm
from .models import Department, Category, Component, SubCategory
from .validators import validate_recipient_id


class DepartmentAction(ActionForm):
    department = forms.ModelChoiceField(queryset=Department.objects.filter(is_active=True, is_deleted=False), required=False, help_text='Select the issuing department. A shared barcode can exist in several departments.')


class ReceiptForm(DepartmentAction):
    name = forms.CharField(max_length=120, label='Item type / component name')
    category = forms.ModelChoiceField(queryset=Category.objects.filter(is_deleted=False), required=False)
    sub_category = forms.ModelChoiceField(queryset=SubCategory.objects.filter(is_deleted=False).select_related('category'), required=False, label='Sub category (optional)')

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
    stock_type = forms.ChoiceField(choices=Component.StockType.choices)
    quantity = forms.IntegerField(min_value=1, max_value=1000000, label='Individual units received')
    unit = forms.CharField(max_length=30, initial='pcs')
    condition = forms.ChoiceField(choices=[('Good', 'Usable'), ('Damaged', 'Damaged / unavailable')])
    location = forms.CharField(max_length=120, initial='Lab store')
    reference = forms.CharField(max_length=100, required=False, label='Receipt reference')


class IssueForm(DepartmentAction):
    roll = forms.CharField(max_length=50, label='Student roll / employee ID')
    codes = forms.CharField(widget=forms.Textarea(attrs={'rows': 6}), label='Item types and quantities', help_text='Each repeated barcode adds one unit. You may also type TYP-000001 x 3.')
    expected_return_date = forms.DateField(required=False, widget=forms.DateInput(attrs={'type': 'date'}))
    remarks = forms.CharField(max_length=400, required=False, widget=forms.Textarea(attrs={'rows': 2}))

    def clean_roll(self):
        return validate_recipient_id(self.cleaned_data['roll'])


class ReturnForm(ActionForm):
    borrowing_id = forms.IntegerField(widget=forms.HiddenInput)
    received = forms.IntegerField(min_value=0, label='Actual units received')
    damaged = forms.IntegerField(min_value=0, initial=0, label='Damaged units within received quantity')
    close_issue = forms.BooleanField(required=False, initial=True, label='Close this issue and record any unreturned units as missing')
    remarks = forms.CharField(max_length=400, required=False, widget=forms.Textarea(attrs={'rows': 2}))


class RepairForm(DepartmentAction):
    code = forms.CharField(max_length=30, label='Shared item barcode')
    quantity = forms.IntegerField(min_value=1, label='Units repaired / made usable')
    remarks = forms.CharField(max_length=400, required=False, widget=forms.Textarea(attrs={'rows': 3}))
